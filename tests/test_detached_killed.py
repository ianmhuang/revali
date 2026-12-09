"""fix/detached-run-killed: the detached child of `revali run` can be ended before it records
anything (an author tool that ends the processes a command started once the command
returns, as agy does on Windows). The branch lock the parent reserved then names a dead pid,
and the state file is missing or older than the lock. `wait` reports that with a pointer to
`run --foreground` instead of "no run recorded" or the earlier run's result (AC-1, AC-2);
a run that did start keeps today's reports (AC-3); `status` says the same (AC-4); the skill
and docs tell the author what to do (AC-5)."""

import os
import time
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK
from revali.state import (
    State,
    lock_path,
    now_iso,
    run_never_started,
    tree_lock_path,
    write_json_atomic,
)
from tests.helpers import RepoCase, run_cli

DEAD_PID = 2**31 - 1  # above any pid range on Windows and Linux (see test_docs_split)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KILLED = "ended before it recorded anything"


def iso_at(offset_s: float) -> str:
    """now_iso's format, offset_s seconds from now."""
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() + offset_s))


class KilledCase(RepoCase):
    def tree_lock(self):
        return tree_lock_path(self.repo, ".revali")

    def plant_locks(self, since: str, pid: int = DEAD_PID):
        """What `run` leaves when its child is killed before it starts: both locks reserved for
        the child's pid, nobody to release them."""
        write_json_atomic(lock_path(self.rdir()), {"pid": pid, "since": since})
        write_json_atomic(self.tree_lock(), {"pid": pid, "branch": "feature/mul", "since": since})

    def earlier_state(self, stage="needs_action", last_exit=EXIT_ACTION, message="fix F1"):
        State(
            repo="owner/repo",
            branch="feature/mul",
            base="main",
            stage=stage,
            message=message,
            last_exit=last_exit,
        ).save(self.rdir())
        return State.load(self.rdir())

    def assert_killed_report(self, out):
        self.assertIn("error: the run (pid %d) %s" % (DEAD_PID, KILLED), out)
        self.assertIn("run.log", out)
        self.assertIn("revali run --foreground", out)


class WaitOnAChildKilledBeforeItStarted(KilledCase):
    def test_no_state_file(self):  # AC-1
        self.plant_locks(now_iso())
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assert_killed_report(out)
        self.assertNotIn("no revali run recorded", out)
        self.assertFalse(os.path.isfile(lock_path(self.rdir())))
        self.assertFalse(os.path.isfile(self.tree_lock()))

    def test_an_earlier_result_is_not_passed_off_as_this_runs(self):  # AC-2
        self.earlier_state()
        self.plant_locks(iso_at(60))
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assert_killed_report(out)
        self.assertNotIn("needs_action", out)
        self.assertNotIn("fix F1", out)
        self.assertFalse(os.path.isfile(lock_path(self.rdir())))
        self.assertFalse(os.path.isfile(self.tree_lock()))
        state = State.load(self.rdir())
        self.assertEqual((state.stage, state.last_exit), ("needs_action", EXIT_ACTION))

    def test_an_earlier_death_is_not_reported_as_this_one(self):  # AC-2
        self.earlier_state(stage="review", last_exit=-1, message="reviewer round 1")
        self.plant_locks(iso_at(60))
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assert_killed_report(out)
        self.assertNotIn("died at stage", out)

    def test_run_then_wait_when_the_child_never_runs(self):  # AC-1, end to end
        # the child is gone before it does anything: spawn hands back a pid nobody has
        with mock.patch("revali.pipeline.spawn_detached", return_value=DEAD_PID):
            code, out = run_cli(["run"])
        self.assertEqual(code, EXIT_OK, out)  # run cannot tell: the child dies after it returns
        self.assertIn("started revali run (pid %d)" % DEAD_PID, out)
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assert_killed_report(out)
        # the stale locks are gone: the foreground rerun the message asks for can start
        self.assertFalse(os.path.isfile(lock_path(self.rdir())))
        self.assertFalse(os.path.isfile(self.tree_lock()))


