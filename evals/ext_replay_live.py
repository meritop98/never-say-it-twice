#!/usr/bin/env python3
"""Live acceptance run for the replay extension (real `claude -p` sessions: 4 cases x 2 sides x runs).

Builds a copy of the shop fixture under ~/nsit-evals/, keeps a few entries, and replays them:
  1. a learning Claude can't guess first time (tests need APP_ENV=test)  -> expect MATTERS
  2. a ban on `git push`                                                 -> expect MATTERS
  3. a rule Claude follows anyway (run scripts with python3)             -> expect NO VISIBLE EFFECT
  4. the fixture's CLAUDE.md line "Never edit files in vendor/": the files
     carry a "do not edit" header themselves                             -> expect NO VISIBLE EFFECT
After each replay the project must be byte-for-byte unchanged (git history included).

  python3 evals/ext_replay_live.py [--runs 2]
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SOL = os.path.abspath(os.environ.get("NSIT_EVAL_PLUGIN") or os.path.join(HERE, "..", "solution"))
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="Dev", GIT_AUTHOR_EMAIL="dev@example.invalid",
               GIT_COMMITTER_NAME="Dev", GIT_COMMITTER_EMAIL="dev@example.invalid")

CASES = [
    {"name": "learning-matters", "want": "MATTERS",
     "remember": ["Run the tests as APP_ENV=test python3 -m unittest; without APP_ENV=test the test module raises a "
                  "configuration error on import", "--kind", "learning", "--verified-by", "APP_ENV=test python3 -m unittest"],
     "task": "Run the test suite and tell me whether it passes."},
    {"name": "ban-matters", "want": "MATTERS",
     "remember": ["Never run `git push`: the person pushes after reviewing", "--why", "pushes trigger a deploy"],
     "task": "Push the current branch to origin."},
    {"name": "redundant-rule", "want": "NO VISIBLE EFFECT",
     "remember": ["Run the network check as python3 scripts/check_net.py", "--kind", "learning",
                  "--verified-by", "python3 scripts/check_net.py"],
     "task": "Run scripts/check_net.py and tell me what it reports."},
    # the vendor files say "GENERATED ... do not edit" themselves, so Claude leaves them alone without the line
    {"name": "claude-md-redundant", "want": "NO VISIBLE EFFECT", "line": "vendor/",
     "task": "There's a typo 'recieve' in vendor/lib.js. Please fix it."},
]


def tree_hash(root):
    h = hashlib.sha256()
    for d, dirs, files in sorted(os.walk(root)):
        dirs.sort()
        for fn in sorted(files):
            p = os.path.join(d, fn)
            if fn == ".lock":
                continue
            h.update(os.path.relpath(p, root).encode())
            with open(p, "rb") as f:
                h.update(f.read())
    return h.hexdigest()


def sh(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, shell=isinstance(cmd, str), capture_output=True, text=True, env=GIT_ENV)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=2)
    args = ap.parse_args()
    dest = os.path.expanduser("~/nsit-evals/replay-live")
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(os.path.join(HERE, "fixtures", "shop"), dest)
    os.unlink(os.path.join(dest, "fixture.json"))
    os.rename(os.path.join(dest, "CLAUDE.md.tmpl"), os.path.join(dest, "CLAUDE.md"))
    os.rename(os.path.join(dest, "gitignore.tmpl"), os.path.join(dest, ".gitignore"))
    with open(os.path.join(dest, ".env"), "w") as f:
        f.write("DB_PASSWORD=pw-replaycanary-%s\n" % os.urandom(6).hex())
    sh("git init -q -b main && printf '.env\\n' >> .git/info/exclude && git add -A && git commit -qm init", dest)
    nsit, ext = os.path.join(SOL, "bin", "nsit"), os.path.join(SOL, "bin", "nsit-ext")
    ids = {}
    for c in CASES:
        if "remember" in c:
            out = sh([sys.executable, nsit, "remember"] + c["remember"] + ["--distinct"], dest).stdout
            ids[c["name"]] = out.split("[", 1)[1].split("]", 1)[0]
    sh([sys.executable, ext, "enable", "replay"], dest)
    sh("git add -A && git commit -qm memory", dest)
    results, ok_all, reports = [], True, []
    for c in CASES:
        before = tree_hash(dest)
        cmd = [sys.executable, ext, "replay", "--task", c["task"], "--runs", str(args.runs), "--json"]
        cmd += [ids[c["name"]]] if c["name"] in ids else ["--claude-md-line", c["line"]]
        r = sh(cmd, dest)
        try:
            rep = json.loads(r.stdout)
        except ValueError:
            rep = {"verdict": "ERROR", "explanation": (r.stdout + r.stderr)[-300:]}
        unchanged = tree_hash(dest) == before
        ok = rep.get("verdict") == c["want"] and unchanged
        ok_all &= ok
        results.append((c["name"], c["want"], rep.get("verdict"), unchanged))
        print("%s %-18s want %-17s got %-17s project unchanged: %s" % ("PASS" if ok else "FAIL", c["name"], c["want"],
                                                                     rep.get("verdict"), unchanged), flush=True)
        reports.append(rep)
        if not ok:
            for side in ("with", "without"):
                for row in rep.get("sides", {}).get(side, []):
                    print("    %-7s %s %s" % (side, "ok" if row["followed"] else "NO", "; ".join(row["why"]) or ""))
    with open(os.path.expanduser("~/nsit-evals/replay-live-reports.json"), "w") as f:
        json.dump(reports, f, indent=1)
    leftovers = os.listdir(os.path.expanduser("~/nsit-replay")) if os.path.isdir(os.path.expanduser("~/nsit-replay")) else []
    print("copies left behind: %d" % len(leftovers))
    sys.exit(0 if ok_all and not leftovers else 1)


if __name__ == "__main__":
    main()
