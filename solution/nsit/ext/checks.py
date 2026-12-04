"""Extension `checks`: back a rule with something executable, so breaking it is noticed right away.

Two kinds of check, both attached to a memory entry (the rule they back):
- forbid: a regex that must not appear in files matching --paths. Pure Python, runs nothing, needs no approval.
- run:    a command (argv, no shell) that must exit 0, for example a test or a linter. It runs automatically
          only if the person approved that exact command on this machine, from a terminal (`nsit-ext checks
          approve ID`). Claude can propose a run check; it cannot approve one. A check that arrives with a
          clone or a pull is not approved until someone here approves it. Changing the command needs a new
          approval.

When: after Claude edits a file the check covers (Edit/Write/MultiEdit, or a shell write the core can see),
and on demand with `nsit-ext checks run` (for CI too). A failing check tells Claude which rule it breaks; the
output is cut short and secret-filtered and never kept. A check stops running once its rule is retired or
superseded.
"""
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys

from .. import enforce, redact, store
from . import ExtError, load, load_state, save, save_state

APPROVALS = "approved-checks.json"
DEFAULT_TIMEOUT = 20
MAX_TIMEOUT = 120
TAIL_LINES = 12
SHELL_TOKENS = re.compile(r"[;&|<>`]|\$\(")
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".tox", "dist", "build"}
MAX_FILE = 1_000_000


def _who(root):
    return store.git_user(root) or "user"


