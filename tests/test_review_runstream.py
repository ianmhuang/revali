"""Reviewer acceptance tests for feature/engine-seam-2: AC-4, `procs.run_stream`.
A command's standard output reaches a callback line by line, the callback may stop the
command, standard input comes from a string, and a timeout or a cancel raises as `procs.run`
does with the output read so far on the error. Round 2 adds what round 1 found: a callback
that raises leaves no command behind, and a command that closed its standard output is
waited for as `procs.run` waits. Real child processes (this interpreter)."""

import os
import sys
import tempfile
import threading
import time
import unittest

from revali import procs

PY = sys.executable
LIMIT_S = 120  # no test waits this long; it only keeps a broken run_stream from hanging
PROMPT_S = 40  # a stopped command returns well inside this; the ticker alone runs 60 s

TICKER = (
    "import os, sys, time\n"
    "print('pid', os.getpid(), flush=True)\n"
    "for i in range(600):\n"
    "    print('tick', i, flush=True)\n"
    "    time.sleep(0.1)\n"
)


def gone(pid, wait_s=20.0):
    """Whether the process has ended, giving it `wait_s` to do so."""
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if not procs.pid_alive(pid):
            return True
        time.sleep(0.1)
    return not procs.pid_alive(pid)


class Lines:
    """An `on_line` that records what it is given and answers True at `stop_at`."""

    def __init__(self, stop_at=None, cancel_at=None, cancel=None):
        self.seen = []
        self.stop_at, self.cancel_at, self.cancel = stop_at, cancel_at, cancel

    def __call__(self, line):
        self.seen.append(line)
        if self.cancel_at is not None and line == self.cancel_at:
            self.cancel.set()
        return self.stop_at is not None and line == self.stop_at

    def pid(self):
        return int(self.seen[0].split()[1])


class ToTheEnd(unittest.TestCase):
    """AC-4: a command that runs to its end"""

    def test_each_line_reaches_the_callback_without_its_ending(self):
        code = r"import sys; sys.stdout.buffer.write(b'one\r\ntwo\n\nlast'); sys.stdout.flush()"
        lines = Lines()
        res = procs.run_stream([PY, "-c", code], lines, timeout=LIMIT_S)
        self.assertEqual(lines.seen, ["one", "two", "", "last"])
        self.assertEqual(res.returncode, 0)
        self.assertTrue(res.ok)
        self.assertFalse(res.stopped)
        self.assertEqual(res.stdout.splitlines(), lines.seen)

    def test_standard_input_is_fed_from_a_string(self):
        code = (
            "import sys\n"
            "data = sys.stdin.read()\n"
            "print(len(data))\n"
            "print(data.splitlines()[-1])\n"
        )
        last = "last line: héllo ✓"
        text = "x" * 300000 + "\n" + last + "\n"  # more than a pipe holds at once
        lines = Lines()
        res = procs.run_stream([PY, "-c", code], lines, input_text=text, timeout=LIMIT_S)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(lines.seen, [str(len(text)), last])

    def test_without_input_the_command_reads_an_empty_standard_input(self):
        code = "import sys; print(len(sys.stdin.read()))"
        lines = Lines()
        res = procs.run_stream([PY, "-c", code], lines, timeout=LIMIT_S)
        self.assertEqual(lines.seen, ["0"])
        self.assertEqual(res.returncode, 0)

    def test_a_failing_command_does_not_raise_and_keeps_its_standard_error(self):
        code = "import sys; print('said'); sys.stderr.write('oops'); sys.exit(3)"
        lines = Lines()
        res = procs.run_stream([PY, "-c", code], lines, timeout=LIMIT_S)
        self.assertEqual(lines.seen, ["said"])
        self.assertEqual(res.returncode, 3)
        self.assertFalse(res.ok)
        self.assertFalse(res.stopped)
        self.assertEqual(res.stderr, "oops")

    def test_the_working_directory_and_the_environment_are_the_callers(self):
        code = "import os; print(os.path.basename(os.getcwd())); print(os.environ['SEAM_TWO'])"
        lines = Lines()
        with tempfile.TemporaryDirectory(prefix="revali stream ") as tmp:
            here = os.path.join(tmp, "here")
            os.makedirs(here)
            res = procs.run_stream(
                [PY, "-c", code], lines, cwd=here, env={"SEAM_TWO": "given"}, timeout=LIMIT_S
            )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(lines.seen, ["here", "given"])


