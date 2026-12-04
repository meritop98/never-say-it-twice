#!/usr/bin/env python3
"""Eval-only hook: appends each InstructionsLoaded payload (one JSON per line) to $NSIT_EVAL_IL_LOG.

run.py wires it into the fixture's .claude/settings.json, so it runs in both arms (with and without the plugin).
It records which instruction file loaded and which file triggered it, nothing else.
"""
import json
import os
import sys

path = os.environ.get("NSIT_EVAL_IL_LOG")
if path:
    try:
        d = json.loads(sys.stdin.read())
        keep = {k: d.get(k) for k in ("file_path", "load_reason", "globs", "trigger_file_path", "memory_type")}
        with open(path, "a") as f:
            f.write(json.dumps(keep) + "\n")
    except Exception:
        pass
sys.exit(0)
