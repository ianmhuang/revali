"""feature/agy-hook (M3.28.3c): the PreToolUse hook of agy sessions, on its own.

No engine calls the hook yet; these tests drive `decide()` directly and run the script the
way agy will start it. They use no engine code, so the agy engine's removability check
deletes this file together with the engine (AC-4). feature/agy-read-limits AC-2 and AC-3
added the `may_read` directories and the check on a search that holds a hidden
directory."""

import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from revali.engines import agy_hook
from tests.helpers import rmtree_force

HOOK = os.path.abspath(agy_hook.__file__)
# the reason the hidden check gives, which the workspace check does not
HIDDEN = "outside what this session may read"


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
            "may_read": [self.ws],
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
            self.assertIn(HIDDEN, self.decide(tool, {"Path": token}), tool)
        self.assertIn(HIDDEN, self.decide("list_dir", {"Path": self.home}))
        # reached through the workspace with ..
        self.assertIn(HIDDEN, self.decide("read_file", {"Path": "../home/policy.json"}))
        # another spelling of the path argument is still checked
        self.assertIn(HIDDEN, self.decide("read_file", {"AbsolutePath": token}))
        self.assertIn(HIDDEN, self.decide("read_file", {"SearchPath": token}))

    def test_reads_stay_in_the_repository(self):
        """feature/agy-read-limits AC-2: a read outside every may_read directory is denied
        with a reason that names the path."""
        other = os.path.join(self.tmp, "other-repo", "x.py")
        for path in (
            other,
            "../other-repo/x.py",
            "tests/../../other-repo/x.py",
            os.path.join(os.path.expanduser("~"), ".ssh", "id_rsa"),
            self.tmp,
        ):
            for tool in ("read_file", "view_file", "list_dir", "grep_search", "find_by_name"):
                reason = self.decide(tool, {"Path": path})
                self.assertIn("outside the repository", reason, (tool, path))
                self.assertIn(path, reason)
        for path in ("src/x.py", ".", "tests/..", self.ws, os.path.join(self.ws, "a", "b.py")):
            self.assertEqual(self.decide("read_file", {"Path": path}), "", path)
        self.assertEqual(self.decide("list_dir", {}), "")  # no path: it runs in the workspace

    def test_more_readable_directories(self):
        """feature/agy-read-limits AC-2: may_read lists every directory a session may read."""
        extra = os.path.join(self.tmp, "extra")
        policy = {"may_read": [self.ws, extra]}
        self.assertEqual(self.decide("read_file", {"Path": os.path.join(extra, "x")}, **policy), "")
        reason = self.decide("read_file", {"Path": "../other/x"}, **policy)
        self.assertIn("outside the repository", reason)

    def test_without_may_read_only_the_workspace(self):
        """feature/agy-read-limits AC-2: a policy that names no readable directory reads
        the workspace alone; an empty list reads nothing."""
        policy = dict(self.policy)
        del policy["may_read"]
        self.assertEqual(agy_hook.decide("read_file", {"Path": "a.py"}, policy), "")
        self.assertIn("outside", agy_hook.decide("read_file", {"Path": "../x"}, policy))
        reason = self.decide("read_file", {"Path": "a.py"}, may_read=[])
        self.assertIn("outside the repository", reason)

    def test_a_search_that_holds_a_hidden_directory(self):
        """feature/agy-read-limits AC-3: a read or search rooted above the session home would
        walk into it, so it is denied even when the root may be read."""
        policy = {"workspace": self.tmp, "may_read": [self.tmp]}
        for tool in ("list_dir", "grep_search", "find_by_name", "read_file"):
            for path in (self.tmp, ".", "repo/.."):
                reason = self.decide(tool, {"Path": path}, **policy)
                self.assertIn("holds a directory this session may not read", reason, (tool, path))
        self.assertIn("holds", self.decide("grep_search", {}, **policy))  # no path: the root
        self.assertEqual(self.decide("grep_search", {"Path": "repo"}, **policy), "")
        self.assertEqual(self.decide("list_dir", {"Path": self.ws}, **policy), "")

    def test_finish_reads_nothing(self):
        """feature/agy-read-limits round 1 F1: `finish` carries no path and reads nothing, so
        a hidden directory in the workspace, a workspace above the session home or a
        may_read without the workspace does not deny it; a file tool without a path is still
        checked as the whole workspace."""
        for policy in (
            {"hidden": [os.path.join(self.ws, "private")]},
            {"workspace": self.tmp, "may_read": [self.tmp]},
            {"may_read": [os.path.join(self.tmp, "elsewhere")]},
        ):
            self.assertEqual(self.decide("finish", {}, **policy), "", policy)
            reason = self.decide("grep_search", {}, **policy)
            self.assertIn("a grep_search without a path covers the whole repository", reason)
        reason = self.decide("list_dir", {}, hidden=[os.path.join(self.ws, "private")])
        self.assertIn("holds a directory this session may not read; name a directory", reason)

    def test_a_file_tool_without_a_path_outside_may_read(self):
        """feature/agy-engine-3 AC-15: its reason does not call the repository outside itself"""
        elsewhere = [os.path.join(self.tmp, "elsewhere")]
        for tool in agy_hook.FILE_TOOLS:
            reason = self.decide(tool, {}, may_read=elsewhere)
            self.assertIn("which this session may not read; name a path inside", reason, tool)
            self.assertNotIn("outside the repository", reason)
        reason = self.decide("read_file", {"Path": "a.py"}, may_read=elsewhere)
        self.assertIn("a.py is outside the repository; read files there only", reason)

    def test_a_policy_list_that_is_not_a_list_of_strings(self):
        """feature/agy-engine-3 AC-14: every call is denied, naming the key; a string would
        be taken one character at a time, `.` among them the hook's own directory"""
        calls = [
            ("read_file", {"Path": "a.py"}),
            ("list_dir", {}),
            ("finish", {}),
            ("write_file", {"Path": "tests/x.py"}),
            ("run_command", {"CommandLine": "git log"}),
        ]
        for key in ("may_read", "hidden", "may_write", "shell_allow"):
            for bad in (".", self.ws, [self.ws, 3], {"a": "b"}, 0, ""):
                for name, args in calls:
                    reason = self.decide(name, args, **{key: bad})
                    self.assertIn("the policy's %s is not a list of" % key, reason, (key, bad))
        # missing or null keeps its meaning: may_read the workspace, the others none
        for key in ("may_read", "hidden", "may_write", "shell_allow"):
            self.assertEqual(self.decide("read_file", {"Path": "a.py"}, **{key: None}), "", key)
        self.assertEqual(self.decide("run_command", {"CommandLine": "git log"}, hidden=None), "")

    def test_a_root_that_cannot_be_compared_fails_closed(self):
        """feature/agy-read-limits AC-3: when it cannot be told whether a root holds the
        session home, it is denied."""
        real = agy_hook._inside

        def inside(path, folder):
            # does the workspace, as the search root, hold the session home?
            if agy_hook._norm(folder) == agy_hook._norm(self.ws) and path == self.home:
                raise ValueError("cannot tell")
            return real(path, folder)

        with mock.patch.object(agy_hook, "_inside", side_effect=inside):
            reason = self.decide("list_dir", {"Path": "."})
        self.assertIn("holds a directory this session may not read", reason)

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
            "git diff\n",  # a line that ends in a newline holds one (round 1 scope note)
            "git diff HEAD" + agy_hook.NUL,
            "git diff --output=x.patch",
            "git log --output x.patch",
            "git show --output-directory=d HEAD",
        ):
            self.assertNotEqual(self.decide("run_command", {"CommandLine": line}), "", line)
        self.assertNotEqual(self.decide("run_command", {}), "")
        self.assertNotEqual(self.decide("run_command", {"CommandLine": ["git", "diff"]}), "")

    def test_a_command_cannot_read_outside_the_repository(self):
        """Round 1 F1: git diff prints a file outside the work tree, with or without
        --no-index, so the paths a command names are checked like the file tools' paths."""
        token = os.path.join(self.home, ".gemini", "antigravity-cli", "antigravity-oauth-token")
        for line in (
            "git diff --no-index a.py b.py",
            "git diff --no-index=x a.py",
            "git diff /dev/null %s" % token,
            "git diff a.py %s" % token,
            "git diff ../home/policy.json a.py",
            "git log -- ../home",
            "git show HEAD --relative=../home",
            "git diff ~/x a.py",
            "git diff ~",
            "git diff $HOME/x a.py",
            "git diff ${HOME}",
        ):
            self.assertNotEqual(self.decide("run_command", {"CommandLine": line}), "", line)
        reason = self.decide("run_command", {"CommandLine": "git diff $HOME/x a.py"})
        self.assertIn("use variables", reason)
        no_index = "git diff --no-index /dev/null %s" % token
        self.assertIn("--no-index", self.decide("run_command", {"CommandLine": no_index}))
        reason = self.decide("run_command", {"CommandLine": "git diff a.py %s" % token})
        self.assertIn("inside the repository", reason)

    def test_a_command_cannot_name_a_hidden_directory_in_the_repository(self):
        hidden = os.path.join(self.ws, "private")
        reason = self.decide(
            "run_command", {"CommandLine": "git log -- private/x"}, hidden=[hidden]
        )
        self.assertIn("inside the repository", reason)

    def test_paths_and_revisions_inside_the_repository(self):
        for line in (
            "git diff -- tests/t.py",
            "git show HEAD~1:src/a.py",
            "git log --since=2.weeks -- src",
            "git diff main...HEAD -- .",
        ):
            self.assertEqual(self.decide("run_command", {"CommandLine": line}), "", line)
        # letters are ASCII only (agy-windows-command-regex): agy's own rule on Windows takes
        # no more, and its refusal ends the turn, so the hook refuses first
        line = "git log -3 --oneline -- tests/test_ü.py"
        self.assertIn("ASCII", self.decide("run_command", {"CommandLine": line}))
        # the workspace of these tests has a space in its path; one without is named whole
        ws = os.path.realpath(tempfile.mkdtemp(prefix="revali_hook_"))
        self.addCleanup(rmtree_force, ws)
        if " " in ws:
            self.skipTest("the temporary directory has a space in its path")
        line = "git diff %s" % os.path.join(ws, "a.py")
        self.assertEqual(self.decide("run_command", {"CommandLine": line}, workspace=ws), "")

    def test_no_quoting_escaping_or_expansion(self):
        """Round 1 F1, found while fixing it: a word is checked as the path it names only
        when the shell cannot turn it into another one."""
        for line in (
            'git diff "/etc/passwd"',
            "git diff '/etc/passwd'",
            "git diff {/etc/passwd,a.py}",
            "git diff a*",
            "git diff a?",
            "git diff [a]",
            "git diff (a)",
            "git diff a\tb",
            "git diff #a",
            "git diff !a",
            "git diff x=~/token",
            "git log --relative=~/x",
            "git show HEAD:~/x",
        ):
            self.assertNotEqual(self.decide("run_command", {"CommandLine": line}), "", line)
        for chars, lines in (
            (agy_hook.POSIX_CHARS, ("git diff \\/etc/passwd", "git diff a\\ b")),
            # feature/agy-windows-login AC-5: PowerShell splats @a and makes a,b an array
            (agy_hook.WINDOWS_CHARS, ("git diff a.py,C:\\x", "git diff @a")),
        ):
            with mock.patch.object(agy_hook, "SHELL_CHARS", chars):
                for line in lines:
                    reason = self.decide("run_command", {"CommandLine": line})
                    self.assertIn("may not hold", reason, (chars, line))
        with mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.POSIX_CHARS):
            line = "git log --format=%h,%an@%s -3 HEAD^"
            self.assertEqual(self.decide("run_command", {"CommandLine": line}), "")
        # AC-5: % and ^ are plain characters to PowerShell, the only shell agy uses on Windows
        # (M3.28.4), so they pass there; %USERPROFILE% reaches git as written, a relative path
        with mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.WINDOWS_CHARS):
            for line in ("git log --format=%h -3 HEAD^", "git diff %USERPROFILE%", "git show C^"):
                self.assertEqual(self.decide("run_command", {"CommandLine": line}), "", line)

    def test_the_stop_parsing_token_is_refused(self):
        """round 1 F1: after PowerShell's --% a %NAME% word is expanded (measured: pwsh 7.6 and
        Windows PowerShell 5.1 hand git C:\\Users\\...\\Roaming for %APPDATA%), so the word
        the hook checked is not the one git gets. Only a word that is --% acts (--%x, a--% and
        --format=--% reach git as written), but any word starting with it is refused"""
        for chars in (agy_hook.WINDOWS_CHARS, agy_hook.POSIX_CHARS):
            with mock.patch.object(agy_hook, "SHELL_CHARS", chars):
                for line in (
                    "git diff --% %APPDATA%/x README.md",
                    "git log --% %USERPROFILE%",
                    "git log --%",
                    "git show --%x",
                ):
                    reason = self.decide("run_command", {"CommandLine": line})
                    self.assertIn("may not use --%", reason, (chars, line))
                for line in ("git log --format=%h -3 HEAD^", "git log a--%"):
                    self.assertEqual(self.decide("run_command", {"CommandLine": line}), "", line)

    def test_a_git_that_is_a_batch_file_refuses_percent_and_caret(self):
        """round 1 F3: cmd.exe runs a batch file, expanding %NAME% and reading ^ as its escape;
        a lookup that fails counts as a batch file"""
        # round 3 F5: what the lookup answers is a path in this platform's own spelling, as
        # a real lookup's is; a Windows spelling has no directory part off Windows
        tools = os.path.join(self.tmp, "tools")
        for found in (os.path.join(tools, "git.cmd"), os.path.join(tools, "GIT.BAT")):
            with (
                mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.WINDOWS_CHARS),
                mock.patch.object(agy_hook.shutil, "which", return_value=found),
            ):
                for line in ("git diff %APPDATA%", "git log HEAD^", "git log --format=%h"):
                    reason = self.decide("run_command", {"CommandLine": line})
                    self.assertIn("is a batch file", reason, (found, line))
                self.assertEqual(self.decide("run_command", {"CommandLine": "git log HEAD~1"}), "")
        with (
            mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.WINDOWS_CHARS),
            mock.patch.object(agy_hook.shutil, "which", side_effect=OSError("no PATH")),
        ):
            reason = self.decide("run_command", {"CommandLine": "git log HEAD^"})
            self.assertIn("is a batch file", reason)
        for found in (os.path.join(tools, "git.exe"), "/usr/bin/git", None):
            with (
                mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.WINDOWS_CHARS),
                mock.patch.object(agy_hook.shutil, "which", return_value=found),
            ):
                line = "git log --format=%h -3 HEAD^"
                self.assertEqual(self.decide("run_command", {"CommandLine": line}), "", found)

    def test_a_git_found_in_the_current_directory_counts_as_a_batch_file(self):
        """round 2 F4: PowerShell never runs a bare `git` from the current directory, so a
        lookup that answers with one there (Python 3.11 searches it first) is not trusted;
        the lookup's environment is left as it was"""
        line = "git log --format=%h -3 HEAD^"
        for found in ("." + os.sep + "git.exe", "git.exe"):
            with (
                mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.WINDOWS_CHARS),
                mock.patch.object(agy_hook.shutil, "which", return_value=found),
            ):
                reason = self.decide("run_command", {"CommandLine": line})
            self.assertIn("is a batch file", reason, found)
        for before in (None, "0"):
            with mock.patch.dict(os.environ, clear=False):
                os.environ.pop(agy_hook.NO_CWD, None)
                if before is not None:
                    os.environ[agy_hook.NO_CWD] = before
                seen = []

                def which(program, seen=seen):
                    seen.append(os.environ.get(agy_hook.NO_CWD))
                    return None

                with mock.patch.object(agy_hook.shutil, "which", which):
                    self.decide("run_command", {"CommandLine": line})
                self.assertEqual(seen, ["1"])
                self.assertEqual(os.environ.get(agy_hook.NO_CWD), before)

    @unittest.skipUnless(os.name == "nt", "the Windows program lookup")
    def test_the_script_looks_on_path_only(self):
        """round 2 F4, the script as agy starts it: an empty git.exe in the hook's current
        directory does not hide a git.cmd on PATH, and a git.cmd there does not count when
        PATH has a git.exe (Python 3.11 searches the current directory, so there it is
        refused instead)"""

        def hook(cwd_file, path_file):
            here = os.path.join(self.tmp, "cwd %s %s" % (cwd_file, path_file))
            bin_dir = os.path.join(here, "bin")
            os.makedirs(bin_dir)
            for folder, name in ((here, cwd_file), (bin_dir, path_file)):
                with open(os.path.join(folder, name), "wb"):
                    pass
            policy_path = os.path.join(self.home, "policy.json")
            with open(policy_path, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(self.policy, fh)
            env = dict(os.environ, PATH=bin_dir, PATHEXT=".COM;.EXE;.BAT;.CMD")
            env.pop(agy_hook.NO_CWD, None)
            call = {"toolCall": {"name": "run_command", "args": {"CommandLine": "git log HEAD^"}}}
            res = subprocess.run(
                [sys.executable, "-I", HOOK, policy_path],
                input=json.dumps(call),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=here,
                env=env,
                timeout=120,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            return json.loads(res.stdout).get("decision")

        self.assertEqual(hook("git.exe", "git.cmd"), "deny")
        expected = "allow" if sys.version_info >= (3, 12) else "deny"
        self.assertEqual(hook("git.cmd", "git.exe"), expected)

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

    def test_every_path_argument_is_checked(self):
        """Round 1 F3: a second argument named like a location cannot ride on a harmless
        `Path`; an argument not named like one (the content) is not a path."""
        token = os.path.join(self.home, "token")
        for args in (
            {"Path": "a.py", "AbsolutePath": token},
            {"Path": "a.py", "SearchDirectory": self.home},
            {"Path": "a.py", "Cwd": self.home},
            {"Path": "a.py", "TargetFile": token},
        ):
            self.assertIn(HIDDEN, self.decide("read_file", args), args)
        for args in (
            {"Path": "tests/t.py", "TargetFile": "setup.py"},
            {"Path": "tests/t.py", "file_path": "src/a.py"},
            {"TargetFile": "tests/t.py", "Path": "setup.py"},
        ):
            self.assertIn("only under", self.decide("write_file", args), args)
        content = {"Path": "tests/t.py", "CodeContent": "setup.py", "FileContent": "../home"}
        self.assertEqual(self.decide("write_file", content), "")
        self.assertEqual(self.decide("write_file", {"TargetFile": "tests/t.py"}), "")

    def test_a_nul_in_a_path(self):
        """Round 1 F2: a NUL makes realpath raise; the call is denied with a reason."""
        for tool in ("read_file", "write_file"):
            reason = self.decide(tool, {"Path": "tests/t" + agy_hook.NUL + ".py"})
            self.assertIn("NUL", reason, tool)

    def test_a_writable_directory_on_another_drive(self):
        """Round 1 F2: on Windows relpath raises ValueError across drives; the reason then
        shows the directory as written."""
        with mock.patch.object(agy_hook.os.path, "relpath", side_effect=ValueError("drive")):
            reason = self.decide("write_file", {"Path": "setup.py"})
        self.assertIn(os.path.join(self.ws, "tests"), reason)

    def test_case_on_macos(self):
        """Round 1 F4: macOS ignores case, so the hidden check does too there."""
        token = os.path.join(self.tmp, "HOME", "token")
        with mock.patch.object(agy_hook.sys, "platform", "darwin"):
            self.assertIn(HIDDEN, self.decide("read_file", {"Path": token}))
            reason = self.decide("write_file", {"Path": os.path.join(self.ws, "TESTS", "t.py")})
            self.assertEqual(reason, "")

    def test_a_command_runs_in_the_workspace_only(self):
        """Round 2 F7: the words of a command are checked from the workspace, so a working
        directory anywhere else is refused."""
        line = "git diff antigravity-oauth-token policy.json"
        for cwd in (self.home, "tests", "..", os.path.join(self.tmp, "x")):
            for key in ("Cwd", "WorkingDirectory", "cwd"):
                reason = self.decide("run_command", {"CommandLine": line, key: cwd})
                self.assertIn("runs in the repository only", reason, (key, cwd))
        for cwd in (self.ws, ".", "tests/.."):
            args = {"CommandLine": "git diff", "Cwd": cwd}
            self.assertEqual(self.decide("run_command", args), "", cwd)
        args = {"CommandLine": "git diff", "Cwd": "a" + agy_hook.NUL}
        self.assertNotEqual(self.decide("run_command", args), "")

    def test_a_location_that_is_not_one_string(self):
        """Round 2 follow-up: a list or a table under a location's name cannot be checked as
        one path; a flag or a number under such a name is not a location."""
        token = os.path.join(self.home, "token")
        for tool, args in (
            ("read_file", {"Paths": [token]}),
            ("list_dir", {"Path": ".", "DirectoryPaths": ["a", token]}),
            ("write_file", {"Path": "tests/t.py", "TargetFile": {"a": token}}),
            ("run_command", {"CommandLine": "git diff", "Cwd": [self.ws]}),
        ):
            self.assertIn("must be a single path", self.decide(tool, args), (tool, args))
        for args in ({"Path": "a.py", "IsDirectory": True}, {"Path": "a.py", "MaxDirDepth": 3}):
            self.assertEqual(self.decide("list_dir", args), "", args)

    def test_a_file_tool_path_that_starts_with_a_tilde(self):
        """Round 2 follow-up: agy may expand ~ to the session home; the check cannot follow."""
        for tool, path in (
            ("read_file", "~/.ssh/id_rsa"),
            ("list_dir", "~"),
            ("grep_search", " ~/x"),
            ("write_file", "~/tests/t.py"),
        ):
            self.assertIn("may not start with ~", self.decide(tool, {"Path": path}), path)
        self.assertEqual(self.decide("read_file", {"Path": "src/a~b.py"}), "")

    def test_a_path_that_cannot_be_resolved_fails_closed(self):
        """Round 2 follow-up: when a path cannot be resolved (a character the file system
        cannot take raises ValueError), it counts as hidden and as outside every allowed
        directory."""
        with mock.patch.object(agy_hook, "_norm", side_effect=ValueError("cannot encode")):
            self.assertIn("outside", self.decide("read_file", {"Path": "a.py"}))
            self.assertIn("only under", self.decide("write_file", {"Path": "tests/t.py"}))
            reason = self.decide("run_command", {"CommandLine": "git diff a.py"})
            self.assertIn("inside the repository", reason)
            reason = self.decide("run_command", {"CommandLine": "git diff", "Cwd": "."})
            self.assertIn("runs in the repository only", reason)

    def test_another_drive(self):
        """Round 3 F9: two drive letters that differ are simply not inside each other, but a
        UNC or device drive (\\\\?\\C:, \\\\server\\share) can name the same file as a drive
        letter, so it cannot be told and fails closed. Driven through mocks so it runs on
        every platform; the Windows test below spells a real device path. Two paths in the
        workspace share its drive, so they compare as usual (feature/agy-read-limits AC-2:
        reads check the workspace too)."""
        cases = (
            (("e:", "c:"), ""),  # workspace on E:, session home on C:
            (("\\\\?\\c:", "c:"), "outside"),
            (("\\\\localhost\\c$", "c:"), "outside"),
            (("c:", "\\\\?\\c:"), "outside"),
        )
        ws = agy_hook._norm(self.ws)
        real = os.path.commonpath

        def commonpath(paths):
            if all(p.startswith(ws) for p in paths):
                return real(paths)
            raise ValueError("drive")

        for drives, expected in cases:

            def drive(path, drives=drives):
                return drives[0] if path.startswith(ws) else drives[1]

            with (
                mock.patch.object(agy_hook.os.path, "commonpath", side_effect=commonpath),
                mock.patch.object(agy_hook, "_drive", side_effect=drive),
            ):
                reason = self.decide("read_file", {"Path": "a.py"})
            if expected:
                self.assertIn(expected, reason, drives)
            else:
                self.assertEqual(reason, "", drives)

    @unittest.skipUnless(os.name == "nt", "a device path is a Windows spelling")
    def test_a_device_path_to_the_session_home(self):
        token = os.path.join(self.home, ".gemini", "antigravity-cli", "antigravity-oauth-token")
        for path in ("\\\\?\\" + token, "\\\\?\\" + self.home):
            for tool in ("read_file", "list_dir"):
                self.assertIn("outside", self.decide(tool, {"Path": path}), (tool, path))
        self.assertEqual(self.decide("read_file", {"Path": "a.py"}), "")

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

    def run_hook(self, stdin, policy_path, flags=()):
        """`python -I` from outside the repository: the script must answer with nothing but
        the standard library (AC-3)."""
        if not isinstance(stdin, str):
            stdin = json.dumps(stdin)
        res = subprocess.run(
            [sys.executable, "-I", *flags, HOOK, policy_path],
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

    def test_a_policy_that_is_not_an_object(self):
        """Round 1 F2: valid JSON of another kind is no policy."""
        call = {"toolCall": {"name": "read_file", "args": {"Path": "a.py"}}}
        for text in ("[1]", '"x"', "3", "null", "[]"):
            path = os.path.join(self.tmp, "odd.json")
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            out = self.run_hook(call, path)
            self.assertEqual(out["decision"], "deny", text)
            self.assertIn("could not be read", out["reason"], text)

    def test_an_error_while_deciding_is_a_denial(self):
        """Round 1 F2: whatever decide raises, the script answers, denies and records it."""
        path = self.write_policy(dict(self.policy, workspace=5))
        out = self.run_hook({"toolCall": {"name": "write_file", "args": {"Path": "t.py"}}}, path)
        self.assertEqual(out["decision"], "deny")
        self.assertIn("could not be checked", out["reason"])
        self.assertEqual([r["tool"] for r in self.denials()], ["write_file"])
        path = self.write_policy()
        nul = {"toolCall": {"name": "read_file", "args": {"Path": "a" + agy_hook.NUL}}}
        self.assertEqual(self.run_hook(nul, path)["decision"], "deny")

    def test_a_call_nested_too_deep(self):
        """Round 2 F8: json.loads raises RecursionError on deep nesting; still a denial."""
        path = self.write_policy()
        deep = '{"toolCall": {"name": "read_file", "args": {"Path": %s}}}' % (
            "[" * 200000 + "]" * 200000
        )
        out = self.run_hook(deep, path)
        self.assertEqual(out["decision"], "deny")
        self.assertEqual(len(self.denials()), 1)

    def test_the_call_is_read_as_utf8(self):
        """Round 1 F5: the call is UTF-8 whatever the platform's code page; a path with a
        non-ASCII character is checked as written. `-X utf8=0` turns off the UTF-8 mode
        that Python 3.15 starts in, so the hook reads as Python 3.11 to 3.14 would on a
        Windows code page."""
        tests = os.path.join(self.ws, "tests ü")
        hidden = os.path.join(self.tmp, "home é")
        path = self.write_policy(dict(self.policy, may_write=[tests], hidden=[hidden]))
        write = {"toolCall": {"name": "write_file", "args": {"Path": "tests ü/t.py"}}}
        read = {"toolCall": {"name": "read_file", "args": {"Path": "../home é/token"}}}
        # sent as raw UTF-8, not as \u escapes
        write, read = (json.dumps(c, ensure_ascii=False) for c in (write, read))
        self.assertIn("ü", write)
        for flags in ((), ("-X", "utf8=0")):
            self.assertEqual(self.run_hook(write, path, flags), {"decision": "allow"}, flags)
            self.assertEqual(self.run_hook(read, path, flags)["decision"], "deny", flags)

    def test_a_denial_that_cannot_be_recorded(self):
        """Round 1 F6: still a denial, and standard error says it was not recorded."""
        log = os.path.join(self.tmp, "no such dir", "denials.jsonl")
        path = self.write_policy(dict(self.policy, denials=log))
        res = subprocess.run(
            [sys.executable, "-I", HOOK, path],
            input=json.dumps({"toolCall": {"name": "search_web", "args": {}}}),
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=self.tmp,
        )
        self.assertEqual(res.returncode, 0)
        self.assertEqual(json.loads(res.stdout)["decision"], "deny")
        self.assertIn("not recorded", res.stderr)
        self.assertFalse(os.path.exists(log))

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
