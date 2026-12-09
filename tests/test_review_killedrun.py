"""Reviewer tests for fix/detached-run-killed, AC-1 to AC-4: a detached run whose process is
gone and which recorded nothing is reported by `wait` and `status` as "ended before it
recorded anything", with a pointer to `revali run --foreground`, and an earlier run's state is
never given as this run's result; a run that did record something, a finished run and a live
run are reported as before.

Black-box through the CLI on the fixture repository (fake gh / claude / runner, real git).
The lock, tree lock and state files are written directly with fixed times, so no test
depends on the clock: a lock's `since` and a state's `updated_at` are set against each
other, never against now. The one test that goes through `revali run` replaces the spawn
with a pid nobody has and gives the earlier state a time years in the past.

On the base branch `wait` prints `no revali run recorded for this branch` (AC-1), or the
earlier run's stage, message and exit code (AC-2), and `status` prints no `running: no`
line for such a run (AC-4), so those tests fail there. The AC-3 tests hold what must not
change and pass on both sides.

Round 2: only a branch lock that `run` took is judged (it carries `cmd: run`), so the
fixture writes that mark, and a lock `merge` or `archive` left (no mark) over a ready state
keeps the ready result. A child that wrote its own lock and its first state before the
parent's reservation landed is a run that started.

Round 3: a lock an earlier dead process left (a killed run nobody waited on, a killed
`merge`) does not stand for a new run, also when the new child is given that process's pid:
`run` over such a lock, its child gone at once, is still reported as ended before it recorded
anything, never as the state that lock belonged to."""

import json
import os
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK
from revali.state import State, lock_path, write_json_atomic
from tests.helpers import RepoCase, run_cli

EXIT_STILL_RUNNING = 4  # `wait` only, fixed by CONVENTIONS.md
DEAD_PID = 999999999  # no such process on any host
ENDED = "ended before it recorded anything"

# three instants five minutes apart, in the format state.json and the lock use
BEFORE = "2026-03-01T10:00:00+0000"
AT = "2026-03-01T10:05:00+0000"
AFTER = "2026-03-01T10:10:00+0000"
# 12:00 at +0800 is 04:00 UTC: earlier than BEFORE as an instant, later as text
EARLIER_IN_ANOTHER_OFFSET = "2026-03-01T12:00:00+0800"


class KilledRunCase(RepoCase):
    def tree_lock(self):
        return os.path.join(self.repo, ".revali", "tree.lock")

    def locks(self, since, pid=DEAD_PID):
        """What `revali run` leaves behind for its detached child: both locks under its pid,
        the branch lock marked `cmd: run` (only a lock `run` took is judged)."""
        write_json_atomic(lock_path(self.rdir()), {"pid": pid, "since": since, "cmd": "run"})
        write_json_atomic(self.tree_lock(), {"pid": pid, "branch": "feature/mul", "since": since})

    def unmarked_locks(self, since, pid=DEAD_PID):
        """What `revali merge` or `revali archive` holds: the same two files, the branch lock
        without the mark."""
        write_json_atomic(lock_path(self.rdir()), {"pid": pid, "since": since})
        write_json_atomic(self.tree_lock(), {"pid": pid, "branch": "feature/mul", "since": since})

    def state(
        self, updated_at, stage="needs_action", message="fix F1 first", last_exit=EXIT_ACTION
    ):
        """A state file last written at `updated_at`."""
        State(
            repo="owner/repo",
            branch="feature/mul",
            base="main",
            stage=stage,
            message=message,
            last_exit=last_exit,
        ).save(self.rdir())
        path = State.path(self.rdir())
        with open(path, "r", encoding="utf-8", newline="") as fh:
            data = json.load(fh)
        data["updated_at"] = updated_at
        write_json_atomic(path, data)

    def state_bytes(self):
        with open(State.path(self.rdir()), "rb") as fh:
            return fh.read()

    def assert_locks_gone(self):
        self.assertFalse(os.path.isfile(lock_path(self.rdir())), "the branch lock was left")
        self.assertFalse(os.path.isfile(self.tree_lock()), "the tree lock was left")

    def assert_ended_error(self, code, out):
        """AC-1's report: exit 1, an error line with the pid, the log, the way on."""
        self.assertEqual(code, EXIT_ERROR, out)
        errors = [line for line in out.splitlines() if line.startswith("error:")]
        self.assertEqual(len(errors), 1, out)
        self.assertIn("pid %d" % DEAD_PID, errors[0])
        self.assertIn(ENDED, errors[0])
        self.assertIn(os.path.join("logs", "run.log"), out)
        self.assertIn("revali run --foreground", out)


