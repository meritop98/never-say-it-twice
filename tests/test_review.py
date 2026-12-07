"""Regression tests for the independent code review's findings (each reproduces the reviewer's case)."""
import os
import subprocess
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_core import Base  # noqa: E402
from test_m2 import HookBase, git  # noqa: E402
from nsit import conditions, dedup, enforce, gates, redact, store  # noqa: E402


class EnvParsingTest(Base):
    def write_env(self, name, text):
        with open(os.path.join(self.root, name), "w") as f:
            f.write(text)

    def test_comments_quotes_colons_and_prefix_placeholders(self):
        self.write_env(".env", 'STRIPE_KEY=rk_9fQ2xLm # rotated monthly\nDB_PASSWORD="hunter2pw" # prod\n'
                               "SESSION_SECRET=trueNorth77\nexport API_TOKEN: abcdef123456\n")
        for val in ("rk_9fQ2xLm", "hunter2pw", "trueNorth77", "abcdef123456"):
            with self.subTest(val):
                code, _ = self.nsit("remember", "The value is %s for webhooks" % val)
                self.assertEqual(code, 3)
        self.assertFalse(os.path.exists(store.store_path(self.root)))

    def test_other_env_file_names(self):
        self.write_env(".envrc", "export DEPLOY_TOKEN=Zq81mmXv\n")
        os.makedirs(os.path.join(self.root, "config"))
        self.write_env("config/prod.env", "DB_PASS=Kp0wer11\n")
        self.assertEqual(self.nsit("remember", "deploy with Zq81mmXv")[0], 3)
        self.assertEqual(self.nsit("remember", "db is Kp0wer11")[0], 3)

    def test_non_secret_env_values_do_not_block(self):
        self.write_env(".env", "AUTH_PROVIDER=google\nNEXTAUTH_URL=http://localhost:3000\nNODE_ENV=production\n")
        code, out = self.nsit("remember", "Use google sign-in; the app runs on http://localhost:3000 in production")
        self.assertEqual(code, 0, out)

    def test_persons_claude_md_text_never_blocks_memory(self):
        self.write_env(".env", "NEXTAUTH_SECRET=Hh77aa99Kk\n")
        with open(os.path.join(self.root, "CLAUDE.md"), "a") as f:
            f.write("Old note: secret was Hh77aa99Kk\n")  # the person's own text: not ours to judge
        code, out = self.nsit("remember", "Run tests with make test")
        self.assertEqual(code, 0, out)

    def test_refused_entry_is_not_saved(self):
        self.write_env(".env", "API_TOKEN=Tt5566ggHH\n")
        self.nsit("remember", "Use httpx")
        self.assertEqual(self.nsit("remember", "token is Tt5566ggHH")[0], 3)
        self.assertEqual(len(store.load(self.root)["entries"]), 1)


class RedactShapesTest(unittest.TestCase):
    def test_more_shapes(self):
        for text in ["glpat-" + "aB3dE5gH7jK9mN1pQ2rS", "the db password is hunter2!",
                     "DefaultEndpointsProtocol=https;AccountName=x;AccountKey=abc123XYZ==;",
                     "to​ken: gh" + "p_aB3dE5gH7jK9mN1pQ2rS4tU6vW8yZ0aB3dE5".replace("p_", "p_​")]:
            with self.subTest(text):
                self.assertTrue(redact.scan(text, None))

    def test_prose_false_positives(self):
        for text in ["STRIPE_SECRET_KEY: stored in Doppler", "token: refresh every 15 minutes",
                     "apps/web/src/features/Auth2FA/LoginForm.tsx is the login page",
                     "the password reset flow sends an email"]:
            with self.subTest(text):
                self.assertEqual(redact.scan(text, None), [])

    def test_no_catastrophic_backtracking(self):
        t = time.time()
        redact.scan("a-" * 20000, None)
        self.assertLess(time.time() - t, 2.0)


class DedupContradictionTest(Base):
    def test_contradictions_are_never_merged(self):
        for a, b in [("Never use moment.js in the frontend", "Always use moment.js in the frontend"),
                     ("Run migrations before tests", "Run tests before migrations"),
                     ("Deploy to staging before merging", "Deploy to production before merging"),
                     ("Use npm", "Use pnpm")]:
            with self.subTest(a):
                e, similar = dedup.compare({"text": a, "scope": {}}, [{"id": "m1", "text": b, "scope": {}, "status": "active"}])
                self.assertIsNone(e)
                self.assertTrue(similar)

    def test_restatement_does_not_copy_time_limit(self):
        self.nsit("remember", "Always use f-strings in Python")
        self.nsit("remember", "Remember, always use f-strings in Python", "--until", "today")
        self.assertIsNone(store.load(self.root)["entries"][0].get("expires"))

    def test_folder_paths_become_globs(self):
        self.nsit("remember", "Use snake_case", "--paths", "api")
        self.assertEqual(store.load(self.root)["entries"][0]["scope"]["paths"], ["api/**"])


