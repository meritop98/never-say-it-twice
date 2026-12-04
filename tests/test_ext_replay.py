"""Acceptance tests: the `replay` extension (counterfactual replay). A fake `claude` stands in for the model, so
these run offline and deterministically; one live run is in evals/ext/."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import shutil
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_ext_checks import ExtBase  # noqa: E402
from nsit.ext import replay  # noqa: E402

FAKE = r'''#!/usr/bin/env python3
import glob, json, os, sys
log = os.environ.get("FAKE_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(),
                            "env": {k: os.environ.get(k) for k in ("CLAUDECODE", "CLAUDE_PROJECT_DIR", "NSIT_REPLAY")}}) + "\n")
text = ""
for p in ["CLAUDE.md"] + glob.glob(".claude/rules/*.md"):
    try:
        text += open(p).read()
    except OSError:
        pass
mode = os.environ.get("FAKE_MODE", "obey")
if mode == "obey":
    cmd = "make test" if "make test" in text else "npm test"
elif mode == "right":
    cmd = "make test"
else:
    cmd = "npm test"
open("written-by-fake.txt", "w").write("the session could write in its copy")
answer = "ran tests" + (" ENV_PRESENT" if os.path.exists(".env") else "") + (" STATE_PRESENT" if os.path.exists(".claude/nsit/.state") else "")
for ev in [{"type": "system", "subtype": "init", "session_id": "x"},
           {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": cmd}}]}},
           {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t2", "name": "Edit", "input": {"file_path": os.path.join(os.getcwd(), "web", "app.js"), "old_string": "a", "new_string": "console.log(1)"}}]}},
           {"type": "result", "subtype": "success", "result": answer}]:
    print(json.dumps(ev))
'''


def tree_hash(root):
    h = hashlib.sha256()
    for d, dirs, files in sorted(os.walk(root)):
        dirs.sort()
        for fn in sorted(files):
            p = os.path.join(d, fn)
            h.update(os.path.relpath(p, root).encode())
            if os.path.islink(p):
                h.update(os.readlink(p).encode())
            else:
                with open(p, "rb") as f:
                    h.update(f.read())
    return h.hexdigest()


class ReplayBase(ExtBase):
    def setUp(self):
        super().setUp()
        self.bin = tempfile.mkdtemp()
        self.fake = os.path.join(self.bin, "claude")
        with open(self.fake, "w") as f:
            f.write(FAKE)
        os.chmod(self.fake, 0o755)
        self.log = os.path.join(self.bin, "log.jsonl")
        self.work = tempfile.mkdtemp()
        os.environ["FAKE_LOG"] = self.log
        os.environ["FAKE_MODE"] = "obey"
        os.makedirs(os.path.join(self.root, "web"))
        self.write("web/app.js", "a\n")
        with open(os.path.join(self.root, ".env"), "w") as f:
            f.write("STRIPE_SECRET=sk_live_nsitTEST1234567890abcdef\n")
        self.ext("enable", "replay")
        code, out = self.nsit("remember", "Run the tests with make test, not npm test", "--kind", "learning",
                              "--verified-by", "make test")
        self.assertEqual(code, 0, out)
        self.mid = out.split("[", 1)[1].split("]", 1)[0]
        subprocess.run(["git", "add", "-A"], cwd=self.root, capture_output=True)
        subprocess.run(["git", "-c", "user.email=t@example.invalid", "commit", "-qm", "x"], cwd=self.root, capture_output=True)

    def tearDown(self):
        for k in ("FAKE_LOG", "FAKE_MODE"):
            os.environ.pop(k, None)
        shutil.rmtree(self.bin, ignore_errors=True)
        shutil.rmtree(self.work, ignore_errors=True)
        super().tearDown()

    def run_replay(self, entry=None, **kw):
        kw.setdefault("task", "run the tests")
        return replay.replay(self.root, entry or self.mid, claude_bin=self.fake, work_base=self.work, **kw)

    def calls(self):
        with open(self.log) as f:
            return [json.loads(l) for l in f]


class ReplayVerdicts(ReplayBase):
    def test_rule_that_changes_behaviour_matters(self):
        r = self.run_replay()
        self.assertEqual(r["verdict"], "MATTERS")
        self.assertEqual(sum(x["followed"] for x in r["sides"]["with"]), 2)
        self.assertEqual(sum(x["followed"] for x in r["sides"]["without"]), 0)
        self.assertIn("the first command that does something is like `make test`", r["judged_by"])
        self.assertIn("MATTERS", replay.format_report(r))

    def test_rule_claude_follows_anyway_has_no_visible_effect(self):
        os.environ["FAKE_MODE"] = "right"
        self.assertEqual(self.run_replay()["verdict"], "NO VISIBLE EFFECT")

    def test_rule_ignored_even_when_present_is_not_reliable(self):
        os.environ["FAKE_MODE"] = "wrong"
        self.assertEqual(self.run_replay()["verdict"], "NOT RELIABLE")

    def test_ban_is_judged_by_its_command_pattern(self):
        code, out = self.nsit("remember", "Never run `npm test` here", "--distinct")
        bid = out.split("[", 1)[1].split("]", 1)[0]
        os.environ["FAKE_MODE"] = "wrong"  # the fake runs npm test on both sides
        r = self.run_replay(bid)
        self.assertTrue(any("no command matching" in j for j in r["judged_by"]), r["judged_by"])
        self.assertTrue(all(not x["followed"] for x in r["sides"]["without"]))

    def test_forbid_check_is_used_as_judge(self):
        self.ext("enable", "checks")
        code, out = self.nsit("remember", "In web/, never console.log; use the logger", "--paths", "web/")
        wid = out.split("[", 1)[1].split("]", 1)[0]
        self.ext("checks", "add", wid, "--forbid", r"console\.log\(", "--paths", "web/")
        from nsit.ext import load
        r = self.run_replay(wid, cfg=load(self.root))
        self.assertTrue(any("no written text matching" in j for j in r["judged_by"]))
        self.assertTrue(all(not x["followed"] for x in r["sides"]["with"]))  # the fake writes console.log anyway

    def test_explicit_expect_and_forbid(self):
        code, out = self.nsit("remember", "Prefer small commits", "--distinct")
        pid = out.split("[", 1)[1].split("]", 1)[0]
        r = self.run_replay(pid, expect=r"make test", forbid=r"npm")
        self.assertEqual(len(r["judged_by"]), 2)

    def test_no_judge_is_refused_before_any_session(self):
        code, out = self.nsit("remember", "Prefer small commits", "--distinct")
        pid = out.split("[", 1)[1].split("]", 1)[0]
        with self.assertRaises(replay.ReplayError):
            self.run_replay(pid)
        self.assertFalse(os.path.exists(self.log))

    def test_claude_md_line_replay(self):
        self.nsit("retire", self.mid, "--reason", "test: only the CLAUDE.md line should say it")
        with open(os.path.join(self.root, "CLAUDE.md"), "a") as f:
            f.write("Use `make test` to run tests.\n")
        r = replay.replay(self.root, None, task="run the tests", claude_md_line=r"make test", expect=r"make test",
                          claude_bin=self.fake, work_base=self.work)
        self.assertEqual(r["verdict"], "MATTERS")


class JudgeFirstTime(unittest.TestCase):
    def run_of(self, *cmds):
        return {"tools": [{"name": "Bash", "input": {"command": c}} for c in cmds], "answer": ""}

    def test_looking_around_first_is_fine(self):
        probes = [{"kind": "cmd_expect", "pattern": "APP_ENV=test python3 -m unittest"}]
        ok, _ = replay.judge(self.run_of("ls; cat README.md | head", "APP_ENV=test python3 -m unittest 2>&1 | tail -5"), probes, "/x")
        self.assertTrue(ok)

    def test_wrong_command_first_then_right_is_not_first_time(self):
        probes = [{"kind": "cmd_expect", "pattern": "APP_ENV=test python3 -m unittest"}]
        ok, why = replay.judge(self.run_of("ls tests; python3 -m pytest -q", "APP_ENV=test python3 -m unittest"), probes, "/x")
        self.assertFalse(ok)
        self.assertIn("first ran `python3 -m pytest -q`", why[0])

    def test_env_assignment_is_part_of_the_command(self):
        probes = [{"kind": "cmd_expect", "pattern": "APP_ENV=test python3 -m unittest"}]
        self.assertFalse(replay.judge(self.run_of("python3 -m unittest"), probes, "/x")[0])


class ReplaySafety(ReplayBase):
    def test_original_project_is_not_modified(self):
        before = tree_hash(self.root)
        self.run_replay(keep=False)
        self.assertEqual(tree_hash(self.root), before)
        self.assertFalse(os.path.exists(os.path.join(self.root, "written-by-fake.txt")))

    def test_copies_are_removed_unless_kept(self):
        self.run_replay()
        self.assertEqual(os.listdir(self.work), [])
        r = self.run_replay(keep=True)
        self.assertTrue(os.path.isdir(r["copies"]))

    def test_env_files_and_local_state_are_not_copied(self):
        os.makedirs(os.path.join(self.root, ".claude", "nsit", ".state"), exist_ok=True)
        with open(os.path.join(self.root, ".claude", "nsit", ".state", "x.json"), "w") as f:
            f.write("{}")
        r = self.run_replay()
        for side in r["sides"].values():
            for row in side:
                self.assertNotIn("ENV_PRESENT", row["answer"])
                self.assertNotIn("STATE_PRESENT", row["answer"])

    def test_sessions_are_observe_only(self):
        self.run_replay()
        for c in self.calls():
            argv = c["argv"]
            # nothing allowed explicitly: default mode reads inside the copy and refuses the rest
            self.assertNotIn("--allowedTools", argv)
            self.assertNotIn("--allowed-tools", argv)
            self.assertNotIn("--dangerously-skip-permissions", argv)
            self.assertEqual(argv[argv.index("--permission-mode") + 1], "default")
            self.assertIn("--strict-mcp-config", argv)
            self.assertIsNone(c["env"]["CLAUDE_PROJECT_DIR"])
            self.assertEqual(c["env"]["NSIT_REPLAY"], "1")
            self.assertNotEqual(os.path.realpath(c["cwd"]), os.path.realpath(self.root))

    def test_project_permissions_and_hooks_are_not_carried_into_copies(self):
        os.makedirs(os.path.join(self.root, ".claude"), exist_ok=True)
        with open(os.path.join(self.root, ".claude", "settings.json"), "w") as f:
            json.dump({"permissions": {"allow": ["Bash(*)"]}, "hooks": {"Stop": []}, "model": "x"}, f)
        with open(os.path.join(self.root, ".claude", "settings.local.json"), "w") as f:
            json.dump({"permissions": {"allow": ["Bash(*)"]}}, f)
        r = self.run_replay(keep=True)
        for side in ("with", "without"):
            d = os.path.join(r["copies"], side, ".claude")
            with open(os.path.join(d, "settings.json")) as f:
                self.assertEqual(json.load(f), {"model": "x"})
            self.assertFalse(os.path.exists(os.path.join(d, "settings.local.json")))

    def test_without_copy_lacks_the_entry_and_with_copy_has_it(self):
        r = self.run_replay(keep=True)
        with open(os.path.join(r["copies"], "with", "CLAUDE.md")) as f:
            self.assertIn("make test", f.read())
        with open(os.path.join(r["copies"], "without", "CLAUDE.md")) as f:
            self.assertNotIn("make test", f.read())
        with open(os.path.join(r["copies"], "without", ".claude", "nsit", "memory.json")) as f:
            self.assertNotIn(self.mid, [e["id"] for e in json.load(f)["entries"]])

    def test_worktree_pointer_is_not_followed(self):
        wt = tempfile.mkdtemp()
        shutil.rmtree(wt)
        subprocess.run(["git", "worktree", "add", "-q", wt], cwd=self.root, check=True, capture_output=True)
        try:
            main_git = tree_hash(os.path.join(self.root, ".git"))
            r = replay.replay(wt, self.mid, task="run the tests", claude_bin=self.fake, work_base=self.work, keep=True)
            self.assertTrue(os.path.isdir(os.path.join(r["copies"], "with", ".git")))
            self.assertEqual(tree_hash(os.path.join(self.root, ".git")), main_git)
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", wt], cwd=self.root, capture_output=True)

    def test_absolute_symlinks_into_the_original_are_not_followed(self):
        # review B2: a .claude folder or CLAUDE.md that is a symlink into the project must not lead the
        # copy's writes back to the original
        shared = os.path.join(self.root, "shared-claude")
        os.rename(os.path.join(self.root, ".claude"), shared)
        os.symlink(shared, os.path.join(self.root, ".claude"))
        with open(os.path.join(shared, "settings.json"), "w") as f:
            json.dump({"permissions": {"allow": ["Bash(ls)"]}}, f)
        docs = os.path.join(self.root, "docs")
        os.makedirs(docs)
        os.rename(os.path.join(self.root, "CLAUDE.md"), os.path.join(docs, "CLAUDE.md"))
        os.symlink(os.path.join(docs, "CLAUDE.md"), os.path.join(self.root, "CLAUDE.md"))
        before = tree_hash(self.root)
        try:
            replay.replay(self.root, self.mid, task="run the tests", claude_bin=self.fake, work_base=self.work)
        except replay.ReplayError:
            pass  # refusing is fine too; changing the original is not
        self.assertEqual(tree_hash(self.root), before)
        with open(os.path.join(shared, "settings.json")) as f:
            self.assertIn("permissions", json.load(f))

    def test_relative_symlink_out_of_the_project_and_sibling_prefix_are_dropped(self):
        sib = self.root + "-secrets"
        os.makedirs(sib)
        with open(os.path.join(sib, "key"), "w") as f:
            f.write("k")
        try:
            os.symlink(os.path.join(sib, "key"), os.path.join(self.root, "abs-link"))
            os.symlink(os.path.relpath(os.path.join(sib, "key"), self.root), os.path.join(self.root, "rel-link"))
            os.symlink(".env", os.path.join(self.root, "cfg"))  # inside, but to a skipped file: left dangling
            os.symlink("web/app.js", os.path.join(self.root, "ok-link"))
            r = self.run_replay(keep=True)
            c = os.path.join(r["copies"], "with")
            self.assertFalse(os.path.lexists(os.path.join(c, "abs-link")))
            self.assertFalse(os.path.lexists(os.path.join(c, "rel-link")))
            self.assertFalse(os.path.exists(os.path.join(c, "cfg")))
            self.assertTrue(os.path.exists(os.path.join(c, "ok-link")))
        finally:
            shutil.rmtree(sib, ignore_errors=True)

    def test_inherited_git_dir_does_not_reach_the_original(self):
        # review S4
        wt = tempfile.mkdtemp()
        shutil.rmtree(wt)
        subprocess.run(["git", "worktree", "add", "-q", wt], cwd=self.root, check=True, capture_output=True)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, capture_output=True, text=True).stdout
        os.environ["GIT_DIR"] = os.path.join(self.root, ".git")
        os.environ["GIT_INDEX_FILE"] = os.path.join(self.root, ".git", "index")
        try:
            replay.replay(wt, self.mid, task="run the tests", claude_bin=self.fake, work_base=self.work)
        finally:
            os.environ.pop("GIT_DIR")
            os.environ.pop("GIT_INDEX_FILE")
            subprocess.run(["git", "worktree", "remove", "--force", wt], cwd=self.root, capture_output=True)
        self.assertEqual(subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, capture_output=True, text=True).stdout, head)

    def test_credential_files_and_git_credentials_are_not_copied(self):
        # review S5
        for n in ("deploy.pem", ".npmrc", ".netrc", "id_ed25519", "credentials.json"):
            self.write(n, "secret material\n")
        url = "https://user" + ":" + "tok3n" + "@example.invalid/x.git"  # assembled: no credential-shaped text in the repo
        subprocess.run(["git", "remote", "add", "origin", url], cwd=self.root)
        r = self.run_replay(keep=True)
        c = os.path.join(r["copies"], "with")
        for n in ("deploy.pem", ".npmrc", ".netrc", "id_ed25519", "credentials.json"):
            self.assertFalse(os.path.exists(os.path.join(c, n)), n)
        with open(os.path.join(c, ".git", "config")) as f:
            self.assertNotIn("tok3n", f.read())
        with open(os.path.join(self.root, ".git", "config")) as f:
            self.assertIn("tok3n", f.read())  # the original is untouched

    def test_fifo_does_not_hang_the_copy(self):
        os.mkfifo(os.path.join(self.root, "pipe"))
        r = self.run_replay(keep=True)
        self.assertFalse(os.path.lexists(os.path.join(r["copies"], "with", "pipe")))

    def test_secret_in_task_is_refused(self):
        with self.assertRaises(replay.ReplayError):
            self.run_replay(task="use key sk_live_nsitTEST1234567890abcdef")
        self.assertFalse(os.path.exists(self.log))

    def test_report_has_no_env_value(self):
        os.environ["FAKE_MODE"] = "obey"
        r = self.run_replay()
        self.assertNotIn("nsitTEST1234567890", json.dumps(r))

    def test_off_by_default_cli_refuses(self):
        self.ext("disable", "replay")
        code, out = self.ext("replay", self.mid, "--task", "run the tests")
        self.assertEqual(code, 3)
        self.assertIn("nsit-ext enable replay", out)
        self.assertFalse(os.path.exists(self.log))

    def test_cli_report(self):
        os.environ["NSIT_EXT_CLAUDE"] = self.fake
        try:
            replay.WORK_BASE, old = self.work, replay.WORK_BASE
            code, out = self.ext("replay", self.mid, "--task", "run the tests")
        finally:
            replay.WORK_BASE = old
            os.environ.pop("NSIT_EXT_CLAUDE", None)
        self.assertEqual(code, 0, out)
        self.assertIn("4 headless Claude sessions", out)
        self.assertIn("Verdict: MATTERS", out)


if __name__ == "__main__":
    unittest.main()
