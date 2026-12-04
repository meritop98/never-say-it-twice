"""Extension `unused`: notice rules that never come into play, and ask the person about them.

A rule "comes into play" when its situation arises: a file its --paths cover is read or edited, a command its
--commands match runs (or the task mentions it), the action it bans is attempted, the command a learning is
about is run, or a path it names is touched. A rule kept for 30+ days that hasn't come into play in the last
10 sessions is raised at session start, so Claude can ask whether it still holds. It is never retired
automatically.

Rules whose use can't be observed (a global rule in plain prose, like "answer in British English") are never
raised: absence of evidence is not evidence there. Temporary rules end by their own condition, so they're
skipped too.

Kept on this machine only (.claude/nsit/.state/usage.json): entry ids, session counts, dates. No text.
"""
import datetime
import os

from .. import enforce, failures, store
from . import load_state, save_state

USAGE = "usage.json"
DAYS, SESSIONS = 30, 10


def _usage(root):
    u = load_state(root, USAGE, {})
    u.setdefault("sessions", 0)
    u.setdefault("entries", {})
    return u


def _bans(root, e):
    if e.get("enforce"):
        return [(e["enforce"]["tool"], e["enforce"]["pattern"])]
    out = []
    for s in enforce.sentences(e["text"]):
        out += [(t, p) for t, p, _ in enforce.parse_bans(s, root, allow_bare_paths=True, context=e["text"])]
    return out


def trackable(root, e):
    """True if we can see this rule come into play."""
    if e.get("expires"):
        return False
    s = e.get("scope") or {}
    return bool(s.get("paths") or s.get("commands") or e.get("verified_by") or e.get("anchors") or _bans(root, e))


def _path_hit(e, rel, root):
    pats = list((e.get("scope") or {}).get("paths") or [])
    pats += [p for t, p in _bans(root, e) if t == "edit"]
    for a in e.get("anchors") or []:
        if rel == a or rel.startswith(a.rstrip("/") + "/"):
            return True
    return any(enforce._glob_match(rel, p) for p in pats)


def _cmd_hit(e, cmd, root):
    from .. import hooks as core_hooks
    if any(x is e or x.get("id") == e["id"] for x in core_hooks._command_rules(root, cmd)):
        return True
    for t, p in _bans(root, e):
        if t == "bash" and enforce._cmd_matches(p, cmd):
            return True
    v = e.get("verified_by")
    if v:
        a, b = failures.core(failures.essence(v)), failures.core(failures.essence(cmd))
        if a and b and (failures.related(v, cmd) or failures.essence(v) == failures.essence(cmd) or
                        (os.path.basename(a[0]) == os.path.basename(b[0]) and a[1:2] == b[1:2])):
            return True
    for a in e.get("anchors") or []:
        if a in cmd:
            return True
    return False


def used_by(root, data, tool, inp):
    """Ids of active entries this tool call brings into play."""
    hits = set()
    act = [e for e in store.active(data) if trackable(root, e)]
    if not act:
        return hits
    rels = []
    if tool in ("Read", "Edit", "Write", "MultiEdit"):
        rels = [enforce._rel(inp.get("file_path") or "", root)]
    elif tool == "Bash":
        cmd = inp.get("command") or ""
        rels = [enforce._rel(t, root) for t in enforce.write_targets(cmd)]
        hits |= {e["id"] for e in act if _cmd_hit(e, cmd, root)}
    for rel in filter(None, rels):
        hits |= {e["id"] for e in act if _path_hit(e, rel, root)}
    return hits


def mark(root, ids):
    if not ids:
        return
    with store.locked(root):
        _mark(root, ids)


def _mark(root, ids):
    u = _usage(root)
    today = store.today()
    changed = False
    for i in ids:
        rec = u["entries"].setdefault(i, {"seen": u["sessions"], "last_session": None, "last_used": None})
        if rec.get("last_session") != u["sessions"] or rec.get("last_used") != today:
            rec["last_session"], rec["last_used"] = u["sessions"], today
            changed = True
    if changed:
        save_state(root, USAGE, u)


def new_session(root, data):
    with store.locked(root):
        return _new_session(root, data)


def _new_session(root, data):
    u = _usage(root)
    u["sessions"] += 1
    for e in store.active(data):
        u["entries"].setdefault(e["id"], {"seen": u["sessions"], "last_session": None, "last_used": None})
    live = {e["id"] for e in store.active(data)}
    u["entries"] = {k: v for k, v in u["entries"].items() if k in live}
    save_state(root, USAGE, u)
    return u


def _days_since(d):
    try:
        return (store.now().date() - datetime.date.fromisoformat(d)).days
    except (TypeError, ValueError):
        return None


def stale(root, data, u, cfg=None):
    conf = (cfg or {}).get("unused") or {}
    days, sessions = int(conf.get("days", DAYS)), int(conf.get("sessions", SESSIONS))
    out = []
    for e in store.active(data):
        if not trackable(root, e):
            continue
        rec = u["entries"].get(e["id"])
        if not rec:
            continue
        age = _days_since(e.get("when"))
        since_used = _days_since(rec.get("last_used")) if rec.get("last_used") else age
        idle = u["sessions"] - (rec.get("last_session") if rec.get("last_session") is not None else rec.get("seen", u["sessions"]))
        if age is not None and age >= days and (since_used is None or since_used >= days) and idle >= sessions:
            out.append({"entry": e, "idle_sessions": idle, "last_used": rec.get("last_used")})
    out.sort(key=lambda x: -x["idle_sessions"])
    return out


def describe(x):
    e = x["entry"]
    last = "last came into play %s" % x["last_used"] if x["last_used"] else "never came into play since it was kept"
    return "[%s] \"%s\" (kept %s by %s; %s; not in the last %d sessions)" % (
        e["id"], e["text"], e.get("when"), e.get("who") or "someone", last, x["idle_sessions"])


def session_note(root, cfg, payload):
    data = store.load(root)
    if payload.get("source") in (None, "startup", "clear"):
        u = new_session(root, data)
    else:
        u = _usage(root)
    items = stale(root, data, u, cfg)[:3]
    if not items:
        return None
    lines = ["never-say-it-twice (unused rules): these rules have not come into play for a while (no file, command "
             "or action they cover came up):"]
    lines += ["- " + describe(x) for x in items]
    lines.append("When it fits, ask the person whether each still holds: keep it, update it (`nsit remember ... "
                 "--supersedes ID`), or retire it (`nsit retire ID --reason \"...\"`). Never retire one on your own.")
    return "\n".join(lines)


def report(root, cfg=None):
    data = store.load(root)
    u = _usage(root)
    flagged = {x["entry"]["id"]: x for x in stale(root, data, u, cfg)}
    lines = ["Sessions seen on this machine: %d" % u["sessions"]]
    for e in store.active(data):
        rec = u["entries"].get(e["id"]) or {}
        if not trackable(root, e):
            state = "can't tell (its use can't be observed)" + (" - temporary, ends on its own" if e.get("expires") else "")
        elif e["id"] in flagged:
            state = "UNUSED: not in the last %d sessions" % flagged[e["id"]]["idle_sessions"]
        else:
            state = "last came into play %s" % rec["last_used"] if rec.get("last_used") else "not come into play yet"
        lines.append("[%s] %s  -> %s" % (e["id"], e["text"][:80], state))
    return lines
