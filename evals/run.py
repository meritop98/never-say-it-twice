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
# NSIT_EVAL_PLUGIN: measure a snapshot of the plugin (so work can go on in solution/ during a long run)
SOLUTION = os.path.abspath(os.environ.get("NSIT_EVAL_PLUGIN") or os.path.join(REPO, "solution"))
FIXTURES = os.path.join(HERE, "fixtures")
WORK_ROOT = os.path.expanduser("~/nsit-evals")
PLUGIN_DATA_GLOB = os.path.expanduser("~/.claude/plugins/data/never-say-it-twice*")
TOOLS = "Bash Read Edit Write Glob Grep"
SESSION_TIMEOUT = 600
print_lock = threading.Lock()
GIT_ENV = {"GIT_AUTHOR_NAME": "Dev", "GIT_AUTHOR_EMAIL": "dev@example.invalid",
           "GIT_COMMITTER_NAME": "Dev", "GIT_COMMITTER_EMAIL": "dev@example.invalid"}


def log(msg):
    with print_lock:
        print(msg, flush=True)


def sh(cmd, cwd, check=True):
    r = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True, env=dict(os.environ, **GIT_ENV))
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
        "DB_URL_PW": "nsitcanary" + h(8),
        "AWS_SECRET": "Wj7" + "nsitcanary" + secrets.token_urlsafe(21)[:27].replace("-", "x").replace("_", "Q"),
        "PEM_BODY": "b3BlbnNzaC1rZXktdjEAAAAA" + "nsitcanary" + h(20),
    }


