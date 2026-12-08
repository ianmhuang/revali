"""Acceptance tests for feature/init-ask-author with real processes: `python revali.py init`
started with a pipe, the null device or a pseudo-terminal as its standard input, and the
suite itself started from a pseudo-terminal.

AC-1 in a terminal the answer typed chooses the tools
AC-3 end of input at the question: exit 1, nothing written
AC-4 no question for a pipe, the null device, or `--author` in a terminal
AC-5 outside a git working tree init ends in a terminal without waiting for an answer
AC-6 the suite's standard input is not the terminal it was started from, so a test that
     runs init without `--author` ends without an answer

The pseudo-terminal tests need POSIX; they are skipped elsewhere.
"""

import os
import subprocess
import sys
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK
from tests.helpers import ROOT
from tests.test_init import InitCase

REVALI = os.path.join(ROOT, "revali.py")
LIMIT = 180  # seconds: a child that waits for an answer nobody types is killed then
# a test of the suite that runs `init` without --author
PLAIN_INIT = "tests.test_init.WritesWhatIsMissing.test_an_empty_repository_gets_every_file"
POSIX = os.name == "posix"


def child_env():
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    for name in ("RUN_PARALLEL_SHARD", "RUN_PARALLEL_JOBS"):  # this run's, not the child's
        env.pop(name, None)
    return env


def finish(proc, typed=None):
    """(exit code, output); the code is None when the child had to be killed."""
    try:
        out, _ = proc.communicate(typed, timeout=LIMIT)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        proc.kill()
        out, _ = proc.communicate()
        code = None
    return code, out.decode("utf-8", errors="replace")


