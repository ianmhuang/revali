"""feature/agy-hook (M3.28.3c): the PreToolUse hook of agy sessions, on its own.

No engine calls the hook yet; these tests drive `decide()` directly and run the script the
way agy will start it. They use no engine code, so the agy engine's removability check
deletes this file together with the engine (AC-4)."""

import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest

from revali.engines import agy_hook
from tests.helpers import rmtree_force

HOOK = os.path.abspath(agy_hook.__file__)


class HookCase(unittest.TestCase):
    def setUp(self):
        # a space in the path, as under a Windows user directory
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali hook "))
        self.addCleanup(rmtree_force, self.tmp)
        self.ws = os.path.join(self.tmp, "repo")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(os.path.join(self.ws, "tests"))
        os.makedirs(self.home)
        self.policy = {
            "workspace": self.ws,
            "shell_allow": ["git diff", "git log", "git show"],
            "may_write": [os.path.join(self.ws, "tests")],
            "read_only": False,
            "hidden": [self.home],
            "denials": os.path.join(self.home, "denials.jsonl"),
        }


# ---- AC-1: the decisions ----------------------------------------------------------------


class Decide(HookCase):
    def decide(self, name, args, **policy):
        return agy_hook.decide(name, args, dict(self.policy, **policy))

    def test_file_reading_tools_are_allowed(self):
        for tool in agy_hook.READ_TOOLS:
            self.assertEqual(self.decide(tool, {"Path": os.path.join(self.ws, "a.py")}), "", tool)
            self.assertEqual(self.decide(tool, {"Path": "src/a.py"}), "", tool)
        self.assertEqual(self.decide("list_dir", {}), "")
        self.assertEqual(self.decide("finish", {}), "")

    def test_the_session_home_cannot_be_read(self):
        token = os.path.join(self.home, ".gemini", "antigravity-cli", "antigravity-oauth-token")
        for tool in ("read_file", "view_file", "list_dir", "grep_search", "find_by_name"):
            self.assertIn("outside", self.decide(tool, {"Path": token}), tool)
        self.assertIn("outside", self.decide("list_dir", {"Path": self.home}))
        # reached through the workspace with ..
        self.assertIn("outside", self.decide("read_file", {"Path": "../home/policy.json"}))
        # another spelling of the path argument is still checked
        self.assertIn("outside", self.decide("read_file", {"AbsolutePath": token}))
        self.assertIn("outside", self.decide("read_file", {"SearchPath": token}))

    def test_allowed_commands(self):
        for line in (
            "git diff",
            "git diff main...HEAD",
            "git log -3 --oneline",
            "git show HEAD",
            "  git show HEAD  ",
        ):
            self.assertEqual(self.decide("run_command", {"CommandLine": line}), "", line)
        self.assertEqual(self.decide("run_command", {"command": "git log"}), "")

    def test_refused_commands(self):
        for line in (
            "",
            "ls",
            "git",
            "git diffx",
            "git push",
            "git diff HEAD; rm -rf x",
            "git log | head",
            "git log && ls",
            "git show & ls",
            "git diff $(ls)",
            "git diff `ls`",
            "git diff > out.txt",
            "git diff < in",
            "git diff HEAD\nls",
            "git diff HEAD\rls",
            "git diff --output=x.patch",
            "git log --output x.patch",
            "git show --output-directory=d HEAD",
        ):
            self.assertNotEqual(self.decide("run_command", {"CommandLine": line}), "", line)
        self.assertNotEqual(self.decide("run_command", {}), "")
        self.assertNotEqual(self.decide("run_command", {"CommandLine": ["git", "diff"]}), "")

    def test_the_reason_names_what_may_run(self):
        reason = self.decide("run_command", {"CommandLine": "ls"})
        self.assertIn("git diff, git log, git show", reason)

    def test_no_command_without_an_allow_list(self):
        reason = self.decide("run_command", {"CommandLine": "git diff"}, shell_allow=[])
        self.assertIn("no command may run", reason)

    def test_writes_only_under_the_writable_directory(self):
        inside = os.path.join(self.ws, "tests", "test_review_x.py")
        self.assertEqual(self.decide("write_file", {"Path": inside}), "")
        self.assertEqual(self.decide("edit_file", {"Path": "tests/test_review_x.py"}), "")
        self.assertEqual(self.decide("write_file", {"Path": "tests/sub/../t.py"}), "")
        for path in (
            os.path.join(self.ws, "src", "calc.py"),
            os.path.join(self.ws, "tests", "..", "src", "calc.py"),
            "tests/../setup.py",
            "setup.py",
            os.path.join(self.tmp, "elsewhere.py"),
            os.path.join(self.home, "x.py"),
            os.path.join(self.ws, "tests_extra", "t.py"),  # a sibling sharing the prefix
        ):
            for tool in agy_hook.WRITE_TOOLS:
                self.assertNotEqual(self.decide(tool, {"Path": path}), "", (tool, path))
        self.assertIn("tests", self.decide("write_file", {"Path": "setup.py"}))

    def test_a_write_without_a_path(self):
        for args in ({}, {"Path": ""}, {"Path": "  "}, None, "tests/t.py"):
            self.assertIn("without a path", self.decide("write_file", args), args)

    def test_a_hidden_directory_inside_a_writable_one(self):
        hidden = os.path.join(self.ws, "tests", "secret")
        reason = self.decide("write_file", {"Path": "tests/secret/x.py"}, hidden=[hidden])
        self.assertNotEqual(reason, "")

    def test_read_only_session(self):
        inside = os.path.join(self.ws, "tests", "t.py")
        for tool in agy_hook.WRITE_TOOLS:
            self.assertIn("may not write", self.decide(tool, {"Path": inside}, read_only=True))
        reason = self.decide("run_command", {"CommandLine": "git diff"}, read_only=True)
        self.assertIn("no command may run", reason)
        self.assertEqual(self.decide("read_file", {"Path": "a.py"}, read_only=True), "")

    def test_any_other_tool_is_refused(self):
        for tool in ("search_web", "invoke_subagent", "read_url", "generate_image", "", "x"):
            reason = self.decide(tool, {"query": "x"})
            self.assertIn("not available", reason, tool)
            self.assertIn("tool %s " % tool, reason)


