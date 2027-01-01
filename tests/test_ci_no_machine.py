"""`revali merge` and a CI job that ended because GitHub had no machine for it: the job has no
result, its run is started again, and what happens at the time limit."""

import json
import os
import tempfile
import unittest
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK, cijobs, merge
from revali.preflight import Stop
from tests.helpers import ROOT, run_cli
from tests.test_required_checks import MergeCase

LINK = "https://github.example/me/sample/actions/runs/%d/job/%d"


def check(name, bucket, run=1, job=0, state=""):
    link = LINK % (run, job) if job else "https://ci.example/build/5"
    return {"name": name, "state": state or bucket.upper(), "bucket": bucket, "link": link}


def job(steps=0, conclusion="cancelled"):
    times = {"created_at": "2027-01-01T11:28:50Z", "completed_at": "2027-01-01T11:43:52Z"}
    return dict(times, status="completed", conclusion=conclusion, steps=steps)


class FakeLog:
    def __init__(self):
        self.lines = []
        self.detail = None

    def stage(self, _name, text):
        self.lines.append(text)


class Waiting(unittest.TestCase):
    """`wait_for_checks` on made-up answers; no process starts."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.logs = os.path.join(tmp.name, "logs")
        self.log = FakeLog()
        self.jobs, self.runs = {}, {1: {"status": "completed", "run_attempt": 1}}
        self.started = []
        self.start_answer = ""
        for target, name, new in (
            (cijobs, "_ask", self.ask),
            (cijobs, "_start_again", self.start),
            (cijobs, "AGAIN_WAIT_S", 0),
            (merge, "_poll_seconds", lambda: 0.001),
        ):
            patcher = mock.patch.object(target, name, new)
            patcher.start()
            self.addCleanup(patcher.stop)

    def ask(self, kind, number, _cwd, _log):
        found = (self.jobs if kind == "jobs" else self.runs).get(int(number))
        return (dict(found), "") if found else (None, "HTTP 502")

    def start(self, run, _cwd, _log):
        self.started.append(int(run))
        if not self.start_answer:
            self.runs[int(run)]["run_attempt"] += 1
        return self.start_answer

    def wait(self, *answers, minutes=1, required=()):
        """The last answer is given again for as long as it is asked."""
        answers = list(answers)
        with mock.patch.object(
            merge, "pr_checks", lambda *_: answers.pop(0) if len(answers) > 1 else answers[0]
        ):
            merge.wait_for_checks(7, ".", minutes, list(required), self.log, self.logs)

    def stopped(self, *answers, **kw):
        with self.assertRaises(Stop) as caught:
            self.wait(*answers, **kw)
        return caught.exception.exit_code, str(caught.exception)

    def said(self):
        return "\n".join(self.log.lines)

    def test_it_is_started_again_until_it_passes(self):
        self.jobs = {11: job(), 12: job()}
        for bucket in ("cancel", "fail"):
            with self.subTest(bucket=bucket):
                self.started.clear()
                self.runs[1]["run_attempt"] = 1
                self.wait(
                    [check("linux", "pass", job=10), check("mac", bucket, job=11)],
                    [check("linux", "pass", job=10), check("mac", "pending", job=12)],
                    [check("linux", "pass", job=10), check("mac", bucket, job=12)],
                    [check("linux", "pass", job=10), check("mac", "pass", job=13)],
                )
                self.assertEqual(self.started, [1, 1])
        self.assertIn("no machine took mac; started again (time 1)", self.said())
        self.assertIn("no machine took mac; started again (time 2)", self.said())
        self.assertIn("CI checks green: linux, mac", self.said())

    def test_a_run_is_started_once_for_all_its_jobs_and_once_per_attempt(self):
        self.jobs = {11: job(), 12: job()}
        idle = [check("mac 1", "cancel", job=11), check("mac 2", "cancel", job=12)]
        # GitHub can show the old answer for a while after the rerun
        with mock.patch.object(cijobs, "AGAIN_WAIT_S", 60):
            passed = [check("mac 1", "pass", job=13), check("mac 2", "pass", job=14)]
            self.wait(idle, idle, idle, passed)
        self.assertEqual(self.started, [1])

    def test_it_waits_for_the_rest_of_the_run_first(self):
        self.jobs = {11: job()}
        self.runs[1]["status"] = "in_progress"
        code, _ = self.stopped(
            [check("mac", "cancel", job=11), check("win", "pending", job=12)], minutes=0
        )
        self.assertEqual((code, self.started), (EXIT_ERROR, []))

    def test_a_job_that_ran_a_step_ends_the_merge(self):
        self.jobs = {11: job(), 12: job(steps=3, conclusion="failure")}
        for bucket in ("fail", "cancel"):
            code, text = self.stopped(
                [check("mac", "cancel", job=11), check("win", bucket, job=12)]
            )
            self.assertEqual((code, text), (EXIT_ACTION, "CI checks failed: win"))
        self.assertEqual(self.started, [])

    def test_another_ci_is_judged_as_before(self):
        code, text = self.stopped([check("build", "cancel")])
        self.assertEqual((code, text), (EXIT_ACTION, "CI checks failed: build"))

    def test_the_time_limit_without_names(self):
        self.jobs = {11: job()}
        code, text = self.stopped(
            [check("linux", "pass", job=10), check("mac", "cancel", job=11)], minutes=0
        )
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("mac (no machine, started again 1 time)", text)

    def test_the_time_limit_when_a_named_check_has_no_result(self):
        self.jobs = {11: job()}
        code, text = self.stopped(
            [check("linux", "pass", job=10), check("mac", "cancel", job=11)],
            minutes=0,
            required=["linux", "mac"],
        )
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("mac (no machine, started again 1 time)", text)
        self.assertNotIn("linux", text.split(";")[0])

    def test_the_time_limit_when_all_named_checks_passed(self):
        self.jobs = {11: job()}
        linux = check("linux", "pass", job=10)
        self.wait(
            [linux, check("mac", "cancel", job=11)],
            [linux, check("mac", "pending", job=12, state="QUEUED")],
            minutes=0.002,
            required=["linux"],
        )
        self.assertIn("CI checks green: linux", self.said())
        self.assertIn("not verified, no machine: mac (started again 1 time)", self.said())

    def test_a_check_that_runs_at_the_time_limit_still_holds_the_merge(self):
        self.jobs = {11: job()}
        linux = check("linux", "pass", job=10)
        code, text = self.stopped(
            [linux, check("mac", "cancel", job=11)],
            [linux, check("mac", "pending", job=12, state="IN_PROGRESS")],
            minutes=0.002,
            required=["linux"],
        )
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("mac (pending)", text)

    def test_two_checks_of_one_name_are_told_apart(self):
        """review-1 F1: what one of them lacks does not excuse the other."""
        self.jobs = {11: job()}
        self.runs[2] = {"status": "completed", "run_attempt": 1}
        linux, idle = check("linux", "pass", job=10), check("mac", "cancel", run=1, job=11)
        for state in ("IN_PROGRESS", "QUEUED"):  # of another workflow, never started again
            other = check("mac", "pending", run=2, job=21, state=state)
            with self.subTest(state=state):
                code, text = self.stopped([linux, idle, other], minutes=0.002, required=["linux"])
                self.assertEqual(code, EXIT_ERROR)
                self.assertIn("mac (pending)", text)

    def test_a_started_check_that_is_not_listed_is_waited_for(self):
        """review-1 F3"""
        self.jobs = {11: job()}
        linux = check("linux", "pass", job=10)
        first = [linux, check("mac", "cancel", job=11)]
        code, text = self.stopped(first, [linux], minutes=0.002)
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("mac (not reported, started again 1 time)", text)
        code, _ = self.stopped([check("mac", "cancel", job=11)], [], minutes=0.002)
        self.assertEqual(code, EXIT_ERROR)
        self.log.lines.clear()
        self.runs[1]["run_attempt"] = 1
        self.wait(first, [linux], [linux, check("mac", "pass", job=12)])
        self.assertIn("CI checks green: linux, mac", self.said())

    def test_a_second_merge_goes_on_counting(self):
        """review-1 F4: no second line for the same job, and the count is the run's."""
        self.jobs = {11: job(), 12: job()}
        self.stopped([check("mac", "cancel", job=11)], minutes=0)
        self.runs[1]["run_attempt"] = 1  # the rerun does not show yet
        self.stopped([check("mac", "cancel", job=11)], minutes=0)
        self.runs[1]["run_attempt"] = 2
        _, text = self.stopped([check("mac", "cancel", job=12)], minutes=0)
        self.assertIn("mac (no machine, started again 2 times)", text)
        with open(os.path.join(self.logs, cijobs.RECORD), encoding="utf-8") as fh:
            self.assertEqual([json.loads(line)["job"] for line in fh], ["11", "12"])

    def test_an_answer_without_steps_is_no_answer(self):
        """review-1 F5"""
        self.jobs = {11: job(steps=None)}
        self.assertEqual(
            self.stopped([check("mac", "cancel", job=11)]), (EXIT_ACTION, "CI checks failed: mac")
        )
        self.assertIn("could not tell whether mac got a machine: no steps", self.said())
        self.assertEqual(self.started, [])

    def test_gh_cannot_tell_or_cannot_start_it(self):
        answer = [check("mac", "cancel", job=11)]
        self.assertEqual(self.stopped(answer), (EXIT_ACTION, "CI checks failed: mac"))
        self.assertIn("could not tell whether mac got a machine: HTTP 502", self.said())
        self.jobs = {11: job()}
        self.start_answer = "HTTP 403"
        self.assertEqual(self.stopped(answer), (EXIT_ACTION, "CI checks failed: mac"))
        self.assertIn("could not start mac again: HTTP 403", self.said())
        self.start_answer = ""
        self.runs = {}
        self.assertEqual(self.stopped(answer), (EXIT_ACTION, "CI checks failed: mac"))

    def test_each_attempt_is_on_record(self):
        self.jobs = {11: job(), 12: job()}
        self.wait(
            [check("mac", "cancel", job=11)],
            [check("mac", "cancel", job=12)],
            [check("mac", "cancel", job=12)],
            [check("mac", "pass", job=13)],
        )
        with open(os.path.join(self.logs, cijobs.RECORD), encoding="utf-8", newline="") as fh:
            text = fh.read()
        self.assertNotIn("\r", text)
        rows = [json.loads(line) for line in text.splitlines()]
        self.assertEqual([r["job"] for r in rows], ["11", "12"])
        self.assertEqual(rows[0]["check"], "mac")
        self.assertEqual(rows[0]["created_at"], "2027-01-01T11:28:50Z")
        self.assertEqual(rows[0]["completed_at"], "2027-01-01T11:43:52Z")


