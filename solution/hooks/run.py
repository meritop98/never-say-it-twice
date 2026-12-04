#!/usr/bin/env python3
"""Hook entry point: python3 run.py <EventName>, payload on stdin.

Optional context (nudges, status) fails open: on any error the hook prints nothing and exits 0, so a bug
here never breaks the session. Writes go through the store, which fails closed on its own.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))


def emit_context(event, text):
    if text:
        sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text[:9000]}}))


def main():
    event = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        payload = {}
    from nsit import hooks
    handler = getattr(hooks, "on_" + event, None)
    if handler is None:
        return 0
    try:
        result = handler(payload)
    except Exception as e:  # optional context: fail open
        hooks.debug("hook %s failed: %s" % (event, type(e).__name__))
        return 0
    if isinstance(result, dict):  # a full hook answer (e.g. a deny)
        sys.stdout.write(json.dumps(result))
    elif result:
        emit_context(event, result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
