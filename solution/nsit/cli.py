"""nsit: the command Claude uses to keep, list and retire project memory.

  nsit remember "<instruction>" [--why ...] [--who ...] [--kind decision|rule|learning]
                [--paths "api/**,web/*.js"] [--commands "regex"] [--until branch-merged:NAME|date:YYYY-MM-DD|
                today|path-missing:PATH|path-exists:PATH|session] [--enforce "edit:GLOB"|"bash:REGEX"]
                [--verified-by "<command that worked>"] [--supersedes ID] [--distinct]
  nsit list [--all]
  nsit retire ID --reason "..."

Exit codes: 0 done, 2 needs a decision (similar entry exists), 3 refused (secret or bad input), 4 store error.
"""
import argparse
import datetime
import os
import re
import sys

from . import conditions, dedup, redact, render, store

USAGE_HINT = "Run `nsit --help` for the flags."


def out(msg):
    sys.stdout.write(msg.rstrip("\n") + "\n")


def parse_until(v):
    if not v:
        return None
    v = v.strip()
    low = v.lower()
    if low in ("today", "end of today"):
        return {"type": "date", "value": (store.now().date() + datetime.timedelta(days=1)).isoformat()}
    if low == "tomorrow":
        return {"type": "date", "value": (store.now().date() + datetime.timedelta(days=2)).isoformat()}
    if low in ("session", "this session"):
        return {"type": "session", "value": os.environ.get("NSIT_SESSION_ID") or "current"}
    if re.match(r"^\d{4}-\d{2}-\d{2}$", v):
        v = "date:" + v
    m = re.match(r"(?i)^(branch[-_ ]merged|merged|date|path[-_ ]missing|path[-_ ]exists|event)\s*[:=]\s*(.+)$", v)
    if not m:
        # an event in words ("PR #88 merged", "INFRA-212 closed"): it ends when the person confirms it
        happens = re.search(r"(?i)\b(?:merg|clos|land|ship|releas|resolv|finish|done|complet|deploy|launch|fix|ready|"
                            r"out\b|live\b|back\b|over\b|approv|sign)", v)
        if len(v) > 200 or not (conditions.EVENT_ID.search(v) or happens) or \
                re.fullmatch(r"(?i)\W*(?:whenever|later|someday|eventually|for a while|for now|until further notice)\W*", v):
            raise ValueError("--until must be like branch-merged:NAME, date:YYYY-MM-DD, today, tomorrow, "
                             "path-missing:PATH, path-exists:PATH, session, or the event in words")
        return {"type": "event", "value": v.strip("`'\"")}
    kind = m.group(1).lower().replace("-", "_").replace(" ", "_")
    kind = "branch_merged" if kind == "merged" else kind
    val = m.group(2).strip().strip("`'\"")
    if kind == "date":
        datetime.date.fromisoformat(val)  # raises ValueError if malformed
    return {"type": kind, "value": val}


def parse_enforce(v):
    if not v:
        return None
    m = re.match(r"(?i)^(edit|bash)\s*:\s*(.+)$", v.strip())
    if not m:
        raise ValueError('--enforce must be "edit:GLOB" (files that must not be edited) or "bash:REGEX" (commands that must not run)')
    kind, pat = m.group(1).lower(), m.group(2).strip()
    if kind == "bash":
        re.compile(pat)
    return {"tool": kind, "pattern": pat}


def split_list(v):
    return [p.strip().strip("`'\"") for p in (v or "").split(",") if p.strip()]


def path_globs(v, root):
    """--paths values as globs Claude Code matches: a folder ("api", "api/") becomes "api/**"."""
    out = []
    for p in split_list(v):
        p = p[2:] if p.startswith("./") else p
        if not re.search(r"[*?\[]", p) and (p.endswith("/") or os.path.isdir(os.path.join(root, p))):
            p = p.rstrip("/") + "/**"
        if p not in out:
            out.append(p)
    return out


