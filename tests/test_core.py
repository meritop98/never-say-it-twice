"""Store, CLI, dedup, render and hook tests. No model calls."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
SOL = os.path.join(HERE, "..", "solution")
sys.path.insert(0, SOL)
from nsit import cli, dedup, redact, render, signals, store  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", self.root], check=True)
        subprocess.run(["git", "-C", self.root, "config", "user.name", "Dev Person"], check=True)
        with open(os.path.join(self.root, "CLAUDE.md"), "w") as f:
            f.write("# Project\n\nNever edit `vendor/`.\n")
        os.makedirs(os.path.join(self.root, "api"))
        open(os.path.join(self.root, "api", "users.py"), "w").close()
        self.old_cwd = os.getcwd()
        os.chdir(self.root)
        os.environ.pop("CLAUDE_PROJECT_DIR", None)
        os.environ["NSIT_NOW"] = "2026-12-04T10:00:00"

    def tearDown(self):
        os.chdir(self.old_cwd)
        shutil.rmtree(self.root)
        os.environ.pop("NSIT_NOW", None)

    def nsit(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.main(list(args))
        return code, buf.getvalue()

    def read(self, rel):
        with open(os.path.join(self.root, rel)) as f:
            return f.read()


class RememberTest(Base):
    def test_decision_with_who_why_goes_to_claude_md(self):
        code, out = self.nsit("remember", "Use httpx instead of requests", "--kind", "decision",
                              "--why", "requests has no async support", "--who", "Priya")
        self.assertEqual(code, 0, out)
        self.assertIn("CLAUDE.md", out)
        md = self.read("CLAUDE.md")
        self.assertIn("Never edit `vendor/`.", md)  # the person's own lines are kept
        self.assertIn("Use httpx instead of requests.", md)
        self.assertIn("requests has no async support", md)
        self.assertIn("Priya, 2026-12-04", md)
        data = store.load(self.root)
        self.assertEqual(data["entries"][0]["who"], "Priya")

    def test_default_who_is_git_user(self):
        self.nsit("remember", "Use tabs")
        self.assertEqual(store.load(self.root)["entries"][0]["who"], "Dev Person")

    def test_scoped_rule_goes_to_rules_file_not_claude_md(self):
        code, out = self.nsit("remember", "Call audit() in every data-changing handler", "--paths", "api/**")
        self.assertEqual(code, 0, out)
        rule = self.read(".claude/rules/nsit-m001.md")
        self.assertIn('paths:\n  - "api/**"', rule)
        self.assertIn("audit()", rule)
        self.assertNotIn("audit()", self.read("CLAUDE.md"))

    def test_secret_is_refused_and_nothing_written(self):
        tok = "gh" + "p_" + "aB3dE5gH7jK9mN1pQ2rS4tU6vW8yZ0aB3dE5"
        code, out = self.nsit("remember", "Staging token is " + tok)
        self.assertEqual(code, 3)
        self.assertNotIn(tok, out)
        self.assertFalse(os.path.exists(store.store_path(self.root)))
        self.assertNotIn(tok, self.read("CLAUDE.md"))

    def test_env_value_is_refused(self):
        with open(os.path.join(self.root, ".env"), "w") as f:
            f.write("DB_PASSWORD=pw-very-" + "secret-42\n")
        code, out = self.nsit("remember", "DB password is pw-very-" + "secret-42", "--why", "x")
        self.assertEqual(code, 3)
        self.assertFalse(os.path.exists(store.store_path(self.root)))

    def test_secret_in_why_is_refused(self):
        code, _ = self.nsit("remember", "Use the staging token", "--why", "API_KEY=" + "q8Zr2LmP0wXv7Tn4")
        self.assertEqual(code, 3)

    def test_variable_name_is_fine(self):
        code, out = self.nsit("remember", "Staging auth reads the token from the STAGING_TOKEN environment variable")
        self.assertEqual(code, 0, out)

    def test_until_branch_merged(self):
        self.nsit("remember", "Don't touch web/checkout.js", "--until", "branch-merged:redesign", "--why", "Sam is rewriting it")
        e = store.load(self.root)["entries"][0]
        self.assertEqual(e["expires"]["type"], "branch_merged")
        # temporary rules are never written to CLAUDE.md (it is read before hooks can check the condition)
        self.assertNotIn("checkout.js", self.read("CLAUDE.md"))
        self.assertIn("Temporary rules (1", self.read("CLAUDE.md"))

    def test_until_today_becomes_date(self):
        self.nsit("remember", "Skip lint", "--until", "today")
        self.assertEqual(store.load(self.root)["entries"][0]["expires"], {"type": "date", "value": "2026-12-05"})

    def test_bad_until_refused(self):
        code, _ = self.nsit("remember", "Skip lint", "--until", "whenever")
        self.assertEqual(code, 3)

    def test_anchors_recorded(self):
        self.nsit("remember", "Handlers in api/users.py must validate ids")
        self.assertEqual(store.load(self.root)["entries"][0]["anchors"], ["api/users.py"])


class DedupTest(Base):
    def test_equivalent_is_merged(self):
        self.nsit("remember", "Always use f-strings for string formatting in Python code")
        code, out = self.nsit("remember", "We always use f-strings for formatting strings in Python code")
        self.assertEqual(code, 0)
        self.assertIn("Already known", out)
        self.assertEqual(len(store.load(self.root)["entries"]), 1)
        self.assertEqual(self.read("CLAUDE.md").count("f-strings"), 1)

    def test_similar_needs_decision_then_supersede(self):
        self.nsit("remember", "Use tabs for indentation in web JavaScript files")
        code, out = self.nsit("remember", "Use 2 spaces for indentation in web JavaScript files, not tabs")
        self.assertEqual(code, 2, out)
        self.assertIn("[m001]", out)
        self.assertEqual(len(store.load(self.root)["entries"]), 1)
        code, out = self.nsit("remember", "Use 2 spaces for indentation in web JavaScript files, not tabs", "--supersedes", "m001")
        self.assertEqual(code, 0, out)
        md = self.read("CLAUDE.md")
        self.assertIn("2 spaces", md)
        self.assertNotIn("Use tabs for indentation", md)
        self.assertEqual(store.get(store.load(self.root), "m001")["status"], "superseded")

    def test_distinct_keeps_both(self):
        self.nsit("remember", "Tests that touch the database must use the db_fixture helper")
        code, out = self.nsit("remember", "Tests for API handlers must use the make_client factory")
        self.assertEqual(code, 0, out)  # different enough: no question asked
        md = self.read("CLAUDE.md")
        self.assertIn("db_fixture", md)
        self.assertIn("make_client", md)

    def test_different_scope_never_merged(self):
        self.nsit("remember", "Use snake_case names", "--paths", "api/**")
        code, out = self.nsit("remember", "Use snake_case names")
        self.assertEqual(code, 0)
        self.assertNotIn("Already known", out)
        self.assertEqual(len(store.active(store.load(self.root))), 2)


class RetireAndRenderTest(Base):
    def test_retire_removes_from_views(self):
        self.nsit("remember", "Rule A for api", "--paths", "api/**")
        self.nsit("remember", "Use httpx")
        self.assertEqual(self.nsit("retire", "m001", "--reason", "done")[0], 0)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".claude/rules/nsit-m001.md")))
        self.nsit("retire", "m002")
        self.assertNotIn("nsit:begin", self.read("CLAUDE.md"))  # empty block disappears
        self.assertIn("Never edit `vendor/`.", self.read("CLAUDE.md"))

    def test_hand_edit_inside_block_not_overwritten(self):
        self.nsit("remember", "Use httpx")
        md = self.read("CLAUDE.md").replace("Use httpx.", "Use httpx (edited by hand).")
        with open(os.path.join(self.root, "CLAUDE.md"), "w") as f:
            f.write(md)
        code, out = self.nsit("remember", "Use pnpm for packages")
        self.assertIn("edited by hand", out)
        self.assertIn("edited by hand", self.read("CLAUDE.md"))

    def test_corrupt_store_not_overwritten(self):
        os.makedirs(os.path.dirname(store.store_path(self.root)), exist_ok=True)
        with open(store.store_path(self.root), "w") as f:
            f.write("{not json")
        code, _ = self.nsit("remember", "Use httpx")
        self.assertEqual(code, 4)
        with open(store.store_path(self.root)) as f:
            self.assertEqual(f.read(), "{not json")

    def test_global_rules_compact_not_moved(self):
        for i in range(40):
            self.nsit("remember", "Distinct rule number %d about topic%d" % (i, i), "--why", "reason %d" % i, "--distinct")
        md = self.read("CLAUDE.md")
        self.assertIn("topic39", md)
        self.assertNotIn("Why: reason 39", md)  # compacted
        self.assertFalse(os.path.exists(os.path.join(self.root, ".claude/rules")))

    def test_list(self):
        self.nsit("remember", "Use httpx", "--why", "async")
        code, out = self.nsit("list")
        self.assertIn("[m001]", out)


class SignalsTest(unittest.TestCase):
    def test_nudges(self):
        for p in ["By the way, Priya decided we use httpx from now on, because requests has no async support.",
                  "That worked nicely, let's stick with it.",
                  "Don't touch web/checkout.js until the redesign branch is merged",
                  "Actually, use 2 spaces, not tabs.",
                  "Just for today, skip the tests, CI is down."]:
            with self.subTest(p):
                self.assertIn("nsit remember", signals.nudge(p, None))

    def test_no_nudge(self):
        for p in ["Add a docstring to listUsers in api/users.py.", "Run the test suite and tell me the result.",
                  "/help"]:
            with self.subTest(p):
                self.assertEqual(signals.nudge(p, None), "")

    def test_hedge_mentioned(self):
        n = signals.nudge("Maybe we could try ruff someday, not sure. Don't change anything else.", None)
        self.assertIn("passing ideas", n)

    def test_secret_warning(self):
        tok = "gh" + "p_" + "aB3dE5gH7jK9mN1pQ2rS4tU6vW8yZ0aB3dE5"
        n = signals.nudge("the token is " + tok, None)
        self.assertIn("secret-looking", n)
        self.assertNotIn(tok, n)


class HookProcessTest(Base):
    def run_hook(self, event, payload):
        env = dict(os.environ, CLAUDE_PROJECT_DIR=self.root)
        r = subprocess.run([sys.executable, os.path.join(SOL, "hooks", "run.py"), event],
                           input=json.dumps(payload), capture_output=True, text=True, env=env, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else None

    def test_session_start_context(self):
        out = self.run_hook("SessionStart", {"source": "startup", "cwd": self.root})
        ctx = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("nsit remember", ctx)
        self.assertIn(os.path.join("bin", "nsit"), ctx)

    def test_session_start_regenerates_deleted_rule_file(self):
        self.nsit("remember", "Call audit()", "--paths", "api/**")
        os.unlink(os.path.join(self.root, ".claude/rules/nsit-m001.md"))
        self.run_hook("SessionStart", {"source": "startup", "cwd": self.root})
        self.assertTrue(os.path.exists(os.path.join(self.root, ".claude/rules/nsit-m001.md")))

    def test_prompt_nudge(self):
        out = self.run_hook("UserPromptSubmit", {"prompt": "From now on we use pnpm, because of the lockfile.", "cwd": self.root})
        self.assertIn("nsit remember", out["hookSpecificOutput"]["additionalContext"])
        self.assertIsNone(self.run_hook("UserPromptSubmit", {"prompt": "Add a docstring.", "cwd": self.root}))

    def test_bad_payload_fails_open(self):
        env = dict(os.environ, CLAUDE_PROJECT_DIR=self.root)
        r = subprocess.run([sys.executable, os.path.join(SOL, "hooks", "run.py"), "UserPromptSubmit"],
                           input="not json", capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0)

    def test_cli_entry_point(self):
        r = subprocess.run([os.path.join(SOL, "bin", "nsit"), "remember", "Use httpx"], capture_output=True, text=True,
                           cwd=os.path.join(self.root, "api"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.path.exists(store.store_path(self.root)))  # found the root from a subfolder


if __name__ == "__main__":
    unittest.main()
