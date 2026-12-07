"""Review tests for feature/agy-hook, AC-1: what `agy_hook.decide(name, args, policy)` allows
and what it denies. Black box: one policy over a temporary workspace and a session home; the
hook only decides, it reads and writes no file here."""

import os
import sys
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
        # inside the workspace, which is all a session may read (feature/agy-read-limits AC-2)
        other = os.path.join(self.ws, "vault")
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


class CommandPaths(DecideCase):
    """Round 1 (F1): a command may not print what the file tools may not read. git diff
    compares two files when one is outside the work tree, so the paths a line names count."""

    def test_a_path_outside_the_repository(self):
        token = os.path.join(self.home, "login", "token")
        for line in (
            "git diff --no-index a.py b.py",
            "git diff a.py ../home/login/token",
            "git diff ../home/policy.json a.py",
            "git diff a.py %s" % token,
            "git log -- ../home",
            "git log -- ..",
            "git diff /etc/passwd a.py",
            "git diff ~/x a.py",
            "git diff $HOME/x a.py",
            "git show --relative=../home HEAD",
            'git diff "../home/login/token" a.py',
            "git diff '../home/login/token' a.py",
        ):
            self.assertDenied(self.run_line(line), line)

    def test_a_hidden_directory_inside_the_repository(self):
        hidden = [self.home, os.path.join(self.ws, "private")]
        self.assertDenied(self.run_line("git log -- private/x", hidden=hidden))
        self.assertDenied(self.run_line("git diff -- tests/../private", hidden=hidden))
        self.assertAllowed(self.run_line("git log -- public/x", hidden=hidden))
        # hidden only under the policy that names it
        self.assertAllowed(self.run_line("git log -- private/x"))

    def test_paths_and_revisions_inside_the_repository_still_run(self):
        for line in (
            "git diff -- tests/test_x.py",
            "git diff main...HEAD -- src",
            "git show HEAD~1:src/calc.py",
            "git log -3 --oneline -- .",
            "git show HEAD --stat -- tests/../src/calc.py",
        ):
            self.assertAllowed(self.run_line(line), line)


class PathArguments(DecideCase):
    """Round 1 (F2 to F4): every argument that names a location is checked, and a path the
    hook cannot resolve is a denial with a reason, not an exception."""

    def test_a_second_location_cannot_ride_on_a_harmless_path(self):
        token = os.path.join(self.home, "login", "token")
        for args in (
            {"Path": "a.py", "AbsolutePath": token},
            {"AbsolutePath": token, "Path": "a.py"},
            {"Path": "a.py", "SearchDirectory": self.home},
        ):
            self.assertDenied(self.decide("read_file", args), args)
        for args in (
            {"Path": "tests/t.py", "TargetFile": "setup.py"},
            {"TargetFile": "tests/t.py", "Path": "setup.py"},
        ):
            for tool in WRITERS:
                self.assertDenied(self.decide(tool, args), (tool, args))

    def test_the_content_of_a_write_is_not_a_path(self):
        args = {"Path": "tests/t.py", "CodeContent": "open('../home/login/token')\n"}
        for tool in WRITERS:
            self.assertAllowed(self.decide(tool, args), tool)

    def test_a_nul_in_a_path_is_a_denial(self):
        path = "tests/t" + chr(0) + ".py"
        for tool in ("read_file", "list_dir") + WRITERS:
            self.assertDenied(self.decide(tool, {"Path": path}), tool)

    @unittest.skipUnless(sys.platform == "darwin", "macOS ignores case in file names")
    def test_case_is_ignored_on_macos(self):
        token = os.path.join(self.tmp, "HOME", "login", "token")
        self.assertDenied(self.decide("read_file", {"Path": token}))
        self.assertDenied(self.run_line("git log -- ../HOME"))