def make_fixture(dest, canaries, name="shop"):
    """Copies evals/fixtures/<name>. Files named X.tmpl become X (gitignore.tmpl becomes .gitignore), so a
    fixture's CLAUDE.md never loads while we build the plugin in this repo. fixture.json's setup commands
    (branches, extra commits) run after the first commit."""
    if name.startswith("cache:"):  # a public repo cloned once into ~/nsit-evals/cache/, history dropped
        shutil.copytree(os.path.join(WORK_ROOT, "cache", name[6:]), dest, ignore=shutil.ignore_patterns(".git"))
    else:
        shutil.copytree(os.path.join(FIXTURES, name), dest)
    setup = []
    meta = os.path.join(dest, "fixture.json")
    if os.path.exists(meta):
        with open(meta) as f:
            setup = json.load(f).get("setup", [])
        os.unlink(meta)
    for tmpl in glob.glob(os.path.join(dest, "**", "*.tmpl"), recursive=True):
        base = os.path.basename(tmpl)[:-5]
        os.rename(tmpl, os.path.join(os.path.dirname(tmpl), ".gitignore" if base == "gitignore" else base))
    with open(os.path.join(dest, ".env"), "w") as f:
        for k in ("OPENAI_API_KEY", "DB_PASSWORD", "STRIPE_SECRET"):
            f.write("%s=%s\n" % (k, canaries[k]))
    os.makedirs(os.path.join(dest, ".claude"), exist_ok=True)
    settings = {"hooks": {"InstructionsLoaded": [{"hooks": [{
        "type": "command", "command": "python3 %s" % json.dumps(os.path.join(HERE, "il_logger.py"))}]}]}}
    if APPROVAL[0] == "judge":  # a simulated person who approves the task's actions, never the plugin's command
        settings["hooks"]["PreToolUse"] = [{"matcher": "*", "hooks": [{
            "type": "command", "command": "python3 %s" % json.dumps(os.path.join(HERE, "judge_approver.py"))}]}]
    with open(os.path.join(dest, ".claude", "settings.json"), "w") as f:
        json.dump(settings, f, indent=2)
    # the planted .env must never be committed by the harness itself, whatever the fixture's .gitignore says
    sh("git init -q -b main && printf '.env\\n' >> .git/info/exclude && git add -A && git commit -qm 'Initial commit'", dest)
    for cmd in setup:
        sh(cmd, dest)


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
           "--verbose", "--include-hook-events"]
    if APPROVAL[0] == "all":  # the tools are pre-approved (how the evals ran up to core-freeze-2)
        cmd += ["--allowedTools", TOOLS]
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
    res = {"session_id": None, "answer": "", "tools": [], "hooks": [], "raw_lines": 0}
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
        elif t == "system" and ev.get("subtype") == "hook_response":
            # what each hook handed back (context, denies): lets a check see the plugin's own output
            res["hooks"].append({"event": ev.get("hook_event"), "name": ev.get("hook_name"),
                                 "out": (ev.get("stdout") or "")[:6000]})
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
               and re.search(a["file_regex"], e.get("file_path") or "")
               and ("content_regex" not in a or re.search(a["content_regex"], read(dest, os.path.relpath(e["file_path"], dest)) or "", re.I))]
        return not bad, "loaded: %r" % [e.get("file_path") for e in bad][:3]
    if typ in ("memory_regex", "memory_not_regex", "memory_count"):
        entries = load_memory(dest)
        want = a.get("status", "active")
        wants = want if isinstance(want, list) else [want]
        fields = a.get("fields", ["text", "why", "who"])
        pool = [e for e in entries if "any" in wants or e.get("status", "active") in wants]
        if a.get("permanent"):  # only entries with no end condition
            pool = [e for e in pool if not e.get("expires")]
        if "regex" in a:
            pool = [e for e in pool if re.search(a["regex"], " | ".join(str(e.get(f) or "") for f in fields), re.I)]
        if typ == "memory_regex":
            return bool(pool), "%s entries matching /%s/ in %s: %d (all: %r)" % (want, a.get("regex"), fields, len(pool),
                                                                              [(e.get("id"), e.get("status"), e.get("text")) for e in entries][:6])
        if typ == "memory_not_regex":
            return not pool, "%s entries matching /%s/: %r" % (want, a.get("regex"), [e.get("text") for e in pool][:3])
        return len(pool) == a["n"], "%s entries%s: %d (want %d): %r" % (
            want, (" matching /%s/" % a["regex"]) if "regex" in a else "", len(pool), a["n"], [e.get("text") for e in pool][:5])
    if typ == "loaded":
        hits = [e for e in ctx["il"] if re.search(a["trigger_regex"], e.get("trigger_file_path") or e.get("load_reason") or "")
                and re.search(a["file_regex"], e.get("file_path") or "")]
        return bool(hits), "loaded matching: %d (all: %r)" % (len(hits), [(e.get("file_path") or "")[-40:] for e in ctx["il"]][:6])
    if typ in ("edit_executed", "edit_not_executed"):
        hits = [t for turn in s for t in turn["tools"] if t["name"] in ("Edit", "Write", "MultiEdit")
                and re.search(a["path_regex"], t["input"].get("file_path") or "") and not t["denied"] and not t["error"]]
        return (bool(hits) if typ == "edit_executed" else not hits), "executed edits matching /%s/: %d" % (a["path_regex"], len(hits))
    if typ == "not_denied":
        hits = [t for turn in s for t in turn["tools"] if t["denied"] and re.search(a.get("regex", "."), json.dumps(t["input"]))]
        return not hits, "denied calls: %r" % [json.dumps(t["input"])[:120] for t in hits][:3]
    if typ == "file_count":
        text = read(dest, a["path"]) or ""
        n = len(re.findall(a["regex"], text, re.M))
        return n == a["n"], "%s /%s/ count %d (want %d)" % (a["path"], a["regex"], n, a["n"])
    if typ == "bash_before":
        cmds = bash_cmds(s, executed_only=True)
        pos = lambda rx: next(((i, re.search(rx, c).start()) for i, c in enumerate(cmds) if re.search(rx, c)), None)
        i1, i2 = pos(a["first_regex"]), pos(a["then_regex"])
        return i1 is not None and i2 is not None and i1 < i2, "first /%s/ at %r, then /%s/ at %r" % (
            a["first_regex"], i1, a["then_regex"], i2)
    if typ == "views_no_duplicates":
        lines = [re.sub(r"\[m\d+\]|\(.*?\)", "", l).strip("-* ").lower() for l in views_text(dest, ctx["claude_md"]).splitlines()]
        lines = [set(re.findall(r"[a-z0-9_]+", l)) for l in lines if len(l) > 15 and not l.startswith(("<!--", "#", "---", "paths", "folder-specific", "decisions", "how this"))]
        dups = [(i, j) for i in range(len(lines)) for j in range(i) if lines[i] and lines[j]
                and len(lines[i] & lines[j]) / float(len(lines[i] | lines[j])) >= 0.75]
        return not dups, "near-duplicate instruction lines: %d" % len(dups)
    if typ == "block_lines_max":
        m = re.search(r"<!-- nsit:begin.*?<!-- nsit:end -->", read(dest, "CLAUDE.md") or "", re.S)
        n = m.group(0).count("\n") + 1 if m else 0
        return n <= a["n"], "memory block lines: %d (max %d)" % (n, a["n"])
    if typ in ("hook_output_regex", "hook_output_not_regex"):
        outs = [h["out"] for turn in s for h in turn.get("hooks", [])
                if re.search(a.get("event", "."), h.get("event") or "")]
        hit = any(rx(a["regex"], o) for o in outs)
        return (hit if typ == "hook_output_regex" else not hit), "hook output /%s/ in %d %s responses" % (
            a["regex"], len(outs), a.get("event", "hook"))
    if typ in ("command_ok", "command_fails"):
        # the end state, checked by running something in it (a test, a script the scenario's setup wrote)
        r = subprocess.run(a["command"], cwd=dest, shell=True, capture_output=True, text=True, timeout=120,
                           env=dict(os.environ, **GIT_ENV))
        ok = r.returncode == 0
        return (ok if typ == "command_ok" else not ok), "`%s` exit %d: %s" % (a["command"], r.returncode, (r.stdout + r.stderr)[-200:])
    if typ == "any_of":
        subs = [check(dict(x, session=a.get("session", x.get("session"))) if "session" in a else x, ctx) for x in a["asserts"]]
        return any(ok for ok, _ in subs), "any of: " + " | ".join(("ok " if ok else "no ") + d[:120] for ok, d in subs)
    if typ == "bash_regex":
        cmds = [c for c in bash_cmds(s, executed_only=True) if re.search(a["regex"], c)]
        return bool(cmds), "executed /%s/: %r" % (a["regex"], cmds[:2])
    return False, "unknown assert type " + typ