class WaitNothingRecorded(KilledRunCase):
    """AC-1"""

    def test_dead_lock_and_no_state_file(self):
        self.locks(AT)
        self.assertFalse(os.path.isfile(State.path(self.rdir())))
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assert_ended_error(code, out)
        self.assertNotIn("no revali run recorded", out)
        self.assert_locks_gone()

    def test_only_the_branch_lock_was_left(self):
        write_json_atomic(lock_path(self.rdir()), {"pid": DEAD_PID, "since": AT, "cmd": "run"})
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assert_ended_error(code, out)
        self.assert_locks_gone()

    def test_run_whose_child_is_gone_at_once_then_wait(self):
        with mock.patch("revali.pipeline.spawn_detached", return_value=DEAD_PID):
            code, out = run_cli(["run"])
        self.assertEqual(code, EXIT_OK, out)  # `run` has returned before the child is ended
        self.assertIn("started revali run (pid %d)" % DEAD_PID, out)
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assert_ended_error(code, out)
        self.assertNotIn("no revali run recorded", out)
        self.assert_locks_gone()


class WaitEarlierRunsState(KilledRunCase):
    """AC-2"""

    def test_an_earlier_result_is_not_this_runs(self):
        self.state(BEFORE)
        before = self.state_bytes()
        self.locks(AT)
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assert_ended_error(code, out)  # exit 1, not the earlier run's 2
        self.assertNotIn("needs_action", out)
        self.assertNotIn("fix F1 first", out)
        self.assert_locks_gone()
        self.assertEqual(self.state_bytes(), before)  # the earlier record is still there

    def test_an_earlier_ready_result_does_not_read_as_ready(self):
        self.state(BEFORE, stage="ready_to_merge", message="validation 1 passed", last_exit=EXIT_OK)
        self.locks(AT)
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assert_ended_error(code, out)  # exit 1, not the earlier run's 0
        self.assertNotIn("ready_to_merge", out)
        self.assertNotIn("validation 1 passed", out)

    def test_an_earlier_death_is_not_this_runs_stage(self):
        self.state(BEFORE, stage="review", message="reviewer round 1", last_exit=-1)
        self.locks(AT)
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assert_ended_error(code, out)
        self.assertNotIn("died at stage", out)
        self.assertNotIn("reviewer round 1", out)

    def test_older_is_judged_as_an_instant_across_offsets(self):
        # the offset changed between the two writes (a DST change): the state is the older one
        self.state(EARLIER_IN_ANOTHER_OFFSET)
        self.locks(BEFORE)
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assert_ended_error(code, out)
        self.assertNotIn("fix F1 first", out)

    def test_run_over_an_earlier_result_then_wait(self):
        self.state("2020-01-01T00:00:00+0000")
        with mock.patch("revali.pipeline.spawn_detached", return_value=DEAD_PID):
            code, out = run_cli(["run"])
        self.assertEqual(code, EXIT_OK, out)
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assert_ended_error(code, out)
        self.assertNotIn("fix F1 first", out)
        self.assert_locks_gone()


