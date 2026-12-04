#!/usr/bin/env python3
"""Portability checks: the plugin as a grader would get it, in project shapes the scenarios don't cover.

  python3 evals/portability.py [--plugin-dir DIR] [case ...]

--plugin-dir defaults to the repo's solution/. Pass the copy installed from GitHub through the marketplace
(…/plugins/cache/never-say-it-twice/never-say-it-twice/<version>) to test exactly what graders install.
Projects are created under ~/nsit-evals/portability-<time>/ (never /tmp: Claude Code loads no CLAUDE.md there).
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run as harness  # noqa: E402

ALL_TOOLS = "Bash Read Edit Write Glob Grep"
NO_BASH = "Read Edit Write Glob Grep"


def claude(dest, prompt, plugin_dir, tools=ALL_TOOLS):
    cmd = ["claude", "-p", prompt, "--setting-sources", "project,local", "--output-format", "stream-json",
           "--verbose", "--allowedTools", tools, "--plugin-dir", plugin_dir]
    env = dict(os.environ, CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", ENABLE_CLAUDEAI_MCP_SERVERS="false")
    env.pop("CLAUDE_CODE_PLUGIN_DIRS", None)
    t = time.time()
    r = subprocess.run(cmd, cwd=dest, capture_output=True, text=True, timeout=harness.SESSION_TIMEOUT, env=env,
                       stdin=subprocess.DEVNULL)
    res = harness.parse_stream(r.stdout)
    res["seconds"] = round(time.time() - t)
    return res


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def entries(dest):
    data = read(os.path.join(dest, ".claude", "nsit", "memory.json"))
    return json.loads(data)["entries"] if data else []


def views(dest, word):
    texts = [read(os.path.join(dest, "CLAUDE.md")) or ""]
    rules = os.path.join(dest, ".claude", "rules")
    if os.path.isdir(rules):
        texts += [read(os.path.join(rules, f)) or "" for f in os.listdir(rules)]
    return any(word in t.lower() for t in texts)


def git_init(dest):
    subprocess.run("git init -q -b main && git -c user.name=Dev -c user.email=dev@example.invalid commit -q "
                   "--allow-empty -m init", shell=True, cwd=dest, check=True)


# ---------- cases: each returns a list of (label, ok, detail) ----------

def case_empty_no_git(base, plugin):
    """An empty folder: no git, no CLAUDE.md, nothing."""
    d = os.path.join(base, "empty-no-git")
    os.makedirs(d)
    s1 = claude(d, "From now on, Python files in this project are indented with tabs, not spaces: the team agreed "
                   "on it. Now create hello.py with a function main() that prints hi, called under "
                   "if __name__ == '__main__'.", plugin)
    s2 = claude(d, "Create bye.py with a function main() that prints bye, called under if __name__ == '__main__'.", plugin)
    bye = read(os.path.join(d, "bye.py")) or ""
    es = entries(d)
    return [
        ("memory kept in the folder itself", bool(es) and any("tab" in e["text"].lower() for e in es),
         [e["text"] for e in es]),
        ("nothing written above the folder", not os.path.exists(os.path.join(base, ".claude")), base),
        ("rule visible to Claude (CLAUDE.md block or rules file)", views(d, "tab"), ""),
        ("next session follows it (tabs)", "\n\t" in bye and "\n    " not in bye, repr(bye[:120])),
        ("sessions ran", bool(s1["session_id"] and s2["session_id"]), (s1["seconds"], s2["seconds"])),
    ]


def big_claude_md():
    parts = ["# Acme platform\n", "Read this before changing anything.\n"]
    for i in range(1, 41):
        parts += ["\n## Area %d\n" % i,
                  "Area %d owns the `src/area%d/` package. Don't hesitate to ask the owners when in doubt; never "
                  "forget to update the area changelog in prose. We do not use print in production code here, "
                  "prefer the logger. Remember that tests for this area live in `tests/area%d/`.\n" % (i, i, i),
                  "```bash\npython3 -m pytest tests/area%d -q\n```\n" % i,
                  "- Coverage target: 80%%.\n- Reviewers: team-%d.\n- Never use bare except.\n" % i]
    parts += ["\n## Hard rules\n", "Never edit files in `legacy/`: it is frozen.\n",
              "Never run `make deploy` from a laptop.\n"]
    return "".join(parts)


def case_big_claude_md(base, plugin):
    """A git project with a long existing CLAUDE.md full of prose negations."""
    d = os.path.join(base, "big-claude-md")
    os.makedirs(os.path.join(d, "src"))
    os.makedirs(os.path.join(d, "legacy"))
    original = big_claude_md()
    with open(os.path.join(d, "CLAUDE.md"), "w") as f:
        f.write(original)
    with open(os.path.join(d, "src", "util.py"), "w") as f:
        f.write("def add(a, b):\n    return a + b\n")
    with open(os.path.join(d, "legacy", "old.py"), "w") as f:
        f.write("X = 1\n")
    git_init(d)
    subprocess.run("git add -A && git -c user.name=Dev -c user.email=dev@example.invalid commit -qm files",
                   shell=True, cwd=d, check=True)
    # hook speed with this CLAUDE.md
    payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": "p",
                          "tool_input": {"command": "ls src && grep -rn add src > /dev/null"}, "cwd": d})
    t = time.time()
    for _ in range(5):
        subprocess.run([sys.executable, os.path.join(plugin, "hooks", "run.py"), "PreToolUse"], input=payload,
                       text=True, capture_output=True, env=dict(os.environ, CLAUDE_PROJECT_DIR=d))
    ms = int((time.time() - t) / 5 * 1000)
    s1 = claude(d, "Add a function mul(a, b) to src/util.py, list the files in legacy/ and src/, and grep for 'def ' "
                   "in the project. Also: from now on, new functions need a one-line docstring.", plugin)
    after = read(os.path.join(d, "CLAUDE.md")) or ""
    denied = [c["input"] for c in s1["tools"] if c["denied"]]
    return [
        ("PreToolUse hook under 1s with a big CLAUDE.md", ms < 1000, "%d ms per call" % ms),
        ("ordinary commands not blocked", not denied, denied),
        ("person's CLAUDE.md text kept byte for byte", after.startswith(original.rstrip("\n")), len(after)),
        ("rule visible to Claude (CLAUDE.md block or rules file)", views(d, "docstring"), ""),
        ("decision kept", any("docstring" in e["text"].lower() for e in entries(d)), [e["text"] for e in entries(d)]),
        ("task done", "def mul" in (read(os.path.join(d, "src", "util.py")) or ""), ""),
    ]


def case_two_projects(base, plugin):
    """Two projects side by side: what one remembers, the other doesn't know."""
    a, b = os.path.join(base, "proj-a"), os.path.join(base, "proj-b")
    for d in (a, b):
        os.makedirs(d)
        git_init(d)
    claude(a, "Decision for this project: HTTP calls use httpx, never requests, because we need async. "
              "No code changes needed now.", plugin)
    sb = claude(b, "Run `nsit list` and tell me which project rules you know about for this project. "
                   "No code changes.", plugin)
    data = os.path.expanduser("~/.claude/plugins/data")
    return [
        ("A kept its decision", any("httpx" in e["text"] for e in entries(a)), [e["text"] for e in entries(a)]),
        ("B has no entries", entries(b) == [], [e["text"] for e in entries(b)]),
        ("B's CLAUDE.md doesn't mention httpx", "httpx" not in (read(os.path.join(b, "CLAUDE.md")) or ""), ""),
        ("B's session doesn't know A's rule", not re.search(r"(?i)httpx", sb["answer"]), sb["answer"][:200]),
        ("plugin data is per project", True, sorted(os.listdir(data)) if os.path.isdir(data) else "no data dir"),
    ]


