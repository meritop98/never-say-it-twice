"""nsit-ext: optional extensions to never-say-it-twice. All are off until enabled for a project.

  nsit-ext status                      what is on
  nsit-ext enable NAME | disable NAME  NAME: checks, replay, repeated, unused

  checks (back a rule with an executable check):
    nsit-ext checks add ENTRY_ID --forbid REGEX [--paths GLOBS]
    nsit-ext checks add ENTRY_ID --run "COMMAND" [--paths GLOBS] [--timeout SECONDS]
    nsit-ext checks list | run [--trust] | approve ID | revoke ID | remove ID

  replay (does a kept rule change what Claude does? runs 2 x RUNS headless model sessions, only when asked):
    nsit-ext replay ENTRY_ID --task "..." [--runs 2] [--expect REGEX] [--forbid REGEX] [--keep] [--json]
    nsit-ext replay --claude-md-line REGEX --task "..." [...]

  repeated (failures that keep coming back across sessions):
    nsit-ext failures                     list them
    nsit-ext failures promote N [--instead "COMMAND THAT WORKS"]   keep one as a learning

  unused (rules that never come into play; flagged, never retired automatically):
    nsit-ext unused                       when each rule last came into play

Exit codes: 0 done, 1 a check failed, 3 refused (secret, bad input, extension off), 4 store error.
"""
import argparse
import sys

from .. import redact, store
from . import NAMES, ExtError, load, save


def out(msg):
    sys.stdout.write(msg.rstrip("\n") + "\n")


def need(root, name):
    if name not in load(root)["enabled"]:
        raise ExtError("the %s extension is off for this project; turn it on with `nsit-ext enable %s`" % (name, name))


def cmd_status(a, root):
    cfg = load(root)
    for n in NAMES:
        out("%-9s %s" % (n, "on" if n in cfg["enabled"] else "off"))
    return 0


def cmd_enable(a, root, on=True):
    if a.name not in NAMES:
        raise ValueError("unknown extension %s (choose from %s)" % (a.name, ", ".join(NAMES)))
    with store.locked(root):
        cfg = load(root)
        en = [n for n in cfg["enabled"] if n != a.name] + ([a.name] if on else [])
        cfg["enabled"] = [n for n in NAMES if n in en]
        save(root, cfg)
    out("%s is now %s for this project." % (a.name, "on" if on else "off"))
    return 0


def cmd_checks(a, root):
    from . import checks
    if a.action != "list":
        need(root, "checks")
    if a.action == "add":
        if not a.target:
            raise ValueError("give the memory entry id the check backs, e.g. `nsit-ext checks add m003 --forbid ...`")
        c, new, e = checks.add(root, a.target, forbid=a.forbid, run=a.run, paths=a.paths, timeout=a.timeout)
        out("%s check %s for [%s] \"%s\": %s." % ("Added" if new else "Already have", c["id"], e["id"], e["text"],
                                               checks.describe(c)))
        if c["kind"] == "run" and not checks.is_approved(root, c):
            out("It will not run until the person approves it in their own terminal: nsit-ext checks approve %s" % c["id"])
        return 0
    if a.action == "list":
        cfg = load(root)
        if not cfg["checks"]:
            out("No checks.")
        data = store.load(root)
        for c in cfg["checks"]:
            e = store.get(data, c.get("entry")) or {}
            why = checks.validate(c)
            state = ("IGNORED: %s" % why) if why else ("rule %s" % e.get("status", "missing")
                     if e.get("status", "active") != "active" or not e else
                     {"approved": "approved", "no": "NOT approved here",
                      "changed": "changed since approval"}[checks.approval_state(root, c)])
            out("%s [%s] %s  (%s)" % (c["id"], c.get("entry"), checks.describe(c), state))
        return 0
    if a.action == "run":
        code, lines = checks.run_all(root, trust=a.trust)
        for l in lines:
            out(l)
        return code
    if not a.target:
        raise ValueError("give the check id")
    if a.action == "approve":
        c, msg = checks.approve(root, a.target, ask=checks.ask_terminal)
        out("%s: %s." % (c["id"], msg))
        return 0
    if a.action == "revoke":
        c = checks.revoke(root, a.target)
        out("%s: approval removed on this machine." % c["id"])
        return 0
    if a.action == "remove":
        checks.remove(root, a.target)
        out("Removed check %s." % a.target)
        return 0
    raise ValueError("unknown action %s" % a.action)


