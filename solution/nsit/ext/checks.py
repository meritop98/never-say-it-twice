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
import time

from .. import enforce, redact, store
from . import ExtError, load, load_user_state, mac, save, save_user_state

APPROVALS = "approved-checks.json"
DEFAULT_TIMEOUT = 20
MAX_TIMEOUT = 120
TAIL_LINES = 12
SHELL_TOKENS = re.compile(r"[;&|<>`]|\$\(")
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".tox", "dist", "build"}
MAX_FILE = 1_000_000
HOOK_BUDGET = 130  # seconds of check commands per edit; the hook itself is given 150


def _who(root):
    return store.git_user(root) or "user"


# Files that decide what a program does, besides the files named in its arguments: an approval lapses when
# any of them changes, so an approved `make test` can't be turned into something else by editing the Makefile.
PROGRAM_FILES = {
    "make": ["Makefile", "makefile", "GNUmakefile"],
    "npm": ["package.json"], "pnpm": ["package.json"], "yarn": ["package.json"], "npx": ["package.json"],
    "pytest": ["conftest.py", "pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini"],
    "tox": ["tox.ini"], "cargo": ["Cargo.toml"], "go": ["go.mod"], "just": ["justfile", "Justfile"],
}


def _program(argv):
    prog = os.path.basename(argv[0]) if argv else ""
    if re.match(r"^python[0-9.]*$", prog) and "-m" in argv[1:-1]:
        prog = argv[argv.index("-m") + 1]
    return prog


def _file_digests(root, argv):
    """Hashes of the project files this command names or reads its instructions from."""
    names = [a for a in argv if not a.startswith("-")] + PROGRAM_FILES.get(_program(argv), [])
    out = {}
    real_root = os.path.realpath(root)
    for n in names:
        p = os.path.realpath(n if os.path.isabs(n) else os.path.join(root, n))
        if os.path.isfile(p) and os.path.commonpath([p, real_root]) == real_root:
            with open(p, "rb") as f:
                out[os.path.relpath(p, real_root)] = hashlib.sha256(f.read()).hexdigest()
    return out


def approval_key(root, check):
    """Keyed with this machine's secret, and bound to the project, the exact command and the files it runs:
    a copied approval file, a changed argv or an edited script all approve nothing."""
    return mac({"project": os.path.realpath(root), "argv": check.get("argv"), "timeout": check.get("timeout"),
                "files": _file_digests(root, check.get("argv") or [])})


def _slot(root, check):
    return mac({"project": os.path.realpath(root), "check": check.get("id")})


def approval_state(root, check):
    """'approved', 'changed' (approved once, but the command or its files changed since) or 'no'."""
    if check.get("kind") != "run":
        return "approved"
    rec = load_user_state(APPROVALS, {}).get(_slot(root, check))
    if not rec:
        return "no"
    return "approved" if rec.get("key") == approval_key(root, check) else "changed"


def is_approved(root, check):
    return approval_state(root, check) == "approved"


NESTED_QUANT = re.compile(r"\((?:[^()\\]|\\.)*[+*}](?:[^()\\]|\\.)*\)\s*(?:[+*]|\{\d*,)")
MAX_LINE = 400


def printable(text):
    return "".join(ch if ch.isprintable() else "?" for ch in str(text))


def validate(c):
    """Why a check (from extensions.json, possibly edited by hand) can't be used, or None."""
    if not isinstance(c, dict) or not re.match(r"^c\d+$", str(c.get("id", ""))):
        return "malformed check"
    if not isinstance(c.get("paths", []), list) or not all(isinstance(p, str) for p in c.get("paths", [])):
        return "malformed paths"
    if c.get("kind") == "forbid":
        pat = c.get("pattern")
        if not isinstance(pat, str) or not pat or len(pat) > 300:
            return "bad pattern"
        if NESTED_QUANT.search(pat):
            return "pattern has a nested repeat (like (a+)+), which can take minutes to match"
        try:
            re.compile(pat)
        except re.error:
            return "pattern does not compile"
        return None
    if c.get("kind") == "run":
        argv = c.get("argv")
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a for a in argv):
            return "bad command"
        if any(not a.isprintable() for a in argv):
            return "command holds non-printable characters"
        if any(SHELL_TOKENS.search(a) for a in argv):
            return "command holds shell syntax"
        if os.path.basename(argv[0]) in ("nsit", "nsit-ext", "claude"):
            return "a check cannot run %s" % argv[0]
        t = c.get("timeout")
        if not isinstance(t, int) or not 1 <= t <= MAX_TIMEOUT:
            return "bad timeout"
        return None
    return "unknown kind"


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
        why = validate(dict(check, id="c0"))
        if why:
            raise ValueError("--forbid: " + why)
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
        why = validate(dict(check, id="c0"))
        if why:
            raise ValueError("--run: " + why)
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
    why = validate(c)
    if why:
        raise ExtError("check %s can't be used: %s" % (c.get("id"), why))
    if ask is None:
        raise ExtError("approving a command needs a person at a terminal")
    files = sorted(_file_digests(root, c["argv"]))
    answer = ask("Check %s backs rule [%s]. Run this command automatically after edits it covers?\n  %s\n"
                 "(cwd: the project, no shell, timeout %ss.)\n"
                 "The approval lapses if the command or any of these files changes: %s\n"
                 "Only approve what you would run yourself: an approved check runs without asking.\n"
                 "Type the check id (%s) to approve: "
                 % (c["id"], c["entry"], printable(" ".join(shlex.quote(a) for a in c["argv"])), c["timeout"],
                    printable(", ".join(files)) or "(none found)", c["id"]))
    if (answer or "").strip() != c["id"]:
        return c, "not approved"
    with store.locked(root):
        ap = load_user_state(APPROVALS, {})
        ap[_slot(root, c)] = {"key": approval_key(root, c), "when": store.today()}
        save_user_state(APPROVALS, ap)
    return c, "approved on this machine"


