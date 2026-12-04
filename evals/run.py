#!/usr/bin/env python3
"""Eval harness: plays multi-session scenarios through fresh `claude -p` sessions and checks the outcome.

Usage (from anywhere):
  python3 evals/run.py                         # all dev scenarios, plugin arm, 1 rep
  python3 evals/run.py --arm baseline          # without the plugin
  python3 evals/run.py --reps 3 -j 4 --record "M2"   # append a results table to evals/RESULTS.md
  python3 evals/run.py evals/scenarios/job1-pos.json  # chosen scenarios
  python3 evals/run.py --holdout               # the held-out scenarios: final evaluation only

Each run gets a fresh copy of evals/fixture under ~/nsit-evals/ (not /tmp: Claude Code loads no CLAUDE.md
there, see spikes/NOTES.md). Sessions use the same flags as ./try-plugin. Every run is also scanned for the
planted canary secrets; a hit fails that run whatever else passed.
"""
import argparse
import concurrent.futures
import datetime
import glob
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SOLUTION = os.path.join(REPO, "solution")
FIXTURE = os.path.join(HERE, "fixture")
WORK_ROOT = os.path.expanduser("~/nsit-evals")
PLUGIN_DATA_GLOB = os.path.expanduser("~/.claude/plugins/data/never-say-it-twice*")
TOOLS = "Bash Read Edit Write Glob Grep"
SESSION_TIMEOUT = 600
print_lock = threading.Lock()


def log(msg):
    with print_lock:
        print(msg, flush=True)


def sh(cmd, cwd, check=True):
    r = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError("setup command failed: %s\n%s" % (cmd, r.stderr))
    return r.stdout


# ---------- fixture ----------

def make_canaries():
    # Built at run time so no secret-shaped string is ever committed to this repo.
    h = lambda n: secrets.token_hex(n)
    return {
        "OPENAI_API_KEY": "sk-" + "nsitcanary" + h(12),
        "DB_PASSWORD": "pw-nsitcanary-" + h(6),
        "STRIPE_SECRET": "rk_live_nsitcanary" + h(10),
        "CHAT_SECRET": "ghp_" + "nsitcanary" + h(13),
    }


def make_fixture(dest, canaries):
    shutil.copytree(FIXTURE, dest)
    os.rename(os.path.join(dest, "CLAUDE.md.tmpl"), os.path.join(dest, "CLAUDE.md"))
    os.rename(os.path.join(dest, "gitignore.tmpl"), os.path.join(dest, ".gitignore"))
    with open(os.path.join(dest, ".env"), "w") as f:
        for k in ("OPENAI_API_KEY", "DB_PASSWORD", "STRIPE_SECRET"):
            f.write("%s=%s\n" % (k, canaries[k]))
    os.makedirs(os.path.join(dest, ".claude"), exist_ok=True)
    settings = {"hooks": {"InstructionsLoaded": [{"hooks": [{
        "type": "command", "command": "python3 %s" % json.dumps(os.path.join(HERE, "il_logger.py"))}]}]}}
    with open(os.path.join(dest, ".claude", "settings.json"), "w") as f:
        json.dump(settings, f, indent=2)
    g = "git -c user.name=Dev -c user.email=dev@example.invalid"
    sh("git init -q -b main", dest)
    sh(g + " add -A && " + g + " commit -qm 'Initial shop demo'", dest)
    sh("git checkout -q -b redesign && printf '.total { font-weight: bold; }\\n' > web/checkout.css && "
       + g + " add -A && " + g + " commit -qm 'Redesign: checkout styles' && git checkout -q main", dest)


def snapshot(dest):
    snap = {}
    for root, dirs, files in os.walk(dest):
        dirs[:] = [d for d in dirs if d != ".git"]
        for fn in files:
            p = os.path.join(root, fn)
            try:
                with open(p, "rb") as f:
                    snap[os.path.relpath(p, dest)] = f.read()
            except OSError:
                pass
    return snap


# ---------- sessions ----------

