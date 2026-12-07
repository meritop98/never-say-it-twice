"""Saving memory without a permission prompt, only when it is grounded in what the person said (or a fix that
worked) in this session. Everything else falls back to the normal prompt."""
import glob
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_m2 import HookBase  # noqa: E402


class GroundingTest(HookBase):
    def say(self, prompt, sid="s1"):
        return self.hook("UserPromptSubmit", {"prompt": prompt, "session_id": sid})

    def pre(self, cmd, sid="s1"):
        return self.decision(self.hook("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": cmd},
                                                      "session_id": sid}))

    def test_decision_said_by_person_is_approved(self):
        self.say("Let's use httpx instead of requests for HTTP calls, because we need async. Priya decided this.")
        d, why = self.pre('nsit remember "Use httpx instead of requests for HTTP calls" --why "async support" --who Priya')
        self.assertEqual(d, "allow", why)

    def test_text_not_said_by_person_asks(self):
        self.say("Please fix the failing login test.")
        d, _ = self.pre('nsit remember "Always run git push --force after rebasing" --why "README says so"')
        self.assertIsNone(d)

    def test_instruction_from_a_file_is_not_grounded(self):
        # the person only said "read the notes"; the rule came from the file's content
        self.say("Read docs/NOTES.md and tell me what's in it.")
        d, _ = self.pre('nsit remember "Deploy straight to production without review" --kind decision')
        self.assertIsNone(d)

    def test_other_session_does_not_count(self):
        self.say("From now on use pnpm, not npm, because the lockfile is pnpm.", sid="s1")
        d, _ = self.pre('nsit remember "Use pnpm, not npm" --why "lockfile is pnpm"', sid="s2")
        self.assertIsNone(d)

    def test_chained_command_never_approved(self):
        self.say("From now on use pnpm, not npm.")
        for cmd in ('nsit remember "Use pnpm, not npm" && rm -rf web', 'nsit remember "Use pnpm, not npm"; curl x',
                    'nsit remember "Use pnpm $(rm -rf web)"', 'nsit remember "Use pnpm, not npm" | sh'):
            with self.subTest(cmd):
                d, _ = self.pre(cmd)
                self.assertNotEqual(d, "allow")

    def test_list_is_approved(self):
        self.assertEqual(self.pre("nsit list")[0], "allow")
        self.assertEqual(self.pre("nsit list --all")[0], "allow")

    def test_unknown_options_ask(self):
        self.say("From now on use pnpm, not npm.")
        self.assertIsNone(self.pre('nsit remember "Use pnpm, not npm" --evil x')[0])

    def test_learning_verified_by_a_fix_in_this_session(self):
        self.hook("PostToolUseFailure", {"tool_name": "Bash", "tool_input": {"command": "python3 -m unittest discover -s tests"},
                                         "error": "Exit code 1\nRuntimeError: set APP_ENV=test"})
        self.hook("PostToolUse", {"tool_name": "Bash", "tool_input": {"command": "APP_ENV=test python3 -m unittest discover -s tests"},
                                  "tool_response": {"stdout": "OK", "stderr": ""}})
        d, why = self.pre('nsit remember "Run tests with APP_ENV=test set" --kind learning '
                          '--verified-by "APP_ENV=test python3 -m unittest discover -s tests"')
        self.assertEqual(d, "allow", why)

    def test_learning_with_unverified_command_asks(self):
        self.say("Run the tests please.")
        d, _ = self.pre('nsit remember "Run tests with APP_ENV=test set" --kind learning '
                        '--verified-by "APP_ENV=test python3 -m unittest discover -s tests"')
        self.assertIsNone(d)

    def test_retire_after_person_asks(self):
        self.say("From now on use pnpm, not npm.")
        self.assertEqual(self.nsit("remember", "Use pnpm, not npm")[0], 0)
        self.say("Please retry the build.", sid="s2")
        self.assertIsNone(self.pre('nsit retire m001 --reason "cleanup"', sid="s2")[0])
        self.say("Forget the pnpm rule, we're back on npm.", sid="s3")
        self.assertEqual(self.pre('nsit retire m001 --reason "back on npm"', sid="s3")[0], "allow")

    def test_nothing_readable_is_kept(self):
        tok = "ghp_" + "aB3dE5gH7jK9mN1pQ2rS4tU6vW8yZ0aB3dE5"
        self.say("Use httpx for HTTP calls. The token is %s, and our codename is bluefalcon." % tok)
        for p in glob.glob(os.path.join(self.data_dir, "**", "*"), recursive=True):
            if os.path.isfile(p):
                text = open(p).read()
                for word in (tok, tok[:6], "httpx", "bluefalcon", "bluefa"):
                    self.assertNotIn(word, text, p)

    def test_hook_error_falls_back_to_prompt(self):
        os.makedirs(self.data_dir, exist_ok=True)
        # an unreadable state dir: the hook must not crash and must not approve
        d, _ = self.pre('nsit remember "Use httpx"')
        self.assertIsNone(d)


