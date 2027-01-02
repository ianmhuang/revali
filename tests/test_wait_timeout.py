"""`revali wait --timeout`: a value it cannot use is a usage error, the others work (M3.93)."""

import contextlib
import io
import time
import unittest
from unittest import mock

from revali import pipeline
from revali.cli import build_parser
from tests.helpers import RepoCase, run_cli

REFUSED = ("abc", "", "  ", "m", "5x", "1h30m", "nan", "nanm", "inf", "-inf", "1e400m", "1e308h")
NEGATIVE = ("-5m", "-1", "-0.1s")
ACCEPTED = {
    "30s": 30,
    "0.2s": 0.2,
    "9m": 540,
    "1h": 3600,
    "90": 90,
    "0": 0,
    "0s": 0,
    " 9M ": 540,
    "1H": 3600,
}


class Refused(unittest.TestCase):
    def wait(self, value):
        err = io.StringIO()
        with mock.patch.object(pipeline, "cmd_wait") as waited:
            with contextlib.redirect_stderr(err):
                code, out = run_cli(["wait", "--timeout=" + value])
        waited.assert_not_called()
        return code, out, err.getvalue()

    def test_a_value_that_is_no_time_is_a_usage_error(self):
        for value in REFUSED + NEGATIVE:
            with self.subTest(value=value):
                code, out, err = self.wait(value)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("usage: revali wait", err)
                self.assertNotIn("Traceback", err)
                errors = [ln for ln in err.splitlines() if "error:" in ln]
                self.assertEqual(len(errors), 1, err)
                for part in ("--timeout", repr(value), "30s", "9m", "1h"):
                    self.assertIn(part, errors[0])


class Clock:
    """The time module as pipeline.py sees it: only its own sleep moves the clock."""

    def __init__(self):
        self.now = 1000.0
        self.slept = []

    def __getattr__(self, name):
        return getattr(time, name)

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class Accepted(RepoCase):
    def test_the_deadline_is_the_time_given(self):
        for value, seconds in ACCEPTED.items():
            with self.subTest(value=value):
                args = build_parser().parse_args(["wait", "--timeout", value])
                self.assertEqual(pipeline.parse_duration(args.timeout), seconds)

    def test_without_the_option_it_is_nine_minutes(self):
        args = build_parser().parse_args(["wait"])
        self.assertEqual(pipeline.parse_duration(args.timeout), 540)

    def test_zero_looks_once_and_returns(self):
        code, out, slept = self.wait_on_a_live_run("0")
        self.assertEqual(code, 4, out)
        self.assertIn("still running (pid 4321)", out)
        self.assertEqual(slept, [])

    def test_a_wait_that_sleeps_is_seen(self):
        # the check above holds only while this one sees the sleep of `revali wait` itself
        code, out, slept = self.wait_on_a_live_run("3s")
        self.assertEqual(code, 4, out)
        self.assertEqual(slept, [2.0, 1.0])

    def wait_on_a_live_run(self, timeout):
        """(exit code, output, the sleeps of pipeline.py). Another part of the process sleeps
        meanwhile, as `subprocess` does while it waits for a child; that one does not count."""

        def alive(*_args, **_kwargs):
            time.sleep(0)
            return 4321

        clock = Clock()
        with mock.patch.object(pipeline, "owner_alive", side_effect=alive):
            with mock.patch.object(pipeline, "time", clock):
                code, out = run_cli(["wait", "--timeout", timeout])
        return code, out, clock.slept


if __name__ == "__main__":
    unittest.main()
