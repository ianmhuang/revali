"""Review of feature/requeue-ci-without-machine, AC-1 to AC-9: what the wait for CI does with a
GitHub Actions job that ended without a step because GitHub had no machine for it.

`wait_for_checks` runs against a small GitHub that lives in this process: it answers the gh
command lines (`pr checks`, `api .../actions/jobs|runs/<id>`, `run rerun <id> --failed`) where
revali would start them. The clock is made up too, a sleep only moves it on, so a wait up to the
time limit takes no time and no process starts."""

import json
import os
import re
import subprocess
import tempfile
import unittest
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR
from revali.merge import wait_for_checks
from revali.preflight import Stop

LIMIT_MIN = 30
# outcome of a job: (state and bucket in `gh pr checks`, conclusion, number of steps it ran)
OUTCOMES = {
    "pass": ("SUCCESS", "pass", "success", 4),
    "skipped": ("SKIPPED", "skipping", "skipped", 0),
    "no machine": ("CANCELLED", "cancel", "cancelled", 0),
    "no machine, failed": ("FAILURE", "fail", "failure", 0),
    "failed": ("FAILURE", "fail", "failure", 3),
    "cancelled": ("CANCELLED", "cancel", "cancelled", 2),
    "running": ("IN_PROGRESS", "pending", None, 1),
    "queued": ("QUEUED", "pending", None, 0),
}
UNFINISHED = ("running", "queued")


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def passed(self):
        return self.now - 1000.0


class GitHub:
    """`runs`: run id -> {job name: its outcome in each attempt, the last one repeated}."""

    def __init__(self, clock, runs):
        self.clock, self.runs = clock, runs
        self.attempt = {run: 1 for run in runs}
        self.tries = {(run, name): 0 for run, jobs in runs.items() for name in jobs}
        self.slow = {}  # job name -> the seconds it runs before its outcome shows
        self.broken = {}  # "jobs", "runs" or "rerun" -> gh's error
        self.unlisted = 0  # how many answers of `pr checks` leave out a job started again
        self.no_steps = False  # a job's answer does not say which steps it ran
        self.reruns = []  # (argv after gh, seconds since the start)

    def outcome(self, run, name, tries):
        if self.clock.passed() < self.slow.get(name, 0):
            return "running"
        outcomes = self.runs[run][name]
        return outcomes[min(tries, len(outcomes) - 1)]

    def current(self, run):
        return {name: self.outcome(run, name, self.tries[run, name]) for name in self.runs[run]}

    def checks(self):
        found = []
        hide = self.unlisted > 0 and any(self.tries.values())
        self.unlisted -= hide
        for run in self.runs:
            for pos, (name, outcome) in enumerate(self.current(run).items()):
                if hide and self.tries[run, name]:
                    continue
                state, bucket = OUTCOMES[outcome][:2]
                number = run * 10000 + pos * 100 + self.tries[run, name] + 1
                link = "https://github.com/me/sample/actions/runs/%d/job/%d" % (run, number)
                found.append({"name": name, "state": state, "bucket": bucket, "link": link})
        return found

    def job(self, number):
        run, pos, tries = number // 10000, number // 100 % 100, number % 100
        outcome = self.outcome(run, list(self.runs[run])[pos], tries - 1)
        _, _, conclusion, steps = OUTCOMES[outcome]
        created, ended = attempt_times(tries)
        return {
            "id": number,
            "status": "in_progress" if outcome in UNFINISHED else "completed",
            "conclusion": conclusion,
            "created_at": created,
            "completed_at": None if outcome in UNFINISHED else ended,
            "steps": None if self.no_steps else [{"number": n + 1} for n in range(steps)],
        }

    def run(self, number):
        unfinished = any(outcome in UNFINISHED for outcome in self.current(number).values())
        status = "in_progress" if unfinished else "completed"
        return {"id": number, "status": status, "run_attempt": self.attempt[number]}

    def rerun(self, number):
        for name, outcome in self.current(number).items():
            if outcome not in ("pass", "skipped"):
                self.tries[number, name] += 1
        self.attempt[number] += 1

    def answer(self, argv):
        """(exit code, stdout, stderr)"""
        if argv[:2] == ["pr", "checks"]:
            return 0, json.dumps(self.checks()), ""
        if argv[:2] == ["run", "rerun"]:
            self.reruns.append((argv, self.clock.passed()))
            if "rerun" in self.broken:
                return 1, "", self.broken["rerun"]
            self.rerun(int(argv[2]))
            return 0, "", ""
        found = re.search(r"/actions/(jobs|runs)/(\d+)$", argv[1]) if argv[0] == "api" else None
        if not found:
            raise AssertionError("unexpected gh call: %s" % argv)
        kind, number = found.group(1), int(found.group(2))
        if kind in self.broken:
            return 1, "", self.broken[kind]
        data = self.job(number) if kind == "jobs" else self.run(number)
        if kind == "jobs" and "--jq" in argv and data["steps"] is not None:
            data["steps"] = len(data["steps"])  # the filter asks for their number
        return 0, json.dumps(data), ""

    def process(self, cmd, **_kw):
        code, out, err = self.answer([str(c) for c in cmd[1:]])
        return subprocess.CompletedProcess(cmd, code, out, err)


