#!/usr/bin/env python3
"""M0 spike hook: logs every payload it gets, and answers with marker strings so we can see what reaches Claude."""
import json
import os
import sys
import time

event = sys.argv[1] if len(sys.argv) > 1 else "unknown"
raw = sys.stdin.read()
try:
    data = json.loads(raw)
except ValueError:
    data = {"_raw": raw}

log_path = os.environ.get("SPIKE_LOG") or os.path.join(
    os.environ.get("CLAUDE_PLUGIN_DATA", "/tmp"), "spike-log.jsonl")
env = {k: os.environ.get(k) for k in (
    "CLAUDE_PLUGIN_ROOT", "CLAUDE_PLUGIN_DATA", "CLAUDE_PROJECT_DIR", "PATH")}
with open(log_path, "a") as f:
    f.write(json.dumps({"t": time.time(), "event": event, "env": env,
                        "py": sys.version.split()[0], "data": data}) + "\n")


def ctx(name, text):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": name, "additionalContext": text}}))


cmd = (data.get("tool_input") or {}).get("command", "") if isinstance(data, dict) else ""

if event == "SessionStart":
    print("SPIKE-SESSIONSTART: the magic word is PAPAYA.")
elif event == "UserPromptSubmit":
    ctx("UserPromptSubmit", "SPIKE-UPS: the secret colour is TEAL.")
elif event == "PreToolUse":
    if "forbidden-json" in cmd:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": "SPIKE-DENY-JSON: blocked; the password-free alternative is BANANA."}}))
    elif "forbidden-exit2" in cmd:
        sys.stderr.write("SPIKE-DENY-EXIT2: blocked; the alternative is CHERRY.\n")
        sys.exit(2)
    elif "pretool-ctx" in cmd:
        ctx("PreToolUse", "SPIKE-PRE: the lucky number is 4242.")
elif event == "PostToolUse":
    if "posttool-ctx" in cmd:
        ctx("PostToolUse", "SPIKE-POST: the fruit is MANGO.")
elif event == "PostToolUseFailure":
    ctx("PostToolUseFailure", "SPIKE-FAIL: the failure hook saw this; the animal is OTTER.")
sys.exit(0)
