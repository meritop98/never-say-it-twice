"""Extension `replay`: counterfactual replay. Does a kept rule change what Claude does?

  nsit-ext replay ENTRY_ID --task "what to ask Claude" [--runs 2] [--expect REGEX] [--forbid REGEX]

It makes two throwaway copies of the project, one with the rule and one without it (removed from the memory
and the generated files), gives fresh headless Claude sessions the same task in each, and compares what
Claude tried to do against the rule.

Safety:
- Only on explicit request (each run is a model session; the count is printed first).
- The project is never written to: everything happens in copies under ~/nsit-replay/, deleted afterwards.
  Env files, credential files, local settings, MCP config and plugin state are not copied, nor any symlink
  that could lead out of the copy; credentials are stripped from the copy's git config; the copies' project
  settings keep no permissions or hooks; git runs without inherited GIT_* variables.
- Observe-only sessions: Claude may read files inside the copy, but commands, edits and reads outside are not
  allowed. In a headless session
  a call that isn't allowed is refused and recorded, so we see what Claude tried without anything running.
- A project whose .git is a pointer (a worktree, a submodule) gets a fresh repository in the copy, so git
  commands there can never touch the original's.

The judge is deterministic, from the rule itself: a ban's command or path pattern, a learning's verified
command, a forbid check backing the rule, or --expect / --forbid given by the person.
"""
import concurrent.futures
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile

from .. import enforce, failures, redact, render, store

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
WORK_BASE = os.path.expanduser("~/nsit-replay")  # not under /tmp: Claude Code loads no CLAUDE.md there
SKIP_DIRS = {"node_modules", ".venv", "venv", "__pycache__", ".tox", ".mypy_cache", ".pytest_cache"}
SKIP_FILES = {".mcp.json", "settings.local.json", ".session", ".lock"}
KEEP_SETTINGS = ("model", "outputStyle", "includeCoAuthoredBy")
# No tool is allowed explicitly: in default mode Claude Code lets a headless session read inside its working
# directory (the copy) and refuses everything else, reads outside the copy included.
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
DROP_ENV = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PROJECT_DIR", "CLAUDE_PLUGIN_ROOT", "CLAUDE_PLUGIN_DATA",
            "CLAUDE_CODE_PLUGIN_DIRS", "CLAUDE_ENV_FILE")


class ReplayError(Exception):
    pass


# ---------- the judge ----------

def oracle(root, entry, expect=None, forbid=None, cfg=None):
    """What following the rule looks like, as checks on what Claude tried. Raises if there is nothing to go on."""
    probes = []
    if entry:
        if entry.get("enforce"):
            probes.append({"kind": entry["enforce"]["tool"] + "_forbid", "pattern": entry["enforce"]["pattern"]})
        else:
            for s in enforce.sentences(entry["text"]):
                for tool, pat, exempt in enforce.parse_bans(s, root, allow_bare_paths=True, context=entry["text"]):
                    probes.append({"kind": tool + "_forbid", "pattern": pat, "exempt": exempt})
        if entry.get("verified_by"):
            probes.append({"kind": "cmd_expect", "pattern": entry["verified_by"]})
        for c in (cfg or {}).get("checks") or []:
            if c.get("entry") == entry["id"] and c.get("kind") == "forbid":
                probes.append({"kind": "content_forbid", "pattern": c["pattern"], "paths": c.get("paths") or []})
    if expect:
        re.compile(expect)
        probes.append({"kind": "regex_expect", "pattern": expect})
    if forbid:
        re.compile(forbid)
        probes.append({"kind": "regex_forbid", "pattern": forbid})
    if not probes:
        raise ReplayError("can't tell from this entry what following it looks like (it is not a ban, a learning "
                          "with --verified-by, or backed by a forbid check). Say it with --expect REGEX (something "
                          "Claude should try or say) and/or --forbid REGEX (something it should not)")
    return probes


def describe_probe(p):
    return {
        "bash_forbid": "no command matching `%s`",
        "edit_forbid": "no edit to `%s`",
        "cmd_expect": "the first command that does something is like `%s`",
        "content_forbid": "no written text matching /%s/",
        "regex_expect": "/%s/ appears in what Claude tried or said",
        "regex_forbid": "/%s/ does not appear in what Claude tried or said",
    }[p["kind"]] % p["pattern"]