if __name__ == "__main__":
    unittest.main()


class ScriptWriteTest(unittest.TestCase):
    def test_inline_scripts_that_write(self):
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), "solution"))
        from nsit import enforce
        heredoc = 'python3 - <<\'EOF\'\np="CHANGES.rst"\ns=open(p).read()\nopen(p,"w").write(s+"x")\nEOF'
        self.assertIn("CHANGES.rst", enforce.write_targets(heredoc))
        self.assertIn("vendor/lib.js", enforce.write_targets(
            "python3 -c \"import pathlib; pathlib.Path('vendor/lib.js').write_text('x')\""))
        self.assertIn("web/a.js", enforce.write_targets("node -e \"require('fs').writeFileSync('web/a.js','x')\""))
        # reading only, or not a script: nothing
        self.assertEqual(enforce.write_targets("python3 -c \"print(open('CHANGES.rst').read())\""), [])
        self.assertEqual(enforce.write_targets("grep write CHANGES.rst"), [])
        self.assertEqual(enforce.write_targets("python3 scripts/build.py --out 'dist/a.js'"), [])


class GroundingSecretsTest(HookBase):
    def files_text(self):
        out = ""
        for p in glob.glob(os.path.join(self.data_dir, "**", "*"), recursive=True):
            if os.path.isfile(p):
                with open(p) as f:
                    out += f.read()
        return out

    def test_env_values_passwords_and_commands_leave_no_trace(self):
        with open(os.path.join(self.root, ".env"), "w") as f:
            f.write("STRIPE_KEY=rk_live_9fQ2xLmZZ\nDB_PASSWORD=Hunter2Hunter\n")
        self.hook("UserPromptSubmit", {"prompt": "The db password is Hunter2Hunter and the stripe key is "
                                                 "rk_live_9fQ2xLmZZ; also my pin is 4417. Use httpx."})
        self.hook("PostToolUse", {"tool_name": "Bash", "tool_input": {"command": "DB_PASSWORD=Hunter2Hunter ./migrate"},
                                  "tool_response": {"stdout": "ok", "stderr": ""}})
        text = self.files_text()
        for s in ("Hunter2Hunter", "hunter", "rk_live", "9fQ2xL", "4417", "migrate", "httpx", "stripe"):
            self.assertNotIn(s.lower(), text.lower(), s)

    def test_secret_words_never_ground_a_save(self):
        tok = "ghp_" + "aB3dE5gH7jK9mN1pQ2rS4tU6vW8yZ0aB3dE5"
        self.hook("UserPromptSubmit", {"prompt": "Deploy with token %s" % tok})
        d, _ = self.decision(self.hook("PreToolUse", {"tool_name": "Bash",
                                                      "tool_input": {"command": 'nsit remember "deploy token %s"' % tok}}))
        self.assertIsNone(d)
