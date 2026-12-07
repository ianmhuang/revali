"""Review tests for feature/agy-read-limits, AC-1: `procs.run_stream` ends its command once
when it times out or is cancelled, and still ends it (once) when the callback raises a
`ProcError` of its own. The criterion names `_end`, so its calls are counted through a
wrapper that still runs it. The commands are real child processes (this interpreter)."""

import sys
import threading
import time
import unittest
from unittest import mock

from revali import procs

PY = sys.executable
LIMIT_S = 120  # no test waits this long; it only keeps a broken run_stream from hanging
PROMPT_S = 40  # an ended command returns well inside this; the ticker alone runs 60 s

TICKER = (
    "import os, sys, time\n"
    "print('pid', os.getpid(), flush=True)\n"
    "for i in range(600):\n"
    "    print('tick', i, flush=True)\n"
    "    time.sleep(0.1)\n"
)

# says its pid and a line, closes its standard output, then runs on
LINGERS = (
    "import os, time\n"
    "print('pid', os.getpid(), flush=True)\n"
    "print('up', flush=True)\n"
    "os.close(1)\n"
    "time.sleep(90)\n"
)

# says its pid and a line, then stays silent with its standard output open
SILENT = (
    "import os, time\n"
    "print('pid', os.getpid(), flush=True)\n"
    "print('quiet now', flush=True)\n"
    "time.sleep(90)\n"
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
    """An `on_line` that records its lines; at the line `at` it sets `cancel`, starts
    `timer` or raises `error`, whichever it was given."""

    def __init__(self, at=None, cancel=None, timer=None, error=None):
        self.seen = []
        self.at, self.cancel, self.timer, self.error = at, cancel, timer, error

    def __call__(self, line):
        self.seen.append(line)
        if self.at is not None and line == self.at:
            if self.cancel is not None:
                self.cancel.set()
            if self.timer is not None:
                self.timer.start()
            if self.error is not None:
                raise self.error
        return False

    def pid(self):
        return int(self.seen[0].split()[1])


class EndCase(unittest.TestCase):
    def raised(self, expected, code, lines, **kw):
        """What `run_stream` raised, and how many times it called `_end` on the way."""
        started = time.monotonic()
        with mock.patch.object(procs, "_end", wraps=procs._end) as end:
            with self.assertRaises(expected) as cm:
                procs.run_stream([PY, "-c", code], lines, **kw)
        self.assertLess(time.monotonic() - started, PROMPT_S)
        return cm.exception, end.call_count


class TimedOut(EndCase):
    """AC-1: a timeout ends the command once"""

    def test_while_the_command_writes_lines(self):
        lines = Lines()
        exc, ends = self.raised(procs.ProcTimeout, TICKER, lines, timeout=5.0)
        self.assertEqual(ends, 1)
        self.assertIn("tick 0", exc.stdout)  # the error still carries what was read
        self.assertTrue(gone(lines.pid()), "the command still runs after its timeout")

    def test_after_the_command_closed_its_standard_output(self):
        lines = Lines()
        exc, ends = self.raised(procs.ProcTimeout, LINGERS, lines, timeout=6.0)
        self.assertEqual(ends, 1)
        self.assertIn("up", exc.stdout)
        self.assertTrue(gone(lines.pid()), "the command still runs after its timeout")


class Cancelled(EndCase):
    """AC-1: a cancel ends the command once"""

    def test_a_cancel_set_by_the_callback(self):
        cancel = threading.Event()
        lines = Lines(at="tick 2", cancel=cancel)
        exc, ends = self.raised(procs.ProcCancelled, TICKER, lines, timeout=LIMIT_S, cancel=cancel)
        self.assertEqual(ends, 1)
        self.assertIn("tick 2", exc.stdout)
        self.assertTrue(gone(lines.pid()), "the command still runs after the cancel")

    def test_a_cancel_from_another_thread_while_the_command_is_silent(self):
        cancel = threading.Event()
        lines = Lines(at="quiet now", timer=threading.Timer(2.0, cancel.set))
        self.addCleanup(lines.timer.cancel)
        exc, ends = self.raised(procs.ProcCancelled, SILENT, lines, timeout=LIMIT_S, cancel=cancel)
        self.assertEqual(ends, 1)
        self.assertIn("quiet now", exc.stdout)
        self.assertTrue(gone(lines.pid()), "the command still runs after the cancel")

    def test_a_cancel_after_the_command_closed_its_standard_output(self):
        cancel = threading.Event()
        lines = Lines(at="up", timer=threading.Timer(2.0, cancel.set))
        self.addCleanup(lines.timer.cancel)
        exc, ends = self.raised(procs.ProcCancelled, LINGERS, lines, timeout=LIMIT_S, cancel=cancel)
        self.assertEqual(ends, 1)
        self.assertTrue(gone(lines.pid()), "the command still runs after the cancel")


class CallbackRaises(EndCase):
    """AC-1: an error the callback raises still ends the command, once. Only the timeout and
    the cancel `run_stream` raised itself have ended it already, so an error of the same
    class that comes from the callback is not taken for one of those."""

    def test_a_proc_error_of_any_class_from_the_callback(self):
        for kind in (procs.ProcError, procs.ProcTimeout, procs.ProcCancelled):
            with self.subTest(error=kind.__name__):
                error = kind("raised by the callback")
                lines = Lines(at="tick 2", error=error)
                exc, ends = self.raised(kind, TICKER, lines, timeout=LIMIT_S)
                self.assertIs(exc, error)
                self.assertEqual(ends, 1)
                self.assertEqual(lines.seen[-1], "tick 2")  # nothing is handed over after it
                self.assertTrue(gone(lines.pid()), "the command still runs after the error")

    def test_a_cancel_class_error_from_the_callback_with_a_cancel_event_unset(self):
        cancel = threading.Event()
        error = procs.ProcCancelled("raised by the callback")
        lines = Lines(at="tick 1", error=error)
        exc, ends = self.raised(procs.ProcCancelled, TICKER, lines, timeout=LIMIT_S, cancel=cancel)
        self.assertIs(exc, error)
        self.assertEqual(ends, 1)
        self.assertTrue(gone(lines.pid()), "the command still runs after the error")

    def test_any_other_exception_still_ends_the_command_once(self):
        error = ValueError("cannot take the line")
        lines = Lines(at="tick 2", error=error)
        exc, ends = self.raised(ValueError, TICKER, lines, timeout=LIMIT_S)
        self.assertIs(exc, error)
        self.assertEqual(ends, 1)
        self.assertTrue(gone(lines.pid()), "the command still runs after the exception")


if __name__ == "__main__":
    unittest.main()