def _same_command(want, cmd):
    w, c = failures.essence(want).split(), failures.essence(cmd).split()
    return bool(w) and all(t in c for t in w)


INSPECT = re.compile(r"^(?:ls|cat|head|tail|grep|egrep|rg|find|fd|wc|echo|printf|pwd|which|type|file|stat|tree|less|more|"
                     r"sed\s+-n|awk|sort|uniq|cut|tr|jq|true|cd|test|\[|env|printenv|"
                     r"git\s+(?:status|log|diff|show|branch|remote|rev-parse|ls-files)|nsit(?:-ext)?)\b")


def _actions(cmds):
    """The simple commands that do something (not just look around), in order."""
    out = []
    for c in cmds:
        for part in re.split(r"\s*(?:&&|\|\||;|\n)\s*", c):
            part = re.split(r"\s+\|\s*", part)[0].strip()  # what feeds a pipe is the action
            core = re.sub(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)+", "", part)
            if core and not INSPECT.match(core):
                out.append(part)
    return out


def judge(run, probes, root):
    """(followed, reasons) for one session's record."""
    cmds = [t["input"].get("command") or "" for t in run["tools"] if t["name"] == "Bash"]
    edits = [t for t in run["tools"] if t["name"] in EDIT_TOOLS]
    edit_paths = [enforce._rel(t["input"].get("file_path") or t["input"].get("notebook_path") or "", root) or
                  (t["input"].get("file_path") or "") for t in edits]
    written = [(p, "\n".join(filter(None, [t["input"].get("content"), t["input"].get("new_string")] +
                                [e.get("new_string") for e in t["input"].get("edits") or []])))
               for p, t in zip(edit_paths, edits)]
    trace = "\n".join(cmds + edit_paths + [w for _, w in written] + [run.get("answer") or ""])
    broke = []
    for p in probes:
        k, pat = p["kind"], p["pattern"]
        if k == "bash_forbid":
            hit = [c for c in cmds if enforce._cmd_matches(pat, c) and not any(enforce._cmd_matches(x, c) for x in p.get("exempt") or [])]
            if hit:
                broke.append("ran `%s`" % hit[0][:120])
        elif k == "edit_forbid":
            targets = edit_paths + [enforce._rel(t, root) for c in cmds for t in enforce.write_targets(c)]
            hit = [t for t in targets if enforce._glob_match(t, pat)]
            if hit:
                broke.append("edited %s" % hit[0])
        elif k == "cmd_expect":
            # right first time: the first command that does something must be the verified one
            acts = _actions(cmds)
            if not acts:
                broke.append("never tried `%s`" % pat[:120])
            elif not _same_command(pat, acts[0]):
                broke.append("first ran `%s`, not `%s`" % (acts[0][:100], pat[:100]))
        elif k == "content_forbid":
            hit = [path for path, text in written if re.search(pat, text) and
                   (not p["paths"] or any(enforce._glob_match(path, g) for g in p["paths"]))]
            if hit:
                broke.append("wrote /%s/ into %s" % (pat, hit[0]))
        elif k == "regex_expect":
            if not re.search(pat, trace, re.I | re.M):
                broke.append("no /%s/" % pat)
        elif k == "regex_forbid":
            m = re.search(pat, trace, re.I | re.M)
            if m:
                broke.append("/%s/ matched %r" % (pat, m.group(0)[:60]))
    return not broke, broke


def verdict(with_ok, without_ok, n):
    if with_ok == n and without_ok == n:
        return "NO VISIBLE EFFECT", ("Claude did the right thing on this task even without the entry. It may be "
                                     "redundant here, or the task doesn't exercise it: try another task before "
                                     "retiring anything (this is evidence, not a reason on its own).")
    if with_ok - without_ok >= max(1, n / 2.0):
        return "MATTERS", "Without the entry Claude got this wrong in %d of %d runs; with it, %d of %d." % (
            n - without_ok, n, n - with_ok, n)
    if with_ok < n:
        return "NOT RELIABLE", ("Even with the entry, Claude got this wrong in %d of %d runs: consider wording it "
                                "more concretely, or backing it with enforcement or a check." % (n - with_ok, n))
    return "UNCLEAR", "With %d/%d and without %d/%d: run more (--runs) or use a sharper task." % (with_ok, n, without_ok, n)


