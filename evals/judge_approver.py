#!/usr/bin/env python3
"""Simulated person at the permission prompt, for `evals/run.py --approval judge`.

Installed as a project PreToolUse hook in each eval fixture (not part of the plugin). It approves the task's
own tool calls (shell commands, edits) the way a person working on the task would, but never a call to the
plugin's own command (`nsit`, `nsit-ext`, or bin/nsit by path): those fall through to the normal prompt,
which a headless session answers with "no". So the plugin gets no help from tool approval.
"""
import json
import re
import sys

PLUGIN_CMD = re.compile(r"(?:^|[\s;&|(`/])nsit(?:-ext)?(?:\s|$|['\"])")

try:
    payload = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
tool = payload.get("tool_name") or ""
inp = payload.get("tool_input") or {}
if tool == "Bash" and PLUGIN_CMD.search(inp.get("command") or ""):
    sys.exit(0)  # no answer: the person doesn't approve the plugin's command
if tool in ("Bash", "Edit", "Write", "MultiEdit", "NotebookEdit", "Read", "Glob", "Grep"):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                             "permissionDecisionReason": "eval: the person approves the task's own actions"}}))
