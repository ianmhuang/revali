"""Reviewer acceptance tests for fix/local-merged-output, AC-1, AC-2 and AC-4.

AC-1: a `local` runner step that writes to standard error and standard output in turn, every
line flushed, gives a StepResult whose `text` has the lines in the order written and whose
`stderr` is empty. AC-2: the step log `<label>-<name>.log` holds that same ordered output
after its `$ <cmd>` and `(exit N)` lines. AC-4: `procs.run_shell` without the option keeps
the two streams apart and hands `subprocess.run` `capture_output=True`; a step that times out
is reported as timed out with no output.

The sessions are real: a worktree of the fixture repository and a child Python. On the base
branch `text` is all of standard output followed by all of standard error, so the order
cases fail there, and `run_shell` has no `merge_stderr` option."""

import os
import subprocess
import tempfile
import unittest
from unittest import mock

from revali import procs
from revali.config import PlatformCfg
from revali.runners import LocalRunner
from tests.fixtures.make_sample_repo import PY
from tests.helpers import RepoCase, git, rmtree_force

LABEL = "validate-r1"
ROUNDS = 6

# standard error first, then standard output, in turn; every line flushed
TURNS = """import sys

code = int(sys.argv[1])
for i in range(%d):
    print("E%%d on stderr" %% i, file=sys.stderr, flush=True)
    print("O%%d on stdout" %% i, flush=True)
sys.exit(code)
""" % ROUNDS
ERR_LINES = ["E%d on stderr" % i for i in range(ROUNDS)]
OUT_LINES = ["O%d on stdout" % i for i in range(ROUNDS)]
WRITTEN = [line for pair in zip(ERR_LINES, OUT_LINES, strict=True) for line in pair]

ONLY_STDERR = """import sys

print("first complaint", file=sys.stderr, flush=True)
print("second complaint", file=sys.stderr, flush=True)
sys.exit(2)
"""


class LocalSession(RepoCase):
    """One session of the real local runner on the fixture repository's HEAD."""

    def session(self, steps, extra):
        self.logs = os.path.join(self.tmp, "session logs")
        head = git(["rev-parse", "HEAD"], self.repo).strip()
        runner = LocalRunner(PlatformCfg(runner="local", command_timeout_min=1))
        return runner.run(self.repo, head, steps, extra, self.logs, LABEL)

    def log_lines(self, name):
        path = os.path.join(self.logs, "%s-%s.log" % (LABEL, name))
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read().splitlines()

    # --- AC-1 -----------------------------------------------------------------------------

    def test_a_failed_step_has_its_lines_in_the_order_written(self):
        cmd = PY + " turns.py 4"
        report = self.session([("test", cmd)], {"turns.py": TURNS})
        step = report.failed
        self.assertIsNotNone(step)
        self.assertEqual(step.name, "test")
        self.assertEqual(step.returncode, 4)
        self.assertFalse(step.timed_out)
        self.assertEqual(step.text.splitlines(), WRITTEN)
        self.assertEqual(step.stderr, "")

    def test_a_passing_step_has_its_lines_in_the_order_written(self):
        report = self.session([("test", PY + " turns.py 0")], {"turns.py": TURNS})
        self.assertTrue(report.ok)
        step = report.step("test")
        self.assertEqual(step.text.splitlines(), WRITTEN)
        self.assertEqual(step.stderr, "")

    def test_output_on_standard_error_alone_is_in_text_and_stderr_is_empty(self):
        report = self.session([("test", PY + " grumble.py")], {"grumble.py": ONLY_STDERR})
        step = report.failed
        self.assertEqual(step.returncode, 2)
        self.assertEqual(step.text.splitlines(), ["first complaint", "second complaint"])
        self.assertEqual(step.stderr, "")

    def test_every_step_of_a_session_keeps_its_own_order(self):
        steps = [("test", PY + " turns.py 0"), ("new_test", PY + " turns.py 1")]
        report = self.session(steps, {"turns.py": TURNS})
        self.assertEqual([s.name for s in report.steps], ["test", "new_test"])
        self.assertEqual(report.failed.name, "new_test")
        for step in report.steps:
            self.assertEqual(step.text.splitlines(), WRITTEN, step.name)
            self.assertEqual(step.stderr, "", step.name)

    # --- AC-2 -----------------------------------------------------------------------------

    def test_the_step_log_holds_the_same_order_after_its_two_lines(self):
        cmd = PY + " turns.py 4"
        report = self.session([("test", cmd)], {"turns.py": TURNS})
        step = report.failed
        self.assertEqual(step.log_path, os.path.join(self.logs, "%s-test.log" % LABEL))
        lines = self.log_lines("test")
        self.assertEqual(lines[0], "$ " + cmd)
        self.assertEqual(lines[1], "(exit 4)")
        self.assertEqual([ln for ln in lines[2:] if ln], WRITTEN)
        # the log's end is what the step printed last, whichever stream it took
        self.assertEqual(lines[-1], OUT_LINES[-1])

    def test_the_log_of_a_passing_step_holds_the_same_order(self):
        cmd = PY + " turns.py 0"
        self.session([("test", cmd)], {"turns.py": TURNS})
        lines = self.log_lines("test")
        self.assertEqual(lines[0], "$ " + cmd)
        self.assertEqual(lines[1], "(exit 0)")
        self.assertEqual([ln for ln in lines[2:] if ln], WRITTEN)

    # --- AC-4: the timeout path -----------------------------------------------------------

    def test_a_step_that_times_out_is_reported_as_timed_out_with_no_output(self):
        real = subprocess.run
        shell_calls = []

        def run(cmd, **kw):
            if kw.get("shell"):  # the step; git keeps running for real
                shell_calls.append(kw)
                raise subprocess.TimeoutExpired(cmd, kw.get("timeout"), output="half a line")
            return real(cmd, **kw)

        with mock.patch("subprocess.run", run):
            report = self.session(
                [("test", PY + " turns.py 0"), ("new_test", PY + " turns.py 0")],
                {"turns.py": TURNS},
            )
        self.assertEqual(len(shell_calls), 1)  # the session stops at the step that timed out
        self.assertEqual(shell_calls[0].get("timeout"), 60)
        self.assertEqual([s.name for s in report.steps], ["test"])
        step = report.failed
        self.assertTrue(step.timed_out)
        self.assertFalse(step.ok)
        self.assertEqual(step.text, "")
        self.assertIn("timed out", "\n".join(self.log_lines("test")))


