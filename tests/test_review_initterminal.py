"""Acceptance tests for feature/init-ask-author with real processes: `python revali.py init`
started with a pipe, the null device or a pseudo-terminal as its standard input, and the
suite itself started from a pseudo-terminal.

AC-1 in a terminal the answer typed chooses the tools
AC-3 end of input at the question: exit 1, nothing written
AC-4 no question for a pipe, the null device, or `--author` in a terminal
AC-5 outside a git working tree init ends in a terminal without waiting for an answer
AC-6 the suite's standard input is not the terminal it was started from, so a test that
     runs init without `--author` ends without an answer

The pseudo-terminal tests need POSIX; they are skipped elsewhere. On Windows the same
commands run with a console of their own (hidden) as standard input: nothing is typed on
it, so those tests tell a command that waits at the question from one that ends by itself.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK, project_init
from tests.helpers import ROOT
from tests.test_init import InitCase

REVALI = os.path.join(ROOT, "revali.py")
LIMIT = 180  # seconds: a child that waits for an answer nobody types is killed then
# a test of the suite that runs `init` without --author
PLAIN_INIT = "tests.test_init.WritesWhatIsMissing.test_an_empty_repository_gets_every_file"
POSIX = os.name == "posix"
WINDOWS = os.name == "nt"
CONSOLE_LIMIT = 120  # seconds a command on the Windows console may take to end by itself
ASKED_GRACE = 3  # seconds a command stays alive after its question to count as waiting

# Run by `run_on_console` in a console of its own: starts the command with that console as
# its standard input and reports, as one JSON line, whether the command ended (its exit
# code) or was still waiting. Arguments: the file the command's output goes to, the seconds
# it may take, the seconds it may stay alive after printing past its first line, the command.
CONSOLE_DRIVER = r"""
import json
import subprocess
import sys
import time


def printed_past_the_first_line(path):
    try:
        with open(path, "rb") as fh:
            return bool(fh.read().partition(b"\n")[2].strip())
    except OSError:
        return False


def main():
    out_path, limit, grace = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
    result = {"setup": "", "code": None, "waiting": False}
    try:
        conin = open("CONIN$", "rb", buffering=0)
    except OSError as exc:
        result["setup"] = "no console input here (%s)" % exc
        print(json.dumps(result))
        return
    with conin, open(out_path, "wb") as out:
        proc = subprocess.Popen(sys.argv[4:], stdin=conin, stdout=out, stderr=subprocess.STDOUT)
        end = time.monotonic() + limit
        seen = False
        while proc.poll() is None and time.monotonic() < end:
            time.sleep(0.05)
            if not seen and printed_past_the_first_line(out_path):
                seen = True
                end = min(end, time.monotonic() + grace)
        if proc.poll() is None:
            result["waiting"] = True
            proc.kill()
            proc.wait()
        else:
            result["code"] = proc.returncode
    print(json.dumps(result))


main()
"""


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


def run_on_console(argv, cwd, grace=None):
    """Windows: run `argv` with a hidden console of its own as its standard input, on which
    nobody types. (exit code, output, waiting): `waiting` says the command had not ended
    after CONSOLE_LIMIT seconds, or `grace` seconds after it printed past its first line,
    and was killed; the exit code is None then. Skips where no such console can be had."""
    limit = float(CONSOLE_LIMIT)
    tmp = tempfile.mkdtemp(prefix="revali console ")
    try:
        driver = os.path.join(tmp, "console_driver.py")
        with open(driver, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(CONSOLE_DRIVER)
        out_path = os.path.join(tmp, "console.out")
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
        alive = limit if grace is None else float(grace)
        head = [sys.executable, driver, out_path, str(limit), str(alive)]
        try:
            proc = subprocess.Popen(
                head + list(argv),
                cwd=cwd,
                env=child_env(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NEW_CONSOLE,
                startupinfo=startup,
            )
        except OSError as exc:
            raise unittest.SkipTest("no console of its own here (%s)" % exc) from exc
        status, report = finish(proc)
        lines = report.strip().splitlines()
        if status != 0 or not lines:
            raise AssertionError("the console driver ended with %r: %s" % (status, report))
        result = json.loads(lines[-1])
        if result["setup"]:
            raise unittest.SkipTest(result["setup"])
        with open(out_path, "r", encoding="utf-8", errors="replace") as fh:
            out = fh.read()
        return result["code"], out, result["waiting"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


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


@unittest.skipUnless(WINDOWS, "a console needs Windows")
class OnAWindowsConsole(RealInit):
    """AC-1, AC-4, AC-5 with a real console as standard input."""

    def test_it_asks_before_any_file_and_waits_for_the_answer(self):
        code, out, waiting = run_on_console(self.init_argv(), self.repo, grace=ASKED_GRACE)
        self.assertTrue(waiting, "init ended (exit %r) without an answer: %s" % (code, out))
        # less the `repo: <path>` line: the path may hold any word
        question = "\n".join(ln for ln in out.splitlines() if not ln.startswith("repo: "))
        for name in project_init.AUTHOR_TOOLS:
            self.assertRegex(question, r"\b%s\b" % re.escape(name))
        self.assertNotIn("wrote ", question)
        self.assertEqual(self.entries(), [".git", "README.md"])

    def test_the_flag_ends_without_an_answer(self):
        code, out, waiting = run_on_console(self.init_argv("--author", "agy"), self.repo)
        self.assertFalse(waiting, out)
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(self.exists("GEMINI.md"), out)
        self.assertFalse(self.exists("CLAUDE.md"), out)

    def test_outside_a_repository_it_ends_without_an_answer(self):
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": self.tmp}):
            code, out, waiting = run_on_console(self.init_argv(), plain)
        self.assertFalse(waiting, out)
        self.assertEqual(code, EXIT_ERROR, out)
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

    @unittest.skipUnless(WINDOWS, "a console needs Windows")
    def test_unittest_started_from_a_windows_console_does_not_wait(self):
        argv = [sys.executable, "-m", "unittest", PLAIN_INIT]
        status, out, waiting = run_on_console(argv, ROOT)
        self.assertFalse(waiting, out)
        self.assertEqual(status, 0, out)
        self.assertRegex(out, r"Ran 1 tests? in")
