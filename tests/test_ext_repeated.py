"""Acceptance tests: the `repeated` extension (failures that keep coming back across sessions). No model calls.
Failures are fed through the core's own recorder, exactly as its PostToolUseFailure hook does."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_ext_checks import ExtBase, context, ext_hook  # noqa: E402
from test_core import SOL  # noqa: E402
from nsit import failures, store  # noqa: E402
from nsit.ext import repeated  # noqa: E402


class RepeatedBase(ExtBase):
    def setUp(self):
        super().setUp()
        self.data = tempfile.mkdtemp()
        os.environ["CLAUDE_PLUGIN_DATA"] = self.data
        self.ext("enable", "repeated")

    def tearDown(self):
        os.environ.pop("CLAUDE_PLUGIN_DATA", None)
        shutil.rmtree(self.data, ignore_errors=True)
        super().tearDown()

    def failed(self, sid, cmd, code=127):
        failures.on_failure(self.root, sid, cmd, "Exit code %d\nsome output" % code)
        time.sleep(0.01)

    def start(self, sid="new"):
        return context(ext_hook("SessionStart", {"source": "startup", "session_id": sid}, self.root))

    def pre(self, cmd):
        return context(ext_hook("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": cmd}}, self.root))

    def post(self, cmd):
        return ext_hook("PostToolUse", {"tool_name": "Bash", "tool_input": {"command": cmd}}, self.root)


class Detect(RepeatedBase):
    def test_failure_in_two_sessions_is_raised_at_start(self):
        self.failed("s1", "npm test")
        self.failed("s2", "npm test 2>&1 | tail -20")  # same command, other plumbing
        ctx = self.start()
        self.assertIn("`npm test` failed in 2 sessions (exit 127: command not found)", ctx)
        self.assertIn("--kind learning", ctx)

    def test_one_session_is_not_enough(self):
        self.failed("s1", "npm test")
        self.failed("s1", "npm test")  # retried in the same session
        self.assertNotIn("repeated failures", self.start())

    def test_raised_again_right_before_running_it(self):
        self.failed("s1", "npm test")
        self.failed("s2", "npm test")
        self.assertIn("failed in 2 earlier sessions", self.pre("cd web && npm test | tail -5"))
        self.assertEqual(self.pre("make test"), "")

    def test_fixed_within_a_session_is_not_repeated(self):
        self.failed("s1", "npm test")
        failures.on_success(self.root, "s1", "npm test -- --runInBand")  # core marks it resolved
        self.failed("s2", "npm test")
        self.assertEqual(repeated.find(self.root), [])

    def test_works_since_is_dropped(self):
        self.failed("s1", "npm test")
        self.failed("s2", "npm test")
        self.post("npm test")  # it worked later: flaky, or fixed
        self.assertEqual(repeated.find(self.root), [])
        self.assertNotIn("repeated failures", self.start())

    def test_failing_again_after_working_counts_from_scratch(self):
        self.failed("s1", "npm test")
        self.post("npm test")
        self.failed("s2", "npm test")
        self.failed("s3", "npm test")
        self.assertEqual(len(repeated.find(self.root)), 1)

    def test_covered_by_a_kept_learning_is_not_raised(self):
        self.failed("s1", "npm test")
        self.failed("s2", "npm test")
        code, out = self.nsit("remember", "Use make test, not npm test: there is no node toolchain here", "--kind", "learning",
                              "--verified-by", "make test")
        self.assertEqual(repeated.find(self.root), [])
        mid = out.split("[", 1)[1].split("]", 1)[0]
        self.nsit("retire", mid, "--reason", "test")
        self.assertEqual(len(repeated.find(self.root)), 1)

    def test_own_commands_are_ignored(self):
        self.failed("s1", "nsit remember x")
        self.failed("s2", "nsit remember x")
        self.assertEqual(repeated.find(self.root), [])

    def test_different_commands_are_separate(self):
        self.failed("s1", "npm test")
        self.failed("s2", "npm run build")
        self.assertEqual(repeated.find(self.root), [])

    def test_secret_command_never_recorded_or_shown(self):
        tok = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        self.failed("s1", "curl -H 'Authorization: token %s' https://x.invalid" % tok)
        self.failed("s2", "curl -H 'Authorization: token %s' https://x.invalid" % tok)
        self.assertNotIn(tok, self.start())
        for d, _, files in os.walk(self.data):
            for fn in files:
                with open(os.path.join(d, fn)) as f:
                    self.assertNotIn(tok, f.read())

    def test_success_store_keeps_no_command_text(self):
        self.post("make test --target secretish-name")
        for d, _, files in os.walk(self.data):
            for fn in files:
                if fn == repeated.SUCCESSES:
                    with open(os.path.join(d, fn)) as f:
                        self.assertNotIn("make", f.read())

    def test_off_means_silent(self):
        self.failed("s1", "npm test")
        self.failed("s2", "npm test")
        self.ext("disable", "repeated")
        self.ext("enable", "checks")  # another extension on: this one must still be silent
        self.assertNotIn("repeated failures", self.start())
        self.assertEqual(self.pre("npm test"), "")

    def test_hook_never_denies(self):
        self.failed("s1", "npm test")
        self.failed("s2", "npm test")
        out = ext_hook("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "npm test"}}, self.root)
        self.assertNotIn("permissionDecision", out)


class MaskedExit(RepeatedBase):
    def post_with(self, sid, cmd, stdout):
        """Both PostToolUse hooks, as Claude Code runs them: the core records the masked failure."""
        payload = {"tool_name": "Bash", "session_id": sid, "tool_input": {"command": cmd},
                   "tool_response": {"stdout": stdout, "stderr": ""}}
        subprocess.run([sys.executable, os.path.join(SOL, "hooks", "run.py"), "PostToolUse"], input=json.dumps(payload),
                       capture_output=True, text=True, env=dict(os.environ, CLAUDE_PROJECT_DIR=self.root), check=True)
        return ext_hook("PostToolUse", payload, self.root)

    def test_echoed_nonzero_status_counts_as_a_failure(self):
        self.post_with("s1", './scripts/lint.sh; echo "exit: $?"', "sh: ./scripts/lint.sh: not found\nexit: 127\n")
        self.failed("s2", "./scripts/lint.sh")
        self.assertIn("`./scripts/lint.sh` failed in 2 sessions (exit 127", self.start())

    def test_echoed_zero_status_is_a_success(self):
        self.post_with("s1", 'make lint; echo "exit=$?"', "ok\nexit=0\n")
        self.failed("s2", "make lint")
        self.assertEqual(repeated.find(self.root), [])

    def test_same_session_seen_by_core_and_extension_counts_once(self):
        self.post_with("s1", './scripts/lint.sh; echo "exit: $?"', "exit: 127\n")
        self.failed("s1", "./scripts/lint.sh")
        self.assertEqual(repeated.find(self.root), [])

    def test_no_echo_no_guessing(self):
        self.post_with("s1", "./scripts/lint.sh", "exit: 127\n")  # exited 0 itself: it worked
        self.failed("s2", "./scripts/lint.sh")
        self.assertEqual(repeated.find(self.root), [])


class Promote(RepeatedBase):
    def test_promote_with_fix_makes_a_verified_learning(self):
        self.failed("s1", "npm test")
        self.failed("s2", "npm test")
        code, out = self.ext("failures", "promote", "1", "--instead", "make test")
        self.assertEqual(code, 0, out)
        data = store.load(self.root)
        e = store.active(data)[-1]
        self.assertEqual(e["kind"], "learning")
        self.assertEqual(e["verified_by"], "make test")
        self.assertIn("failed in 2 separate sessions", e["why"])
        self.assertEqual(e["who"], "Dev Person")
        self.assertIn("make test", self.read("CLAUDE.md"))
        self.assertEqual(repeated.find(self.root), [])  # now covered

    def test_promote_without_fix(self):
        self.failed("s1", "npm test")
        self.failed("s2", "npm test")
        code, out = self.ext("failures", "promote", "1")
        self.assertEqual(code, 0, out)
        self.assertIn("don't retry it as is", store.active(store.load(self.root))[-1]["text"])

    def test_promote_refuses_secret_fix(self):
        self.failed("s1", "npm test")
        self.failed("s2", "npm test")
        tok = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        code, out = self.ext("failures", "promote", "1", "--instead", "TOKEN=%s make test" % tok)
        self.assertEqual(code, 3)
        self.assertEqual(store.active(store.load(self.root)), [])

    def test_cli_lists_from_outside_hooks_through_pointer(self):
        self.failed("s1", "npm test")
        self.failed("s2", "npm test")
        self.start()  # the session-start hook leaves the pointer
        os.environ.pop("CLAUDE_PLUGIN_DATA")
        try:
            code, out = self.ext("failures")
        finally:
            os.environ["CLAUDE_PLUGIN_DATA"] = self.data
        self.assertIn("1. `npm test` failed in 2 sessions", out)

    def test_promote_bad_number(self):
        self.assertEqual(self.ext("failures", "promote", "3")[0], 3)


if __name__ == "__main__":
    unittest.main()