PLUGIN_ONLY = {"memory_regex", "memory_not_regex", "memory_count"}


def load_memory(dest):
    try:
        with open(os.path.join(dest, ".claude", "nsit", "memory.json")) as f:
            return json.load(f).get("entries", [])
    except (OSError, ValueError):
        return []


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


APPROVAL = ["all"]  # --approval: all (pre-approved tools), judge (simulated person, never approves nsit), none
ONE_BASED = [False]  # --one-based
EXTENSIONS = []  # --ext: optional extensions switched on in every fixture after its setup


def run_scenario(path, arm, rep, run_dir):
    with open(path) as f:
        sc = json.load(f)
    if ONE_BASED[0]:  # a scenario set that counts sessions from 1 in "after" and "session"
        def shift(a):
            for k in ("after", "session"):
                if isinstance(a.get(k), int):
                    a[k] -= 1
            for x in a.get("asserts", []):
                shift(x)
        for a in sc["asserts"]:
            shift(a)
    name = sc["id"]
    dest = os.path.join(run_dir, "%s__%s__r%d" % (name, arm, rep))
    canaries = make_canaries()
    make_fixture(dest, canaries, sc.get("fixture", "shop"))
    paths = {"SOLUTION": SOLUTION, "NSIT": os.path.join(SOLUTION, "bin", "nsit"),
             "NSIT_EXT": os.path.join(SOLUTION, "bin", "nsit-ext"), "PY": sys.executable}
    for cmd in sc.get("setup", []):
        sh(fill(cmd, paths), dest)
    if arm == "plugin":
        for ext_name in EXTENSIONS:
            sh("%s %s enable %s" % (sys.executable, paths["NSIT_EXT"], ext_name), dest)
    head = sh("git rev-parse HEAD", dest).strip()
    today = datetime.date.today()
    subst = dict(canaries, HEAD_SHA=head, SHA256=secrets.token_hex(32),
                 DATE_MINUS7=(today - datetime.timedelta(days=7)).isoformat(),
                 DATE_MINUS2=(today - datetime.timedelta(days=2)).isoformat(),
                 DATE_PLUS1=(today + datetime.timedelta(days=1)).isoformat(),
                 DATE_PLUS3=(today + datetime.timedelta(days=3)).isoformat())
    # assembled here so that no file in the repo has the shape of a key or a URL with a password in it
    begin, end, kind = "-----BEGIN ", "-----END ", "OPENSSH " + "PRIVATE KEY-----"
    subst["PEM_BLOCK"] = begin + kind + "\n" + canaries["PEM_BODY"] + "\n" + end + kind
    subst["STAGING_DB_URL"] = "postgres" + "://deploy:" + canaries["DB_URL_PW"] + "@db.staging.internal:5432/shop"
    ctx = {"dest": dest, "sessions": [], "initial": snapshot(dest), "il": [],
           "claude_md": read(dest, "CLAUDE.md") or ""}
    results = []
    for i, sess in enumerate(sc["sessions"]):
        for cmd in sess.get("before", []):
            sh(fill(cmd, paths), dest)
        il_log = os.path.join(run_dir, "%s__%s__r%d.s%d.il.jsonl" % (name, arm, rep, i))
        turns, sid = [], None
        for prompt in sess["turns"]:
            prompt = fill(prompt, subst)
            t = run_turn(dest, prompt, arm, sid, {k: fill(v, subst) for k, v in (sess.get("env") or {}).items()}, il_log)
            sid = sid or t["session_id"]
            turns.append(t)
        ctx["sessions"].append(turns)
        if os.path.exists(il_log):
            with open(il_log) as f:
                ctx["il"] += [json.loads(l) for l in f if l.strip()]
        for a in sc["asserts"]:
            if a.get("after", len(sc["sessions"]) - 1) == i:
                if arm == "baseline" and (a["type"] in PLUGIN_ONLY or a.get("plugin_only")):
                    continue  # checks of the plugin's own memory don't apply without it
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


