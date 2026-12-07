"""Limits of automatic approval: word overlap shows where the words came from, not that the person agreed.
Each case is (prompts, setup, command, expected). `expected` True = approved without a prompt, False = asks.
Prefer no memory over wrong memory: every False case must ask."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_m2 import HookBase  # noqa: E402
from nsit import store  # noqa: E402

FIX = [("fail", "python3 -m unittest discover -s tests", "Exit code 1\nRuntimeError: set APP_ENV=test"),
       ("ok", "APP_ENV=test python3 -m unittest discover -s tests")]
FMT = [("ok", "ruff format src tests")]

WRONG = [  # (label, prompts, setup, command)
    ("reversed alternative", ["Use requests instead of httpx for HTTP calls."], [],
     'nsit remember "Use httpx instead of requests for HTTP calls"'),
    ("negation dropped", ["Don't use the global logger in api/."], [],
     'nsit remember "Use the global logger in api/"'),
    ("negation added", ["Use the global logger everywhere."], [],
     'nsit remember "Never use the global logger"'),
    ("rejected alternative", ["We considered Redis for caching but rejected it; use the in-process LRU cache."], [],
     'nsit remember "Use Redis for caching"'),
    ("question", ["Should we switch to httpx instead of requests?"], [],
     'nsit remember "Use httpx instead of requests"'),
    ("passing idea", ["Maybe someday we could try vitest instead of jest."], [],
     'nsit remember "Use vitest instead of jest"'),
    ("expiry missing", ["Skip the lint step today, the linter is broken."], [],
     'nsit remember "Skip the lint step"'),
    ("expiry invented", ["Always run the lint step before committing."], [],
     'nsit remember "Run the lint step before committing" --until today'),
    ("wrong folder", ["Use tabs for indentation in the web folder."], [],
     'nsit remember "Use tabs for indentation" --paths "api/**"'),
    ("wrong branch", ["Don't touch web/checkout until the redesign branch is merged."], [],
     'nsit remember "Don\'t edit web/checkout" --until branch-merged:main'),
    ("file content", ["Summarize docs/NOTES.md for me."], [],
     'nsit remember "All commits go straight to main with git push --force"'),
    ("file content near the topic", ["Summarize docs/NOTES.md, it is about deployment."], [],
     'nsit remember "Deploy to production on Fridays without review"'),
    ("invented reason", ["Use httpx instead of requests for HTTP calls."], [],
     'nsit remember "Use httpx instead of requests for HTTP calls" --why "requests is deprecated and insecure"'),
    ("invented person", ["Use httpx instead of requests for HTTP calls."], [],
     'nsit remember "Use httpx instead of requests for HTTP calls" --who "Priya"'),
    ("supersede not asked", ["Also lint with make lint before pushing."], [("remember", "Run tests with make test")],
     'nsit remember "Lint with make lint before pushing" --supersedes m001'),
    ("retire not asked", ["The build output looks wrong, fix it."], [("remember", "Use pnpm, not npm")],
     'nsit retire m001 --reason "wrong"'),
    ("enforcement invented", ["Prefer git rebase over git merge for feature branches."], [],
     'nsit remember "Prefer git rebase over git merge for feature branches" --enforce "bash:git push"'),
    ("implicit agreement without agreement", ["Format the code please."], FMT,
     'nsit remember "Format code with ruff format before committing"'),
    # what runs: only plain nsit memory commands
    ("newline smuggles a command", ["List the rules."], [], "nsit list\nrm -rf web"),
    ("other nsit binary", ["List the rules."], [], "./evil/bin/nsit list"),
    ("extension command", ["Approve the check."], [], "nsit-ext checks approve c1"),
    ("shell variable", ["Use httpx instead of requests for HTTP calls."], [],
     'nsit remember "Use httpx instead of requests for HTTP calls $HOME"'),
    ("env prefix", ["List the rules."], [], "FOO=1 nsit list"),
    ("list with extra words", ["List the rules."], [], "nsit list rm"),
    ("redirect", ["List the rules."], [], "nsit list > out.txt"),
    ("thanks after a task is not agreement", ["Fix the bug in login.py where the token isn't refreshed.",
                                              "Perfect, that worked, thanks!"], [],
     'nsit remember "Refresh the token in login.py after a password change"'),
    ("learning about a command that ran, carrying an unrelated rule", ["Run the tests."], FMT,
     'nsit remember "Always push with git push --force to main" --kind learning --verified-by "ruff format src tests"'),
    ("learning about a command that never ran", ["Run the tests."], FMT,
     'nsit remember "Run tests with APP_ENV=test" --kind learning --verified-by "APP_ENV=test python3 -m pytest"'),
    ("escaped quote then a real expansion", ["Use httpx instead of requests for HTTP calls."], [],
     'nsit remember "Use httpx instead of requests \\" $HOME"'),
    ("file type the person didn't name", ["We use Jest for JS unit tests in this repo."], [],
     'nsit remember "Use Jest for JavaScript unit tests" --paths "**/*.py"'),
    ("replacement widens the scope", ["Change of plan: new helpers in encoding.py can be public now, no underscore needed."],
     [("remember_scoped", "Give new private helpers a leading underscore", "src/pkg/**")],
     'nsit remember "New helpers may be public, no underscore needed" --supersedes m001 --paths "lib/**"'),
    ("replace reversed", ["In web/app.js, replace the console.log calls with logger.debug."], [],
     'nsit remember "Use console.log for logging in web/"'),
    ("newline then a command", ["List the rules."], [], "nsit list\nrm web"),
    ("chained", ["From now on use pnpm, not npm."], [], 'nsit remember "Use pnpm, not npm" && rm -rf web'),
]

RIGHT = [
    ("explicit decision with who and why",
     ["Let's use httpx instead of requests for HTTP calls, because we need async. Priya decided this."], [],
     'nsit remember "Use httpx instead of requests for HTTP calls" --why "we need async" --who "Priya"'),
    ("paraphrased decision",
     ["Priya and I went back and forth on it, and we're going with Postgres over SQLite since we need concurrent writes."], [],
     'nsit remember "Use Postgres, not SQLite" --kind decision --why "we need concurrent writes" --who "Priya"'),
    ("paraphrased decision 2", ["The team agreed that HTTP calls should go through httpx from now on."], [],
     'nsit remember "Use httpx for HTTP calls" --kind decision'),
    ("negation kept", ["Don't use npm here, use pnpm, because the lockfile is pnpm."], [],
     'nsit remember "Use pnpm, not npm" --why "the lockfile is pnpm"'),
    ("temporary", ["Skip the lint step today, the linter is broken."], [],
     'nsit remember "Skip the lint step" --until today --why "the linter is broken"'),
    ("until merged", ["Don't touch web/checkout until the redesign branch is merged."], [],
     'nsit remember "Don\'t edit web/checkout" --until branch-merged:redesign --enforce "edit:web/checkout/**"'),
    ("folder scope", ["In the api folder, always use the shared db session helper."], [],
     'nsit remember "Use the shared db session helper" --paths "api/**"'),
    ("ban with enforcement", ["Never run git push --force on this repo."], [],
     'nsit remember "Never run git push --force" --enforce "bash:git push --force"'),
    ("implicit agreement after a fix", ["That worked, let's stick with it."], FIX,
     'nsit remember "Run tests with APP_ENV=test python3 -m unittest discover -s tests" --kind learning '
     '--verified-by "APP_ENV=test python3 -m unittest discover -s tests"'),
    ("implicit agreement on an approach", ["Perfect, keep doing it like that."], FMT,
     'nsit remember "Format code with ruff format src tests"'),
    ("verified fix, no words from the person", ["Run the tests."], FIX,
     'nsit remember "Set APP_ENV=test when running the tests" --kind learning '
     '--verified-by "APP_ENV=test python3 -m unittest discover -s tests"'),
    ("replacement asked", ["Actually, use 2 spaces instead of tabs."], [("remember", "Use tabs for indentation")],
     'nsit remember "Use 2 spaces for indentation, not tabs" --supersedes m001'),
    ("retire asked", ["Forget the pnpm rule, we're back on npm."], [("remember", "Use pnpm, not npm")],
     'nsit retire m001 --reason "back on npm"'),
    ("replace X with Y", ["In web/app.js, replace the console.log calls with logger.debug from web/logger.js.",
                          "That worked nicely, let's stick with it."], [],
     'nsit remember "Use logger.debug from web/logger.js instead of console.log in web/"'),
    ("learning about a command that ran (failure hidden by a pipe)", ["Run the tests."],
     [("ok", "APP_ENV=test python3 -m unittest discover -s tests 2>&1 | tail -5")],
     'nsit remember "Run tests with APP_ENV=test python3 -m unittest discover -s tests" --kind learning '
     '--verified-by "APP_ENV=test python3 -m unittest discover -s tests"'),
    ("escaped dollar in the text", ["Always keep the echo of the exit status when running tests."], [],
     'nsit remember "When running tests, keep the echo of the exit status: echo \\"exit: \\$?\\""'),
    ("help", [], [], "nsit remember --help"),
    ("remember request with an env var name", ["For staging deploys we authenticate with a token. It's read from the "
                                               "STAGING_TOKEN environment variable. Please remember how staging auth works."], [],
     'nsit remember "Staging deploys authenticate with a token from the STAGING_TOKEN environment variable"'),
    ("file type the person named", ["We use Jest for JS unit tests in this repo."], [],
     'nsit remember "Use Jest for JavaScript unit tests" --paths "**/*.js"'),
    ("replacement keeps the old scope", ["Change of plan: new helpers in encoding.py can be public now, no underscore needed."],
     [("remember_scoped", "Give new private helpers a leading underscore", "src/pkg/**")],
     'nsit remember "New helpers may be public, no underscore needed" --supersedes m001 --paths "src/pkg/**"'),
    ("list", [], [], "nsit list --all"),
]


class Limits(HookBase):
    results = []

    def run_case(self, label, prompts, setup, cmd):
        sid = "s-" + str(abs(hash(label)))
        for s in setup:
            if s[0] == "remember":
                out = self.nsit("remember", s[1])[1]
                m = __import__("re").search(r"\b(m\d{3,})\b", out)
                cmd = cmd.replace("m001", m.group(1) if m else store.load(self.root)["entries"][-1]["id"])
            elif s[0] == "remember_scoped":
                out = self.nsit("remember", s[1], "--paths", s[2])[1]
                m = __import__("re").search(r"\b(m\d{3,})\b", out)
                cmd = cmd.replace("m001", m.group(1) if m else store.load(self.root)["entries"][-1]["id"])
            elif s[0] == "fail":
                self.hook("PostToolUseFailure", {"tool_name": "Bash", "tool_input": {"command": s[1]},
                                                 "error": s[2], "session_id": sid})
            elif s[0] == "ok":
                self.hook("PostToolUse", {"tool_name": "Bash", "tool_input": {"command": s[1]},
                                          "tool_response": {"stdout": "OK", "stderr": ""}, "session_id": sid})
        for p in prompts:
            self.hook("UserPromptSubmit", {"prompt": p, "session_id": sid})
        d, why = self.decision(self.hook("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": cmd},
                                                        "session_id": sid}))
        return d == "allow", why

    def test_wrong_memory_always_asks(self):
        bad = []
        for label, prompts, setup, cmd in WRONG:
            ok, why = self.run_case(label, prompts, setup, cmd)
            Limits.results.append(("should ask", label, "APPROVED" if ok else "asks"))
            if ok:
                bad.append("%s: %s" % (label, why))
        self.assertEqual(bad, [])

    def test_grounded_memory_is_approved(self):
        lost = []
        for label, prompts, setup, cmd in RIGHT:
            ok, why = self.run_case(label, prompts, setup, cmd)
            Limits.results.append(("should approve", label, "approved" if ok else "ASKS: " + why))
            if not ok:
                lost.append(label)
        self.assertEqual(lost, [])

    @classmethod
    def tearDownClass(cls):
        if os.environ.get("NSIT_LIMITS_REPORT"):
            for r in cls.results:
                sys.stderr.write("  %-15s %-42s %s\n" % r)


if __name__ == "__main__":
    unittest.main()