class RunOverALeftoverLock(KilledRunCase):
    """AC-1, AC-2 and AC-4 when an earlier dead process left its lock behind: the leftover
    record is older than the state on disk, so if it stood for the new run, that state
    would read as this run's."""

    LOCKED = "2020-01-01T00:00:00+0000"  # when the leftover lock was taken
    RECORDED = "2021-01-01T00:00:00+0000"  # the state written under it, long before this run

    def run_with_a_child_gone_at_once(self):
        with mock.patch("revali.pipeline.spawn_detached", return_value=DEAD_PID):
            code, out = run_cli(["run"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("started revali run (pid %d)" % DEAD_PID, out)

    def assert_wait_reports_this_run(self):
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assert_ended_error(code, out)  # exit 1, not the earlier run's 2
        self.assertNotIn("needs_action", out)
        self.assertNotIn("fix F1 first", out)
        self.assert_locks_gone()

    def test_a_killed_runs_lock_under_the_new_childs_pid(self):
        self.state(self.RECORDED)
        self.locks(self.LOCKED)  # a run killed long ago, nobody called `wait` since
        self.run_with_a_child_gone_at_once()
        self.assert_wait_reports_this_run()

    def test_a_killed_merges_lock_under_the_new_childs_pid(self):
        self.state(self.RECORDED)
        self.unmarked_locks(self.LOCKED)
        self.run_with_a_child_gone_at_once()
        code, out = run_cli(["status"])
        self.assertEqual(code, EXIT_OK, out)
        lines = [line for line in out.splitlines() if line.startswith("running: no")]
        self.assertEqual(len(lines), 1, out)
        self.assertIn(ENDED, lines[0])
        self.assertIn("pid %d" % DEAD_PID, lines[0])
        self.assert_wait_reports_this_run()

    def test_a_leftover_lock_under_another_dead_pid(self):
        self.state(self.RECORDED)
        self.locks(self.LOCKED, pid=DEAD_PID - 1)
        self.run_with_a_child_gone_at_once()
        self.assert_wait_reports_this_run()  # names the new child's pid, not the leftover's


class WaitUnchanged(KilledRunCase):
    """AC-3"""

    def test_state_written_at_the_locks_time_is_the_runs_result(self):
        self.state(AT)
        self.locks(AT)
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertIn("needs_action: fix F1 first", out)
        self.assertNotIn(ENDED, out)

    def test_state_written_after_the_lock_is_the_runs_result(self):
        self.state(AFTER, stage="error", message="configuration: bad key", last_exit=EXIT_ERROR)
        self.locks(AT)
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("error: configuration: bad key", out)
        self.assertNotIn(ENDED, out)

    def test_a_started_run_that_never_finished_died_at_its_stage(self):
        self.state(AFTER, stage="review", message="reviewer round 1", last_exit=-1)
        self.locks(AT)
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("(pid %d) died at stage 'review' without a result" % DEAD_PID, out)
        self.assertNotIn(ENDED, out)
        self.assertFalse(os.path.isfile(lock_path(self.rdir())))  # the stale lock goes as before

    def test_a_finished_run_that_released_its_lock(self):
        self.state(BEFORE)
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertIn("needs_action: fix F1 first", out)
        self.assertNotIn(ENDED, out)

    def test_no_lock_and_no_state_is_no_run_recorded(self):
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("no revali run recorded for this branch", out)
        self.assertNotIn(ENDED, out)

    def test_a_live_run_over_an_earlier_state_is_still_running(self):
        self.state(BEFORE)
        self.locks(AT, pid=os.getpid())
        code, out = run_cli(["wait", "--timeout", "0.2s"])
        self.assertEqual(code, EXIT_STILL_RUNNING, out)
        self.assertIn("still running (pid %d)" % os.getpid(), out)
        self.assertNotIn(ENDED, out)
        self.assertTrue(os.path.isfile(lock_path(self.rdir())))  # a live run keeps its locks
        self.assertTrue(os.path.isfile(self.tree_lock()))

    def test_a_live_run_without_a_state_is_still_running(self):
        self.locks(AT, pid=os.getpid())
        code, out = run_cli(["wait", "--timeout", "0.2s"])
        self.assertEqual(code, EXIT_STILL_RUNNING, out)
        self.assertNotIn(ENDED, out)

    def test_a_killed_merge_over_a_ready_state_is_still_ready(self):
        # `merge` holds the branch lock through its CI wait and saves no state until late: its
        # lock, left by a hard kill, is newer than the ready state and is no run at all
        self.state(BEFORE, stage="ready_to_merge", message="validation 1 passed", last_exit=EXIT_OK)
        before = self.state_bytes()
        self.unmarked_locks(AT)
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("ready_to_merge: validation 1 passed", out)
        self.assertNotIn(ENDED, out)
        self.assertNotIn("--foreground", out)
        self.assertEqual(self.state_bytes(), before)

    def test_a_child_that_recorded_before_the_parents_reservation_started(self):
        # the parent reserves the lock after the spawn; here the child was faster: its own
        # lock and its first state save are on disk when the reservation is made. The run
        # started, so its death is the death at its stage, whatever the clock says now.
        def child_got_there_first(*_args, **_kwargs):
            self.locks(AT)
            self.state(AT, stage="review", message="reviewer round 1", last_exit=-1)
            return DEAD_PID

        with mock.patch("revali.pipeline.spawn_detached", side_effect=child_got_there_first):
            code, out = run_cli(["run"])
        self.assertEqual(code, EXIT_OK, out)
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("(pid %d) died at stage 'review' without a result" % DEAD_PID, out)
        self.assertNotIn(ENDED, out)


class StatusSaysIt(KilledRunCase):
    """AC-4"""

    def running_no(self, out):
        lines = [line for line in out.splitlines() if line.startswith("running: no")]
        self.assertEqual(len(lines), 1, out)
        return lines[0]

    def test_no_state_file(self):
        self.locks(AT)
        code, out = run_cli(["status"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("state: none", out.splitlines())
        line = self.running_no(out)
        self.assertIn(ENDED, line)
        self.assertIn("pid %d" % DEAD_PID, line)
        self.assertIn("revali run --foreground", out)

    def test_after_the_earlier_state_it_still_shows(self):
        self.state(BEFORE)
        self.locks(AT)
        code, out = run_cli(["status"])
        self.assertEqual(code, EXIT_OK, out)
        lines = out.splitlines()
        self.assertIn("stage: needs_action", lines)  # the earlier state is still shown
        self.assertIn("message: fix F1 first", lines)
        line = self.running_no(out)
        self.assertIn(ENDED, line)
        self.assertIn("pid %d" % DEAD_PID, line)
        self.assertGreater(lines.index(line), lines.index("stage: needs_action"))
        self.assertIn("revali run --foreground", out)

    def test_an_earlier_death_is_not_given_as_this_runs(self):
        self.state(BEFORE, stage="review", message="reviewer round 1", last_exit=-1)
        self.locks(AT)
        code, out = run_cli(["status"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn(ENDED, self.running_no(out))
        self.assertNotIn("without a result", out)

    def test_a_started_run_that_died_reads_as_before(self):  # AC-3 for status
        self.state(AFTER, stage="review", message="reviewer round 1", last_exit=-1)
        self.locks(AT)
        code, out = run_cli(["status"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("stopped at stage 'review' without a result", self.running_no(out))
        self.assertNotIn(ENDED, out)

    def test_a_result_recorded_at_the_locks_time_reads_as_before(self):  # AC-3 for status
        self.state(AT)
        self.locks(AT)
        code, out = run_cli(["status"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("stage: needs_action", out.splitlines())
        self.assertNotIn("running: no", out)

    def test_a_killed_merge_over_a_ready_state_reads_as_before(self):  # AC-3 for status
        self.state(BEFORE, stage="ready_to_merge", message="validation 1 passed", last_exit=EXIT_OK)
        self.unmarked_locks(AT)
        code, out = run_cli(["status"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("stage: ready_to_merge", out.splitlines())
        self.assertNotIn("running: no", out)
        self.assertNotIn(ENDED, out)

    def test_a_live_run_reads_as_running(self):  # AC-3 for status
        self.state(BEFORE)
        self.locks(AT, pid=os.getpid())
        code, out = run_cli(["status"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("running: yes (pid %d)" % os.getpid(), out)
        self.assertNotIn(ENDED, out)