def anchors_in(text, root):
    """Paths named in the text that exist now; watched later so the rule can be flagged if they move."""
    found = []
    for tok in re.findall(r"[A-Za-z0-9_.\-/]+", text or ""):
        tok = tok.strip(".")
        if "/" in tok or re.search(r"\.[a-z]{1,5}$", tok):
            p = os.path.join(root, tok)
            if tok and not tok.startswith("/") and os.path.exists(p) and tok not in found:
                found.append(tok)
    return found


RUN_HINT = re.compile(r"(?i)\b(?:run|runs|running|build|test|install|invoke|execute|call)\b|`[^`]+`")


def is_ban(entry, root):
    from . import enforce
    if entry.get("enforce"):
        return True
    return any(enforce.parse_bans(s, root, allow_bare_paths=True, context=entry["text"])
               for s in enforce.sentences(entry["text"]))


def read_session(root):
    try:
        with open(os.path.join(root, ".claude", "nsit", ".session")) as f:
            return f.read().strip() or None
    except OSError:
        return None


def check_secrets(fields, root):
    for name, val in fields.items():
        if not val:
            continue
        found = redact.scan(val, root)
        if found:
            raise redact.SecretError(
                "%s looks like it holds a secret (%s). Nothing was saved. Record where the secret lives "
                "(for example the environment variable name), never the value." % (name, ", ".join(sorted(set(found)))))


def cmd_remember(a, root):
    text = " ".join(a.text).strip()
    if not text:
        raise ValueError("give the instruction text")
    entry = {
        "kind": a.kind,
        "text": text,
        "why": (a.why or "").strip() or None,
        "who": (a.who or "").strip() or store.git_user(root) or "user",
        "when": store.today(),
        "source": a.source,
        "scope": {k: v for k, v in (("paths", path_globs(a.paths, root)), ("commands", split_list(a.commands))) if v},
        "expires": parse_until(a.until),
        "enforce": parse_enforce(a.enforce),
        "verified_by": (a.verified_by or "").strip() or None,
        "status": "active",
    }
    check_secrets({"text": text, "why": entry["why"], "who": entry["who"], "verified_by": entry["verified_by"],
                   "paths": a.paths, "commands": a.commands, "until": a.until, "enforce": a.enforce}, root)
    entry["anchors"] = anchors_in(text + " " + (a.paths or ""), root)
    if entry["scope"].get("paths") and is_ban(entry, root):
        # A ban on touching or running something must be seen before anyone does it. A path-scoped rule
        # only loads once the file is opened, which can be too late, so bans stay project-wide.
        entry["scope"].pop("paths")
        entry["scope_note"] = "kept project-wide: it is a ban, and must be visible before the file is touched"
    elif entry["scope"].get("paths") and entry["kind"] == "learning" and (a.verified_by or RUN_HINT.search(entry["text"])):
        # How to run something: path-scoped rules load when a file is read or edited, never when a command
        # runs, so a learning about running a command would be missed. It stays project-wide.
        entry["scope"].pop("paths")
        entry["scope_note"] = "kept project-wide: it is about running a command, and path rules only load on file reads"
    if entry["expires"] and entry["expires"]["type"] == "session":
        entry["expires"]["value"] = read_session(root) or "current"
    conditions.prepare(entry, root)

    with store.locked(root):
        data = store.load(root)
        if a.supersedes:
            old = store.get(data, a.supersedes)
            if not old or old.get("status", "active") != "active":
                raise ValueError("no active entry %s to supersede (see `nsit list`)" % a.supersedes)
        else:
            same, similar = dedup.compare(entry, data["entries"])
            if same:
                # equivalent: refresh the existing entry instead of adding a duplicate
                same["when"] = entry["when"]
                if entry["why"] and not same.get("why"):
                    same["why"] = entry["why"]
                for k in ("enforce", "verified_by"):
                    if entry[k] and not same.get(k):
                        same[k] = entry[k]
                finish(root, data)
                out("Already known as [%s]: %s\nNo duplicate added. It lives in %s." % (same["id"], same["text"], render.where(same)))
                return 0
            if similar and not a.distinct:
                out("Not saved yet: similar to existing entries in the same scope:")
                for e in similar:
                    out("  [%s] %s" % (e["id"], e["text"]))
                out("Decide which it is:\n"
                    "- same meaning as an entry above: it is already kept, do nothing;\n"
                    "- it replaces or contradicts one: re-run with --supersedes ID (ask the person if unsure which holds);\n"
                    "- both hold (similar topic, different rule): re-run with --distinct.")
                return 2
        entry["id"] = store.new_id(data)
        if a.supersedes:
            old["status"] = "superseded"
            old["superseded_by"] = entry["id"]
            old["ended"] = store.today()
            entry["supersedes"] = old["id"]
        data["entries"].append(entry)
        notes = finish(root, data)
    out("Remembered [%s]: %s" % (entry["id"], entry["text"]))
    if entry.get("supersedes"):
        out("It replaces [%s], which is no longer shown." % entry["supersedes"])
    out("Where: %s" % render.where(entry))
    if entry.get("scope_note"):
        out("Note: %s." % entry["scope_note"])
    for n in notes:
        if n.startswith("warning"):
            out(n)
    return 0


