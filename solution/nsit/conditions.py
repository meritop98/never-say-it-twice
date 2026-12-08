"""Ends rules whose condition is met, and flags rules that name files which no longer exist.

Conditions are checked with git and the filesystem only. A missing path is never a reason to retire a rule:
it is flagged for review, with the new location if git shows a rename.
"""
import os
import re
import shutil
import subprocess
import tempfile

from . import redact, store


def git(root, *args):
    try:
        r = subprocess.run(["git"] + list(args), cwd=root, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def branch_tip(root, name):
    for ref in (name, "origin/" + name, "refs/remotes/origin/" + name):
        sha = git(root, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
        if sha:
            return sha
    return None


def current_branch(root):
    return git(root, "rev-parse", "--abbrev-ref", "HEAD")


def targets(root, branch=None):
    """Commits a branch counts as merged into: the default branch (local or remote), and HEAD unless HEAD is
    that branch itself (a branch is never "merged into itself")."""
    out = []
    refs = ["main", "master", "origin/HEAD", "origin/main", "origin/master"]
    if branch and current_branch(root) not in (branch, None):
        refs.append("HEAD")
    for ref in refs:
        sha = git(root, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
        if sha and sha not in out:
            out.append(sha)
    return out


def is_merged(root, sha, branch=None):
    for t in targets(root, branch):
        try:
            r = subprocess.run(["git", "merge-base", "--is-ancestor", sha, t], cwd=root, capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return False
        if r.returncode == 0:
            return True
    return False


# An event the person named as the end of a rule ("until PR #88 merges", "until INFRA-212 is closed"). Nothing
# outside the project is asked (no network): it ends when the person says it happened, or when git shows a
# local branch it names merged. Ambiguous evidence never ends it.
EVENT_ID = re.compile(r"#\d+|\b[A-Za-z][A-Za-z0-9]*-\d+\b|\bv?\d+(?:\.\d+)+\b")
DONE = re.compile(r"(?i)\b(?:closed|merged|landed|shipped|released|resolved|finished|done|completed?|deployed|"
                  r"went (?:out|in|live)|is (?:in|out|live)|got (?:in|through))\b")
NOT_DONE = re.compile(r"(?i)(?:\bnot\b|n't\b|\balmost\b|\bnearly\b|\bsoon\b|\babout to\b|\bshould be\b|\bwill be\b|"
                      r"\bonce\b|\bwhen\b|\buntil\b|\bif\b|\bmaybe\b|\bhopefully\b|\byet\b|\bstill\b|\bwhether\b)")


DONE_WORDS = ("closed", "merged", "landed", "shipped", "released", "resolved", "finished", "done", "complete",
              "completed", "deployed", "merge", "close", "land", "lands", "ships", "release")


def event_ids(text):
    return {m.lower() for m in EVENT_ID.findall(text or "")}


def confirms(event, prompt):
    """True when a sentence of the prompt says, plainly and affirmatively, that the event happened: it names
    the same identifiers (#88 is not #86), or, if the event has none, most of its words."""
    from .grounding import sentences, stems
    from .grounding import _stem
    ids = event_ids(event)
    words = stems(event) - {_stem(w) for w in DONE_WORDS}
    for s in sentences(prompt or ""):
        if s.rstrip().endswith("?") or NOT_DONE.search(s) or not DONE.search(s):
            continue
        if ids:
            if ids <= event_ids(s):
                return True
        elif words and len(words & stems(s)) * 2 >= len(words):
            return True
    return False


def mentions(event, prompt):
    ids = event_ids(event)
    from .grounding import stems
    return bool(ids & event_ids(prompt)) if ids else len(stems(event) & stems(prompt or "")) >= 2


def local_branch(root, text):
    """A local branch the event names, if any ("until feature/pricing lands")."""
    names = (git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads") or "").splitlines()
    for n in sorted(names, key=len, reverse=True):
        if n not in ("main", "master") and re.search(r"(?<![\w/.-])%s(?![\w/-])" % re.escape(n), text or ""):
            return n
    return None


def prepare(entry, root):
    """Called when an entry is created: records what is needed to judge its condition later."""
    exp = entry.get("expires")
    if exp and exp.get("type") == "event":
        b = local_branch(root, exp.get("value"))
        if b:  # clear local evidence can end it: only work not yet merged now
            tip = branch_tip(root, b)
            exp["branch"], exp["tip"] = b, tip
            exp["seen_unmerged"] = bool(tip and not is_merged(root, tip, b))
    if exp and exp.get("type") == "branch_merged":
        tip = branch_tip(root, exp["value"])
        exp["tip"] = tip
        # Only work that was not yet merged when the rule was made can end it: a branch that doesn't exist
        # yet, or is already merged, has to get new commits first.
        exp["seen_unmerged"] = bool(tip and not is_merged(root, tip, exp["value"]))


def check(entry, root, session_id=None):
    """Returns a reason string if the entry's condition is met now, else None."""
    exp = entry.get("expires")
    if not exp:
        return None
    t, v = exp.get("type"), exp.get("value")
    if t == "date":
        try:
            if store.now().date().isoformat() >= v:
                return "its end date %s has come" % v
        except TypeError:
            return None
    elif t == "event":
        b = exp.get("branch")
        if b and exp.get("seen_unmerged"):
            tip = branch_tip(root, b) or exp.get("tip")
            if tip and is_merged(root, tip, b):
                return "branch `%s` has been merged" % b
        return None  # otherwise only the person can say it happened
    elif t == "branch_merged":
        tip = branch_tip(root, v)
        if not tip:
            if exp.get("tip") and exp.get("seen_unmerged"):
                if is_merged(root, exp["tip"], v):
                    return "branch `%s` has been merged" % v
                return "branch `%s` was deleted after it existed (most likely merged)" % v
            return None
        if not is_merged(root, tip, v):
            if not exp.get("seen_unmerged"):
                exp["seen_unmerged"] = True
                exp["_changed"] = True
            exp["tip"] = tip
            return None
        if exp.get("seen_unmerged"):
            return "branch `%s` has been merged" % v
    elif t == "path_missing":
        if not os.path.exists(os.path.join(root, v)):
            return "`%s` is gone" % v
    elif t == "path_exists":
        if os.path.exists(os.path.join(root, v)):
            return "`%s` now exists" % v
    elif t == "session":
        if session_id and v not in (session_id, "current"):
            return "it was for one session only"
    return None


def renames(root):
    """{old_path: new_path} from recent committed renames and from uncommitted moves. Nothing is written to
    git: uncommitted moves are found by hashing files in memory (`git hash-object` without -w) and matching
    them to deleted tracked files, then by file name."""
    found = {}
    log = git(root, "log", "-M", "--diff-filter=R", "--name-status", "--format=", "-n", "300")
    for line in (log or "").splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[0].startswith("R") and parts[1] not in found:
            found[parts[1]] = parts[2]
    deleted = (git(root, "ls-files", "-d") or "").splitlines()
    if not deleted:
        return found
    untracked = [u for u in (git(root, "ls-files", "-o", "--exclude-standard") or "").splitlines()[:2000]
                 if not redact.ENV_FILE.match(os.path.basename(u))]
    blobs = {}
    for d in deleted[:200]:
        info = git(root, "ls-files", "-s", "--", d)
        if info:
            blobs[info.split()[1]] = d
    if blobs and untracked:
        try:
            r = subprocess.run(["git", "hash-object", "--stdin-paths"], cwd=root, input="\n".join(untracked),
                               capture_output=True, text=True, timeout=15)
            for path, sha in zip(untracked, r.stdout.split()):
                if sha in blobs:
                    found[blobs[sha]] = path
        except (OSError, subprocess.SubprocessError):
            pass
    for d in deleted:
        if d not in found:
            same = [u for u in untracked if os.path.basename(u) == os.path.basename(d)]
            if len(same) == 1:
                found[d] = same[0]
    return found


def stale_note(path, moved):
    key = path.rstrip("/")
    new = moved.get(key)
    if not new:  # a folder moved: derive its new location from a file that was in it
        for old, nw in moved.items():
            if old.startswith(key + "/"):
                rest = old[len(key) + 1:]
                if nw.endswith(rest):
                    new = nw[: len(nw) - len(rest)].rstrip("/")
                    break
    return "`%s` no longer exists%s" % (path, (", it moved to `%s`" % new) if new else "")


def refresh(root, data, session_id=None):
    """Retires entries whose condition is met and (un)flags entries whose paths are missing.
    Returns (retired [(entry, reason)], flagged [entry], changed [entry whose condition state moved on]);
    changes data in place."""
    retired, flagged, changed, moved = [], [], [], None
    for e in store.active(data):
        reason = check(e, root, session_id)
        if (e.get("expires") or {}).pop("_changed", None):
            changed.append(e)
        if reason:
            e["status"] = "retired"
            e["ended"] = store.today()
            e["retired_reason"] = "condition met: " + reason
            retired.append((e, reason))
            continue
        missing = [a for a in e.get("anchors") or [] if not os.path.exists(os.path.join(root, a))]
        if missing:
            if moved is None:
                moved = renames(root)
            e["flag"] = "; ".join(stale_note(a, moved) for a in missing) + " (review this rule)"
            flagged.append(e)
        elif e.get("flag"):
            e.pop("flag")
    return retired, flagged, changed


PATH_TOKEN = re.compile(r"`([^`\s]+)`")


def stale_claude_md_lines(root, moved=None):
    """Lines of the person's own CLAUDE.md (outside our block) that name a path which no longer exists.
    Only backticked tokens that look like paths are checked, to stay quiet on prose."""
    p = os.path.join(root, "CLAUDE.md")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        text = f.read()
    text = re.sub(r"<!-- nsit:begin.*?<!-- nsit:end -->", "", text, flags=re.S)
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for tok in PATH_TOKEN.findall(line):
            if "/" not in tok or re.search(r"[*?<>{}$|]|://", tok) or tok.startswith(("-", "~", "/", "http")):
                continue
            if os.path.exists(os.path.join(root, tok)):
                continue
            if not git(root, "log", "-n", "1", "--format=%h", "--", tok.rstrip("/")):
                continue  # never tracked here: a build output or an example, not a moved file
            if moved is None:
                moved = renames(root)
            out.append("CLAUDE.md line %d: %s" % (n, stale_note(tok, moved)))
    return out
