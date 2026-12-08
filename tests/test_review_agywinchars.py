"""Review tests for feature/agy-windows-login AC-5: the characters a command line may hold on
Windows, in the hook and in the tool policy above the prompt.

The hook's Windows set is played with `agy_hook.SHELL_CHARS = agy_hook.WINDOWS_CHARS`, so the
tests run on every platform; on Windows the script is also started the way agy starts it.
`^` and `%` pass (`git log --format=%h -3 HEAD^`), `@` and `,` stay refused, the policy names
`@` and `,` as refused and no longer `^` and `%`, and PROMPT_VERSION is at least 27.

Round 2: `%` and `^` are plain characters only while PowerShell hands the words on as
written, so the two ways around that are refused. A word that starts with `--%`
(PowerShell's stop-parsing token, after which `%NAME%` becomes the environment variable) is
refused on every platform, and a `git` that is found on PATH as a batch file, which cmd.exe
runs, takes neither `%` nor `^`. The lookup of `git` is played (`shutil.which`) in the
in-process tests, and done on a PATH of the test's own in the script tests.

Round 3: the lookup is PowerShell's, PATH only. A `git` the lookup finds in the current
directory, where PowerShell never looks for a bare name, is not trusted: `%` and `^` are
refused as with a batch file, so a `git.exe` in the hook's directory does not hide a `git.cmd`
on PATH. The paths the played lookup answers with are the platform's own, as the real one's
are.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from revali import PROMPT_VERSION
from revali.engines import agy_hook
from tests.helpers import rmtree_force
from tests.test_review_agysession import BODY, AgyCase, content

HOOK = os.path.abspath(agy_hook.__file__)
# where the played lookup finds git: an absolute directory, spelled as the platform spells it
TOOLS = os.path.join(os.path.abspath(os.sep), "tools")
GIT_EXE = os.path.join(TOOLS, "git.exe")
BATCH_GITS = tuple(os.path.join(TOOLS, name) for name in ("git.cmd", "git.bat", "GIT.CMD"))
# what Windows's program lookup reads to leave the current directory out
NO_CWD = "NoDefaultCurrentDirectoryInExePath"
PASS = (
    "git log --format=%h -3 HEAD^",
    "git show HEAD^",
    "git log --format=%H -1",
    "git diff HEAD^ HEAD -- src",
)
REFUSED = (
    "git diff @a",
    "git show HEAD@1",
    "git diff a.py,b.py",
    "git log --format=%h,%an -3",
)
# each word but --% is a path inside the repository as written; after --% PowerShell would
# hand git the value of the environment variable instead
STOP_PARSING = (
    "git diff --% %APPDATA%/x README.md",
    "git log --% %USERPROFILE%",
    "git log -3 --% %APPDATA%",
    "git show --%",
)
BATCH_REFUSED = ("git log --format=%h -3", "git show HEAD^", "git diff %APPDATA%")
BATCH_PASS = ("git log -3 HEAD~1", "git diff HEAD -- src")


def decide(line, policy, chars, which=GIT_EXE):
    """The hook's decision with the character set `chars`, when the PATH lookup of the
    command's program gives `which` (an exception: the lookup fails with it)."""
    if isinstance(which, Exception):
        lookup = mock.Mock(side_effect=which)
    else:
        lookup = mock.Mock(return_value=which)
    with (
        mock.patch.object(agy_hook, "SHELL_CHARS", chars),
        mock.patch("shutil.which", lookup),
    ):
        return agy_hook.decide("run_command", {"CommandLine": line}, policy)


def refused_list(text):
    """The clause of the policy that ends on "refused", in its sentence about commands:
    "(`HEAD~1` works; `@`, `,` are refused)" gives " `@`, `,` are "."""
    found = re.search(r"([^;(]*)\brefused\b", text)
    return found.group(1) if found else ""


class HookCase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali review winchars "))
        self.addCleanup(rmtree_force, self.tmp)
        self.ws = os.path.join(self.tmp, "repo")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(os.path.join(self.ws, "src"))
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

    def assert_refused(self, reason, about):
        self.assertIsInstance(reason, str, about)
        self.assertNotEqual(reason.strip(), "", about)