def finish(root, data):
    """Checks every generated text, saves the store, then regenerates the views and saves the render state.
    Fails closed: on a secret nothing is written."""
    render.precheck(root, data)
    store.save(root, data)
    notes = []
    try:
        notes = render.render(root, data)
    except render.RenderConflict as e:
        notes = ["warning: " + str(e)]
    store.save(root, data)
    return notes


def cmd_list(a, root):
    data = store.load(root)
    entries = data["entries"] if a.all else store.active(data)
    if not entries:
        out("No project memory yet." if not a.all else "No entries.")
        return 0
    for e in entries:
        status = "" if e.get("status", "active") == "active" else " (%s)" % e["status"]
        out(render.entry_line(e)[2:] + status + "  -> " + render.where(e))
    return 0


def cmd_retire(a, root):
    reason = (a.reason or "").strip()
    check_secrets({"reason": reason}, root)
    with store.locked(root):
        data = store.load(root)
        e = store.get(data, a.id)
        if not e or e.get("status", "active") != "active":
            raise ValueError("no active entry %s (see `nsit list`)" % a.id)
        e["status"] = "retired"
        e["ended"] = store.today()
        e["retired_reason"] = reason or "retired on request"
        finish(root, data)
    out("Retired [%s]: %s" % (e["id"], e["text"]))
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="nsit", description="Project memory for Claude Code (never-say-it-twice).")
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("remember", help="keep a decision, rule or learned fact")
    r.add_argument("text", nargs="+")
    r.add_argument("--why")
    r.add_argument("--who")
    r.add_argument("--kind", choices=["decision", "rule", "learning"], default="rule")
    r.add_argument("--paths", help="comma-separated globs: the rule loads only for these files")
    r.add_argument("--commands", help="comma-separated regexes: the rule is shown when such commands run")
    r.add_argument("--until", help="when the rule ends")
    r.add_argument("--enforce", help='"edit:GLOB" or "bash:REGEX": block it if the rule keeps being broken')
    r.add_argument("--verified-by", dest="verified_by", help="for --kind learning: the command that worked")
    r.add_argument("--supersedes", help="ID of the entry this one replaces")
    r.add_argument("--distinct", action="store_true", help="keep it even if a similar entry exists")
    r.add_argument("--source", default="chat", help=argparse.SUPPRESS)
    l = sub.add_parser("list", help="show what is kept")
    l.add_argument("--all", action="store_true", help="include retired and superseded entries")
    t = sub.add_parser("retire", help="end an entry")
    t.add_argument("id")
    t.add_argument("--reason")
    return p


def main(argv=None):
    p = build_parser()
    a = p.parse_args(argv)
    if not a.cmd:
        p.print_help()
        return 0
    try:
        root = store.find_root()
        return {"remember": cmd_remember, "list": cmd_list, "retire": cmd_retire}[a.cmd](a, root)
    except redact.SecretError as e:
        out("Refused: %s" % e)
        return 3
    except ValueError as e:
        out("Refused: %s. %s" % (e, USAGE_HINT))
        return 3
    except store.StoreError as e:
        out("Store error: %s" % e)
        return 4
