"""Extension `repeated`: promote failures that keep coming back into instructions.

The core learns from "this failed, then that worked" within one session. This extension looks across
sessions: a command that failed in two or more separate sessions, never worked since, and that nothing kept in
memory explains, is raised at session start and again right before Claude runs it. It can then be promoted
into a learning (`nsit-ext failures promote N [--instead "CMD"]`), which goes through the core's `remember`:
the same secret check, de-duplication, who/when/why.

What is read: the core's per-session failure records (commands only, already secret-filtered; never output).
What is kept: hashes of command shapes that later succeeded (to drop fixed and flaky ones). No command text.
Retries are not counted twice: commands are compared without output plumbing (`2>&1 | tail`), like the core.
"""
import glob
import io
import json
import os
import re
import time
from contextlib import redirect_stdout

from .. import failures, redact, store
from . import load_state, mac, save_state

SUCCESSES = "ext-successes.json"
POINTER = "failures-dir.json"
MIN_SESSIONS = 2
MAX_FILES = 200
KEEP_SUCCESSES = 1000
EXIT_MEANING = {127: "command not found", 126: "not executable"}


def _sha(essence):
    """Keyed with this machine's secret: the stored value can't be turned back into the command."""
    return mac({"essence": essence})


def data_dir(root):
    """Where the core keeps failure records. Hooks know it (plugin data folder); the CLI finds it through a
    pointer the session-start hook leaves in local state."""
    if os.environ.get("CLAUDE_PLUGIN_DATA"):
        return failures.state_dir(root)
    p = load_state(root, POINTER, {}).get("dir")
    return p if p and os.path.isdir(p) else failures.state_dir(root)


def remember_dir(root):
    if os.environ.get("CLAUDE_PLUGIN_DATA"):
        d = failures.state_dir(root)
        if load_state(root, POINTER, {}).get("dir") != d:
            save_state(root, POINTER, {"dir": d})