class WindowsSet(HookCase):
    """AC-5: what the hook decides with the Windows characters, for a git that is an .exe"""

    def decide(self, line, which=GIT_EXE):
        return decide(line, self.policy, agy_hook.WINDOWS_CHARS, which)

    def test_caret_and_percent_pass(self):
        for line in PASS:
            self.assertEqual(self.decide(line), "", line)

    def test_at_and_comma_stay_refused(self):
        for line in REFUSED:
            self.assert_refused(self.decide(line), line)


class StopParsing(HookCase):
    """Round 1 F1: `--%` is refused as the start of a word, whatever the character set"""

    def test_a_word_that_starts_with_the_token_is_refused(self):
        for chars in (agy_hook.WINDOWS_CHARS, agy_hook.POSIX_CHARS):
            for line in STOP_PARSING:
                with self.subTest(chars=chars, line=line):
                    self.assert_refused(decide(line, self.policy, chars), line)

    def test_percent_elsewhere_still_passes(self):
        for chars in (agy_hook.WINDOWS_CHARS, agy_hook.POSIX_CHARS):
            for line in PASS:
                with self.subTest(chars=chars, line=line):
                    self.assertEqual(decide(line, self.policy, chars), "", line)


class BatchFileGit(HookCase):
    """Round 1 F3: cmd.exe runs a batch file, so with one `%` and `^` are refused"""

    def decide(self, line, which):
        return decide(line, self.policy, agy_hook.WINDOWS_CHARS, which)

    def test_percent_and_caret_are_refused(self):
        for found in BATCH_GITS:
            for line in BATCH_REFUSED + PASS:
                with self.subTest(found=found, line=line):
                    self.assert_refused(self.decide(line, found), line)

    def test_a_line_without_them_still_passes(self):
        for line in BATCH_PASS:
            self.assertEqual(self.decide(line, BATCH_GITS[0]), "", line)

    def test_a_lookup_that_fails_counts_as_a_batch_file(self):
        for line in BATCH_REFUSED:
            self.assert_refused(self.decide(line, OSError("no PATH")), line)
        for line in BATCH_PASS:
            self.assertEqual(self.decide(line, OSError("no PATH")), "", line)


class CurrentDirectoryGit(HookCase):
    """Round 2 F4: PowerShell runs a bare `git` from PATH only, so a lookup that answers with
    one in the current directory says nothing about the program PowerShell runs"""

    def decide(self, line, which):
        return decide(line, self.policy, agy_hook.WINDOWS_CHARS, which)

    def test_a_git_found_in_the_current_directory_is_not_trusted(self):
        for found in (os.path.join(os.curdir, "git.exe"), "git.exe"):
            for line in BATCH_REFUSED + PASS:
                with self.subTest(found=found, line=line):
                    self.assert_refused(self.decide(line, found), line)
            for line in BATCH_PASS:
                with self.subTest(found=found, line=line):
                    self.assertEqual(self.decide(line, found), "", line)

    def test_a_git_that_is_not_found_is_not_a_batch_file(self):
        for line in PASS:
            self.assertEqual(self.decide(line, None), "", line)

    def test_the_lookup_leaves_the_environment_as_it_was(self):
        for before in (None, "0"):
            with self.subTest(before=before), mock.patch.dict(os.environ, clear=False):
                os.environ.pop(NO_CWD, None)
                if before is not None:
                    os.environ[NO_CWD] = before
                was = dict(os.environ)
                for which in (GIT_EXE, BATCH_GITS[0], None, OSError("no PATH")):
                    self.decide(PASS[0], which)
                    self.assertEqual(dict(os.environ), was, which)


