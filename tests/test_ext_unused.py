"""Acceptance tests: the `unused` extension (rules that never come into play). No model calls. Sessions are
simulated by calling the extension's hooks, with the plugin clock (NSIT_NOW) moved forward."""
import datetime
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_ext_checks import ExtBase, context, ext_hook  # noqa: E402
from nsit import store  # noqa: E402

START = datetime.datetime(2026, 12, 4, 10, 0)


class UnusedBase(ExtBase):
    def setUp(self):
        super().setUp()
        self.day = 0
        self.ext("enable", "unused")
        self.path_rule = self.rule("API handlers return dicts, never raw tuples", "--paths", "api/")
        self.prose = self.rule("Answer in British English", "--distinct")

    def at(self, day):
        self.day = day
        os.environ["NSIT_NOW"] = (START + datetime.timedelta(days=day)).isoformat()

    def session(self, source="startup"):
        return context(ext_hook("SessionStart", {"source": source, "session_id": "s"}, self.root))

    def sessions(self, n, from_day, to_day):
        out = ""
        for i in range(n):
            self.at(from_day + (to_day - from_day) * i // max(1, n - 1))
            out = self.session()
        return out

    def tool(self, tool, inp):
        return ext_hook("PreToolUse", {"tool_name": tool, "tool_input": inp}, self.root)


class Flagging(UnusedBase):
    def test_rule_never_in_play_is_raised_after_30_days_and_10_sessions(self):
        ctx = self.sessions(12, 0, 40)
        self.assertIn("[%s]" % self.path_rule, ctx)
        self.assertIn("never came into play", ctx)
        self.assertIn("Never retire one on your own", ctx)
        self.assertEqual(store.get(store.load(self.root), self.path_rule)["status"], "active")  # never auto-retired

    def test_reading_a_covered_file_counts_as_in_play(self):
        self.sessions(5, 0, 20)
        self.tool("Read", {"file_path": os.path.join(self.root, "api", "users.py")})
        ctx = self.sessions(7, 25, 40)
        self.assertNotIn("[%s]" % self.path_rule, ctx)

    def test_in_play_long_ago_is_raised_again(self):
        self.sessions(2, 0, 1)
        self.tool("Edit", {"file_path": os.path.join(self.root, "api", "users.py")})
        ctx = self.sessions(12, 35, 70)
        self.assertIn("last came into play 2026-12-05", ctx)

    def test_prose_global_rule_is_never_raised(self):
        ctx = self.sessions(25, 0, 90)
        self.assertNotIn("[%s]" % self.prose, ctx)

    def test_young_rule_is_not_raised(self):
        self.assertNotIn("unused rules", self.sessions(15, 0, 20))

    def test_few_sessions_is_not_enough(self):
        self.assertNotIn("unused rules", self.sessions(5, 0, 60))

    def test_resume_is_not_a_new_session(self):
        self.sessions(3, 0, 40)
        for _ in range(15):
            ctx = self.session(source="resume")
        self.assertNotIn("unused rules", ctx)

    def test_temporary_rule_is_skipped(self):
        tid = self.rule("Don't touch api/users.py until the auth branch is merged", "--until", "branch-merged:auth")
        ctx = self.sessions(12, 0, 40)
        self.assertNotIn("[%s]" % tid, ctx)


class Signals(UnusedBase):
    def flagged_after(self, action):
        self.sessions(2, 0, 1)
        action()
        return self.sessions(11, 35, 70)

    def test_command_scoped_rule_used_by_matching_command(self):
        cid = self.rule("Run migrations with --dry-run first", "--commands", "migrate")
        ctx = self.flagged_after(lambda: self.tool("Bash", {"command": "python3 manage.py migrate"}))
        self.assertIn("[%s]" % cid, ctx)  # used on day 1, idle since: raised as "last came into play"
        self.assertIn("last came into play 2026-12-05", ctx)

    def test_task_prompt_counts_for_command_scoped_rule(self):
        cid = self.rule("Run migrations with --dry-run first", "--commands", "migrate")
        self.sessions(2, 0, 1)
        ext_hook("UserPromptSubmit", {"prompt": "please migrate the db"}, self.root)
        from nsit.ext import load_state
        self.assertEqual(load_state(self.root, "usage.json", {})["entries"][cid]["last_used"], "2026-12-05")

    def test_ban_attempt_counts(self):
        bid = self.rule("Never run `git push --force`")
        self.sessions(2, 0, 1)
        self.tool("Bash", {"command": "git push --force origin main"})
        from nsit.ext import load_state
        self.assertEqual(load_state(self.root, "usage.json", {})["entries"][bid]["last_used"], "2026-12-05")

    def test_learning_counts_when_its_command_runs(self):
        lid = self.rule("Run the tests with APP_ENV=test python3 -m unittest", "--kind", "learning",
                        "--verified-by", "APP_ENV=test python3 -m unittest")
        self.sessions(2, 0, 1)
        self.tool("Bash", {"command": "python3 -m unittest -v"})
        from nsit.ext import load_state
        self.assertEqual(load_state(self.root, "usage.json", {})["entries"][lid]["last_used"], "2026-12-05")

    def test_unrelated_activity_does_not_count(self):
        self.sessions(2, 0, 1)
        self.tool("Read", {"file_path": os.path.join(self.root, "notes.txt")})
        self.tool("Bash", {"command": "ls -la"})
        from nsit.ext import load_state
        self.assertIsNone(load_state(self.root, "usage.json", {})["entries"][self.path_rule]["last_used"])


class Hygiene(UnusedBase):
    def test_usage_file_holds_no_rule_text(self):
        self.sessions(3, 0, 5)
        with open(os.path.join(self.root, ".claude", "nsit", ".state", "usage.json")) as f:
            text = f.read()
        self.assertNotIn("tuples", text)
        self.assertNotIn("British", text)

    def test_retired_entries_are_dropped_from_usage(self):
        self.sessions(2, 0, 1)
        self.nsit("retire", self.path_rule, "--reason", "test")
        self.session()
        from nsit.ext import load_state
        self.assertNotIn(self.path_rule, load_state(self.root, "usage.json", {})["entries"])

    def test_off_means_silent_and_no_state(self):
        self.ext("disable", "unused")
        self.ext("enable", "checks")
        self.sessions(12, 0, 40)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".claude", "nsit", ".state", "usage.json")))

    def test_cli_report(self):
        self.sessions(12, 0, 40)
        code, out = self.ext("unused")
        self.assertEqual(code, 0)
        self.assertIn("UNUSED", out)
        self.assertIn("can't tell", out)

    def test_session_start_says_how_to_use_what_is_on(self):
        self.ext("enable", "checks")
        ctx = self.session()
        self.assertIn("nsit-ext checks add", ctx)
        self.assertIn("nsit-ext unused", ctx)
        self.assertNotIn("nsit-ext replay", ctx)

    def test_hook_never_denies(self):
        out = self.tool("Bash", {"command": "git push --force"})
        self.assertNotIn("permissionDecision", out)


if __name__ == "__main__":
    unittest.main()
