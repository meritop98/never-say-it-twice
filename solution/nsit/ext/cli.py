"""nsit-ext: optional extensions to never-say-it-twice. All are off until enabled for a project.

  nsit-ext status                      what is on
  nsit-ext enable NAME | disable NAME  NAME: checks, replay, repeated, unused

  checks (back a rule with an executable check):
    nsit-ext checks add ENTRY_ID --forbid REGEX [--paths GLOBS]
    nsit-ext checks add ENTRY_ID --run "COMMAND" [--paths GLOBS] [--timeout SECONDS]
    nsit-ext checks list | run [--trust] | approve ID | revoke ID | remove ID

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
            state = "rule %s" % e.get("status", "missing") if e.get("status", "active") != "active" or not e else \
                ("approved" if checks.is_approved(root, c) else "NOT approved here")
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
