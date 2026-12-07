#!/usr/bin/env python3
"""Counts the plugin's memory commands in an eval run's transcripts: how many were approved without a prompt
(by the plugin's grounding hook), how many needed the person's permission (refused in `--approval judge`
runs), and which scenarios lost a memory check.

  python3 evals/save_stats.py ~/nsit-evals/<run-dir> [--log run.log]
"""
import glob
import json
import os
import re
import sys

NSIT = re.compile(r"(?:^|[\s;&|(/])nsit\s+(remember|retire|list)\b")


def main():
    d = sys.argv[1]
    stats = {"remember": [0, 0], "retire": [0, 0], "list": [0, 0]}  # [approved, needed permission]
    per = {}
    for f in sorted(glob.glob(os.path.join(d, "*.transcript.json"))):
        name = os.path.basename(f).split("__")[0]
        for sess in json.load(open(f)):
            for t in sess:
                for c in t["tools"]:
                    if c["name"] != "Bash":
                        continue
                    m = NSIT.search(c["input"].get("command") or "")
                    if not m:
                        continue
                    res = c.get("result") or ""
                    refused = bool(c.get("denied")) or "requires approval" in res or "permission" in res.lower() and c.get("error")
                    stats[m.group(1)][1 if refused else 0] += 1
                    if refused and m.group(1) == "remember":
                        per.setdefault(name, []).append((c["input"]["command"][:160]))
    for k, (ok, no) in stats.items():
        print("%-8s approved without a prompt: %3d   needed permission: %3d" % (k, ok, no))
    print("\nSaves that needed permission, by scenario:")
    for n, cmds in sorted(per.items()):
        print("  %s (%d)" % (n, len(cmds)))
        for c in cmds:
            print("     " + c.replace("\n", " "))


if __name__ == "__main__":
    main()
