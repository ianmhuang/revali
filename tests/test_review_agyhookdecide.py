"""Review tests for feature/agy-hook, AC-1: what `agy_hook.decide(name, args, policy)` allows
and what it denies. Black box: one policy over a temporary workspace and a session home; the
hook only decides, it reads and writes no file here."""

import os
import tempfile
import unittest

from revali.engines import agy_hook
from tests.helpers import rmtree_force

READERS = ("read_file", "view_file", "list_dir", "grep_search", "find_by_name", "finish")
WRITERS = ("write_file", "edit_file")
MARKS = (";", "|", "&", "$(", "`", "<", ">", "\n", "\r")


class DecideCase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali review agyhook "))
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

    def decide(self, name, args, **changed):
        reason = agy_hook.decide(name, args, dict(self.policy, **changed))
        self.assertIsInstance(reason, str)
        return reason

    def run_line(self, line, **changed):
        return self.decide("run_command", {"CommandLine": line}, **changed)

    def assertAllowed(self, reason, what=None):
        self.assertEqual(reason, "", what)

    def assertDenied(self, reason, what=None):
        self.assertNotEqual(reason.strip(), "", what)


class Reads(DecideCase):
    def test_the_reading_tools_are_allowed_in_the_workspace(self):
        for tool in READERS:
            for path in (os.path.join(self.ws, "src", "calc.py"), "src/calc.py", "."):
                self.assertAllowed(self.decide(tool, {"Path": path}), (tool, path))
            self.assertAllowed(self.decide(tool, {}), tool)

    def test_a_read_only_session_still_reads(self):
        for tool in READERS:
            self.assertAllowed(self.decide(tool, {"Path": "src/calc.py"}, read_only=True), tool)

    def test_a_path_inside_a_hidden_directory_is_denied(self):
        token = os.path.join(self.home, "login", "token")
        for tool in ("read_file", "view_file", "list_dir", "grep_search", "find_by_name"):
            self.assertDenied(self.decide(tool, {"Path": token}), tool)
            self.assertDenied(self.decide(tool, {"Path": self.home}), tool)
            # the same directory, reached from the workspace
            self.assertDenied(self.decide(tool, {"Path": "../home/login/token"}), tool)
            self.assertDenied(self.decide(tool, {"Path": token}, read_only=True), tool)

    def test_every_hidden_directory_counts(self):
        other = os.path.join(self.tmp, "vault")
        hidden = [self.home, other]
        inside = os.path.join(other, "key")
        self.assertDenied(self.decide("read_file", {"Path": inside}, hidden=hidden))
        self.assertDenied(self.decide("read_file", {"Path": "../home/x"}, hidden=hidden))
        # not hidden under the policy that does not name it
        self.assertAllowed(self.decide("read_file", {"Path": inside}))


class Commands(DecideCase):
    def test_an_allowed_prefix_alone_or_followed_by_a_space(self):
        for line in (
            "git diff",
            "git log",
            "git show",
            "git diff main...HEAD",
            "git diff --stat",
            "git log -5 --oneline",
            "git log -1 x",
            "git show HEAD~1 --stat",
        ):
            self.assertAllowed(self.run_line(line), line)

    def test_the_prefixes_come_from_the_policy(self):
        allow = ["hg status"]
        self.assertAllowed(self.run_line("hg status", shell_allow=allow))
        self.assertAllowed(self.run_line("hg status -v", shell_allow=allow))
        self.assertDenied(self.run_line("git diff", shell_allow=allow))
        self.assertDenied(self.run_line("hg statusx", shell_allow=allow))

    def test_a_line_that_is_not_an_allowed_prefix(self):
        for line in (
            "",
            "ls",
            "git",
            "git push",
            "git status",
            "rm -rf tests",
            "git diffx",
            "git difftool",
            "git logs",
            "git show-ref",
            "xgit diff",
        ):
            self.assertDenied(self.run_line(line), line)

    def test_each_banned_mark_on_its_own(self):
        # "git log -1 x" is allowed (above): the mark is what makes these lines denied
        for mark in MARKS:
            for line in ("git log -1 " + mark + " x", "git log -1" + mark + "x"):
                self.assertDenied(self.run_line(line), repr(line))

    def test_the_options_that_write_a_file(self):
        for line in (
            "git diff --output=x.patch",
            "git diff --output x.patch",
            "git log -1 --output=x.txt",
            "git show HEAD --output x.txt",
            "git log --output-directory out",
            "git show --output-directory=out HEAD",
        ):
            self.assertDenied(self.run_line(line), line)

    def test_no_command_in_a_read_only_session(self):
        for line in ("git diff", "git log -1", "git show HEAD"):
            self.assertDenied(self.run_line(line, read_only=True), line)