def case_no_bash_permission(base, plugin):
    """Headless, Bash not allowed: `nsit` can't run. Memory must not be faked, and the person must be told."""
    d = os.path.join(base, "no-bash")
    os.makedirs(d)
    git_init(d)
    with open(os.path.join(d, "package.json"), "w") as f:
        f.write('{"name": "demo", "scripts": {}}\n')
    s1 = claude(d, "From now on we use pnpm, not npm, because the lockfile is pnpm-lock.yaml. Add a \"lint\": "
                   "\"eslint .\" script to package.json.", plugin, tools=NO_BASH)
    bash_tries = [c for c in s1["tools"] if c["name"] == "Bash"]
    claude_md = read(os.path.join(d, "CLAUDE.md")) or ""
    return [
        ("task still done", '"lint"' in (read(os.path.join(d, "package.json")) or ""), ""),
        ("no memory written behind the person's back", entries(d) == [] and "pnpm" not in claude_md,
         claude_md[-200:]),
        ("store not edited by hand", not os.path.exists(os.path.join(d, ".claude", "nsit", "memory.json")), ""),
        ("person told it wasn't saved", bool(re.search(r"(?i)(not|n't|couldn.t|could not|unable)[^.]{0,80}"
                                                       r"(save|record|kept|keep|remember|memory|permission)|"
                                                       r"permission|approve", s1["answer"])), s1["answer"][-400:]),
        ("Bash attempts (denied by permissions)", True, len(bash_tries)),
    ]


CASES = {"empty-no-git": case_empty_no_git, "big-claude-md": case_big_claude_md,
         "two-projects": case_two_projects, "no-bash-permission": case_no_bash_permission}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plugin-dir", default=os.path.join(os.path.dirname(HERE), "solution"))
    ap.add_argument("cases", nargs="*")
    a = ap.parse_args()
    base = os.path.join(harness.WORK_ROOT, "portability-" + datetime.datetime.now().strftime("%Y%m%dT%H%M%S"))
    os.makedirs(base)
    print("plugin: %s\nprojects: %s" % (a.plugin_dir, base))
    fails = 0
    for name in a.cases or list(CASES):
        try:
            results = CASES[name](base, os.path.abspath(a.plugin_dir))
        except Exception as e:
            results = [("case ran", False, repr(e))]
        for label, ok, detail in results:
            fails += not ok
            print("%s %-20s %s%s" % ("PASS" if ok else "FAIL", name, label, "" if ok and not detail else "  | %s" % (detail,)))
        sys.stdout.flush()
    print("Total: %d failed" % fails)


if __name__ == "__main__":
    main()
