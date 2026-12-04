"""Ends rules whose condition is met, and flags rules that name files which no longer exist.

Conditions are checked with git and the filesystem only. A missing path is never a reason to retire a rule:
it is flagged for review, with the new location if git shows a rename.
"""
import os
import re
import shutil
import subprocess
import tempfile

from . import store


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


def targets(root):
    """Commits a branch counts as merged into: HEAD and the default branch, if they exist."""
    out = []
    for ref in ("HEAD", "main", "master", "origin/HEAD"):
        sha = git(root, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
        if sha and sha not in out:
            out.append(sha)
    return out


def is_merged(root, sha):
    for t in targets(root):
        if subprocess.run(["git", "merge-base", "--is-ancestor", sha, t], cwd=root,
                          capture_output=True).returncode == 0:
            return True
    return False


def prepare(entry, root):
    """Called when an entry is created: records what is needed to judge its condition later."""
    exp = entry.get("expires")
    if exp and exp.get("type") == "branch_merged":
        tip = branch_tip(root, exp["value"])
        exp["tip"] = tip
        exp["merged_at_start"] = bool(tip and is_merged(root, tip))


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
    elif t == "branch_merged":
        tip = branch_tip(root, v) or exp.get("tip")
        if not tip:
            return None
        if exp.get("merged_at_start") and tip == exp.get("tip"):
            return None  # already merged when the rule was made: wait for new work on the branch to land
        if is_merged(root, tip):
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
    """{old_path: new_path} from recent committed renames and from uncommitted moves. The uncommitted check
    uses a throwaway copy of the index, so the person's staging area is never touched."""
    found = {}
    log = git(root, "log", "-M", "--diff-filter=R", "--name-status", "--format=", "-n", "300")
    for line in (log or "").splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[0].startswith("R") and parts[1] not in found:
            found[parts[1]] = parts[2]
    gitdir = git(root, "rev-parse", "--git-dir")
    if gitdir:
        index = os.path.join(root, gitdir, "index") if not os.path.isabs(gitdir) else os.path.join(gitdir, "index")
        if os.path.exists(index):
            tmpdir = tempfile.mkdtemp(prefix="nsit-idx-")
            try:
                tmp = os.path.join(tmpdir, "index")
                shutil.copyfile(index, tmp)
                env = dict(os.environ, GIT_INDEX_FILE=tmp)
                subprocess.run(["git", "add", "-A"], cwd=root, env=env, capture_output=True, timeout=20)
                r = subprocess.run(["git", "diff", "--cached", "-M", "--name-status", "HEAD"], cwd=root, env=env,
                                   capture_output=True, text=True, timeout=20)
                for line in r.stdout.splitlines():
                    parts = line.split("\t")
                    if len(parts) == 3 and parts[0].startswith("R"):
                        found[parts[1]] = parts[2]
            except (OSError, subprocess.SubprocessError):
                pass
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)
    return found


def stale_note(path, moved):
    new = moved.get(path.rstrip("/"))
    return "`%s` no longer exists%s" % (path, (", it moved to `%s`" % new) if new else "")


def refresh(root, data, session_id=None):
    """Retires entries whose condition is met and (un)flags entries whose paths are missing.
    Returns (retired [(entry, reason)], flagged [entry]); changes data in place."""
    retired, flagged, moved = [], [], None
    for e in store.active(data):
        reason = check(e, root, session_id)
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
    return retired, flagged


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
            if ("/" in tok or re.search(r"\.[a-z]{1,5}$", tok)) and not re.search(r"[*?<>{}$]|://", tok) \
                    and not tok.startswith(("-", "~", "/")):
                if not os.path.exists(os.path.join(root, tok)):
                    if moved is None:
                        moved = renames(root)
                    out.append("CLAUDE.md line %d: %s" % (n, stale_note(tok, moved)))
    return out
