"""Acceptance tests for fix/test-monotonic-clock: the four assertions that a pause lasted at
least 1.0 s or 0.9 s hold when the wall clock steps back between the two stamps they subtract
(AC-1, AC-2), and the stamps a stand-in git writes are readings of the clock this process
reads too, so their difference is the time that passed and stays under the limit when nothing
paused (AC-3).

Each test here runs one of the four tests as its own module has it, with `time.time()` set
back 5 s once the first stamp is written. In the pull and fetch tests a stand-in git writes
the stamps, one process per git call: the stand-in runs under a wrapper whose `time.time` is
5 s further back after every pull (or fetch). In the parallel baseline test the test process
writes both stamps: `time.time` is patched in this process and steps when the failing PR
stage raises. `time.monotonic()` is left alone throughout.

On the base branch the stamps are `time.time()` readings, the differences come out below
zero and the four tests fail at the assertions this change is about."""

import os
import sys
import time
import unittest
from unittest import mock

from revali import procs
from tests import test_review_fetchretry as fetchretry
from tests import test_review_parbaseline as parbaseline
from tests import test_review_pullretry as pullretry
from tests.helpers import _quote

STEP_S = 5.0

PULL_TEST = "test_one_failed_pull_is_run_again_after_a_pause_and_reads_like_a_success"
PREFLIGHT_FETCH_TEST = "test_one_failed_fetch_is_tried_again_after_a_pause_and_leaves_no_note"
MERGE_FETCH_TEST = "test_a_retried_fetch_ends_detached_at_the_merged_base"
PR_STAGE_TEST = "test_a_failing_pr_stage_waits_for_the_baseline_and_is_the_reported_reason"

# Runs a stand-in git (argv: the steps file, the subcommand, the stand-in, git's arguments)
# with a wall clock that has stepped back STEP_S once for every earlier call of the subcommand.
STEPPING_CLOCK = """import os, runpy, sys, time
steps, sub, script = sys.argv[1:4]
back = %r * (os.path.getsize(steps) if os.path.exists(steps) else 0)
wall = time.time
time.time = lambda: wall() - back
sys.argv = [script] + sys.argv[4:]
try:
    runpy.run_path(script, run_name="__main__")
finally:
    if sub in sys.argv[1:]:
        with open(steps, "a", encoding="utf-8") as fh:
            fh.write("x")
"""


def without_inherited_tests(cls):
    """Leaves the class the tests its own body defines: the inherited ones already run in
    the module they come from."""
    for name in unittest.defaultTestLoader.getTestCaseNames(cls):
        if name not in vars(cls):
            setattr(cls, name, None)
    return cls


class SteppingWallClock:
    """For a case of the pull or fetch tests: as soon as the case has put its stand-in git in
    place, that stand-in runs under STEPPING_CLOCK."""

    def stand_in(self, sub, fails, stderr=""):
        super().stand_in(sub, fails, stderr)
        self.step_back_after_each(sub)

    def flaky_git(self, fails):
        super().flaky_git(fails)
        self.step_back_after_each("fetch")

    def step_back_after_each(self, sub):
        stand_in = procs.resolve("git")  # as revali reads it: the interpreter, the script
        self.assertEqual(len(stand_in), 2, stand_in)
        self.steps = os.path.join(self.tmp, "clock steps")
        wrapper = os.path.join(self.tmp, "stepping clock.py")
        with open(wrapper, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(STEPPING_CLOCK % STEP_S)
        parts = [sys.executable, wrapper, self.steps, sub, stand_in[1]]
        os.environ["REVALI_GIT_CMD"] = " ".join(_quote(part) for part in parts)

    def assert_read_from_this_clock(self, before, calls, after):
        """The wall clock did step between the two recorded calls, and their stamps lie, in
        order, between two `time.monotonic()` readings this process took around them: what
        the assertion subtracts is time that passed, in a process that is not this one."""
        self.assertGreaterEqual(os.path.getsize(self.steps), 2)
        first, second = (call["at"] for call in calls)
        self.assertLessEqual(before, first)
        self.assertLessEqual(first, second)
        self.assertLessEqual(second, after)


@without_inherited_tests
class PullPause(SteppingWallClock, pullretry.RetriedPull):
    """AC-1, AC-2, AC-3: the pause before the second `git pull` of `revali merge`."""

    def test_the_pause_is_measured_while_the_wall_clock_steps_back(self):
        before = time.monotonic()
        getattr(pullretry.RetriedPull, PULL_TEST)(self)
        self.assert_read_from_this_clock(before, self.recorded("pull"), time.monotonic())


@without_inherited_tests
class PreflightFetchPause(SteppingWallClock, fetchretry.PreflightFetchRetry):
    """AC-1, AC-2, AC-3: the pause before the second `git fetch` of preflight."""

    def test_the_pause_is_measured_while_the_wall_clock_steps_back(self):
        before = time.monotonic()
        getattr(fetchretry.PreflightFetchRetry, PREFLIGHT_FETCH_TEST)(self)
        self.assert_read_from_this_clock(before, self.base_fetches(), time.monotonic())


@without_inherited_tests
class MergeFetchPause(SteppingWallClock, fetchretry.MergeFetchRetry):
    """AC-1, AC-2, AC-3: the pause before the second `git fetch` of `revali merge` in a
    linked worktree."""

    def test_the_pause_is_measured_while_the_wall_clock_steps_back(self):
        before = time.monotonic()
        getattr(fetchretry.MergeFetchRetry, MERGE_FETCH_TEST)(self)
        self.assert_read_from_this_clock(before, self.base_fetches(), time.monotonic())


@without_inherited_tests
class PrStageWait(parbaseline.TheRunEndsForAnotherReason):
    """AC-1, AC-2: the wait for the baseline after the PR stage failed. Both stamps are this
    process's, so the wall clock steps in this process."""

    def test_the_wait_is_measured_while_the_wall_clock_steps_back(self):
        wall = time.time
        back = []
        make_stop = parbaseline.Stop

        def stop_and_step(*args, **kw):
            # the failing PR stage has written its stamp and is about to raise
            back.append(STEP_S)
            return make_stop(*args, **kw)

        stepping = mock.patch.object(time, "time", lambda: wall() - sum(back))
        with mock.patch.object(parbaseline, "Stop", stop_and_step), stepping:
            getattr(parbaseline.TheRunEndsForAnotherReason, PR_STAGE_TEST)(self)
        self.assertTrue(back, "the wall clock never stepped")


if __name__ == "__main__":
    unittest.main()