def _successes(d):
    try:
        with open(os.path.join(d, SUCCESSES)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def record_success(root, cmd):
    e = failures.essence(cmd)
    if not e or redact.scan(cmd, root):
        return
    d = failures.state_dir(root)
    with store.locked(root):
        s = _successes(d)
        s[_sha(e)] = time.time()
        if len(s) > KEEP_SUCCESSES:
            s = dict(sorted(s.items(), key=lambda kv: kv[1])[-KEEP_SUCCESSES:])
        store.write_text_atomic(os.path.join(d, SUCCESSES), json.dumps(s), root)


ECHO_STATUS = re.compile(r"""(?:;|&&|\|\|)\s*echo\s+["']?[^"'\n]*\$\?""")
SHOWN_STATUS = re.compile(r"(?im)^\W*(?:exit(?:\s*code)?|exit_code|rc|status|return code)\s*[:=]?\s*([0-9]{1,3})\s*$")


def record_masked_failure(root, session_id, cmd, response):
    """`X; echo "exit: $?"` always exits 0, so the core's failure hook never sees X fail. When the output shows
    X's own nonzero status, record it in the core's format (command only, secret-filtered)."""
    if not cmd or not ECHO_STATUS.search(cmd) or redact.scan(cmd, root):
        return
    text = response if isinstance(response, str) else "\n".join(
        str((response or {}).get(k) or "") for k in ("stdout", "stderr", "output"))
    codes = [int(c) for c in SHOWN_STATUS.findall(text or "")]
    if not codes or codes[-1] == 0:
        return
    sid = re.sub(r"[^A-Za-z0-9_-]", "", session_id or "nosession")[:64]
    path = os.path.join(failures.state_dir(root), "failures-ext-%s.json" % sid)
    try:
        with open(path) as f:
            items = json.load(f)
    except (OSError, ValueError):
        items = []
    items.append({"cmd": cmd[:500], "exit": codes[-1], "t": time.time(), "resolved": False})
    store.write_text_atomic(path, json.dumps(items[-failures.KEEP:]), root)


def _session_of(path):
    name = os.path.basename(path)[len("failures-"):-len(".json")]
    return name[4:] if name.startswith("ext-") else name


def _covered(essence, cmd, entries):
    toks = failures.core(essence)
    key = [t for t in toks if not t.startswith("-")][:2]
    for e in entries:
        hay = " ".join(filter(None, [e.get("text"), e.get("verified_by")])).lower()
        if key and all(t.lower() in hay for t in key):
            return True
        if e.get("verified_by") and failures.related(cmd, e["verified_by"]):
            return True
    return False


def find(root, min_sessions=MIN_SESSIONS):
    d = data_dir(root)
    files = sorted(glob.glob(os.path.join(d, "failures-*.json")), key=os.path.getmtime)[-MAX_FILES:]
    groups = {}
    for path in files:
        sid = _session_of(path)
        try:
            with open(path) as f:
                items = json.load(f)
        except (OSError, ValueError):
            continue
        for it in items if isinstance(items, list) else []:
            cmd = it.get("cmd") or ""
            if it.get("resolved") or not cmd:
                continue
            e = failures.essence(cmd)
            if not e or e.startswith("nsit") or "/bin/nsit" in e:
                continue
            g = groups.setdefault(e, {"essence": e, "cmd": cmd, "sessions": set(), "last": 0, "exits": []})
            g["sessions"].add(sid)
            g["last"] = max(g["last"], it.get("t") or 0)
            if it.get("exit") is not None:
                g["exits"].append(it["exit"])
    succ = _successes(d)
    try:
        entries = store.active(store.load(root))
    except store.StoreError:
        entries = []
    out = []
    for e, g in groups.items():
        if len(g["sessions"]) < min_sessions:
            continue
        if succ.get(_sha(e), 0) > g["last"]:
            continue  # it has worked since: fixed, or it was flaky
        if _covered(e, g["cmd"], entries):
            continue
        if redact.scan(e, root):
            continue
        out.append({"essence": e, "sessions": len(g["sessions"]), "exit": g["exits"][-1] if g["exits"] else None,
                    "last": g["last"]})
    out.sort(key=lambda x: (-x["sessions"], -x["last"]))
    return out


def _exit_text(x):
    if x["exit"] is None:
        return ""
    return " (exit %s%s)" % (x["exit"], ": " + EXIT_MEANING[x["exit"]] if x["exit"] in EXIT_MEANING else "")


def session_note(root, cfg):
    remember_dir(root)
    items = find(root)[:3]
    if not items:
        return None
    lines = ["never-say-it-twice (repeated failures): these commands failed in several separate sessions, and "
             "nothing kept says what to do instead:"]
    lines += ["- `%s` failed in %d sessions%s" % (x["essence"][:160], x["sessions"], _exit_text(x)) for x in items]
    lines.append("If one comes up, find the right way first (README, Makefile, package.json, scripts) instead of "
                 "retrying it. Once something works, keep it: `nsit remember \"<how to do it right>\" --kind learning "
                 "--verified-by \"<command that worked>\"`. If it can't work here, ask the person and keep their answer.")
    return "\n".join(lines)


def before_command(root, cmd):
    e = failures.essence(cmd)
    if not e:
        return None
    for x in find(root):
        if x["essence"] == e:
            return ("never-say-it-twice (repeated failures): `%s` failed in %d earlier sessions%s and nothing kept "
                    "explains it. Check how this project does it before running it again."
                    % (e[:160], x["sessions"], _exit_text(x)))
    return None


def promote(root, index, instead=None):
    """Turns repeated failure N (1-based, as listed) into a learning through the core's `remember`."""
    from .. import cli as core_cli
    items = find(root)
    if not 1 <= index <= len(items):
        raise ValueError("no repeated failure %d (see `nsit-ext failures`)" % index)
    x = items[index - 1]
    why = "failed in %d separate sessions%s" % (x["sessions"], _exit_text(x))
    if instead:
        text = "Don't run `%s` here: it fails; use `%s` instead" % (x["essence"], instead.strip())
        args = ["remember", text, "--kind", "learning", "--why", why, "--verified-by", instead.strip()]
    else:
        text = "`%s` fails in this project; don't retry it as is, find out how the project does it" % x["essence"]
        args = ["remember", text, "--kind", "learning", "--why", why]
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = core_cli.main(args)
    return code, buf.getvalue()