def cmd_replay(a, root):
    from . import replay
    need(root, "replay")
    n = 2 * max(1, min(a.runs, 5))
    if not a.json:
        out("Replaying in throwaway copies: %d headless Claude sessions (observe-only), this takes a minute or two..." % n)
        sys.stdout.flush()
    try:
        r = replay.replay(root, a.entry, task=a.task, runs=a.runs, expect=a.expect, forbid=a.forbid,
                          claude_md_line=a.claude_md_line, timeout=a.timeout, keep=a.keep, cfg=load(root))
    except replay.ReplayError as e:
        raise ExtError(str(e))
    if a.json:
        import json
        out(json.dumps(r, indent=1))
    else:
        out(replay.format_report(r))
    return 0


def cmd_failures(a, root):
    from . import repeated
    need(root, "repeated")
    if a.action == "promote":
        if not a.n:
            raise ValueError("give the number from `nsit-ext failures`")
        code, text = repeated.promote(root, int(a.n), instead=a.instead)
        out(text)
        return code
    items = repeated.find(root)
    if not items:
        out("No repeated failures.")
    for i, x in enumerate(items, 1):
        out("%d. `%s` failed in %d sessions%s" % (i, x["essence"], x["sessions"], repeated._exit_text(x)))
    return 0


def cmd_unused(a, root):
    from . import unused
    need(root, "unused")
    for l in unused.report(root, load(root)):
        out(l)
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="nsit-ext", description="Optional extensions to never-say-it-twice.")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("status", help="which extensions are on")
    for name in ("enable", "disable"):
        s = sub.add_parser(name)
        s.add_argument("name")
    c = sub.add_parser("checks", help="back a rule with an executable check")
    c.add_argument("action", choices=["add", "list", "run", "approve", "revoke", "remove"])
    c.add_argument("target", nargs="?")
    c.add_argument("--forbid")
    c.add_argument("--run")
    c.add_argument("--paths")
    c.add_argument("--timeout", type=int)
    c.add_argument("--trust", action="store_true", help="run: also run unapproved commands (for CI you control)")
    r = sub.add_parser("replay", help="counterfactual replay: does a kept rule change what Claude does?")
    r.add_argument("entry", nargs="?")
    r.add_argument("--task", required=True)
    r.add_argument("--runs", type=int, default=2)
    r.add_argument("--expect")
    r.add_argument("--forbid")
    r.add_argument("--claude-md-line", dest="claude_md_line")
    r.add_argument("--timeout", type=int, default=300)
    r.add_argument("--keep", action="store_true", help="keep the copies for inspection")
    r.add_argument("--json", action="store_true")
    f = sub.add_parser("failures", help="failures that keep coming back across sessions")
    f.add_argument("action", nargs="?", choices=["list", "promote"], default="list")
    f.add_argument("n", nargs="?")
    f.add_argument("--instead")
    sub.add_parser("unused", help="rules that never come into play")
    return p


def main(argv=None):
    p = build_parser()
    a = p.parse_args(argv)
    if not a.cmd:
        p.print_help()
        return 0
    try:
        root = store.find_root()
        if a.cmd == "status":
            return cmd_status(a, root)
        if a.cmd in ("enable", "disable"):
            return cmd_enable(a, root, on=a.cmd == "enable")
        if a.cmd == "checks":
            return cmd_checks(a, root)
        if a.cmd == "replay":
            return cmd_replay(a, root)
        if a.cmd == "failures":
            return cmd_failures(a, root)
        if a.cmd == "unused":
            return cmd_unused(a, root)
        p.print_help()
        return 0
    except redact.SecretError as e:
        out("Refused: %s" % e)
        return 3
    except (ValueError, ExtError) as e:
        out("Refused: %s." % str(e).rstrip("."))
        return 3
    except store.StoreError as e:
        out("Store error: %s" % e)
        return 4