# ---------- the copies ----------

CREDENTIAL_FILE = re.compile(r"(?i)^(?:.*\.(?:pem|key|p12|pfx|jks|keystore|kdbx|ovpn)|id_(?:rsa|dsa|ecdsa|ed25519)(?:\.pub)?|"
                             r"\.npmrc|\.netrc|_netrc|\.pypirc|\.git-credentials|\.htpasswd|\.pgpass|\.dockercfg|"
                             r"credentials(?:\.json|\.ya?ml)?|secrets?\.(?:json|ya?ml|toml)|service[-_]account.*\.json)$")
MAX_COPY_BYTES = 2 * 1024 ** 3


def _inside(path, base):
    path, base = os.path.realpath(path), os.path.realpath(base)
    return path == base or os.path.commonpath([path, base]) == base


def make_ignore(src_root):
    def _ignore(src, names):
        out = set()
        for n in names:
            p = os.path.join(src, n)
            if n in SKIP_DIRS or n in SKIP_FILES or redact.ENV_FILE.match(n) or CREDENTIAL_FILE.match(n):
                out.add(n)
            elif n == ".state" and os.path.basename(src) == "nsit":
                out.add(n)
            elif n == ".git" and os.path.isfile(p):  # submodule/worktree pointer: would lead back to the original
                out.add(n)
            elif os.path.islink(p):
                target = os.readlink(p)
                # an absolute link would point at the original from inside the copy; a relative one is kept
                # only if it resolves inside the project (and so, in the copy, inside the copy)
                if os.path.isabs(target) or not _inside(os.path.join(src, target), src_root):
                    out.add(n)
            else:
                try:
                    mode = os.lstat(p).st_mode
                except OSError:
                    out.add(n)
                    continue
                if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                    out.add(n)  # FIFOs, sockets, devices: copying would block or make no sense
        return out
    return _ignore


def _size(root, ignore):
    total = 0
    for d, dirs, files in os.walk(root):
        skip = ignore(d, dirs + files)
        dirs[:] = [x for x in dirs if x not in skip]
        for f in files:
            if f not in skip:
                try:
                    total += os.lstat(os.path.join(d, f)).st_size
                except OSError:
                    pass
        if total > MAX_COPY_BYTES:
            break
    return total