def attempt_times(tries):
    return "2027-01-01T%02d:00:07Z" % tries, "2027-01-01T%02d:15:09Z" % tries


class Log:
    def __init__(self):
        self.lines = []

    def stage(self, _name, text):
        self.lines.append(text)

    def detail(self, _text):
        pass


class WaitCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.logs = os.path.join(tmp.name, "logs")
        os.makedirs(self.logs)

    def wait(self, runs, required=(), slow=None, broken=None, unlisted=0, no_steps=False):
        """The Stop that ended the wait, or None when the merge may go on."""
        self.clock = Clock()
        self.github = GitHub(self.clock, runs)
        self.github.slow = slow or {}
        self.github.broken = broken or {}
        self.github.unlisted = unlisted
        self.github.no_steps = no_steps
        return self.wait_once_more(required)

    def wait_once_more(self, required=()):
        """A merge, on GitHub as the one before left it."""
        self.log = Log()
        env = {"REVALI_GH_CMD": "gh", "REVALI_POLL_SECONDS": "20"}
        with (
            mock.patch.dict(os.environ, env),
            mock.patch("subprocess.run", self.github.process),
            mock.patch("time.sleep", self.clock.sleep),
            mock.patch("time.monotonic", self.clock.monotonic),
        ):
            try:
                wait_for_checks(7, ".", LIMIT_MIN, list(required), self.log, self.logs)
            except Stop as stop:
                return stop
        return None

    def said(self):
        return "\n".join(self.log.lines)

    def assert_stopped(self, stop, code):
        self.assertIsNotNone(stop, "the merge would have gone on: %s" % self.said())
        self.assertEqual(stop.exit_code, code, str(stop))


class StartedAgain(WaitCase):
    """AC-1, AC-2, AC-7"""

    def test_until_it_passes(self):
        for outcome in ("no machine", "no machine, failed"):
            with self.subTest(outcome=outcome):
                stop = self.wait({1: {"linux": ["pass"], "mac": [outcome, outcome, "pass"]}})
                self.assertIsNone(stop, str(stop))
                self.assertEqual(
                    [argv for argv, _ in self.github.reruns],
                    [["run", "rerun", "1", "--failed"]] * 2,
                )
                self.assertRegex(self.said(), r"no machine.*\bmac\b.*started again")

    def test_one_rerun_for_all_jobs_of_a_run(self):
        jobs = {"linux": ["pass"], "mac 1": ["no machine", "pass"], "mac 2": ["no machine", "pass"]}
        self.assertIsNone(self.wait({1: jobs}))
        self.assertEqual(len(self.github.reruns), 1)

    def test_only_once_the_run_has_finished(self):
        jobs = {"win": ["pass"], "mac": ["no machine", "pass"]}
        self.assertIsNone(self.wait({1: jobs}, slow={"win": 300}))
        # `mac` ended at once, `win` of the same run only after 300 seconds
        self.assertEqual(len(self.github.reruns), 1)
        self.assertGreaterEqual(self.github.reruns[0][1], 300)

    def test_only_the_run_with_the_job_is_started(self):
        runs = {1: {"lint": ["pass"]}, 2: {"mac": ["no machine", "pass"]}}
        self.assertIsNone(self.wait(runs))
        self.assertEqual([argv[2] for argv, _ in self.github.reruns], ["2"])