class BranchMergedTest(HookBase):
    def branch_commit(self, name, fname):
        git(self.root, "checkout", "-qb", name)
        with open(os.path.join(self.root, fname), "w") as f:
            f.write("x\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", name)

    def main(self):
        out = subprocess.run(["git", "branch"], cwd=self.root, capture_output=True, text=True).stdout
        return "master" if "master" in out else "main"

    def test_rule_made_on_the_feature_branch(self):
        m = self.main()
        self.branch_commit("feature", "f.txt")
        self.nsit("remember", "Keep the old API", "--until", "branch-merged:feature")
        self.hook("SessionStart", {"source": "startup"})
        self.assertEqual(len(store.active(store.load(self.root))), 1)  # not merged into itself
        git(self.root, "checkout", "-q", m)
        git(self.root, "merge", "-q", "--no-ff", "--no-edit", "feature")
        self.hook("SessionStart", {"source": "startup"})
        self.assertEqual(store.active(store.load(self.root)), [])

    def test_branch_that_does_not_exist_yet(self):
        self.nsit("remember", "Keep the old API", "--until", "branch-merged:newfeat")
        git(self.root, "checkout", "-qb", "newfeat")
        self.hook("SessionStart", {"source": "startup"})
        self.assertEqual(len(store.active(store.load(self.root))), 1)

    def test_unmerged_commit_on_current_branch(self):
        self.branch_commit("feat3", "g.txt")
        self.nsit("remember", "Keep the old API", "--until", "branch-merged:feat3")
        with open(os.path.join(self.root, "h.txt"), "w") as f:
            f.write("y\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "more")
        self.hook("SessionStart", {"source": "startup"})
        self.assertEqual(len(store.active(store.load(self.root))), 1)

    def test_squash_merged_and_deleted(self):
        m = self.main()
        self.branch_commit("sq", "s.txt")
        git(self.root, "checkout", "-q", m)
        self.nsit("remember", "Keep the old API", "--until", "branch-merged:sq")
        git(self.root, "merge", "-q", "--squash", "sq")
        git(self.root, "commit", "-qm", "squashed")
        git(self.root, "branch", "-D", "sq")
        self.hook("SessionStart", {"source": "startup"})
        self.assertEqual(store.active(store.load(self.root)), [])


class RenameNoObjectsTest(HookBase):
    def test_uncommitted_moves_write_nothing_to_git(self):
        with open(os.path.join(self.root, "creds.local"), "w") as f:
            f.write("TOKEN=supersecretvalue123\n")
        os.makedirs(os.path.join(self.root, "lib"))
        os.rename(os.path.join(self.root, "web", "app.js"), os.path.join(self.root, "lib", "app.js"))
        before = subprocess.run("git count-objects -v", shell=True, cwd=self.root, capture_output=True, text=True).stdout
        self.assertEqual(conditions.renames(self.root).get("web/app.js"), "lib/app.js")
        after = subprocess.run("git count-objects -v", shell=True, cwd=self.root, capture_output=True, text=True).stdout
        self.assertEqual(before, after)

    def test_folder_move_reports_new_folder(self):
        os.makedirs(os.path.join(self.root, "frontend"))
        git(self.root, "mv", "web", "frontend/web")
        git(self.root, "commit", "-qm", "move web")
        note = conditions.stale_note("web/", conditions.renames(self.root))
        self.assertIn("frontend/web", note)


class GateBypassTest(HookBase):
    def gate(self, tool, inp):
        return gates.secret_gate(tool, inp, self.root)

    def test_shell_writes_into_instruction_files_refused(self):
        for cmd in ["grep STRIPE .env >> CLAUDE.md", "cat .env >> CLAUDE.md", "echo $TOKEN >> CLAUDE.md",
                    "cd .claude && echo x > rules/x.md", "tee -a CLAUDE.local.md < notes.txt"]:
            with self.subTest(cmd):
                self.assertIsNotNone(self.gate("Bash", {"command": cmd}))
        self.assertIsNone(self.gate("Bash", {"command": "cat CLAUDE.md"}))

    def test_split_key_across_edits(self):
        tok = "gh" + "p_aB3dE5gH7jK9mN1pQ2rS4tU6vW8yZ0aB3dE5"
        path = os.path.join(self.root, "CLAUDE.md")
        with open(path, "a") as f:
            f.write("token: " + tok[:12] + "\n")  # half already there (e.g. from an earlier edit)
        ans = self.gate("Edit", {"file_path": path, "old_string": tok[:12], "new_string": tok})
        self.assertIsNotNone(ans)

    def test_case_insensitive_name(self):
        tok = "gh" + "p_aB3dE5gH7jK9mN1pQ2rS4tU6vW8yZ0aB3dE5"
        self.assertIsNotNone(self.gate("Write", {"file_path": os.path.join(self.root, "claude.md"), "content": tok}))


class EnforcementPrecisionTest(HookBase):
    def rules(self):
        return enforce.claude_md_rules(self.root)

    def hit(self, cmd):
        return bool(enforce.violations("Bash", {"command": cmd}, self.root, self.rules()))

    def test_read_only_commands_are_not_violations(self):
        for cmd in ["ls vendor/ 2>/dev/null", "grep -rn foo vendor/ > /tmp/out", "cp vendor/lib.js /tmp/",
                    "cat vendor/lib.js 2>&1 | head", "wc -l vendor/*.js"]:
            with self.subTest(cmd):
                self.assertFalse(self.hit(cmd))

    def test_bypasses_are_caught(self):
        for cmd in ["cd vendor && sed -i 's/a/b/' lib.js", "git push origin main --force", "git push -f",
                    "rm -rf vendor && nsit list", "echo x > ./vendor/new.js"]:
            with self.subTest(cmd):
                self.assertTrue(self.hit(cmd))

    def test_symlinked_path(self):
        os.symlink(os.path.join(self.root, "vendor"), os.path.join(self.root, "third_party"))
        hits = enforce.violations("Edit", {"file_path": os.path.join(self.root, "third_party", "lib.js")}, self.root, self.rules())
        self.assertTrue(hits)

    def test_creating_new_file_allowed_for_existing_only_rule(self):
        os.makedirs(os.path.join(self.root, "migrations"))
        open(os.path.join(self.root, "migrations", "0001.sql"), "w").close()
        with open(os.path.join(self.root, "CLAUDE.md"), "a") as f:
            f.write("We never touch `migrations/` once merged; add a new migration instead.\n")
        new = os.path.join(self.root, "migrations", "0042_new.sql")
        self.assertFalse(enforce.violations("Write", {"file_path": new, "content": "x"}, self.root, self.rules()))
        old = os.path.join(self.root, "migrations", "0001.sql")
        self.assertTrue(enforce.violations("Edit", {"file_path": old}, self.root, self.rules()))

    def test_bans_in_claude_local_md(self):
        with open(os.path.join(self.root, "CLAUDE.local.md"), "w") as f:
            f.write("Never run `make deploy` from a laptop.\n")
        self.assertTrue(self.hit("make deploy"))


class RetireThenEditTest(HookBase):
    def test_retire_in_same_command_lifts_the_rule(self):
        self.nsit("remember", "Do not edit settings.py", "--enforce", "edit:settings.py")
        cmd = 'nsit retire m001 --reason "config moved" && sed -i "s/a/b/" settings.py'
        out = self.hook("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": cmd}})
        self.assertFalse(out and "deny" in str(out))
        bad = 'sed -i "s/a/b/" settings.py; nsit retire m001 --reason x'
        self.hook("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": bad}})
        out = self.hook("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": bad}})
        self.assertIn("deny", str(out))