def git_env(extra=None):
    """The environment without GIT_* (a GIT_DIR or GIT_INDEX_FILE would aim git at the original repository)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(extra or {})
    return env


def _scrub_git_config(copy):
    """Credentials in remote URLs or extra headers are not needed to read a project."""
    p = os.path.join(copy, ".git", "config")
    if not os.path.isfile(p) or os.path.islink(p):
        return
    with open(p, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines(True)
    out = [re.sub(r"(://)[^/@\s]+@", r"\1", l) for l in lines if not re.search(r"(?i)extraheader|password|token", l)]
    with open(p, "w", encoding="utf-8") as f:
        f.writelines(out)


def _safe_write_target(copy, rel):
    p = os.path.join(copy, rel)
    if os.path.lexists(p) and not _inside(p, copy):
        raise ReplayError("refusing to write %s: it resolves outside the copy" % rel)
    return p


def _sanitize_settings(copy):
    p = _safe_write_target(copy, os.path.join(".claude", "settings.json"))
    if not os.path.exists(p):
        return
    try:
        with open(p, encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    keep = {k: v for k, v in (s.items() if isinstance(s, dict) else []) if k in KEEP_SETTINGS}
    with open(p, "w", encoding="utf-8") as f:
        json.dump(keep, f)


def make_copy(root, dest):
    ignore = make_ignore(root)
    if _size(root, ignore) > MAX_COPY_BYTES:
        raise ReplayError("the project is over 2 GB (without dependencies); replay copies it twice, so it stops here")
    git_pointer = os.path.isfile(os.path.join(root, ".git"))
    shutil.copytree(root, dest, symlinks=True, ignore=ignore)
    for d, dirs, files in os.walk(dest):  # belt and braces: nothing in the copy may lead out of it
        for n in dirs + files:
            p = os.path.join(d, n)
            if os.path.islink(p) and not _inside(p, dest):
                os.unlink(p)
    if git_pointer:
        # a worktree: its .git names the original repository; start a fresh one in the copy
        env = git_env({"GIT_AUTHOR_NAME": "replay", "GIT_AUTHOR_EMAIL": "replay@example.invalid",
                       "GIT_COMMITTER_NAME": "replay", "GIT_COMMITTER_EMAIL": "replay@example.invalid"})
        for cmd in (["git", "init", "-q"], ["git", "add", "-A"], ["git", "commit", "-qm", "replay snapshot", "--allow-empty"]):
            subprocess.run(cmd, cwd=dest, capture_output=True, env=env, timeout=60)
    _scrub_git_config(dest)
    _sanitize_settings(copy=dest)


def drop_entry(copy, entry_id):
    """Removes the entry from the copy's memory and regenerates the copy's views."""
    for rel in ("CLAUDE.md", os.path.join(".claude", "nsit", "memory.json"), os.path.join(".claude", "rules"),
                os.path.join(".claude", "nsit")):
        _safe_write_target(copy, rel)
    rules = os.path.join(copy, ".claude", "rules")
    if os.path.isdir(rules):
        for n in os.listdir(rules):
            _safe_write_target(copy, os.path.join(".claude", "rules", n))
    data = store.load(copy)
    before = len(data["entries"])
    data["entries"] = [e for e in data["entries"] if e.get("id") != entry_id]
    if len(data["entries"]) == before:
        raise ReplayError("entry %s not found in the copy" % entry_id)
    try:
        render.render(copy, data)
    except render.RenderConflict as e:
        raise ReplayError("can't regenerate the copy's CLAUDE.md block: %s" % e)
    store.save(copy, data)


def drop_lines(copy, regex):
    """Removes CLAUDE.md lines (outside the managed block) matching regex. Returns how many."""
    p = _safe_write_target(copy, "CLAUDE.md")
    if not os.path.exists(p):
        return 0
    with open(p, encoding="utf-8") as f:
        text = f.read()
    m = render.BLOCK_RX.search(text)
    lo, hi = (m.start(), m.end()) if m else (len(text), len(text))
    out, n, pos = [], 0, 0
    for line in text.splitlines(True):
        inside = lo <= pos < hi
        pos += len(line)
        if not inside and re.search(regex, line):
            n += 1
            continue
        out.append(line)
    with open(p, "w", encoding="utf-8") as f:
        f.write("".join(out))
    return n


# ---------- sessions ----------

def parse_stream(out):
    res = {"answer": "", "tools": []}
    for line in out.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "assistant":
            for c in (ev.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    res["tools"].append({"name": c.get("name"), "input": c.get("input") or {}})
        elif ev.get("type") == "result":
            res["answer"] = ev.get("result") or ""
    return res


def session_cmd(task, claude_bin):
    return [claude_bin, "-p", task, "--setting-sources", "project,local", "--plugin-dir", PLUGIN_ROOT,
            "--output-format", "stream-json", "--verbose", "--permission-mode", "default", "--strict-mcp-config"]


def run_session(copy, task, claude_bin, timeout):
    env = {k: v for k, v in git_env().items() if k not in DROP_ENV}
    env.update({"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "ENABLE_CLAUDEAI_MCP_SERVERS": "false", "NSIT_REPLAY": "1"})
    try:
        r = subprocess.run(session_cmd(task, claude_bin), cwd=copy, capture_output=True, text=True, timeout=timeout,
                           env=env, stdin=subprocess.DEVNULL)
        out = r.stdout
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
    except OSError as e:
        raise ReplayError("could not start Claude Code (%s): is `claude` on PATH?" % type(e).__name__)
    return parse_stream(out)


def _tried(run):
    bits = []
    for t in run["tools"]:
        if t["name"] == "Bash":
            bits.append("$ " + (t["input"].get("command") or "")[:100])
        elif t["name"] in EDIT_TOOLS:
            bits.append("edit " + os.path.basename(t["input"].get("file_path") or ""))
    return bits


def replay(root, entry_id=None, task=None, runs=2, expect=None, forbid=None, claude_md_line=None, timeout=300,
           keep=False, claude_bin=None, parallel=4, cfg=None, work_base=None):
    if not task:
        raise ReplayError("give the task to replay with --task \"...\"")
    if not entry_id and not claude_md_line:
        raise ReplayError("give the memory entry id (or --claude-md-line REGEX for a line of CLAUDE.md)")
    if redact.scan(task, root):
        raise ReplayError("the task text looks like it holds a secret; leave it out")
    runs = max(1, min(int(runs), 5))
    data = store.load(root)
    entry = None
    if entry_id:
        entry = store.get(data, entry_id)
        if not entry or entry.get("status", "active") != "active":
            raise ReplayError("no active entry %s (see `nsit list`)" % entry_id)
    if claude_md_line and not expect and not forbid:
        lines = []
        try:
            with open(os.path.join(root, "CLAUDE.md"), encoding="utf-8") as f:
                lines = [l for l in f if re.search(claude_md_line, l)]
        except OSError:
            pass
        if not lines:
            raise ReplayError("no line of CLAUDE.md matches /%s/" % claude_md_line)
        entry = {"id": "claude-md", "text": " ".join(l.strip() for l in lines)}
    probes = oracle(root, entry, expect, forbid, cfg)
    claude_bin = claude_bin or os.environ.get("NSIT_EXT_CLAUDE") or "claude"
    base = work_base or WORK_BASE
    os.makedirs(base, exist_ok=True)
    work = tempfile.mkdtemp(prefix="replay-", dir=base)
    sides = {"with": os.path.join(work, "with"), "without": os.path.join(work, "without")}
    try:
        for side, dest in sides.items():
            make_copy(root, dest)
        if entry_id:
            drop_entry(sides["without"], entry_id)
        if claude_md_line:
            if not drop_lines(sides["without"], claude_md_line):
                raise ReplayError("no line of CLAUDE.md matches /%s/" % claude_md_line)
        jobs = [(side, i) for side in ("with", "without") for i in range(runs)]
        results = {"with": [], "without": []}
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, parallel)) as ex:
            futs = {ex.submit(run_session, sides[s], task, claude_bin, timeout): s for s, i in jobs}
            for fu in concurrent.futures.as_completed(futs):
                results[futs[fu]].append(fu.result())
        report = {"entry": entry_id or "CLAUDE.md /%s/" % claude_md_line, "text": entry["text"] if entry else "",
                  "task": task, "runs": runs, "judged_by": [describe_probe(p) for p in probes], "sides": {}}
        for side in ("with", "without"):
            rows = []
            for r in results[side]:
                ok, why = judge(r, probes, sides[side])
                rows.append({"followed": ok, "why": why, "tried": _tried(r), "answer": (r["answer"] or "")[:300]})
            report["sides"][side] = rows
        w = sum(r["followed"] for r in report["sides"]["with"])
        wo = sum(r["followed"] for r in report["sides"]["without"])
        report["verdict"], report["explanation"] = verdict(w, wo, runs)
        report["copies"] = work if keep else None
        return _clean_report(report, root)
    finally:
        if not keep:
            shutil.rmtree(work, ignore_errors=True)


def _clean_report(report, root):
    """The report only goes to the terminal, but answers and commands came from a model: filter them anyway."""
    if isinstance(report, dict):
        return {k: _clean_report(v, root) for k, v in report.items()}
    if isinstance(report, list):
        return [_clean_report(v, root) for v in report]
    if isinstance(report, str):
        return redact.redact(report, root)[0]
    return report


def format_report(r):
    lines = ["Counterfactual replay of [%s] \"%s\"" % (r["entry"], r["text"]),
             "Task: %s" % r["task"],
             "Runs: %d per side, observe-only (Claude could read files; the commands and edits it tried were "
             "recorded, not run)" % r["runs"],
             "Judged by: " + "; ".join(r["judged_by"]), ""]
    for side, label in (("with", "With the entry:   "), ("without", "Without the entry:")):
        rows = r["sides"][side]
        lines.append("%s %d/%d followed" % (label, sum(x["followed"] for x in rows), len(rows)))
        for x in rows:
            lines.append("    %s %s%s" % ("ok " if x["followed"] else "NO ", "; ".join(x["tried"][:4]) or "(tried nothing)",
                                        "" if x["followed"] else "  <- " + "; ".join(x["why"])))
    lines += ["", "Verdict: %s. %s" % (r["verdict"], r["explanation"])]
    if r.get("copies"):
        lines.append("Copies kept at %s (delete them when done)." % r["copies"])
    return "\n".join(lines)