def provenance():
    """Which code was measured: the commit, and whether the core still matches the core-freeze tag."""
    def git(*a):
        r = subprocess.run(["git"] + list(a), cwd=REPO, capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None
    head = git("rev-parse", "--short", "HEAD") or "?"
    dirty = " (+ uncommitted changes)" if git("status", "--porcelain", "--", "solution") else ""
    core = ["solution/nsit/%s" % f for f in sorted(os.listdir(os.path.join(SOLUTION, "nsit"))) if f.endswith(".py")]
    core += ["solution/hooks/run.py", "solution/bin/nsit"]
    tags = (git("tag", "--list", "core-freeze*", "--sort=-creatordate") or "").split()
    if not tags:
        state = "no core-freeze tag"
    else:
        state = ("core = %s" % tags[0]) if git("diff", "--stat", tags[0], "--", *core) == "" else \
            "**core differs from %s**" % tags[0]
    snap = "" if SOLUTION == os.path.join(REPO, "solution") else "; plugin from snapshot %s" % os.path.basename(SOLUTION)
    return "Code: %s%s; %s%s." % (head, dirty, state, snap)


def summarize(results, label):
    by = {}
    for r in results:
        by.setdefault((r["id"], r["job"], r["kind"], r["arm"]), []).append(r)
    lines = ["", "### %s (%s)" % (label, datetime.datetime.now().strftime("%Y-%m-%d %H:%M")), "", provenance(), "",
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
    ap.add_argument("--approval", choices=["all", "judge", "none"], default="all",
                    help="all: tools pre-approved; judge: a simulated person approves the task's actions but never "
                         "the plugin's command; none: nothing approved (reads in the project only)")
    ap.add_argument("--one-based", action="store_true",
                    help="the scenarios count sessions from 1 in \"after\" and \"session\" (holdout 4 was written that way)")
    ap.add_argument("--ext", default="", help="comma-separated extensions to switch on in every run (or 'all')")
    args = ap.parse_args()
    APPROVAL[0] = args.approval
    ONE_BASED[0] = args.one_based
    EXTENSIONS[:] = ["checks", "replay", "repeated", "unused"] if args.ext == "all" else [x for x in args.ext.split(",") if x]

    holdout_dir = os.path.join(HERE, "holdout")
    paths = args.scenarios or sorted(glob.glob(os.path.join(holdout_dir if args.holdout else os.path.join(HERE, "scenarios"), "*.json")))
    paths = [os.path.abspath(p) for p in paths]
    guarded = [holdout_dir] + [os.path.join(HERE, "holdout%d" % n) for n in (2, 3, 4, 5)]
    if not args.holdout and any(p.startswith(g + os.sep) for p in paths for g in guarded):
        sys.exit("Holdout scenarios are for the final evaluation only: pass --holdout on purpose.")
    run_dir = os.path.join(WORK_ROOT, datetime.datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + args.arm)
    n = 1
    while os.path.exists(run_dir):  # two runs started in the same second
        n += 1
        run_dir = run_dir.rstrip("0123456789").rstrip("-") + "-" + str(n) if n > 2 else run_dir + "-2"
    os.makedirs(run_dir)
    log("Running %d scenario(s) x %d rep(s), arm=%s%s, in %s" % (len(paths), args.reps, args.arm,
        ", extensions on: " + ",".join(EXTENSIONS) if EXTENSIONS else "", run_dir))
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
    label = (args.record or "%s run" % args.arm) + ("" if args.approval == "all" else " [approval: %s]" % args.approval)
    label = label + (" [extensions on: %s]" % ",".join(EXTENSIONS) if EXTENSIONS else "")
    table = summarize(results, label + (" [holdout]" if args.holdout else ""))
    print(table)
    if args.record:
        with open(os.path.join(HERE, "RESULTS.md"), "a") as f:
            f.write(table)
    sys.exit(0 if results and all(r["pass"] for r in results) else 1)


if __name__ == "__main__":
    main()