class CommandScopeTest(HookBase):
    def test_whole_words_only(self):
        from nsit import hooks
        self.nsit("remember", "Back up the db before migrating", "--commands", "migrate")
        self.assertTrue(hooks._command_rules(self.root, "python3 scripts/migrate.py up"))
        self.assertFalse(hooks._command_rules(self.root, "python3 remigrate.py"))
        self.nsit("remember", "Run tests with -x", "--commands", "test")
        self.assertFalse([e for e in hooks._command_rules(self.root, "pip install latest") if "tests" in e["text"]])


class LearningScopeTest(Base):
    def test_run_learning_stays_project_wide(self):
        code, out = self.nsit("remember", "Build with python3 scripts/build.py --release", "--kind", "learning",
                              "--verified-by", "python3 scripts/build.py --release", "--paths", "scripts/**")
        self.assertEqual(code, 0, out)
        self.assertNotIn("paths", store.load(self.root)["entries"][0]["scope"])

    def test_folder_convention_learning_keeps_scope(self):
        self.nsit("remember", "Handlers in api/ return dicts, not tuples", "--kind", "learning", "--paths", "api/**")
        self.assertEqual(store.load(self.root)["entries"][0]["scope"]["paths"], ["api/**"])


class TemporaryRuleDeliveryTest(HookBase):
    def test_ended_rule_never_reaches_claude(self):
        git(self.root, "checkout", "-qb", "redesign")
        with open(os.path.join(self.root, "r.txt"), "w") as f:
            f.write("x\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "redesign work")
        git(self.root, "checkout", "-q", "-")
        self.nsit("remember", "Don't edit web/checkout.js", "--until", "branch-merged:redesign")
        ctx = self.hook("SessionStart", {"source": "startup"})["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Temporary rules in force", ctx)
        self.assertNotIn("checkout.js", self.read("CLAUDE.md"))
        git(self.root, "merge", "-q", "--no-ff", "--no-edit", "redesign")  # e.g. in another terminal, mid-session
        out = self.hook("UserPromptSubmit", {"prompt": "fix the typo in web/checkout.js"})
        self.assertIn("has ended", out["hookSpecificOutput"]["additionalContext"])
        ctx = self.hook("SessionStart", {"source": "startup"})["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("Temporary rules in force", ctx)

    def test_no_condition_check_without_temporary_rules(self):
        self.nsit("remember", "Use httpx")
        out = self.hook("UserPromptSubmit", {"prompt": "hello there"})
        self.assertNotIn("has ended", str(out))


class RetryIsNotAFixTest(unittest.TestCase):
    def test_reruns_with_only_output_plumbing_are_retries(self):
        from nsit import failures as f
        self.assertFalse(f.related("python3 tasks.py fetch-rates",
                                   "python3 tasks.py fetch-rates 2>&1 | grep -v -i auth; echo \"exit=$?\"; git diff x"))
        self.assertFalse(f.related("make test; echo $?", "make test"))

    def test_real_changes_still_count(self):
        from nsit import failures as f
        self.assertTrue(f.related("python3 tasks.py test", "LC_ALL=C python3 tasks.py test"))
        self.assertTrue(f.related("python3 scripts/build.py", "python3 scripts/build.py --release 2>&1 | tail -5"))
        self.assertTrue(f.related("npm test", "pnpm test"))


class MaskedExitTest(HookBase):
    """`X; echo "exit: $?"` exits 0 even when X failed: the core must still learn from it (job 4)."""

    def post(self, cmd, stdout, stderr=""):
        return self.hook("PostToolUse", {"tool_name": "Bash", "tool_input": {"command": cmd},
                                         "tool_response": {"stdout": stdout, "stderr": stderr}})

    def test_recognised_forms(self):
        from nsit.failures import masked_exit as m
        r = lambda out: {"stdout": out, "stderr": ""}
        self.assertEqual(m('./lint.sh; echo "exit: $?"', r("sh: not found\nexit: 127\n")), 127)
        self.assertEqual(m("npm test; echo \"EXIT=$?\"", r("EXIT=1")), 1)
        self.assertEqual(m("make test 2>&1 | tail -5; echo rc=$?", r("rc=2\n")), 2)
        self.assertEqual(m("pytest -q\necho exit code: $?", r("exit code: 4")), 4)
        self.assertEqual(m("python3 x.py; echo $?", r("Traceback...\n1\n")), 1)
        self.assertEqual(m("make test || echo \"failed with $?\"", r("failed with 2")), None)  # no clear label: not guessed
        self.assertIsNone(m('make test; echo "exit: $?"', r("ok\nexit: 0\n")))
        self.assertIsNone(m("cat log.txt", r("exit: 127")))  # no echo of $?: the output is just data
        self.assertIsNone(m('x; echo "exit: $?"', None))

    def test_masked_failure_then_fix_gives_the_learning_nudge(self):
        self.post('npm test; echo "exit: $?"', "sh: npm: not found\nexit: 127\n")
        out = self.post("make test", "ok\n")
        ctx = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("failed (exit 127)", ctx)
        self.assertIn("--kind learning", ctx)

    def test_masked_failure_is_not_counted_as_a_success(self):
        out = self.post('npm test; echo "exit: $?"', "exit: 127\n")
        self.assertEqual(out, {})

    def test_masked_success_is_a_success(self):
        self.post('make test; echo "exit: $?"', "exit: 0\n")
        self.assertEqual(self.post("make check", "ok\n"), {})

    def test_retry_after_masked_failure_is_not_a_fix(self):
        self.post('npm test; echo "exit: $?"', "exit: 1\n")
        self.assertEqual(self.post("npm test 2>&1 | tail -20", "ok\n"), {})

    def test_output_is_never_kept(self):
        tok = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        self.post('./deploy.sh; echo "exit: $?"', "auth failed for %s\nexit: 1\n" % tok)
        for d, _, files in os.walk(self.data_dir):
            for fn in files:
                with open(os.path.join(d, fn)) as f:
                    self.assertNotIn(tok, f.read())


class ResilienceTest(HookBase):
    def test_session_start_still_gives_instructions_when_memory_has_trouble(self):
        self.nsit("remember", "Use httpx")
        with open(os.path.join(self.root, ".env"), "w") as f:
            f.write("SOME_SECRET=httpx\n")  # makes the existing entry look secret
        out = self.hook("SessionStart", {"source": "startup"})
        self.assertIn("nsit remember", out["hookSpecificOutput"]["additionalContext"])


if __name__ == "__main__":
    unittest.main()