class RunShell(unittest.TestCase):
    """AC-4: the lint line, the formatter and the reviewer's lint call `run_shell` without the
    option and keep their two streams; with it the two are one, in the order written."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="revali streams ")
        self.addCleanup(rmtree_force, self.dir)
        with open(os.path.join(self.dir, "turns.py"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(TURNS)

    def test_without_the_option_the_streams_stay_apart(self):
        res = procs.run_shell(PY + " turns.py 4", cwd=self.dir, timeout=60)
        self.assertEqual(res.returncode, 4)
        self.assertEqual(res.stdout.splitlines(), OUT_LINES)
        self.assertEqual(res.stderr.splitlines(), ERR_LINES)

    def test_with_the_option_there_is_one_stream_in_the_order_written(self):
        res = procs.run_shell(PY + " turns.py 4", cwd=self.dir, timeout=60, merge_stderr=True)
        self.assertEqual(res.returncode, 4)
        self.assertEqual(res.stdout.splitlines(), WRITTEN)
        self.assertEqual(res.stderr, "")
        self.assertEqual(res.text.splitlines(), WRITTEN)

    def recorded(self, **opts):
        """The keyword arguments `run_shell` hands to subprocess.run, and its result."""
        calls = []

        def run(cmd, **kw):
            calls.append((cmd, kw))
            return subprocess.CompletedProcess(cmd, 0, "out\n", "err\n")

        with mock.patch("subprocess.run", run):
            res = procs.run_shell("make lint", cwd=self.dir, timeout=7, **opts)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "make lint")
        return calls[0][1], res

    def test_without_the_option_the_call_is_what_it_was(self):
        for opts in ({}, {"merge_stderr": False}):
            with self.subTest(opts=opts):
                kw, res = self.recorded(**opts)
                self.assertIs(kw.get("capture_output"), True)
                self.assertNotIn("stdout", kw)
                self.assertNotIn("stderr", kw)
                self.assertTrue(kw.get("shell"))
                self.assertEqual(kw.get("cwd"), self.dir)
                self.assertEqual(kw.get("timeout"), 7)
                self.assertTrue(kw.get("text"))
                self.assertEqual(kw.get("encoding"), "utf-8")
                self.assertEqual(kw.get("errors"), "replace")
                self.assertEqual((res.stdout, res.stderr), ("out\n", "err\n"))

    def test_a_timeout_is_a_proc_timeout_with_and_without_the_option(self):
        def run(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))

        for opts in ({}, {"merge_stderr": True}):
            with self.subTest(opts=opts):
                with mock.patch("subprocess.run", run):
                    with self.assertRaises(procs.ProcTimeout):
                        procs.run_shell("sleep 100", timeout=1, **opts)


if __name__ == "__main__":
    unittest.main()
