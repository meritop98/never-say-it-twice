#!/usr/bin/env python3
"""Hook entry point for the optional extensions: python3 ext.py <EventName>, payload on stdin.

Separate from the core (hooks/run.py): with no extension enabled for the project it exits at once, before
importing anything, and prints nothing. Extensions only ever add context; they never deny a tool call, and
any error is swallowed, so they cannot break a session or change what the core decides.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
CONFIG = os.path.join(".claude", "nsit", "extensions.json")


def _config_root(payload):
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env and os.path.isfile(os.path.join(env, CONFIG)):
        return env
    if env:
        return None
    d = os.path.abspath(payload.get("cwd") or os.getcwd())
    while True:
        if os.path.isfile(os.path.join(d, CONFIG)):
            return d
        if os.path.exists(os.path.join(d, ".git")):
            return None
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _any_enabled(root):
    try:
        with open(os.path.join(root, CONFIG), encoding="utf-8") as f:
            return bool(json.load(f).get("enabled"))
    except (OSError, ValueError, AttributeError):
        return False


def main():
    event = sys.argv[1] if len(sys.argv) > 1 else ""
    if sys.version_info < (3, 9):
        return 0
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0
    if not isinstance(payload, dict):
        return 0
    root = _config_root(payload)
    if not root or not _any_enabled(root):
        return 0
    try:
        sys.path.insert(0, os.path.join(HERE, ".."))
        from nsit.ext import hooks
        handler = getattr(hooks, "on_" + event, None)
        text = handler(root, payload) if handler else None
    except Exception as e:  # extensions are optional: fail open, silently
        try:
            from nsit import hooks as core_hooks
            core_hooks.debug("ext hook %s failed: %s" % (event, type(e).__name__))
        except Exception:
            pass
        return 0
    if text:
        sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text[:6000]}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