class RealFailure(WaitCase):
    """AC-3"""

    def test_it_ends_the_merge_and_starts_nothing(self):
        for outcome in ("failed", "cancelled"):
            for required in ((), ("linux",)):
                with self.subTest(outcome=outcome, required=required):
                    jobs = {"linux": ["pass"], "mac": ["no machine"], "win": [outcome]}
                    stop = self.wait({1: jobs}, required)
                    self.assert_stopped(stop, EXIT_ACTION)
                    self.assertIn("win", str(stop))
                    self.assertNotIn("mac", str(stop))
                    self.assertEqual(self.github.reruns, [])

    def test_a_failure_after_the_rerun(self):
        stop = self.wait({1: {"linux": ["pass"], "mac": ["no machine", "failed"]}})
        self.assert_stopped(stop, EXIT_ACTION)
        self.assertIn("mac", str(stop))
        self.assertEqual(len(self.github.reruns), 1)


class TimeLimit(WaitCase):
    """AC-4 to AC-7: no machine for `mac` up to the time limit."""

    def assert_waited(self):
        self.assertGreaterEqual(self.clock.passed(), LIMIT_MIN * 60)
        self.assertGreater(len(self.github.reruns), 1)

    def assert_counted(self, text):
        """`text` names mac and says how often it was started again."""
        self.assertRegex(text, r"\bmac\b.*\b%d times\b" % len(self.github.reruns))

    def test_without_names(self):
        stop = self.wait({1: {"linux": ["pass"], "mac": ["no machine"]}})
        self.assert_stopped(stop, EXIT_ERROR)
        self.assert_waited()
        self.assert_counted(str(stop))

    def test_a_named_check(self):
        jobs = {"linux": ["pass"], "mac": ["no machine"]}
        stop = self.wait({1: jobs}, required=["linux", "mac"])
        self.assert_stopped(stop, EXIT_ERROR)
        self.assert_waited()
        self.assert_counted(str(stop))

    def test_not_named_and_all_named_passed(self):
        stop = self.wait({1: {"linux": ["pass"], "mac": ["no machine"]}}, required=["linux"])
        self.assertIsNone(stop, str(stop))
        self.assert_waited()  # it gets the whole time first
        line = [text for text in self.log.lines if "not verified" in text]
        self.assertEqual(len(line), 1, self.said())
        self.assert_counted(line[0])
        green = [text for text in self.log.lines if "green" in text]
        self.assertNotIn("mac", "".join(green))

    def test_not_named_but_a_named_one_did_not_pass(self):
        for name, jobs in (
            ("skipped", {"linux": ["skipped"], "mac": ["no machine"]}),
            ("not reported", {"lint": ["pass"], "mac": ["no machine"]}),
        ):
            with self.subTest(name):
                stop = self.wait({1: jobs}, required=["linux"])
                self.assert_stopped(stop, EXIT_ERROR)
                self.assertIn("linux", str(stop))

    def test_started_again_and_still_queued(self):
        jobs = {"linux": ["pass"], "mac": ["no machine", "queued"]}
        stop = self.wait({1: jobs}, required=["linux"])
        self.assertIsNone(stop, str(stop))
        self.assertRegex(self.said(), r"not verified.*\bmac\b")
        self.assert_stopped(self.wait({1: jobs}), EXIT_ERROR)

    def test_the_count_goes_on_in_a_second_merge(self):
        self.assert_stopped(self.wait({1: {"linux": ["pass"], "mac": ["no machine"]}}), EXIT_ERROR)
        first = len(self.github.reruns)
        stop = self.wait_once_more()
        self.assert_stopped(stop, EXIT_ERROR)
        self.assertGreater(len(self.github.reruns), first)
        self.assert_counted(str(stop))