class Stopped(unittest.TestCase):
    """AC-4: the callback stops the command"""

    def test_the_callback_stops_the_command(self):
        lines = Lines(stop_at="tick 3")
        started = time.monotonic()
        res = procs.run_stream([PY, "-c", TICKER], lines, timeout=LIMIT_S)
        self.assertLess(time.monotonic() - started, PROMPT_S)
        self.assertTrue(res.stopped)
        self.assertEqual(lines.seen[-1], "tick 3")  # nothing is handed over after the stop
        self.assertEqual(lines.seen[1:], ["tick 0", "tick 1", "tick 2", "tick 3"])
        self.assertIn("tick 3", res.stdout)
        self.assertNotIn("tick 300", res.stdout)
        self.assertTrue(gone(lines.pid()), "the command still runs after it was stopped")

    def test_a_command_that_ends_on_its_own_is_not_stopped(self):
        lines = Lines(stop_at="never said")
        res = procs.run_stream([PY, "-c", "print('a'); print('b')"], lines, timeout=LIMIT_S)
        self.assertFalse(res.stopped)
        self.assertEqual(lines.seen, ["a", "b"])

    def test_a_stop_while_the_input_is_still_unread(self):
        lines = Lines(stop_at="tick 1")
        started = time.monotonic()
        res = procs.run_stream([PY, "-c", TICKER], lines, input_text="y" * 2000000, timeout=LIMIT_S)
        self.assertLess(time.monotonic() - started, PROMPT_S)
        self.assertTrue(res.stopped)
        self.assertTrue(gone(lines.pid()), "the command still runs after it was stopped")


class Raised(unittest.TestCase):
    """AC-4: a timeout or a cancel raises as procs.run does, with the output read so far"""

    def test_a_timeout_carries_what_was_read(self):
        lines = Lines()
        started = time.monotonic()
        with self.assertRaises(procs.ProcTimeout) as cm:
            procs.run_stream([PY, "-c", TICKER], lines, timeout=5.0)
        self.assertLess(time.monotonic() - started, PROMPT_S)
        self.assertIsInstance(cm.exception, procs.ProcError)
        self.assertIn("tick 0", cm.exception.stdout)
        self.assertNotIn("tick 300", cm.exception.stdout)
        self.assertEqual(cm.exception.stdout.splitlines()[: len(lines.seen)], lines.seen)
        self.assertTrue(gone(lines.pid()), "the command still runs after its timeout")

    def test_a_timeout_carries_the_standard_error_too(self):
        code = (
            "import sys, time\n"
            "sys.stderr.write('warned\\n')\n"
            "sys.stderr.flush()\n"
            "print('began', flush=True)\n"
            "time.sleep(60)\n"
        )
        with self.assertRaises(procs.ProcTimeout) as cm:
            procs.run_stream([PY, "-c", code], Lines(), timeout=5.0)
        self.assertIn("began", cm.exception.stdout)
        self.assertIn("warned", cm.exception.stderr)

    def test_a_cancel_carries_what_was_read(self):
        cancel = threading.Event()
        lines = Lines(cancel_at="tick 2", cancel=cancel)
        started = time.monotonic()
        with self.assertRaises(procs.ProcCancelled) as cm:
            procs.run_stream([PY, "-c", TICKER], lines, timeout=LIMIT_S, cancel=cancel)
        self.assertLess(time.monotonic() - started, PROMPT_S)
        self.assertIsInstance(cm.exception, procs.ProcError)
        self.assertIn("tick 2", cm.exception.stdout)
        self.assertNotIn("tick 300", cm.exception.stdout)
        self.assertTrue(gone(lines.pid()), "the command still runs after the cancel")

    def test_a_cancel_from_another_thread_while_the_command_is_silent(self):
        cancel = threading.Event()
        lines = Lines()
        timer = threading.Timer(5.0, cancel.set)
        timer.start()
        self.addCleanup(timer.cancel)
        code = "import time; print('quiet now', flush=True); time.sleep(60)"
        started = time.monotonic()
        with self.assertRaises(procs.ProcCancelled) as cm:
            procs.run_stream([PY, "-c", code], lines, timeout=LIMIT_S, cancel=cancel)
        self.assertLess(time.monotonic() - started, PROMPT_S)
        self.assertIn("quiet now", cm.exception.stdout)

    def test_cancelled_before_it_starts_the_command_never_runs(self):
        cancel = threading.Event()
        cancel.set()
        lines = Lines()
        with tempfile.TemporaryDirectory(prefix="revali stream ") as tmp:
            marker = os.path.join(tmp, "ran")
            code = "import sys; open(sys.argv[1], 'w').close(); print('ran')"
            with self.assertRaises(procs.ProcCancelled):
                procs.run_stream([PY, "-c", code, marker], lines, timeout=LIMIT_S, cancel=cancel)
            time.sleep(0.5)
            self.assertFalse(os.path.exists(marker))
        self.assertEqual(lines.seen, [])

    def test_an_unset_cancel_changes_nothing(self):
        lines = Lines()
        res = procs.run_stream(
            [PY, "-c", "print('done')"], lines, timeout=LIMIT_S, cancel=threading.Event()
        )
        self.assertEqual((res.returncode, res.stopped, lines.seen), (0, False, ["done"]))