class Backoff(unittest.TestCase):
    def test_the_wait_doubles(self):
        again = cijobs.NoMachine(".", None, "")
        self.assertEqual([again.pause(n) for n in (0, 1, 2, 3, 4)], [0, 60, 120, 240, 480])
        self.assertEqual(again.pause(40), 900)


class ThroughGh(MergeCase):
    """The same through the fake gh."""

    def test_merged_after_the_rerun(self):
        self.ready()
        self.scenario(
            {
                "jobs": {"11": job()},
                "runs": {"1": {"status": "completed", "run_attempt": 1}},
                "checks_sequence": [
                    [check("linux", "pass", job=10), check("mac", "cancel", job=11)],
                    [check("linux", "pass", job=10), check("mac", "pass", job=12)],
                ],
            }
        )
        code, out = run_cli(["merge"])
        self.assert_merged(code, out, asked=2)
        self.assertEqual(
            [c["argv"] for c in self.calls("run")], [["run", "rerun", "1", "--failed"]]
        )
        self.assertIn("no machine took mac; started again (time 1)", out)
        self.assertEqual(code, EXIT_OK)


class Texts(unittest.TestCase):
    def read(self, *rel):
        with open(os.path.join(ROOT, *rel), encoding="utf-8") as fh:
            return " ".join(fh.read().split())

    def test_pages_and_skill(self):
        for page in (("side-effects", "merge.md"), ("side-effects.md",)):  # review-1 F2
            self.assertIn("gh run rerun <id> --failed", self.read("docs", *page))
        self.assertIn("no machine", self.read("docs", "configuration", "pull-requests.md"))
        self.assertIn(cijobs.RECORD, self.read("docs", "files", "branch.md"))
        skill = self.read("skill", "SKILL.md")
        self.assertNotIn("may be rerun once", skill)
        self.assertIn("`revali merge` starts it again", skill)


if __name__ == "__main__":
    unittest.main()
