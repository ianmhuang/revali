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
GIT_EXE = "C:\\Program Files\\Git\\cmd\\git.exe"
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
        for found in ("C:\\tools\\git.cmd", "C:\\tools\\git.bat", "C:\\tools\\GIT.CMD"):
            for line in BATCH_REFUSED + PASS:
                with self.subTest(found=found, line=line):
                    self.assert_refused(self.decide(line, found), line)

    def test_a_line_without_them_still_passes(self):
        for line in BATCH_PASS:
            self.assertEqual(self.decide(line, "C:\\tools\\git.cmd"), "", line)

    def test_a_lookup_that_fails_counts_as_a_batch_file(self):
        for line in BATCH_REFUSED:
            self.assert_refused(self.decide(line, OSError("no PATH")), line)
        for line in BATCH_PASS:
            self.assertEqual(self.decide(line, OSError("no PATH")), "", line)


@unittest.skipUnless(os.sep == "\\", "the script takes the Windows set on Windows only")
class ScriptOnWindows(HookCase):
    """AC-5: the script as agy starts it, on the platform itself. `git` is found first in a
    directory of the test's own, which holds an empty file of the given name."""

    def hook(self, line, git="git.exe"):
        bin_dir = os.path.join(self.tmp, "bin " + git)
        os.makedirs(bin_dir, exist_ok=True)
        with open(os.path.join(bin_dir, git), "wb"):
            pass
        policy_path = os.path.join(self.home, "policy.json")
        with open(policy_path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(self.policy, fh)
        env = dict(os.environ)
        env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
        env["PATHEXT"] = ".COM;.EXE;.BAT;.CMD"
        res = subprocess.run(
            [sys.executable, "-I", HOOK, policy_path],
            input=json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": line}}}),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=self.tmp,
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