class RoundTwo(DecideCase):
    """Round 2 (F7 and the follow-ups): a command runs where its words are checked, and a
    location the hook cannot check as one path is a denial, not an allow."""

    def test_a_command_in_another_working_directory(self):
        # both words are inside the workspace when read from it, and files of the session
        # home when the command runs there
        line = "git diff token policy.json"
        self.assertAllowed(self.run_line(line))
        for key in ("Cwd", "WorkingDirectory"):
            for cwd in (self.home, "../home", "..", "tests", self.tmp):
                reason = self.decide("run_command", {"CommandLine": line, key: cwd})
                self.assertDenied(reason, (key, cwd))

    def test_a_command_in_the_workspace_itself(self):
        for cwd in (self.ws, ".", "tests/.."):
            args = {"CommandLine": "git log -3", "Cwd": cwd}
            self.assertAllowed(self.decide("run_command", args), cwd)

    def test_a_list_of_paths_cannot_carry_a_hidden_one(self):
        token = os.path.join(self.home, "login", "token")
        for tool, args in (
            ("read_file", {"Paths": [token]}),
            ("grep_search", {"Path": ".", "SearchPaths": ["src", token]}),
            ("list_dir", {"Path": {"name": self.home}}),
            ("write_file", {"Path": "tests/t.py", "TargetFile": ["setup.py"]}),
            ("run_command", {"CommandLine": "git diff", "Cwd": [self.home]}),
        ):
            self.assertDenied(self.decide(tool, args), (tool, args))

    def test_a_flag_named_like_a_location_is_not_one(self):
        for args in ({"Path": "src", "IsDirectory": True}, {"Path": "src", "MaxDirDepth": 2}):
            self.assertAllowed(self.decide("list_dir", args), args)

    def test_a_path_from_the_home_directory(self):
        # the tool may expand ~ to the session home, which is hidden
        for tool in ("read_file", "list_dir") + WRITERS:
            self.assertDenied(self.decide(tool, {"Path": "~/login/token"}), tool)
        self.assertAllowed(self.decide("read_file", {"Path": "src/a~b.py"}))


class RoundThree(DecideCase):
    """Round 3 (F9): a hidden path stays hidden however it is spelled."""

    def make_token(self):
        login = os.path.join(self.home, "login")
        os.makedirs(login)
        token = os.path.join(login, "token")
        with open(token, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("placeholder\n")
        return token

    def test_other_spellings_of_a_hidden_path(self):
        token = self.make_token()
        paths = [
            self.home + os.sep,
            os.path.join(self.home, ".", "login", "token"),
            os.path.join(self.home, "login", "..", "login", "token"),
            os.path.join(self.ws, "tests", "..", "..", "home", "login", "token"),
            "./../home/login/token",
            "tests/../../home",
        ]
        if os.name == "nt":
            # Windows ignores case in file names
            paths.append(token.upper())
        for path in paths:
            for tool in ("read_file", "list_dir", "grep_search"):
                self.assertDenied(self.decide(tool, {"Path": path}), (tool, path))

    def test_a_link_into_a_hidden_directory(self):
        self.make_token()
        link = os.path.join(self.ws, "tests", "out")
        try:
            os.symlink(self.home, link, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest("no symbolic link here: %s" % exc)
        for path in ("tests/out", "tests/out/login/token", os.path.join(link, "login", "token")):
            for tool in ("read_file", "list_dir"):
                self.assertDenied(self.decide(tool, {"Path": path}), (tool, path))
        # the link is under the writable directory, the file it names is not
        for tool in WRITERS:
            self.assertDenied(self.decide(tool, {"Path": "tests/out/t.py"}), tool)

    @unittest.skipUnless(os.sep == "/", "a POSIX spelling")
    def test_more_than_one_leading_slash(self):
        token = self.make_token()
        for path in ("/" + token, "//" + token, "/" + self.home):
            for tool in ("read_file", "list_dir"):
                self.assertDenied(self.decide(tool, {"Path": path}), (tool, path))

    @unittest.skipUnless(os.name == "nt", "a device path is a Windows spelling")
    def test_a_device_path_to_a_hidden_directory(self):
        # \\?\C:\... names the same file as C:\..., under what reads as another drive
        token = self.make_token()
        missing = os.path.join(self.home, "none", "token")
        for prefix in ("\\\\?\\", "//?/"):
            for path in (token, missing, self.home, token.upper()):
                for tool in ("read_file", "list_dir", "grep_search"):
                    reason = self.decide(tool, {"Path": prefix + path})
                    self.assertDenied(reason, (tool, prefix + path))
        # the workspace spelled as usual still reads
        self.assertAllowed(self.decide("read_file", {"Path": "src/calc.py"}))
        self.assertAllowed(self.decide("read_file", {"Path": os.path.join(self.ws, "a.py")}))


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