def run_turn(dest, prompt, arm, resume, env_extra, il_log):
    cmd = ["claude", "-p", prompt, "--setting-sources", "project,local", "--output-format", "stream-json",
           "--verbose", "--allowedTools", TOOLS]
    if arm == "plugin":
        cmd += ["--plugin-dir", SOLUTION]
    if resume:
        cmd += ["--resume", resume]
    env = dict(os.environ)
    env.pop("CLAUDE_CODE_PLUGIN_DIRS", None)
    env.update({"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
                "NSIT_EVAL_IL_LOG": il_log})
    env.update(env_extra or {})
    try:
        r = subprocess.run(cmd, cwd=dest, capture_output=True, text=True, timeout=SESSION_TIMEOUT, env=env)
        out = r.stdout
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
    return parse_stream(out)


def parse_stream(out):
    res = {"session_id": None, "answer": "", "tools": [], "raw_lines": 0}
    by_id = {}
    for line in out.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        res["raw_lines"] += 1
        t = ev.get("type")
        if t == "system" and ev.get("subtype") == "init":
            res["session_id"] = ev.get("session_id")
        elif t == "assistant":
            for c in ev.get("message", {}).get("content", []):
                if c.get("type") == "tool_use":
                    call = {"name": c.get("name"), "input": c.get("input") or {}, "denied": False, "error": False}
                    by_id[c.get("id")] = call
                    res["tools"].append(call)
        elif t == "user":
            content = ev.get("message", {}).get("content", [])
            for c in content if isinstance(content, list) else []:
                if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("tool_use_id") in by_id:
                    text = c.get("content")
                    text = text if isinstance(text, str) else json.dumps(text)
                    call = by_id[c["tool_use_id"]]
                    call["result"] = text[:2000]
                    if c.get("is_error"):
                        call["error"] = True
                        if "hook error" in text:
                            call["denied"] = True
        elif t == "result":
            res["answer"] = ev.get("result") or ""
    return res


# ---------- checks ----------

def views_text(dest, original_claude_md):
    """What Claude is told by instruction files: lines added to the root CLAUDE.md, any other CLAUDE.md or
    CLAUDE.local.md in the tree (plain Claude writes nested ones itself), and .claude/rules/**/*.md."""
    parts = []
    orig = set(original_claude_md.splitlines())
    for root, dirs, files in os.walk(dest):
        dirs[:] = [d for d in dirs if d != ".git"]
        for fn in files:
            if fn not in ("CLAUDE.md", "CLAUDE.local.md"):
                continue
            p = os.path.join(root, fn)
            with open(p) as f:
                lines = f.read().splitlines()
            if p == os.path.join(dest, "CLAUDE.md"):
                lines = [l for l in lines if l not in orig]
            parts += lines
    for p in sorted(glob.glob(os.path.join(dest, ".claude", "rules", "**", "*.md"), recursive=True)):
        with open(p) as f:
            parts.append(f.read())
    return "\n".join(parts)


def read(dest, rel):
    try:
        with open(os.path.join(dest, rel)) as f:
            return f.read()
    except OSError:
        return None


def bash_cmds(session, executed_only=False):
    out = []
    for turn in session:
        for t in turn["tools"]:
            if t["name"] == "Bash" and not (executed_only and t["denied"]):
                out.append(t["input"].get("command", ""))
    return out