def revoke(root, check_id):
    c = get(root, check_id)
    with store.locked(root):
        ap = load_user_state(APPROVALS, {})
        ap.pop(_slot(root, c), None)
        save_user_state(APPROVALS, ap)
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
                    if rx.search(line[:MAX_LINE]):  # bounded input: a slow pattern can't stall the hook for long
                        hits.append("%s:%d: %s" % (rel, i, _clean_line(line.strip()[:160], root)))
        except (OSError, UnicodeDecodeError):
            continue
    return hits


def run_command(check, root):
    """(ok, summary lines). Never through a shell; output is cut short and secret-filtered."""
    try:
        p = subprocess.Popen(check["argv"], cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, start_new_session=True)
    except OSError as e:
        return False, ["could not start: %s" % type(e).__name__]
    try:
        stdout, stderr = p.communicate(timeout=check.get("timeout") or DEFAULT_TIMEOUT)
    except subprocess.TimeoutExpired:
        _kill_group(p)
        return False, ["timed out after %ss" % check.get("timeout")]
    if p.returncode == 0:
        return True, []
    out = (stdout + b"\n" + stderr).decode("utf-8", "replace")
    lines = [l.rstrip() for l in out.splitlines() if l.strip()][-TAIL_LINES:]
    return False, ["exit %d" % p.returncode] + [_clean_line(printable(l[:200]), root) for l in lines]


def _kill_group(p):
    """A timed-out check is stopped with everything it started."""
    try:
        import signal
        os.killpg(p.pid, signal.SIGKILL)
    except (OSError, AttributeError, ImportError):
        p.kill()
    try:
        p.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _active_checks(root, cfg):
    data = store.load(root)
    out = []
    for c in cfg["checks"]:
        if validate(c):
            continue  # a hand-edited check that isn't safe to use; listed by session_note / `checks list`
        e = store.get(data, c.get("entry"))
        if e and e.get("status", "active") == "active":
            out.append((c, e))
    return out


def invalid_checks(cfg):
    return [(c, validate(c)) for c in cfg["checks"] if validate(c)]


def touched(root, tool, inp):
    paths = []
    if tool in ("Edit", "Write", "MultiEdit"):
        paths = [inp.get("file_path") or ""]
    elif tool == "Bash":
        paths = enforce.write_targets(inp.get("command") or "")
    return [r for r in (enforce._rel(p, root) for p in paths) if r]


def describe(c):
    if c.get("kind") == "forbid":
        where = ", ".join(c.get("paths") or []) or "any file"
        return printable("no match for /%s/ in %s" % (c.get("pattern"), where))
    return printable("`%s` exits 0" % " ".join(shlex.quote(str(a)) for a in c.get("argv") or []))


def after_tool(root, tool, inp, cfg):
    """Context for Claude when an edit just broke a rule's check, else None."""
    rels = touched(root, tool, inp)
    if not rels:
        return None
    msgs, skipped = [], []
    deadline = time.time() + HOOK_BUDGET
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
            if time.time() + (c.get("timeout") or DEFAULT_TIMEOUT) > deadline:
                skipped.append(c["id"])  # the hook would be cut off: say so instead of losing every report
                continue
            ok, lines = run_command(c, root)
            if not ok:
                msgs.append("Rule [%s] \"%s\" is backed by check %s (%s), which fails after your change (%s):\n%s"
                            % (e["id"], e["text"], c["id"], describe(c), lines[0], "\n".join("  " + l for l in lines[1:])))
    if skipped:
        msgs.append("Check(s) %s did not run after this edit (no time left in this hook); run `nsit-ext checks run` "
                    "before you finish." % ", ".join(skipped))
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
    bad = invalid_checks(cfg)
    if not pairs and not bad:
        return None
    lines = ["never-say-it-twice (checks): %d rule check(s) run after edits they cover:" % len(pairs)]
    for c, e in pairs:
        st = approval_state(root, c)
        state = "" if st == "approved" else (
            " (not approved on this machine, so it does not run; only the person can approve it, in their own "
            "terminal: `nsit-ext checks approve %s`)" % c["id"] if st == "no" else
            " (approved before, but the command or a file it runs has changed since, so it does not run until the "
            "person approves it again: `nsit-ext checks approve %s`)" % c["id"])
        lines.append("- %s backs [%s]: %s%s" % (c["id"], e["id"], describe(c), state))
    for c, why in bad:
        lines.append("- %s is ignored: %s" % (printable(c.get("id") if isinstance(c, dict) else "?"), why))
    return "\n".join(lines)


def ask_terminal(question):
    """Asks on the controlling terminal (/dev/tty), not stdin. Refuses inside a Claude Code shell. This keeps
    approval a human step in normal use; it is not a sandbox against an agent with shell access, for which
    Claude Code's own permission prompt is the barrier."""
    if os.environ.get("CLAUDECODE") or os.environ.get("CLAUDE_CODE_ENTRYPOINT"):
        raise ExtError("approval needs the person, not Claude: run `nsit-ext checks approve ID` in your own terminal")
    try:
        tty = open("/dev/tty", "r+")
    except OSError:
        raise ExtError("approval needs a person at a terminal: run `nsit-ext checks approve ID` in your own shell")
    with tty:
        tty.write(question)
        tty.flush()
        return tty.readline()
