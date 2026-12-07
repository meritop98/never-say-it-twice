"""Failure learning: notices "this failed, then that worked" within a session and asks Claude to keep the
verified lesson. Only command lines are kept (after the secret filter; a command that holds anything
secret-looking is not kept at all), never their output. Session scratch lives in the plugin's data folder."""
import hashlib
import json
import os
import re
import time

from . import redact, store

KEEP = 20
TRIVIAL = {"sudo", "env", "time", "exec", "command", "npx", "bash", "sh", "-c", "cd", "&&"}


def state_dir(root):
    base = os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.join(root, ".claude", "nsit", ".state")
    d = os.path.join(base, "projects", hashlib.sha256(root.encode("utf-8")).hexdigest()[:12])
    os.makedirs(d, exist_ok=True)
    return d


def _path(root, session_id):
    sid = re.sub(r"[^A-Za-z0-9_-]", "", session_id or "nosession")[:64]
    return os.path.join(state_dir(root), "failures-%s.json" % sid)


def _load(root, session_id):
    try:
        with open(_path(root, session_id)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _save(root, session_id, items):
    store.write_text_atomic(_path(root, session_id), json.dumps(items[-KEEP:]), root)


def core(cmd):
    """The command without leading env assignments, cd prefixes and trivial wrappers."""
    cmd = cmd.strip()
    cmd = re.sub(r"^(?:cd\s+\S+\s*&&\s*)+", "", cmd)
    toks = cmd.split()
    while toks and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]):
        toks.pop(0)
    while toks and toks[0] in TRIVIAL:
        toks.pop(0)
    return toks


PLUMBING_TAIL = re.compile(r"\s*(?:;|&&|\|\|)\s*(?:echo|printf|true|exit|git\s+(?:diff|status)|ls|cat|grep|head|tail)\b.*$")
PIPE_FILTER = re.compile(r"\s*\|\s*(?:grep|egrep|head|tail|tee|less|more|cat|sed|awk|sort|uniq|wc|cut|tr|jq)\b[^|]*")


def essence(cmd):
    """What a command does, without output plumbing: `X 2>&1 | grep -v y; echo "exit=$?"` is just X."""
    c = re.sub(r"^(?:cd\s+\S+\s*(?:&&|;)\s*)+", "", (cmd or "").strip())
    c = c.split("\n")[0]
    prev = None
    while prev != c:
        prev = c
        c = PLUMBING_TAIL.sub("", c)
        c = PIPE_FILTER.sub("", c)
        c = re.sub(r"\s*(?:[12]?>&[12]|[12]?>\s*/dev/null)", "", c)
    toks = c.split()  # env assignments are kept here: `LC_ALL=C cmd` is a different way to run cmd
    while toks and toks[0] in TRIVIAL:
        toks.pop(0)
    return " ".join(toks)


ECHO_STATUS = re.compile(r"""(?:;|&&|\|\||\n)\s*echo\s+(["']?)([^"'\n]*)\$\?""")
SHOWN_STATUS = re.compile(r"(?im)^\W*(?:exit(?:[ _]?(?:code|status))?|rc|status|return code|code)\s*[:=]?\s*([0-9]{1,3})\W*$")


def masked_exit(cmd, response):
    """`X; echo "exit: $?"` always exits 0, so it never reaches the failure hook even when X failed. Returns X's
    own status when the command echoes it and the output shows it nonzero; None otherwise."""
    m = None
    for m in ECHO_STATUS.finditer(cmd or ""):
        pass
    if not m:
        return None
    if isinstance(response, str):
        text = response
    elif isinstance(response, dict):
        text = "\n".join(str(response.get(k) or "") for k in ("stdout", "stderr", "output"))
    else:
        return None
    codes = [int(c) for c in SHOWN_STATUS.findall(text)]
    if not codes and not m.group(2).strip():  # a bare `echo $?`: its line is just the number
        lines = [l.strip() for l in (response.get("stdout") if isinstance(response, dict) else text or "").splitlines() if l.strip()]
        if lines and re.match(r"^[0-9]{1,3}$", lines[-1]):
            codes = [int(lines[-1])]
    return codes[-1] if codes and codes[-1] != 0 else None


def related(failed, ok):
    """A success that may fix a failure: a related command that runs differently. The same command run
    again (only output plumbing changed) is a retry: whatever happened was flaky, there is nothing to learn."""
    ea, eb = essence(failed), essence(ok)
    a, b = core(ea), core(eb)
    if not a or not b or ea == eb:
        return False
    if a[0] != b[0] and os.path.basename(a[0]) != os.path.basename(b[0]):
        # different programs: related only if they share the meaningful target (e.g. a script name)
        sa = set(t for t in a[1:] if not t.startswith("-"))
        sb = set(t for t in b[1:] if not t.startswith("-"))
        return bool(sa & sb)
    sa, sb = set(ea.split()), set(eb.split())
    return len(sa & sb) / float(len(sa | sb)) >= 0.4


def on_failure(root, session_id, cmd, error):
    if not cmd or redact.scan(cmd, root):
        return
    m = re.match(r"Exit code (\d+)", error or "")
    items = _load(root, session_id)
    items.append({"cmd": cmd[:500], "exit": int(m.group(1)) if m else None, "t": time.time(), "resolved": False})
    _save(root, session_id, items)


def on_success(root, session_id, cmd):
    """Context to add if this success fixes an earlier failure in the session, else ''."""
    if not cmd or cmd.lstrip().startswith(("nsit", "git ")) or "/bin/nsit" in cmd:
        return ""
    items = _load(root, session_id)
    for it in reversed(items):
        if not it.get("resolved") and related(it["cmd"], cmd):
            it["resolved"] = True
            _save(root, session_id, items)
            if redact.scan(cmd, root):
                return ""
            return ("never-say-it-twice: earlier `%s` failed%s, and now `%s` worked. If that reflects how this project "
                    "works (not a typo or a one-off), keep the lesson so the next session gets it right first time: "
                    "`nsit remember \"<how to do it right, and why the first way fails>\" --kind learning --verified-by \"%s\"`. "
                    "Skip it if it was just a slip."
                    % (it["cmd"][:200], " (exit %s)" % it["exit"] if it.get("exit") is not None else "", cmd[:200],
                       cmd[:200].replace('"', '\\"')))
    return ""