class SameName(WaitCase):
    """AC-6 is about the check without a machine, not about another one of its name."""

    def test_the_other_one_holds_the_merge(self):
        for outcome in ("running", "queued"):
            with self.subTest(outcome=outcome):
                runs = {1: {"linux": ["pass"], "mac": ["no machine"]}, 2: {"mac": [outcome]}}
                stop = self.wait(runs, required=["linux"])
                self.assert_stopped(stop, EXIT_ERROR)
                self.assertIn("mac", str(stop))
                self.assertNotIn("2", [argv[2] for argv, _ in self.github.reruns])

    def test_the_other_one_passed(self):
        runs = {1: {"linux": ["pass"], "mac": ["no machine"]}, 2: {"mac": ["pass"]}}
        self.assertIsNone(self.wait(runs, required=["linux"]))
        self.assertRegex(self.said(), r"not verified.*\bmac\b")
        # named, both must have passed
        self.assert_stopped(self.wait(runs, required=["linux", "mac"]), EXIT_ERROR)


class NotListed(WaitCase):
    """AC-2, AC-4: gh leaves the job out for a while after it was started again."""

    def test_its_result_is_waited_for(self):
        for jobs in (
            {"linux": ["pass"], "mac": ["no machine", "failed"]},
            {"mac": ["no machine", "failed"]},  # then gh lists no check at all
        ):
            with self.subTest(jobs=list(jobs)):
                stop = self.wait({1: jobs}, unlisted=3)
                self.assert_stopped(stop, EXIT_ACTION)
                self.assertIn("mac", str(stop))

    def test_up_to_the_time_limit(self):
        jobs = {"linux": ["pass"], "mac": ["no machine", "pass"]}
        stop = self.wait({1: jobs}, unlisted=10**6)
        self.assert_stopped(stop, EXIT_ERROR)
        self.assertIn("mac", str(stop))


class CannotTell(WaitCase):
    """AC-8"""

    JOBS = {"linux": ["pass"], "mac": ["no machine"]}

    def test_it_counts_as_failed_and_says_why(self):
        for call in ("jobs", "runs", "rerun"):
            for required in ((), ("linux",)):
                with self.subTest(call=call, required=required):
                    error = "gh: trouble with %s (HTTP 502)" % call
                    stop = self.wait({1: self.JOBS}, required, broken={call: error})
                    self.assert_stopped(stop, EXIT_ACTION)
                    self.assertIn("mac", str(stop))
                    self.assertLess(self.clock.passed(), 120)  # at once, as a failure is
                    self.assertIn(error, self.said() + str(stop))

    def test_an_answer_that_does_not_say_which_steps_ran(self):
        stop = self.wait({1: self.JOBS}, no_steps=True)
        self.assert_stopped(stop, EXIT_ACTION)
        self.assertIn("mac", str(stop))
        self.assertEqual(self.github.reruns, [])
        self.assertIn("steps", self.said() + str(stop))


class Record(WaitCase):
    """AC-9"""

    def lines(self):
        found = []
        for name in os.listdir(self.logs):
            with open(os.path.join(self.logs, name), encoding="utf-8", newline="") as fh:
                found += fh.read().splitlines()
        return found

    def test_each_attempt_with_its_times(self):
        self.assertIsNone(
            self.wait({1: {"linux": ["pass"], "mac": ["no machine", "no machine", "pass"]}})
        )
        lines = self.lines()
        for tries in (1, 2):
            created, ended = attempt_times(tries)
            with self.subTest(attempt=tries):
                rows = [text for text in lines if created in text and ended in text]
                self.assertEqual(len(rows), 1, lines)
                self.assertIn("mac", rows[0])
        # the third attempt got a machine
        self.assertEqual([text for text in lines if attempt_times(3)[0] in text], [])

    def test_one_line_when_a_second_merge_meets_the_same_job(self):
        jobs = {"linux": ["pass"], "mac": ["no machine", "pass"]}
        self.assert_stopped(self.wait({1: jobs}, broken={"rerun": "HTTP 502"}), EXIT_ACTION)
        self.github.broken = {}
        self.assertIsNone(self.wait_once_more())
        self.assertEqual(len([text for text in self.lines() if attempt_times(1)[0] in text]), 1)

    def test_nothing_without_such_a_job(self):
        self.assert_stopped(self.wait({1: {"win": ["failed"]}}), EXIT_ACTION)
        self.assertEqual(self.lines(), [])


if __name__ == "__main__":
    unittest.main()