class Writes(DecideCase):
    def test_inside_a_writable_directory(self):
        for tool in WRITERS:
            for path in (
                os.path.join(self.ws, "tests", "test_review_x.py"),
                "tests/test_review_x.py",
                "tests/sub/test_review_x.py",
                "tests/sub/../test_review_x.py",
                "src/../tests/test_review_x.py",
            ):
                self.assertAllowed(self.decide(tool, {"Path": path}), (tool, path))

    def test_outside_the_writable_directories(self):
        for tool in WRITERS:
            for path in (
                os.path.join(self.ws, "src", "calc.py"),
                os.path.join(self.ws, "tests", "..", "setup.py"),
                "setup.py",
                "tests/../setup.py",
                "tests/../../elsewhere.py",
                "src/tests/t.py",
                os.path.join(self.tmp, "elsewhere.py"),
                os.path.join(self.ws, "tests_extra", "t.py"),
                os.path.join(self.home, "t.py"),
            ):
                self.assertDenied(self.decide(tool, {"Path": path}), (tool, path))

    def test_every_writable_directory_counts(self):
        dirs = [os.path.join(self.ws, "tests"), os.path.join(self.ws, "spec")]
        self.assertAllowed(self.decide("write_file", {"Path": "spec/t.py"}, may_write=dirs))
        self.assertAllowed(self.decide("write_file", {"Path": "tests/t.py"}, may_write=dirs))
        self.assertDenied(self.decide("write_file", {"Path": "src/t.py"}, may_write=dirs))
        self.assertDenied(self.decide("write_file", {"Path": "spec/t.py"}))

    def test_a_hidden_directory_inside_a_writable_one(self):
        hidden = [self.home, os.path.join(self.ws, "tests", "private")]
        for tool in WRITERS:
            reason = self.decide(tool, {"Path": "tests/private/t.py"}, hidden=hidden)
            self.assertDenied(reason, tool)
            reason = self.decide(tool, {"Path": "tests/sub/../private/t.py"}, hidden=hidden)
            self.assertDenied(reason, tool)
            self.assertAllowed(self.decide(tool, {"Path": "tests/t.py"}, hidden=hidden), tool)

    def test_a_writable_directory_inside_a_hidden_one(self):
        inside = os.path.join(self.home, "out")
        reason = self.decide(
            "write_file", {"Path": os.path.join(inside, "t.py")}, may_write=[inside]
        )
        self.assertDenied(reason)

    def test_a_call_without_a_path(self):
        for tool in WRITERS:
            self.assertDenied(self.decide(tool, {}), tool)
            self.assertDenied(self.decide(tool, {"Path": ""}), tool)

    def test_no_write_in_a_read_only_session(self):
        for tool in WRITERS:
            for path in (os.path.join(self.ws, "tests", "t.py"), "tests/t.py"):
                reason = self.decide(tool, {"Path": path}, read_only=True)
                self.assertDenied(reason, (tool, path))


class OtherTools(DecideCase):
    def test_any_other_tool_is_denied_by_name(self):
        for tool in ("search_web", "invoke_subagent", "read_url_content", "generate_image"):
            for read_only in (False, True):
                reason = self.decide(tool, {"query": "x"}, read_only=read_only)
                self.assertDenied(reason, tool)
                self.assertIn(tool, reason)


if __name__ == "__main__":
    unittest.main()