# ---- AC-2 and AC-3: the script as agy starts it -----------------------------------------


class Script(HookCase):
    def write_policy(self, policy=None):
        path = os.path.join(self.home, "policy.json")
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(self.policy if policy is None else policy, fh)
        return path

    def run_hook(self, stdin, policy_path):
        """`python -I` from outside the repository: the script must answer with nothing but
        the standard library (AC-3)."""
        if not isinstance(stdin, str):
            stdin = json.dumps(stdin)
        res = subprocess.run(
            [sys.executable, "-I", HOOK, policy_path],
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=self.tmp,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stderr, "")
        return json.loads(res.stdout)

    def denials(self):
        if not os.path.exists(self.policy["denials"]):
            return []
        with open(self.policy["denials"], encoding="utf-8", newline="") as fh:
            return [json.loads(line) for line in fh]

    def test_an_allowed_call(self):
        path = self.write_policy()
        call = {"toolCall": {"name": "read_file", "args": {"Path": "a.py"}}}
        self.assertEqual(self.run_hook(call, path), {"decision": "allow"})
        self.assertEqual(self.denials(), [])

    def test_denials_are_answered_and_recorded(self):
        path = self.write_policy()
        denied = self.run_hook(
            {"toolCall": {"name": "search_web", "parameters": {"query": "q"}}}, path
        )
        self.assertEqual(denied["decision"], "deny")
        self.assertIn("search_web", denied["reason"])
        command = {"toolCall": {"name": "run_command", "args": {"CommandLine": "git push"}}}
        self.assertEqual(self.run_hook(command, path)["decision"], "deny")
        allowed = {"toolCall": {"name": "run_command", "args": {"CommandLine": "git diff"}}}
        self.assertEqual(self.run_hook(allowed, path), {"decision": "allow"})
        rows = self.denials()
        self.assertEqual([r["tool"] for r in rows], ["search_web", "run_command"])
        self.assertEqual(rows[0]["reason"], denied["reason"])

    def test_parameters_are_read_like_args(self):
        path = self.write_policy()
        call = {"toolCall": {"name": "write_file", "parameters": {"Path": "tests/t.py"}}}
        self.assertEqual(self.run_hook(call, path), {"decision": "allow"})
        call = {"toolCall": {"name": "write_file", "parameters": {"Path": "setup.py"}}}
        self.assertEqual(self.run_hook(call, path)["decision"], "deny")

    def test_no_policy_denies_everything(self):
        call = {"toolCall": {"name": "read_file", "args": {"Path": "a.py"}}}
        missing = os.path.join(self.tmp, "none.json")
        self.assertEqual(self.run_hook(call, missing)["decision"], "deny")
        broken = os.path.join(self.tmp, "broken.json")
        with open(broken, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("{not json")
        self.assertEqual(self.run_hook(call, broken)["decision"], "deny")
        empty = self.write_policy({})
        self.assertEqual(self.run_hook(call, empty)["decision"], "deny")

    def test_no_policy_argument_denies(self):
        res = subprocess.run(
            [sys.executable, "-I", HOOK],
            input=json.dumps({"toolCall": {"name": "list_dir", "args": {}}}),
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=self.tmp,
        )
        self.assertEqual(json.loads(res.stdout)["decision"], "deny")

    def test_a_call_that_is_not_json_is_denied(self):
        path = self.write_policy()
        for stdin in ("", "not json", "[1, 2]", '{"toolCall": "read_file"}', "{}"):
            out = self.run_hook(stdin, path)
            self.assertEqual(out["decision"], "deny", stdin)
        self.assertEqual(len(self.denials()), 5)


class StandardLibraryOnly(unittest.TestCase):
    """AC-3: what the script imports, read from its source."""

    def test_imports(self):
        with open(HOOK, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, "a relative import")
                names.add(node.module.split(".")[0])
        self.assertTrue(names)
        self.assertNotIn("revali", names)
        self.assertEqual(names - sys.stdlib_module_names, set())


if __name__ == "__main__":
    unittest.main()