@unittest.skipUnless(os.sep == "\\", "the script takes the Windows set on Windows only")
class ScriptOnWindows(HookCase):
    """AC-5: the script as agy starts it, on the platform itself. `git` is found first in a
    directory of the test's own, which holds an empty file of the given name; with `in_cwd`
    the script's current directory holds an empty file of that name too."""

    def hook(self, line, git="git.exe", in_cwd=None):
        bin_dir = os.path.join(self.tmp, "bin " + git)
        cwd = os.path.join(self.tmp, "cwd " + in_cwd) if in_cwd else self.tmp
        for folder, name in ((bin_dir, git), (cwd, in_cwd)):
            if name:
                os.makedirs(folder, exist_ok=True)
                with open(os.path.join(folder, name), "wb"):
                    pass
        policy_path = os.path.join(self.home, "policy.json")
        with open(policy_path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(self.policy, fh)
        # the variable is the lookup's own business: the test's environment does not set it
        env = {k: v for k, v in os.environ.items() if k.upper() != NO_CWD.upper()}
        env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
        env["PATHEXT"] = ".COM;.EXE;.BAT;.CMD"
        res = subprocess.run(
            [sys.executable, "-I", HOOK, policy_path],
            input=json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": line}}}),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=cwd,
            env=env,
            timeout=120,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)

    def test_caret_and_percent_pass(self):
        for line in PASS:
            self.assertEqual(self.hook(line), {"decision": "allow"}, line)

    def test_at_and_comma_stay_refused(self):
        for line in REFUSED:
            self.assertEqual(self.hook(line).get("decision"), "deny", line)

    def test_the_stop_parsing_token_is_refused(self):
        for line in STOP_PARSING:
            self.assertEqual(self.hook(line).get("decision"), "deny", line)

    def test_a_batch_file_git_refuses_percent_and_caret(self):
        for line in BATCH_REFUSED:
            self.assertEqual(self.hook(line, "git.cmd").get("decision"), "deny", line)
        for line in BATCH_PASS:
            self.assertEqual(self.hook(line, "git.cmd"), {"decision": "allow"}, line)

    def test_a_git_exe_in_the_current_directory_does_not_hide_a_batch_file_on_path(self):
        """Round 2 F4: PowerShell would run the git.cmd on PATH, whatever the directory holds"""
        for line in BATCH_REFUSED:
            decision = self.hook(line, "git.cmd", in_cwd="git.exe").get("decision")
            self.assertEqual(decision, "deny", line)
        for line in BATCH_PASS:
            answer = self.hook(line, "git.cmd", in_cwd="git.exe")
            self.assertEqual(answer, {"decision": "allow"}, line)


class PolicyOnWindows(AgyCase):
    """AC-5: the tool policy at the top of the prompt, with the Windows characters"""

    def policy_text(self):
        with mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.WINDOWS_CHARS):
            self.run_session({"structured_output": {}, "step_tokens": [10]})
        text = content(self.sessions()[-1])
        self.assertTrue(text.endswith(BODY), text[-200:])
        return text[: -len(BODY)]

    def test_it_names_at_and_comma_as_refused_and_no_longer_caret_and_percent(self):
        text = self.policy_text()
        clause = refused_list(text)
        for char in "@,":
            self.assertIn("`%s`" % char, clause, text)
        for char in "^%":
            self.assertNotIn("`%s`" % char, clause, text)
            # they are named among what a command may hold instead
            self.assertIn("`%s`" % char, text)
        self.assertIn("HEAD~1", text)

    def test_what_it_calls_refused_is_what_the_hook_refuses(self):
        text = self.policy_text()
        clause = refused_list(text)
        policy = {"workspace": self.repo, "shell_allow": ["git log"], "may_read": [self.repo]}
        refuses = [
            char for char in "^@,%" if decide("git log a%sb" % char, policy, agy_hook.WINDOWS_CHARS)
        ]
        self.assertEqual(refuses, list("@,"))
        self.assertEqual([c for c in "^@,%" if "`%s`" % c in clause], refuses)

    def test_the_prompt_version_moved(self):
        self.assertGreaterEqual(int(PROMPT_VERSION), 27)


if __name__ == "__main__":
    unittest.main()
