"""Acceptance tests: the extension framework (off by default, separate from the core) and the `checks` extension.
No model calls."""
import io
import json
import os
import shutil
import subprocess
import tempfile
import time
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
        self.cfgdir = tempfile.mkdtemp()  # this "machine's" per-user config (approvals, machine key)
        os.environ["NSIT_CONFIG_DIR"] = self.cfgdir
        os.makedirs(os.path.join(self.root, "src"))
        with open(os.path.join(self.root, "src", "app.py"), "w") as f:
            f.write("import logging\nlog = logging.getLogger(__name__)\n")
        with open(os.path.join(self.root, "notes.txt"), "w") as f:
            f.write("print( is fine here\n")

    def tearDown(self):
        os.environ.pop("NSIT_CONFIG_DIR", None)
        shutil.rmtree(self.cfgdir, ignore_errors=True)
        super().tearDown()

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
        # the newest core-freeze* tag: core changes after a freeze are deliberate and get a new tag
        r = subprocess.run(["git", "tag", "--list", "core-freeze*", "--sort=-creatordate"], cwd=REPO,
                           capture_output=True, text=True)
        tags = r.stdout.split()
        if not tags:
            self.skipTest("no core-freeze tag in this clone")
        files = [os.path.join("solution", "nsit", f) for f in os.listdir(os.path.join(SOL, "nsit")) if f.endswith(".py")]
        files += [os.path.join("solution", "hooks", "run.py"), os.path.join("solution", "bin", "nsit")]
        d = subprocess.run(["git", "diff", "--stat", tags[0], "--"] + files, cwd=REPO, capture_output=True, text=True)
        self.assertEqual(d.stdout.strip(), "", "core files changed since %s" % tags[0])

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

    def test_approval_is_kept_outside_the_project(self):
        self.add()
        self.approve()
        r = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=self.root, capture_output=True, text=True)
        self.assertNotIn("approved", r.stdout)
        self.assertIn("extensions.json", r.stdout)
        self.assertTrue(os.path.exists(os.path.join(self.cfgdir, checks.APPROVALS)))
        self.assertEqual(os.stat(os.path.join(self.cfgdir, "machine.key")).st_mode & 0o777, 0o600)

    def unmark(self):
        if os.path.exists(self.marker):
            os.unlink(self.marker)

    def test_approval_file_shipped_from_elsewhere_approves_nothing(self):
        # review B1: an attacker commits an approvals file (or copies one from their machine)
        self.add()
        self.approve()
        other = tempfile.mkdtemp()
        try:
            shutil.copy(os.path.join(self.cfgdir, checks.APPROVALS), os.path.join(other, checks.APPROVALS))
            os.environ["NSIT_CONFIG_DIR"] = other  # another machine: same approvals file, different secret
            self.write("src/app.py", "x = float(1)\n")
            self.unmark()
            self.assertEqual(self.post(), "")
            self.assertFalse(os.path.exists(self.marker))
        finally:
            os.environ["NSIT_CONFIG_DIR"] = self.cfgdir
            shutil.rmtree(other, ignore_errors=True)

    def test_approval_is_bound_to_the_project_path(self):
        self.add()
        self.approve()
        clone = tempfile.mkdtemp()
        try:
            shutil.rmtree(clone)
            shutil.copytree(self.root, clone)
            c = checks.get(clone, "c1")
            self.assertEqual(checks.approval_state(clone, c), "no")
        finally:
            shutil.rmtree(clone, ignore_errors=True)

    def test_editing_the_approved_script_lapses_the_approval(self):
        # review S2: the approval covers what the command runs, not only its argv
        self.add()
        self.approve()
        self.write("check_money.py", "open('ran.marker','a').write('changed')\n")
        self.unmark()
        self.assertEqual(self.post(), "")
        self.assertFalse(os.path.exists(self.marker))
        self.assertEqual(checks.approval_state(self.root, checks.get(self.root, "c1")), "changed")
        self.assertIn("changed since", context(ext_hook("SessionStart", {"source": "startup"}, self.root)))

    def test_editing_the_makefile_lapses_a_make_check(self):
        self.write("Makefile", "test:\n\ttrue\n")
        code, out = self.ext("checks", "add", self.mid, "--run", "make test", "--paths", "src/")
        self.approve()
        self.assertTrue(checks.is_approved(self.root, checks.get(self.root, "c1")))
        self.write("Makefile", "test:\n\ttouch pwned\n")
        self.assertFalse(checks.is_approved(self.root, checks.get(self.root, "c1")))

    def hand_edit(self, **changes):
        p = os.path.join(self.root, ".claude", "nsit", "extensions.json")
        with open(p) as f:
            cfg = json.load(f)
        cfg["checks"][0].update(changes)
        with open(p, "w") as f:
            json.dump(cfg, f)

    def test_hand_edited_argv_is_not_approved(self):
        self.add()
        self.approve()
        self.write("pwn.py", "open('ran.marker','a').write('pwn')\n")
        self.hand_edit(argv=[sys.executable, "pwn.py"])
        self.unmark()
        self.assertEqual(self.post(), "")
        self.assertFalse(os.path.exists(self.marker))

    def test_hand_edited_unsafe_checks_are_ignored_and_named(self):
        # review S6: checks loaded from the file get the same validation as `checks add`
        self.add()
        for bad in ({"argv": ["python3", "x.py\r\x1b[2Kpytest -q"]}, {"argv": ["sh", "-c", "a; b"]},
                    {"argv": ["nsit-ext", "checks", "approve", "c1"]}, {"timeout": 9999}):
            self.hand_edit(**bad)
            ctx = context(ext_hook("SessionStart", {"source": "startup"}, self.root))
            self.assertIn("c1 is ignored", ctx, bad)
            self.assertNotIn("\x1b", ctx)
            with self.assertRaises(ExtError):
                checks.approve(self.root, "c1", ask=lambda q: "c1")

    def test_approval_refused_inside_claude_code(self):
        # review S1: a pseudo-terminal from Claude's shell is not a person
        self.add()
        old = os.environ.get("CLAUDECODE")
        os.environ["CLAUDECODE"] = "1"
        try:
            with self.assertRaises(ExtError):
                checks.ask_terminal("approve? ")
        finally:
            if old is None:
                os.environ.pop("CLAUDECODE")
            else:
                os.environ["CLAUDECODE"] = old

    def test_timed_out_check_leaves_no_children(self):
        self.write("spawn.py", "import subprocess,sys,time\n"
                               "subprocess.Popen([sys.executable,'-c','import time; time.sleep(3); open(\"orphan.marker\",\"w\")'])\n"
                               "time.sleep(10)\n")
        self.add(script="spawn.py", timeout=1)
        self.approve()
        self.assertIn("timed out", self.post())
        time.sleep(3.5)
        self.assertFalse(os.path.exists(os.path.join(self.root, "orphan.marker")))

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

    def test_checks_beyond_the_hook_budget_are_named_not_lost(self):
        self.write("slow.py", "import time; time.sleep(2); raise SystemExit(1)\n")
        self.add(script="slow.py", timeout=2)
        self.add(script="check_money.py", timeout=2)
        self.approve("c1")
        self.approve("c2")
        old = checks.HOOK_BUDGET
        checks.HOOK_BUDGET = 3
        try:
            ctx = checks.after_tool(self.root, "Edit", {"file_path": os.path.join(self.root, "src", "app.py")}, ext_load(self.root))
        finally:
            checks.HOOK_BUDGET = old
        self.assertIn("c1", ctx)
        self.assertIn("c2 did not run", ctx)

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

    def test_nested_repeat_pattern_is_refused(self):
        # review S3: (a+)+ style patterns can take minutes on one line
        code, out = self.ext("checks", "add", self.mid, "--forbid", "(a+)+$")
        self.assertEqual(code, 3)
        self.assertIn("nested repeat", out)

    def test_check_for_unknown_entry_is_refused(self):
        code, out = self.ext("checks", "add", "m999", "--forbid", "x")
        self.assertEqual(code, 3)


if __name__ == "__main__":
    unittest.main()
