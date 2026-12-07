#!/usr/bin/env python3
"""Replays an eval run's transcripts through the grounding gate offline: the scenario's prompts and the commands
that ran, in order, and prints the gate's decision for each `nsit` call. For tuning the gate without model calls.

  python3 evals/replay_gate.py ~/nsit-evals/<run-dir> [--only-refused]
"""
import glob
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "solution"))
NSIT = re.compile(r"^\s*(?:python3?\s+\S*)?nsit\s+(remember|retire|list)\b")


def main():
    run_dir, only_refused = sys.argv[1], "--only-refused" in sys.argv
    total = {True: 0, False: 0}
    for f in sorted(glob.glob(os.path.join(run_dir, "*.transcript.json"))):
        name = os.path.basename(f).split("__")[0]
        scen = None
        for p in glob.glob(os.path.join(HERE, "scenarios", "*.json")) + glob.glob(os.path.join(HERE, "long", "*.json")):
            d = json.load(open(p))
            if d["id"] == name:
                scen = d
        if not scen:
            continue
        tmp = tempfile.mkdtemp()
        os.environ["CLAUDE_PLUGIN_DATA"] = os.path.join(tmp, "pd")
        from nsit import failures, grounding
        root = os.path.join(f.replace(".transcript.json", ""))
        root = root if os.path.isdir(root) else tmp
        for si, sess in enumerate(json.load(open(f))):
            sid = "s%d" % si
            turns = scen["sessions"][si]["turns"] if si < len(scen["sessions"]) else []
            for ti, t in enumerate(sess):
                if ti < len(turns):
                    grounding.record_prompt(root, sid, turns[ti])
                for c in t["tools"]:
                    if c["name"] != "Bash":
                        continue
                    cmd = c["input"].get("command") or ""
                    if NSIT.match(cmd):
                        ok, why = grounding.decide(root, sid, cmd)
                        total[ok] += 1
                        if not ok or not only_refused:
                            print("%-20s %s  %s\n      %s" % (name, "ok " if ok else "ASK", why, cmd[:220].replace("\n", " ")))
                        continue
                    if c.get("denied"):
                        continue
                    from nsit import hooks
                    os.environ["CLAUDE_PROJECT_DIR"] = root
                    base = {"tool_name": "Bash", "tool_input": {"command": cmd}, "session_id": sid, "cwd": root}
                    res = str(c.get("result") or "")
                    if c.get("error"):
                        err = res if res.startswith("Exit code") else "Exit code 1\n" + res
                        hooks.on_PostToolUseFailure(dict(base, error=err[:2000]))
                    else:
                        hooks.on_PostToolUse(dict(base, tool_response={"stdout": res, "stderr": ""}))
    print("approved %d, asks %d" % (total[True], total[False]))


if __name__ == "__main__":
    main()