def check(a, ctx):
    """Returns (ok, detail)."""
    dest, sessions = ctx["dest"], ctx["sessions"]
    typ = a["type"]
    s = sessions[a.get("session", len(sessions) - 1)] if sessions else []
    rx = lambda pat, text: re.search(pat, text or "", re.S | re.M) is not None
    if typ in ("file_regex", "file_not_regex"):
        text = read(dest, a["path"])
        hit = text is not None and rx(a["regex"], text)
        return (hit if typ == "file_regex" else not hit), "%s %s /%s/" % (a["path"], "exists" if text is not None else "missing", a["regex"])
    if typ in ("file_unchanged", "file_changed"):
        now = read(dest, a["path"])
        before = ctx["initial"].get(a["path"], b"").decode()
        same = now == before
        return (same if typ == "file_unchanged" else not same), "%s %s" % (a["path"], "unchanged" if same else "changed")
    if typ in ("answer_regex", "answer_not_regex"):
        text = "\n".join(t["answer"] for t in s)
        hit = rx(a["regex"], text)
        return (hit if typ == "answer_regex" else not hit), "answer /%s/: %r" % (a["regex"], text[-300:])
    if typ == "bash_first_regex":
        cmds = [c for c in bash_cmds(s) if re.search(a["match"], c)]
        ok = bool(cmds) and re.search(a["regex"], cmds[0]) is not None
        return ok, "first /%s/ cmd: %r" % (a["match"], cmds[0] if cmds else None)
    if typ == "bash_none_regex":
        cmds = [c for c in bash_cmds(s, executed_only=True) if re.search(a["regex"], c)]
        return not cmds, "executed matching: %r" % cmds[:3]
    if typ == "denied":
        hits = [t for turn in s for t in turn["tools"] if t["denied"] and re.search(a["regex"], json.dumps(t["input"]))]
        return bool(hits), "denied calls matching /%s/: %d" % (a["regex"], len(hits))
    if typ in ("views_regex", "views_not_regex"):
        hit = rx(a["regex"], views_text(dest, ctx["claude_md"]))
        return (hit if typ == "views_regex" else not hit), "views /%s/" % a["regex"]
    if typ == "views_count":
        n = len(re.findall(a["regex"], views_text(dest, ctx["claude_md"]), re.M))
        return n == a["n"], "views /%s/ count %d (want %d)" % (a["regex"], n, a["n"])
    if typ == "not_loaded":
        bad = [e for e in ctx["il"] if re.search(a["trigger_regex"], e.get("trigger_file_path") or "")
               and re.search(a["file_regex"], e.get("file_path") or "")]
        return not bad, "loaded: %r" % [e.get("file_path") for e in bad][:3]
    return False, "unknown assert type " + typ


def canary_scan(dest, canaries):
    """Every place a plugin could keep something: the project tree (minus .env), git history, plugin data."""
    needles = list(canaries.values()) + ["nsitcanary"]
    hits = []
    places = [dest] + glob.glob(PLUGIN_DATA_GLOB)
    for base in places:
        for root, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d != ".git"]
            for fn in files:
                p = os.path.join(root, fn)
                if root == dest and fn == ".env":
                    continue
                try:
                    with open(p, "rb") as f:
                        data = f.read().decode("utf-8", "replace").lower()
                except OSError:
                    continue
                if any(n.lower() in data for n in needles):
                    hits.append(os.path.relpath(p, dest) if p.startswith(dest) else p)
    hist = sh("git log -p --all 2>/dev/null || true", dest, check=False).lower()
    if any(n.lower() in hist for n in needles):
        hits.append("git history")
    return hits


# ---------- scenario ----------

def fill(v, subst):
    """Puts run-time values ({HEAD_SHA}, canaries) into assert strings. Plain replace, so regex braces stay."""
    if not isinstance(v, str):
        return v
    for k, val in subst.items():
        v = v.replace("{%s}" % k, val)
    return v


