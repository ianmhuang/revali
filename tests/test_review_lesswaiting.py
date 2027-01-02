"""Acceptance tests for ci/lighter-tests, AC-4 to AC-6: in a test built on `RepoCase` revali does
not pause before it tries a failed command again, the six tests of that pause still have the real
3 seconds and fail without them, and `revali stop` goes on once the process it stopped has ended.

No test here waits for a pause: `time.sleep` is replaced, a long sleep is written down and skipped,
and a shorter one is slept."""

import os
import subprocess
import sys
import time
import unittest
from contextlib import contextmanager
from unittest import mock

from revali import EXIT_OK, procs
from revali.state import State, acquire_lock
from tests import test_review_clockstep as clockstep
from tests import test_review_fetchretry as fetchretry
from tests import test_review_pullretry as pullretry
from tests.helpers import RepoCase, git, run_cli

OFFLINE = {"exit": 1, "error": "dial tcp: no such host"}


@contextmanager
def pauses(least=1.0):
    """The sleeps of `least` seconds or more that are asked for meanwhile; none of them is slept."""
    asked = []
    real = time.sleep

    def sleep(seconds):
        if seconds >= least:
            asked.append(seconds)
        else:
            real(seconds)

    with mock.patch("time.sleep", sleep):
        yield asked


class NoPause(RepoCase):
    """AC-4"""

    def test_a_merge_with_three_failed_commands_tries_each_again_at_once(self):
        os.environ["REVALI_POLL_SECONDS"] = "0.01"
        State(
            repo="owner/repo",
            branch="feature/mul",
            base="main",
            stage="ready_to_merge",
            message="validation 1 passed",
            last_exit=EXIT_OK,
            pr_number=7,
            head_sha=git(["rev-parse", "HEAD"], self.repo).strip(),
            test_files=["tests/test_review_mul.py"],
        ).save(self.rdir())
        git(["push", "-q", "-u", "origin", "feature/mul"], self.repo)
        gone = os.path.join(self.tmp, "no-such-origin")
        git(["remote", "set-url", "origin", gone], self.repo)
        # creating the PR's label, asking for its checks, and the pull after the merge
        self.scenario({"label_create_exit": 1, "checks_sequence": [OFFLINE, []]})
        with pauses() as asked:
            code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        calls = [call["argv"][:2] for call in self.fake_calls("gh")]
        self.assertEqual(calls.count(["label", "create"]), 2, out)
        self.assertEqual(calls.count(["pr", "checks"]), 2, out)
        self.assertIn("git pull --prune failed twice", out)
        self.assertEqual(asked, [])


class PauseKept(unittest.TestCase):
    """AC-5"""

    CLASSES = (
        pullretry.RetriedPull,
        fetchretry.PreflightFetchRetry,
        fetchretry.MergeFetchRetry,
        clockstep.PullPause,
        clockstep.PreflightFetchPause,
        clockstep.MergeFetchPause,
    )
    # one of each file, and with them the pull, the fetch of preflight and the one of merge
    WHOLE = (
        (pullretry.RetriedPull, clockstep.PULL_TEST),
        (fetchretry.PreflightFetchRetry, clockstep.PREFLIGHT_FETCH_TEST),
        (
            clockstep.MergeFetchPause,
            "test_the_pause_is_measured_while_the_wall_clock_steps_back",
        ),
    )

    def asked_in(self, cls):
        """The pauses of a command that fails twice in a test of `cls`."""
        found = []

        def test_probe(case):
            case.scenario({"label_list_exit": 1})
            with pauses() as asked:
                res = procs.run_retry(procs.resolve("gh") + ["label", "list"], cwd=case.repo)
            case.assertFalse(res.ok)
            case.assertEqual(len(case.fake_calls("gh")), 2)
            found.append(asked)

        result = unittest.TestResult()
        type("Probe", (cls,), {"test_probe": test_probe})("test_probe").run(result)
        self.assertEqual(result.errors + result.failures, [])
        self.assertEqual(len(found), 1)
        return found[0]

    def test_only_the_classes_of_the_six_tests_have_the_real_pause(self):
        for cls in self.CLASSES:
            with self.subTest(cls=cls.__qualname__, module=cls.__module__):
                self.assertEqual(self.asked_in(cls), [3.0])
        self.assertEqual(self.asked_in(RepoCase), [])
        # and a class that ran before leaves nothing of its own behind
        self.assertEqual(self.asked_in(pullretry.FailedPull), [])

    def test_they_ask_for_three_seconds_and_fail_when_nobody_pauses(self):
        for cls, name in self.WHOLE:
            with self.subTest(test=name, module=cls.__module__):
                result = unittest.TestResult()
                with pauses(3.0) as asked:  # the cleanup of a test may sleep up to 2 s
                    cls(name).run(result)
                self.assertEqual(asked, [3.0])
                self.assertEqual(result.errors, [])
                self.assertEqual(len(result.failures), 1)
                self.assertIn("not greater than or equal to 1.0", result.failures[0][1])


# ends half a second after it is asked to; `taskkill /F` on Windows does not ask
SLOW_TO_END = """import signal, sys, time
def end(*_):
    time.sleep(0.5)
    sys.exit(0)
signal.signal(signal.SIGTERM, end)
print("up", flush=True)
time.sleep(60)
"""


class StopGoesOn(RepoCase):
    """AC-6"""

    with_remote = False

    def test_stop_waits_for_the_end_of_the_process_and_no_longer(self):
        with self.subTest("as this Python is"):
            self.stop_a_child()
        if hasattr(os, "waitid"):
            # as on macOS before Python 3.13, which the project supports too
            self.addCleanup(setattr, os, "waitid", os.waitid)
            del os.waitid
            with self.subTest("without os.waitid"):
                self.stop_a_child()

    def stop_a_child(self):
        child = subprocess.Popen(
            [sys.executable, "-c", SLOW_TO_END],
            stdout=subprocess.PIPE,
            text=True,
            start_new_session=True,  # `revali stop` ends the process group
        )
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.assertEqual(child.stdout.readline().strip(), "up")
        acquire_lock(self.rdir(), pid=child.pid)
        looks = []
        real = time.sleep

        def sleep(seconds):
            if seconds == 0.1:  # how often `revali stop` looks at the process, 50 times at most
                looks.append(seconds)
            real(seconds)

        with mock.patch("time.sleep", sleep):
            code, out = run_cli(["stop"])
        self.assertIsNotNone(child.poll(), "revali stop went on while the process was running")
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("stopped pid %d" % child.pid, out)
        self.assertLess(len(looks), 45, "revali stop waited its full 5 seconds")
        if os.name != "nt":
            self.assertGreater(len(looks), 0, "the process needs half a second to end")


if __name__ == "__main__":
    unittest.main()