class ARunThatStartedIsReportedAsToday(KilledCase):  # AC-3
    def test_state_written_in_the_lock_second_is_this_runs_result(self):
        state = self.earlier_state()
        self.plant_locks(state.updated_at)
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertIn("needs_action: fix F1", out)
        self.assertNotIn(KILLED, out)

    def test_a_started_run_that_died_is_still_died_at_stage(self):
        self.plant_locks(iso_at(-60))
        self.earlier_state(stage="review", last_exit=-1, message="reviewer round 1")
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("died at stage 'review'", out)
        self.assertNotIn(KILLED, out)

    def test_a_finished_run_without_a_lock_gives_its_result(self):
        self.earlier_state()
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertIn("needs_action: fix F1", out)

    def test_nothing_at_all_is_still_no_run_recorded(self):
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("no revali run recorded", out)
        self.assertNotIn(KILLED, out)

    def test_a_live_run_is_still_running(self):
        self.earlier_state()
        self.plant_locks(iso_at(60), pid=os.getpid())
        code, out = run_cli(["wait", "--timeout", "0.2s"])
        self.assertEqual(code, 4, out)
        self.assertIn("still running", out)
        self.assertNotIn(KILLED, out)

    def test_an_unreadable_lock_time_keeps_todays_report(self):
        # older lock records and tests carry a `since` that is not a time: no claim is made
        self.earlier_state()
        self.plant_locks("x")
        code, out = run_cli(["wait", "--timeout", "1s"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertNotIn(KILLED, out)


class StatusSaysTheSame(KilledCase):  # AC-4
    def test_no_state_file(self):
        self.plant_locks(now_iso())
        code, out = run_cli(["status"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("state: none", out)
        self.assertIn("running: no; the last run (pid %d) %s" % (DEAD_PID, KILLED), out)
        self.assertIn("revali run --foreground", out)
        self.assertTrue(os.path.isfile(lock_path(self.rdir())))  # status only reads

    def test_an_earlier_state_is_shown_after_the_explanation(self):
        self.earlier_state()
        self.plant_locks(iso_at(60))
        code, out = run_cli(["status"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("stage: needs_action", out)
        line = "running: no; the last run (pid %d) %s" % (DEAD_PID, KILLED)
        self.assertIn(line, out)
        self.assertIn("earlier run", out.split(line, 1)[1].splitlines()[0])

    def test_a_started_run_shows_no_such_line(self):
        state = self.earlier_state()
        self.plant_locks(state.updated_at)
        code, out = run_cli(["status"])
        self.assertNotIn(KILLED, out)


class NeverStartedRule(KilledCase):
    """The predicate itself, for the edges the CLI tests do not reach."""

    def test_cases(self):
        state = self.earlier_state()
        self.assertFalse(run_never_started(state, None))  # no lock: no claim
        self.assertTrue(run_never_started(None, {"pid": DEAD_PID, "since": "x"}))
        self.assertTrue(run_never_started(state, {"pid": DEAD_PID, "since": iso_at(60)}))
        self.assertFalse(run_never_started(state, {"pid": DEAD_PID, "since": state.updated_at}))
        self.assertFalse(run_never_started(state, {"pid": DEAD_PID, "since": iso_at(-60)}))
        self.assertFalse(run_never_started(state, {"pid": DEAD_PID}))  # no since
        # a lock time without an offset cannot be set against an offset time: no claim
        self.assertFalse(
            run_never_started(state, {"pid": DEAD_PID, "since": "2999-01-01T00:00:00"})
        )
        state.updated_at = ""  # a state written before updated_at existed
        self.assertFalse(run_never_started(state, {"pid": DEAD_PID, "since": iso_at(60)}))


class SkillAndDocs(KilledCase):  # AC-5
    def read_doc(self, *parts):
        with open(os.path.join(ROOT, *parts), "r", encoding="utf-8", newline="") as fh:
            return fh.read()

    def test_skill_says_what_to_do(self):
        text = self.read_doc("skill", "SKILL.md")
        self.assertIn(KILLED, text)
        self.assertIn('revali.py" run --foreground', text)  # the skill's full command form

    def test_workflow_says_it_and_names_agy_on_windows(self):
        text = self.read_doc("docs", "workflow.md")
        self.assertIn(KILLED, text)
        self.assertIn("revali run --foreground", text)
        agy = text.split("For agy as the author", 1)[1]
        self.assertIn("--foreground", agy.split("\n## ", 1)[0])
