"""`revali wait --timeout`: a value that is no time is refused as a usage error before anything
waits (AC-1); the values that worked keep the length of wait they had (AC-2)."""

import contextlib
import io
import os
import subprocess
import sys
import time
from unittest import mock

from revali import pipeline
from tests.helpers import ROOT, RepoCase, run_cli

REFUSED = ("abc", "", "5x", "1h30m", "nan", "inf", "1e400m", "-5m")
ACCEPTED = (
    ("30s", 30),
    ("0.2s", 0.2),
    ("9m", 540),
    ("1h", 3600),
    ("90", 90),
    ("0", 0),
    (" 9M ", 540),
    ("30S", 30),
)


class Waited(Exception):
    """`wait` went to sleep although its --timeout is no time."""


class Clock:
    """Stands in for the time module in revali.pipeline: a sleep only moves the clock."""

    def __init__(self, may_sleep=True):
        self.now = 1000.0
        self.may_sleep = may_sleep

    def __getattr__(self, name):
        return getattr(time, name)

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        if not self.may_sleep:
            raise Waited()
        self.now += seconds


class WaitTimeout(RepoCase):
    with_remote = False

    def wait(self, argv, clock):
        """`revali wait` on a run that never ends: (exit code, stdout, stderr)."""
        err = io.StringIO()
        with mock.patch.object(pipeline, "owner_alive", return_value=4321):
            with mock.patch.object(pipeline, "time", clock):
                with contextlib.redirect_stderr(err):
                    code, out = run_cli(["wait"] + argv)
        return code, out, err.getvalue()

    def test_a_value_that_is_no_time_is_refused(self):
        for value in REFUSED:
            with self.subTest(value=value):
                code, out, err = self.wait(["--timeout=" + value], Clock(may_sleep=False))
                self.assertEqual(code, 2)
                self.assertNotIn("still running", out)
                self.assertNotIn("Traceback", out + err)
                self.assertIn("usage:", err)
                lines = [ln for ln in err.splitlines() if "error:" in ln]
                self.assertEqual(len(lines), 1, err)
                for part in ("--timeout", value, "30s", "9m", "1h"):
                    self.assertIn(part, lines[0])

    def test_the_process_exits_2_without_a_traceback(self):
        done = subprocess.run(
            [sys.executable, os.path.join(ROOT, "revali.py"), "wait", "--timeout", "abc"],
            cwd=self.repo,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertNotIn("Traceback", done.stdout + done.stderr)
        self.assertIn("abc", done.stderr)

    def assert_waits(self, argv, seconds):
        clock = Clock()
        code, out, err = self.wait(argv, clock)
        self.assertEqual(code, 4, out + err)
        self.assertIn("still running (pid 4321)", out)
        # the last sleep may pass the deadline by the 0.1 s it lasts at least
        self.assertAlmostEqual(clock.now - 1000.0, seconds, delta=0.11)

    def test_accepted_values_wait_as_long_as_they_say(self):
        for value, seconds in ACCEPTED:
            with self.subTest(value=value):
                self.assert_waits(["--timeout", value], seconds)

    def test_no_timeout_is_nine_minutes(self):
        self.assert_waits([], 540)