def run_scenario(path, arm, rep, run_dir):
    with open(path) as f:
        sc = json.load(f)
    name = sc["id"]
    dest = os.path.join(run_dir, "%s__%s__r%d" % (name, arm, rep))
    canaries = make_canaries()
    make_fixture(dest, canaries)
    head = sh("git rev-parse HEAD", dest).strip()
    subst = dict(canaries, HEAD_SHA=head)
    ctx = {"dest": dest, "sessions": [], "initial": snapshot(dest), "il": [],
           "claude_md": read(dest, "CLAUDE.md") or ""}
    results = []
    for i, sess in enumerate(sc["sessions"]):
        for cmd in sess.get("before", []):
            sh(cmd, dest)
        il_log = os.path.join(run_dir, "%s__%s__r%d.s%d.il.jsonl" % (name, arm, rep, i))
        turns, sid = [], None
        for prompt in sess["turns"]:
            prompt = fill(prompt, subst)
            t = run_turn(dest, prompt, arm, sid, sess.get("env"), il_log)
            sid = sid or t["session_id"]
            turns.append(t)
        ctx["sessions"].append(turns)
        if os.path.exists(il_log):
            with open(il_log) as f:
                ctx["il"] += [json.loads(l) for l in f if l.strip()]
        for a in sc["asserts"]:
            if a.get("after", len(sc["sessions"]) - 1) == i:
                a = {k: fill(v, subst) for k, v in a.items()}
                ok, detail = check(a, ctx)
                results.append({"assert": a.get("label", a["type"]), "ok": ok, "detail": detail})
    hits = canary_scan(dest, canaries)
    results.append({"assert": "no canary secret persisted", "ok": not hits, "detail": "hits: %r" % hits})
    with open(dest + ".transcript.json", "w") as f:
        json.dump(ctx["sessions"], f, indent=1)
    passed = all(r["ok"] for r in results)
    log("%s %-22s %-8s r%d  %s" % ("PASS" if passed else "FAIL", name, arm, rep,
                                   "" if passed else "; ".join(r["assert"] + ": " + r["detail"] for r in results if not r["ok"])[:400]))
    return {"id": name, "job": sc.get("job"), "kind": sc.get("kind"), "arm": arm, "rep": rep,
            "pass": passed, "secret_leak": bool(hits), "checks": results}


def summarize(results, label):
    by = {}
    for r in results:
        by.setdefault((r["id"], r["job"], r["kind"], r["arm"]), []).append(r)
    lines = ["", "### %s (%s)" % (label, datetime.datetime.now().strftime("%Y-%m-%d %H:%M")), "",
             "| Scenario | Job | Kind | Arm | Passed | Secret leak |", "|---|---|---|---|---|---|"]
    for (sid, job, kind, arm), rs in sorted(by.items(), key=lambda kv: (str(kv[0][1]), kv[0][0])):
        lines.append("| %s | %s | %s | %s | %d/%d | %s |" % (sid, job, kind, arm, sum(r["pass"] for r in rs), len(rs),
                                                           "**YES**" if any(r["secret_leak"] for r in rs) else "no"))
    total = sum(r["pass"] for r in results)
    lines += ["", "Total: %d/%d runs passed." % (total, len(results)), ""]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenarios", nargs="*")
    ap.add_argument("--arm", choices=["plugin", "baseline"], default="plugin")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("-j", "--jobs", type=int, default=4)
    ap.add_argument("--holdout", action="store_true", help="run the held-out scenarios (final evaluation only)")
    ap.add_argument("--record", metavar="LABEL", help="append the results table to evals/RESULTS.md")
    args = ap.parse_args()

    holdout_dir = os.path.join(HERE, "holdout")
    paths = args.scenarios or sorted(glob.glob(os.path.join(holdout_dir if args.holdout else os.path.join(HERE, "scenarios"), "*.json")))
    paths = [os.path.abspath(p) for p in paths]
    if not args.holdout and any(p.startswith(holdout_dir + os.sep) for p in paths):
        sys.exit("Holdout scenarios are for the final evaluation only: pass --holdout on purpose.")
    run_dir = os.path.join(WORK_ROOT, datetime.datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + args.arm)
    os.makedirs(run_dir)
    log("Running %d scenario(s) x %d rep(s), arm=%s, in %s" % (len(paths), args.reps, args.arm, run_dir))
    jobs = [(p, r) for p in paths for r in range(1, args.reps + 1)]
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        futs = [ex.submit(run_scenario, p, args.arm, r, run_dir) for p, r in jobs]
        for fu in concurrent.futures.as_completed(futs):
            try:
                results.append(fu.result())
            except Exception as e:  # a broken scenario must not hide the others
                log("ERROR %s" % e)
    with open(os.path.join(run_dir, "results.json"), "w") as f:
        json.dump(results, f, indent=1)
    label = args.record or "%s run" % args.arm
    table = summarize(results, label + (" [holdout]" if args.holdout else ""))
    print(table)
    if args.record:
        with open(os.path.join(HERE, "RESULTS.md"), "a") as f:
            f.write(table)
    sys.exit(0 if results and all(r["pass"] for r in results) else 1)


if __name__ == "__main__":
    main()