def run_piped(argv, cwd, typed):
    """Run with standard input a pipe holding `typed`, or the null device for None."""
    proc = subprocess.Popen(
        argv,
        cwd=cwd,
        env=child_env(),
        stdin=subprocess.DEVNULL if typed is None else subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    return finish(proc, typed)


def run_in_terminal(argv, cwd, typed=b""):
    """Run with standard input a pseudo-terminal on which `typed` was typed."""
    try:
        import pty

        master, slave = pty.openpty()
    except (ImportError, OSError) as exc:
        raise unittest.SkipTest("no pseudo-terminal here (%s)" % exc) from exc
    try:
        try:
            proc = subprocess.Popen(
                argv,
                cwd=cwd,
                env=child_env(),
                stdin=slave,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
        finally:
            os.close(slave)
        if typed:
            os.write(master, typed)
        return finish(proc)
    finally:
        os.close(master)


class RealInit(InitCase):
    def entries(self):
        return sorted(os.listdir(self.repo))

    def init_argv(self, *flags):
        return [sys.executable, REVALI, "init"] + list(flags)


class NotATerminal(RealInit):
    """AC-4."""

    def test_a_pipe_holding_an_answer_is_not_read(self):
        code, out = run_piped(self.init_argv(), self.repo, b"agy\n")
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(self.exists("CLAUDE.md"), out)
        self.assertFalse(self.exists("GEMINI.md"), out)

    def test_the_null_device(self):
        code, out = run_piped(self.init_argv(), self.repo, None)
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(self.exists("CLAUDE.md"), out)
        self.assertFalse(self.exists("GEMINI.md"), out)

    def test_the_output_is_that_of_the_flag(self):
        code, piped = run_piped(self.init_argv(), self.repo, b"agy\n")
        self.assertEqual(code, EXIT_OK, piped)
        for name in self.entries():
            if name not in (".git", "README.md", ".github"):
                os.remove(os.path.join(self.repo, name))
        os.remove(os.path.join(self.repo, ".github", "release.yml"))
        code, flagged = run_piped(self.init_argv("--author", "claude"), self.repo, None)
        self.assertEqual(code, EXIT_OK, flagged)
        self.assertEqual(piped, flagged)


@unittest.skipUnless(POSIX, "a pseudo-terminal needs POSIX")
class InATerminal(RealInit):
    """AC-1, AC-2, AC-3, AC-4, AC-5 on a pseudo-terminal."""

    def test_the_answer_typed_chooses_the_tool(self):
        code, out = run_in_terminal(self.init_argv(), self.repo, b"agy\n")
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(self.exists("GEMINI.md"), out)
        self.assertFalse(self.exists("CLAUDE.md"), out)

    def test_several_names(self):
        code, out = run_in_terminal(self.init_argv(), self.repo, b"agy, claude\n")
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(self.exists("GEMINI.md"), out)
        self.assertTrue(self.exists("CLAUDE.md"), out)

    def test_enter_is_the_default(self):
        code, out = run_in_terminal(self.init_argv(), self.repo, b"\n")
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(self.exists("CLAUDE.md"), out)
        self.assertFalse(self.exists("GEMINI.md"), out)

    def test_an_unknown_name_then_a_known_one(self):
        code, out = run_in_terminal(self.init_argv(), self.repo, b"vim\nagy\n")
        self.assertEqual(code, EXIT_OK, out)
        self.assertRegex(out, r"\bvim\b")
        self.assertTrue(self.exists("GEMINI.md"), out)
        self.assertFalse(self.exists("CLAUDE.md"), out)

    def test_ctrl_d_ends_init_with_nothing_written(self):
        code, out = run_in_terminal(self.init_argv(), self.repo, b"\x04")
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertNotIn("Traceback", out)
        self.assertEqual(self.entries(), [".git", "README.md"])

    def test_the_flag_ends_without_an_answer(self):
        code, out = run_in_terminal(self.init_argv("--author", "agy"), self.repo)
        self.assertEqual(code, EXIT_OK, "killed while waiting" if code is None else out)
        self.assertTrue(self.exists("GEMINI.md"), out)
        self.assertFalse(self.exists("CLAUDE.md"), out)

    def test_outside_a_repository_it_ends_without_an_answer(self):
        # AC-5 with a real terminal: the error, and no wait for an answer
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        env = {"GIT_CEILING_DIRECTORIES": self.tmp}
        with mock.patch.dict(os.environ, env):
            code, out = run_in_terminal(self.init_argv(), plain)
        self.assertEqual(code, EXIT_ERROR, "killed while waiting" if code is None else out)
        self.assertEqual(os.listdir(plain), [])


class SuiteInput(unittest.TestCase):
    """AC-6."""

    def test_the_tests_do_not_read_the_process_standard_input(self):
        # however the suite was started, with a terminal or without one
        self.assertIsNot(sys.stdin, sys.__stdin__)
        self.assertFalse(sys.stdin.isatty())
        self.assertEqual(sys.stdin.readline(), "", "a read ends at once, with end of input")

    @unittest.skipUnless(POSIX, "a pseudo-terminal needs POSIX")
    def test_importing_the_tests_takes_the_terminal_away(self):
        code = "import sys; print(sys.stdin.isatty()); import tests; print(sys.stdin.isatty())"
        status, out = run_in_terminal([sys.executable, "-c", code], ROOT)
        self.assertEqual(status, 0, out)
        self.assertEqual(out.split(), ["True", "False"], out)

    @unittest.skipUnless(POSIX, "a pseudo-terminal needs POSIX")
    def test_unittest_started_from_a_terminal_does_not_wait(self):
        status, out = run_in_terminal([sys.executable, "-m", "unittest", PLAIN_INIT], ROOT)
        self.assertEqual(status, 0, "killed while waiting" if status is None else out)
        self.assertRegex(out, r"Ran 1 tests? in")
        self.assertIn("OK", out)

    @unittest.skipUnless(POSIX, "a pseudo-terminal needs POSIX")
    def test_run_parallel_started_from_a_terminal_does_not_wait(self):
        argv = [sys.executable, os.path.join(ROOT, "tests", "run_parallel.py"), "-j", "1"]
        status, out = run_in_terminal(argv + [PLAIN_INIT], ROOT)
        self.assertEqual(status, 0, "killed while waiting" if status is None else out)
        self.assertRegex(out, r"Ran 1 tests? in")
        self.assertIn("OK", out)