class Raising(Lines):
    """An `on_line` that raises `error` at the line `at`."""

    def __init__(self, error, at):
        super().__init__()
        self.error, self.at = error, at

    def __call__(self, line):
        super().__call__(line)
        if line == self.at:
            raise self.error("cannot take %s" % line)
        return False


class CallbackRaises(unittest.TestCase):
    """AC-4 (round 1 F1): a callback that raises leaves no command behind, as `procs.run`
    leaves none on an exception"""

    def test_the_command_is_ended_before_the_exception_leaves(self):
        for error in (ValueError, KeyboardInterrupt):
            with self.subTest(error=error.__name__):
                lines = Raising(error, "tick 2")
                started = time.monotonic()
                with self.assertRaises(error):
                    procs.run_stream([PY, "-c", TICKER], lines, timeout=LIMIT_S)
                self.assertLess(time.monotonic() - started, PROMPT_S)
                self.assertEqual(lines.seen[-1], "tick 2")  # nothing is handed over after it
                self.assertTrue(gone(lines.pid()), "the command still runs after the exception")


# says its pid and a line, closes its standard output, then runs on for argv[1] seconds and
# ends with the exit code argv[2] (os._exit: nothing is flushed to the closed output)
LINGERS = (
    "import os, sys, time\n"
    "print('pid', os.getpid(), flush=True)\n"
    "print('up', flush=True)\n"
    "os.close(1)\n"
    "time.sleep(float(sys.argv[1]))\n"
    "os._exit(int(sys.argv[2]))\n"
)


class CancelAfter(Lines):
    """An `on_line` that sets `cancel` a moment after the line `at`."""

    def __init__(self, cancel, at, delay_s):
        super().__init__()
        self.at = at
        self.timer = threading.Timer(delay_s, cancel.set)

    def __call__(self, line):
        super().__call__(line)
        if line == self.at:
            self.timer.start()
        return False


class OutputClosed(unittest.TestCase):
    """AC-4 (round 1 F2): a command whose standard output closed while it runs on is waited
    for as `procs.run` waits: to its own end, to the timeout, or to a cancel"""

    def test_it_runs_to_its_own_end(self):
        lines = Lines()
        res = procs.run_stream([PY, "-c", LINGERS, "7", "4"], lines, timeout=LIMIT_S)
        self.assertEqual(lines.seen[1:], ["up"])
        self.assertEqual(res.returncode, 4)  # its own exit code, not a kill's
        self.assertFalse(res.stopped)
        self.assertGreaterEqual(res.duration, 6.0)

    def test_the_timeout_still_raises(self):
        lines = Lines()
        started = time.monotonic()
        with self.assertRaises(procs.ProcTimeout) as cm:
            procs.run_stream([PY, "-c", LINGERS, "90", "0"], lines, timeout=8.0)
        self.assertLess(time.monotonic() - started, PROMPT_S)
        self.assertIn("up", cm.exception.stdout)
        self.assertTrue(gone(lines.pid()), "the command still runs after its timeout")

    def test_a_cancel_still_raises(self):
        cancel = threading.Event()
        lines = CancelAfter(cancel, "up", 2.0)
        self.addCleanup(lines.timer.cancel)
        started = time.monotonic()
        with self.assertRaises(procs.ProcCancelled) as cm:
            procs.run_stream([PY, "-c", LINGERS, "90", "0"], lines, timeout=LIMIT_S, cancel=cancel)
        self.assertLess(time.monotonic() - started, PROMPT_S)
        self.assertIn("up", cm.exception.stdout)
        self.assertTrue(gone(lines.pid()), "the command still runs after the cancel")


if __name__ == "__main__":
    unittest.main()