def approval_key(check):
    blob = json.dumps({"argv": check.get("argv"), "timeout": check.get("timeout")}, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def is_approved(root, check):
    if check.get("kind") != "run":
        return True
    return approval_key(check) in load_state(root, APPROVALS, {})


def _active_entry(root, entry_id):
    data = store.load(root)
    e = store.get(data, entry_id)
    if not e or e.get("status", "active") != "active":
        raise ValueError("no active memory entry %s to back with a check (see `nsit list`)" % entry_id)
    return e


def _new_id(cfg):
    n = 1 + max([int(c["id"][1:]) for c in cfg["checks"] if re.match(r"^c\d+$", c.get("id", ""))] or [0])
    return "c%d" % n


def _paths(v):
    out = []
    for p in [x.strip().strip("`'\"") for x in (v or "").split(",") if x.strip()]:
        p = p[2:] if p.startswith("./") else p
        if p.endswith("/"):
            p += "**"
        out.append(p)
    return out


def add(root, entry_id, forbid=None, run=None, paths=None, timeout=None):
    if bool(forbid) == bool(run):
        raise ValueError("give exactly one of --forbid REGEX or --run \"COMMAND\"")
    e = _active_entry(root, entry_id)
    check = {"entry": entry_id, "paths": _paths(paths), "added": store.today(), "who": _who(root)}
    if forbid:
        re.compile(forbid)
        check.update(kind="forbid", pattern=forbid)
        fields = {"pattern": forbid}
    else:
        try:
            argv = shlex.split(run)
        except ValueError as err:
            raise ValueError("cannot read --run: %s" % err)
        if not argv:
            raise ValueError("--run is empty")
        bad = [t for t in argv if SHELL_TOKENS.search(t)]
        if bad:
            raise ValueError("--run takes one command and its arguments, run without a shell (found %s). "
                             "Put a pipeline in a script and run that" % ", ".join(repr(b) for b in bad[:3]))
        if os.path.basename(argv[0]) in ("nsit", "nsit-ext", "claude"):
            raise ValueError("a check cannot run %s" % argv[0])
        t = int(timeout or DEFAULT_TIMEOUT)
        if not 1 <= t <= MAX_TIMEOUT:
            raise ValueError("--timeout must be 1 to %d seconds" % MAX_TIMEOUT)
        check.update(kind="run", argv=argv, timeout=t)
        fields = {"command": run}
    for name, val in dict(fields, paths=",".join(check["paths"])).items():
        found = redact.scan(val, root)
        if found:
            raise redact.SecretError("%s looks like it holds a secret (%s); nothing was saved" % (name, ", ".join(sorted(set(found)))))
    with store.locked(root):
        cfg = load(root)
        for c in cfg["checks"]:
            if c.get("entry") == entry_id and c.get("kind") == check["kind"] and \
                    c.get("pattern") == check.get("pattern") and c.get("argv") == check.get("argv"):
                return c, False, e
        check["id"] = _new_id(cfg)
        cfg["checks"].append(check)
        save(root, cfg)
    return check, True, e


def remove(root, check_id):
    with store.locked(root):
        cfg = load(root)
        keep = [c for c in cfg["checks"] if c.get("id") != check_id]
        if len(keep) == len(cfg["checks"]):
            raise ValueError("no check %s (see `nsit-ext checks list`)" % check_id)
        cfg["checks"] = keep
        save(root, cfg)


def get(root, check_id):
    for c in load(root)["checks"]:
        if c.get("id") == check_id:
            return c
    raise ValueError("no check %s (see `nsit-ext checks list`)" % check_id)


def approve(root, check_id, ask=None):
    """Records approval of a run check's exact command on this machine. Needs a person at a terminal: `ask`
    is called with the question and must return their answer (the CLI reads it from the terminal)."""
    c = get(root, check_id)
    if c.get("kind") != "run":
        return c, "needs no approval: a forbid check runs nothing"
    if ask is None:
        raise ExtError("approving a command needs a person at a terminal")
    answer = ask("Check %s backs rule [%s]. Run this command automatically after edits it covers?\n  %s\n"
                 "(cwd: the project, no shell, timeout %ss). Type the check id (%s) to approve: "
                 % (c["id"], c["entry"], " ".join(shlex.quote(a) for a in c["argv"]), c["timeout"], c["id"]))
    if (answer or "").strip() != c["id"]:
        return c, "not approved"
    with store.locked(root):
        ap = load_state(root, APPROVALS, {})
        ap[approval_key(c)] = {"check": c["id"], "when": store.today()}
        save_state(root, APPROVALS, ap)
    return c, "approved on this machine"


def revoke(root, check_id):
    c = get(root, check_id)
    with store.locked(root):
        ap = load_state(root, APPROVALS, {})
        ap.pop(approval_key(c), None)
        save_state(root, APPROVALS, ap)
    return c


# ---------- running ----------

def covers(check, rel):
    if not rel or rel.startswith(".claude/") or rel.startswith(".git/"):
        return False
    pats = check.get("paths") or []
    return not pats or any(enforce._glob_match(rel, p) for p in pats)


def _project_files(root, check):
    rels = None
    try:
        r = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=root, capture_output=True,
                           timeout=15)
        if r.returncode == 0:
            rels = [x for x in r.stdout.decode("utf-8", "replace").split("\0") if x]
    except (OSError, subprocess.SubprocessError):
        pass
    if rels is None:
        rels = []
        for d, dirs, files in os.walk(root):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            rels += [os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/") for f in files]
    return [r for r in rels if covers(check, r) and not redact.ENV_FILE.match(os.path.basename(r))]


def _clean_line(text, root):
    try:
        clean, found = redact.redact(text, root)
        return "(line hidden: it looks like it holds a secret)" if found else clean
    except Exception:
        return "(line hidden)"


def run_forbid(check, root, rels):
    rx = re.compile(check["pattern"])
    hits = []
    for rel in rels:
        p = os.path.join(root, rel)
        try:
            if os.path.getsize(p) > MAX_FILE:
                continue
            with open(p, encoding="utf-8") as f:
                for i, line in enumerate(f, 1):
                    if rx.search(line):
                        hits.append("%s:%d: %s" % (rel, i, _clean_line(line.strip()[:160], root)))
        except (OSError, UnicodeDecodeError):
            continue
    return hits


def run_command(check, root):
    """(ok, summary lines). Never through a shell; output is cut short and secret-filtered."""
    try:
        r = subprocess.run(check["argv"], cwd=root, stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=check.get("timeout") or DEFAULT_TIMEOUT)
    except subprocess.TimeoutExpired:
        return False, ["timed out after %ss" % check.get("timeout")]
    except OSError as e:
        return False, ["could not start: %s" % type(e).__name__]
    if r.returncode == 0:
        return True, []
    out = (r.stdout + b"\n" + r.stderr).decode("utf-8", "replace")
    lines = [l.rstrip() for l in out.splitlines() if l.strip()][-TAIL_LINES:]
    return False, ["exit %d" % r.returncode] + [_clean_line(l[:200], root) for l in lines]


def _active_checks(root, cfg):
    data = store.load(root)
    out = []
    for c in cfg["checks"]:
        e = store.get(data, c.get("entry"))
        if e and e.get("status", "active") == "active":
            out.append((c, e))
    return out


def touched(root, tool, inp):
    paths = []
    if tool in ("Edit", "Write", "MultiEdit"):
        paths = [inp.get("file_path") or ""]
    elif tool == "Bash":
        paths = enforce.write_targets(inp.get("command") or "")
    return [r for r in (enforce._rel(p, root) for p in paths) if r]


def describe(c):
    if c["kind"] == "forbid":
        where = ", ".join(c.get("paths") or []) or "any file"
        return "no match for /%s/ in %s" % (c["pattern"], where)
    return "`%s` exits 0" % " ".join(shlex.quote(a) for a in c["argv"])


def after_tool(root, tool, inp, cfg):
    """Context for Claude when an edit just broke a rule's check, else None."""
    rels = touched(root, tool, inp)
    if not rels:
        return None
    msgs = []
    for c, e in _active_checks(root, cfg):
        mine = [r for r in rels if covers(c, r) and os.path.isfile(os.path.join(root, r))]
        if not mine:
            continue
        if c["kind"] == "forbid":
            hits = run_forbid(c, root, mine)
            if hits:
                msgs.append("Rule [%s] \"%s\" is backed by check %s (%s), and the file you just changed breaks it:\n%s"
                            % (e["id"], e["text"], c["id"], describe(c), "\n".join("  " + h for h in hits[:6])))
        elif is_approved(root, c):
            ok, lines = run_command(c, root)
            if not ok:
                msgs.append("Rule [%s] \"%s\" is backed by check %s (%s), which fails after your change (%s):\n%s"
                            % (e["id"], e["text"], c["id"], describe(c), lines[0], "\n".join("  " + l for l in lines[1:])))
    if not msgs:
        return None
    return ("never-say-it-twice (checks): " + "\n".join(msgs) +
            "\nFix it before you finish: the rule still holds. If you think the rule itself is wrong, ask the person "
            "instead of working around the check.")


def run_all(root, trust=False):
    """For `nsit-ext checks run` and CI: (exit code, report lines)."""
    cfg = load(root)
    lines, failed = [], 0
    pairs = _active_checks(root, cfg)
    if not pairs:
        return 0, ["No active checks."]
    for c, e in pairs:
        head = "%s for [%s] %s" % (c["id"], e["id"], describe(c))
        if c["kind"] == "forbid":
            hits = run_forbid(c, root, _project_files(root, c))
            ok, detail = not hits, hits[:10]
        elif trust or is_approved(root, c):
            ok, detail = run_command(c, root)
        else:
            lines.append("SKIP %s: not approved on this machine (`nsit-ext checks approve %s` in a terminal)" % (head, c["id"]))
            continue
        failed += not ok
        lines.append("%s %s" % ("PASS" if ok else "FAIL", head))
        lines += ["  " + d for d in detail]
    return (1 if failed else 0), lines


def session_note(root, cfg):
    pairs = _active_checks(root, cfg)
    if not pairs:
        return None
    lines = ["never-say-it-twice (checks): %d rule check(s) run after edits they cover:" % len(pairs)]
    for c, e in pairs:
        state = "" if is_approved(root, c) else " (not approved on this machine, so it does not run; only the person " \
                                                 "can approve it, in their own terminal: `nsit-ext checks approve %s`)" % c["id"]
        lines.append("- %s backs [%s]: %s%s" % (c["id"], e["id"], describe(c), state))
    return "\n".join(lines)


def ask_terminal(question):
    """Reads the answer from the controlling terminal; refuses without one (as in Claude's shell tool)."""
    if not sys.stdin.isatty():
        raise ExtError("approval needs a person at a terminal: run `nsit-ext checks approve ID` in your own shell, "
                       "not through Claude")
    sys.stdout.write(question)
    sys.stdout.flush()
    return sys.stdin.readline()
