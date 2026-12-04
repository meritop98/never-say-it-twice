"""Acceptance tests: the extension framework (off by default, separate from the core) and the `checks` extension.
No model calls."""
import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_core import SOL, Base  # noqa: E402
from nsit import store  # noqa: E402
from nsit.ext import ExtError, checks  # noqa: E402
from nsit.ext import cli as ext_cli  # noqa: E402
from nsit.ext import load as ext_load  # noqa: E402

EXT_HOOK = os.path.join(SOL, "hooks", "ext.py")
REPO = os.path.dirname(HERE)


def ext_hook(event, payload, root):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=root)
    r = subprocess.run([sys.executable, EXT_HOOK, event], input=json.dumps(payload), capture_output=True, text=True,
                       env=env, cwd=root)
    return r.stdout


def context(out):
    return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out.strip() else ""


class ExtBase(Base):
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.root, "src"))
        with open(os.path.join(self.root, "src", "app.py"), "w") as f:
            f.write("import logging\nlog = logging.getLogger(__name__)\n")
        with open(os.path.join(self.root, "notes.txt"), "w") as f:
            f.write("print( is fine here\n")

    def ext(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = ext_cli.main(list(args))
        return code, buf.getvalue()

    def rule(self, text, *extra):
        code, out = self.nsit("remember", text, *extra)
        self.assertEqual(code, 0, out)
        return out.split("[", 1)[1].split("]", 1)[0]

    def write(self, rel, text):
        with open(os.path.join(self.root, rel), "w") as f:
            f.write(text)

    def tree(self):
        out = {}
        for d, dirs, files in os.walk(self.root):
            dirs[:] = [x for x in dirs if x != ".git"]
            for fn in files:
                p = os.path.join(d, fn)
                with open(p, "rb") as f:
                    out[os.path.relpath(p, self.root)] = f.read()
        return out


class OffByDefault(ExtBase):
    def test_no_config_means_no_output_and_no_files(self):
        before = self.tree()
        for ev, payload in [("SessionStart", {"source": "startup", "session_id": "s1"}),
                            ("UserPromptSubmit", {"prompt": "hi"}),
                            ("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "ls"}}),
                            ("PostToolUse", {"tool_name": "Write", "tool_input": {"file_path": os.path.join(self.root, "src", "app.py")}})]:
            self.assertEqual(ext_hook(ev, payload, self.root), "")
        self.assertEqual(self.tree(), before)

    def test_config_with_nothing_enabled_is_silent(self):
        self.assertEqual(self.ext("enable", "checks")[0], 0)
        self.assertEqual(self.ext("disable", "checks")[0], 0)
        self.assertEqual(ext_load(self.root)["enabled"], [])
        self.assertEqual(ext_hook("SessionStart", {"source": "startup"}, self.root), "")

    def test_commands_refused_while_off(self):
        mid = self.rule("Never use print in src; use the logger", "--paths", "src/")
        code, out = self.ext("checks", "add", mid, "--forbid", r"\bprint\(")
        self.assertEqual(code, 3)
        self.assertIn("nsit-ext enable checks", out)

    def test_core_never_imports_extensions(self):
        core = os.path.join(SOL, "nsit")
        for fn in os.listdir(core):
            if fn.endswith(".py"):
                with open(os.path.join(core, fn)) as f:
                    src = f.read()
                self.assertNotIn("nsit.ext", src, fn)
                self.assertNotIn("from .ext", src, fn)
                self.assertNotIn("from . import ext", src, fn)

    def test_core_code_unchanged_since_freeze(self):
        r = subprocess.run(["git", "rev-parse", "-q", "--verify", "core-freeze"], cwd=REPO, capture_output=True)
        if r.returncode != 0:
            self.skipTest("no core-freeze tag in this clone")
        files = [os.path.join("solution", "nsit", f) for f in os.listdir(os.path.join(SOL, "nsit")) if f.endswith(".py")]
        files += [os.path.join("solution", "hooks", "run.py"), os.path.join("solution", "bin", "nsit")]
        d = subprocess.run(["git", "diff", "--stat", "core-freeze", "--"] + files, cwd=REPO, capture_output=True, text=True)
        self.assertEqual(d.stdout.strip(), "", "core files changed since core-freeze")

    def test_core_hook_entries_unchanged(self):
        with open(os.path.join(SOL, "hooks", "hooks.json")) as f:
            h = json.load(f)["hooks"]
        core = [hk["command"] for ev in h.values() for m in ev for hk in m["hooks"] if "/hooks/run.py" in hk["command"]]
        self.assertEqual(len(core), 5)
        for ev in h.values():
            for m in ev:
                for hk in m["hooks"]:
                    self.assertTrue("/hooks/run.py" in hk["command"] or "/hooks/ext.py" in hk["command"])


class ChecksForbid(ExtBase):
    def setUp(self):
        super().setUp()
        self.ext("enable", "checks")
        self.mid = self.rule("Never use print in src; use the logger", "--paths", "src/", "--why", "logs go to the collector")
        code, out = self.ext("checks", "add", self.mid, "--forbid", r"\bprint\(", "--paths", "src/")
        self.assertEqual(code, 0, out)

    def post(self, tool, inp):
        return context(ext_hook("PostToolUse", {"tool_name": tool, "tool_input": inp}, self.root))

    def test_breaking_edit_is_reported_with_rule_and_line(self):
        self.write("src/app.py", "import logging\nprint('debug')\n")
        ctx = self.post("Edit", {"file_path": os.path.join(self.root, "src", "app.py")})
        self.assertIn("[%s]" % self.mid, ctx)
        self.assertIn("src/app.py:2", ctx)
        self.assertIn("Fix it", ctx)

    def test_clean_edit_is_silent(self):
        self.write("src/app.py", "import logging\nlog.info('x')\n")
        self.assertEqual(self.post("Edit", {"file_path": os.path.join(self.root, "src", "app.py")}), "")

    def test_file_outside_paths_is_not_checked(self):
        self.write("notes.txt", "print('x')\n")
        self.assertEqual(self.post("Write", {"file_path": os.path.join(self.root, "notes.txt")}), "")

    def test_shell_write_is_checked(self):
        self.write("src/app.py", "print('x')\n")
        ctx = self.post("Bash", {"command": "sed -i 's/a/b/' src/app.py"})
        self.assertIn("src/app.py:1", ctx)

    def test_retired_rule_stops_its_check(self):
        self.write("src/app.py", "print('x')\n")
        self.nsit("retire", self.mid, "--reason", "we print now")
        self.assertEqual(self.post("Edit", {"file_path": os.path.join(self.root, "src", "app.py")}), "")

    def test_cli_run_reports_failure_with_exit_1(self):
        self.write("src/app.py", "print('x')\n")
        code, out = self.ext("checks", "run")
        self.assertEqual(code, 1)
        self.assertIn("FAIL c1", out)
        self.write("src/app.py", "log.info('x')\n")
        self.assertEqual(self.ext("checks", "run")[0], 0)

    def test_matched_secret_line_is_hidden(self):
        tok = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        self.write("src/app.py", "print('%s')\n" % tok)
        ctx = self.post("Edit", {"file_path": os.path.join(self.root, "src", "app.py")})
        self.assertIn("src/app.py:1", ctx)
        self.assertNotIn(tok, ctx)

    def test_adding_same_check_twice_keeps_one(self):
        self.ext("checks", "add", self.mid, "--forbid", r"\bprint\(", "--paths", "src/")
        self.assertEqual(len(ext_load(self.root)["checks"]), 1)

    def test_hook_never_denies(self):
        self.write("src/app.py", "print('x')\n")
        for ev, tool in (("PreToolUse", "Edit"), ("PostToolUse", "Edit")):
            out = ext_hook(ev, {"tool_name": tool, "tool_input": {"file_path": os.path.join(self.root, "src", "app.py")}}, self.root)
            self.assertNotIn("permissionDecision", out)

    def test_session_start_lists_checks(self):
        ctx = context(ext_hook("SessionStart", {"source": "startup"}, self.root))
        self.assertIn("c1 backs [%s]" % self.mid, ctx)


class ChecksRun(ExtBase):
    def setUp(self):
        super().setUp()
        self.ext("enable", "checks")
        self.mid = self.rule("Keep the money tests passing", "--paths", "src/")
        self.marker = os.path.join(self.root, "ran.marker")
        self.write("check_money.py", "import sys\nopen('ran.marker','a').write('x')\n"
                                     "src=open('src/app.py').read()\nprint('money check output')\n"
                                     "sys.exit(1 if 'float' in src else 0)\n")

    def add(self, script="check_money.py", **kw):
        args = ["checks", "add", self.mid, "--run", "%s %s" % (sys.executable, script), "--paths", "src/"]
        for k, v in kw.items():
            args += ["--" + k, str(v)]
        code, out = self.ext(*args)
        self.assertEqual(code, 0, out)
        return out

    def post(self):
        return context(ext_hook("PostToolUse", {"tool_name": "Edit", "tool_input": {"file_path": os.path.join(self.root, "src", "app.py")}}, self.root))

    def approve(self, cid="c1"):
        return checks.approve(self.root, cid, ask=lambda q: cid)

    def test_unapproved_command_never_runs(self):
        out = self.add()
        self.assertIn("approves it in their own terminal", out)
        self.write("src/app.py", "x = float(1)\n")
        self.assertEqual(self.post(), "")
        self.assertEqual(self.ext("checks", "run")[0], 0)
        self.assertFalse(os.path.exists(self.marker))
        self.assertIn("not approved", context(ext_hook("SessionStart", {"source": "startup"}, self.root)))

    def test_approval_needs_a_terminal(self):
        self.add()
        with self.assertRaises(ExtError):
            checks.approve(self.root, "c1", ask=checks.ask_terminal)  # stdin is not a tty under unittest
        code, out = subprocess.run([sys.executable, os.path.join(SOL, "bin", "nsit-ext"), "checks", "approve", "c1"],
                                   cwd=self.root, capture_output=True, text=True, stdin=subprocess.DEVNULL).returncode, ""
        self.assertEqual(code, 3)
        self.assertFalse(checks.is_approved(self.root, checks.get(self.root, "c1")))

    def test_wrong_answer_does_not_approve(self):
        self.add()
        _, msg = checks.approve(self.root, "c1", ask=lambda q: "yes")
        self.assertEqual(msg, "not approved")

    def test_approved_failing_check_is_reported(self):
        self.add()
        self.approve()
        self.write("src/app.py", "x = float(1)\n")
        ctx = self.post()
        self.assertIn("[%s]" % self.mid, ctx)
        self.assertIn("exit 1", ctx)
        self.assertIn("money check output", ctx)
        self.write("src/app.py", "from decimal import Decimal\n")
        self.assertEqual(self.post(), "")

    def test_changed_command_needs_new_approval(self):
        self.add()
        self.approve()
        self.write("other_check.py", "open('ran.marker','a').write('y')\n")
        self.add(script="other_check.py")
        c2 = checks.get(self.root, "c2")
        self.assertFalse(checks.is_approved(self.root, c2))
        self.assertTrue(checks.is_approved(self.root, checks.get(self.root, "c1")))

    def test_approval_is_local_and_untracked(self):
        self.add()
        self.approve()
        r = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=self.root, capture_output=True, text=True)
        self.assertNotIn(".state", r.stdout)
        self.assertIn("extensions.json", r.stdout)

    def test_clone_brings_check_but_not_approval(self):
        self.add()
        self.approve()
        os.unlink(os.path.join(self.root, ".claude", "nsit", ".state", checks.APPROVALS))
        self.write("src/app.py", "x = float(1)\n")
        if os.path.exists(self.marker):
            os.unlink(self.marker)
        self.assertEqual(self.post(), "")
        self.assertFalse(os.path.exists(self.marker))

    def test_output_secret_is_hidden(self):
        with open(os.path.join(self.root, ".env"), "w") as f:
            f.write("STRIPE_SECRET=sk_live_nsitTEST1234567890abcdef\n")
        self.write("leak.py", "print('key sk_live_nsitTEST1234567890abcdef'); raise SystemExit(2)\n")
        self.add(script="leak.py")
        self.approve()
        ctx = self.post()
        self.assertIn("exit 2", ctx)
        self.assertNotIn("nsitTEST1234567890", ctx)

    def test_timeout(self):
        self.write("slow.py", "import time; time.sleep(5)\n")
        self.add(script="slow.py", timeout=1)
        self.approve()
        self.assertIn("timed out", self.post())

    def test_shell_syntax_is_refused(self):
        for bad in ("pytest; rm -rf /", "make test | tee log", "echo $(whoami)", "a && b"):
            code, out = self.ext("checks", "add", self.mid, "--run", bad)
            self.assertEqual(code, 3, bad)
        self.assertEqual(ext_load(self.root)["checks"], [])

    def test_secret_in_command_is_refused_and_nothing_saved(self):
        tok = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        code, out = self.ext("checks", "add", self.mid, "--run", "curl -H token:%s https://x.invalid" % tok)
        self.assertEqual(code, 3)
        p = os.path.join(self.root, ".claude", "nsit", "extensions.json")
        if os.path.exists(p):
            with open(p) as f:
                self.assertNotIn(tok, f.read())

    def test_trust_flag_runs_unapproved_in_ci(self):
        self.add()
        self.write("src/app.py", "x = float(1)\n")
        code, out = self.ext("checks", "run", "--trust")
        self.assertEqual(code, 1)
        self.assertTrue(os.path.exists(self.marker))

    def test_check_for_unknown_entry_is_refused(self):
        code, out = self.ext("checks", "add", "m999", "--forbid", "x")
        self.assertEqual(code, 3)


if __name__ == "__main__":
    unittest.main()
