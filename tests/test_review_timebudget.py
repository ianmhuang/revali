"""Acceptance tests for feature/ci-time-budget (M3.76).

AC-1: `over_budget(ids, seconds, budget)` of tests/test_time_budget.py on small suites whose
estimate is worked out by hand, and the tests of that module run here with `BUDGET_S` set just
above and just below the estimate of this repository's suite, which this file computes from
the AC's words: the seconds tests/durations.json records for the collected classes, plus the
tests of the other classes times the mean seconds per test of the recorded ones.

AC-2: a recorded class that is not collected adds nothing, and a durations file that is
missing, unreadable or lists no collected class gives a failure that names the file.

AC-3: what the failure message holds, and the order of its steps.

AC-4: the committed tests/durations.json and `BUDGET_S`. The file of this change does not list
this module, which the change's review added; once the file is recorded again it does, the
budget no longer has to be 1.25 times its total, and those tests skip. That the file lists
the reviewer-written modules class for class is tests/test_review_eightshards.py's check,
which runs against the new file as it is.
"""

import functools
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from unittest import mock

from tests import test_time_budget as budget
from tests.helpers import ROOT, rmtree_force
from tests.run_parallel import load_durations

RUNNER = os.path.join(ROOT, "tests", "run_parallel.py")
COMMITTED = os.path.join(ROOT, "tests", "durations.json")
VAR = "RUN_PARALLEL_SHARD"
COMMAND = "tests/run_parallel.py --durations-out tests/durations.json"
# change.md, What: the classes and the seconds of the recording of 2026-12-20
RECORDED_CLASSES = 1711
RECORDED_SECONDS = 12965
# modules the file recorded for M3.75.1 could not list: that change's own review tests,
# those of M3.75.2 and this change's
NEWER = (
    "tests.test_review_eightshards",
    "tests.test_light_fakes",
    "tests.test_review_fakestarts",
    "tests.test_review_gitlauncher",
    "tests.test_time_budget",
)


def ids_of(counts):
    """Test ids for `{class id: number of tests}`."""
    return ["%s.test_%d" % (name, i) for name, n in counts.items() for i in range(n)]


def class_of(test_id):
    return test_id.rsplit(".", 1)[0]


def estimate_of(ids, seconds):
    """AC-1's estimate, written from the AC."""
    counts = Counter(class_of(tid) for tid in ids)
    recorded = sum(seconds[name] for name in counts if name in seconds)
    listed_tests = sum(n for name, n in counts.items() if name in seconds)
    other_tests = sum(n for name, n in counts.items() if name not in seconds)
    return recorded + other_tests * recorded / listed_tests


@functools.lru_cache(maxsize=None)
def collected():
    """The test ids `tests/run_parallel.py --list` prints for the whole suite here."""
    res = subprocess.run(
        [sys.executable, RUNNER, "--list"],
        cwd=ROOT,
        env={k: v for k, v in os.environ.items() if k != VAR},
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        raise AssertionError("--list: exit %d\n%s" % (res.returncode, res.stderr))
    return tuple(line.strip() for line in res.stdout.splitlines() if line.strip())


def committed():
    with open(COMMITTED, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise AssertionError("tests/durations.json is not a JSON object")
    return data


def run_budget_module(limit):
    """Run the tests of tests/test_time_budget.py with `BUDGET_S` set to `limit`."""
    suite = unittest.defaultTestLoader.loadTestsFromModule(budget)
    result = unittest.TestResult()
    with mock.patch.object(budget, "BUDGET_S", limit):
        suite.run(result)
    return result


class Estimate(unittest.TestCase):
    """AC-1: what the estimate is, and that the budget itself still passes."""

    def test_recorded_seconds_count_once_per_class(self):
        # 7.5 s for a class of three tests and 2.5 s for a class of one: 10 s, not 25
        ids = ids_of({"pkg.mod.A": 3, "pkg.mod.B": 1})
        seconds = {"pkg.mod.A": 7.5, "pkg.mod.B": 2.5}
        self.assertEqual(budget.over_budget(ids, seconds, 11), "")
        self.assertEqual(budget.over_budget(ids, seconds, 10), "")
        self.assertEqual(budget.over_budget(ids, seconds, 10.0), "")
        self.assertNotEqual(budget.over_budget(ids, seconds, 9.99), "")
        self.assertNotEqual(budget.over_budget(ids, seconds, 9), "")

    def test_unlisted_classes_weigh_their_tests_times_the_mean_per_test(self):
        # listed: 9 s over one test and 3 s over three, so 12 s over 4 tests is 3 s a test
        # (the mean and the median of the two classes' own rates are both 5). Not listed:
        # three tests in two classes, 9 s more. 21 s in all.
        ids = ids_of({"pkg.mod.A": 1, "pkg.mod.B": 3, "pkg.new.X": 2, "pkg.new.Y": 1})
        seconds = {"pkg.mod.A": 9.0, "pkg.mod.B": 3.0}
        self.assertEqual(estimate_of(ids, seconds), 21.0)
        self.assertEqual(budget.over_budget(ids, seconds, 21), "")
        self.assertNotEqual(budget.over_budget(ids, seconds, 20.9), "")
        # 18 s would be the two new classes at one test each, or at the listed median
        self.assertRegex(budget.over_budget(ids, seconds, 18), r"\b21\b")

    def test_the_order_of_the_ids_does_not_matter(self):
        ids = ids_of({"pkg.mod.A": 1, "pkg.new.X": 2, "pkg.mod.B": 3})
        seconds = {"pkg.mod.B": 3.0, "pkg.mod.A": 9.0}
        for order in (ids, ids[::-1]):
            with self.subTest(first=order[0]):
                self.assertEqual(budget.over_budget(order, seconds, 18), "")
                self.assertNotEqual(budget.over_budget(order, seconds, 17.9), "")


class TheTestInTheSuite(unittest.TestCase):
    """AC-1: a test of tests/test_time_budget.py applies `BUDGET_S` to this suite."""

    @classmethod
    def setUpClass(cls):
        cls.estimate = estimate_of(collected(), load_durations(COMMITTED))

    def test_the_estimate_of_this_suite_is_the_limit_of_the_function(self):
        ids, seconds = collected(), load_durations(COMMITTED)
        self.assertGreater(self.estimate, 60)
        self.assertEqual(budget.over_budget(ids, seconds, self.estimate + 0.001), "")
        self.assertNotEqual(budget.over_budget(ids, seconds, self.estimate - 1), "")

    def test_it_fails_with_the_budget_one_second_under_the_estimate(self):
        result = run_budget_module(self.estimate - 1)
        self.assertEqual(result.errors, [])
        self.assertGreaterEqual(len(result.failures), 1)
        text = "\n".join(trace for _, trace in result.failures)
        self.assertIn(COMMAND, text)
        self.assertIn("approval", text)

    def test_it_passes_with_the_budget_at_the_estimate(self):
        result = run_budget_module(self.estimate + 0.001)
        self.assertGreaterEqual(result.testsRun, 1)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.failures, [])


class GoneAndUnusable(unittest.TestCase):
    """AC-2: a class that is gone, and a file with nothing to go by."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="timebudget ")
        cls.addClassCleanup(rmtree_force, cls.dir)
        cls.paths = {"missing": os.path.join(cls.dir, "missing.json")}
        files = {
            "not JSON": b"{not json",
            "a JSON list": b"[1, 2]",
            "not UTF-8": b'\xff\xfe{"pkg.mod.A": 1}',
            "empty": b"",
            "an empty object": b"{}",
            "another class only": b'{"pkg.mod.Other": 5.0}',
            "seconds that are text": b'{"pkg.mod.A": "fast"}',
        }
        for number, (label, data) in enumerate(files.items()):
            cls.paths[label] = os.path.join(cls.dir, "f%d.json" % number)
            with open(cls.paths[label], "wb") as fh:
                fh.write(data)
        cls.paths["a directory"] = os.path.join(cls.dir, "dir.json")
        os.mkdir(cls.paths["a directory"])

    def test_a_recorded_class_that_is_not_collected_adds_nothing(self):
        seconds = {"pkg.mod.A": 2.0, "pkg.mod.Gone": 1000.0}
        ids = ids_of({"pkg.mod.A": 1})
        self.assertEqual(budget.over_budget(ids, seconds, 2), "")
        self.assertNotIn("pkg.mod.Gone", budget.over_budget(ids, seconds, 1))
        # nor does it move the mean per test: one listed test of 2 s, one test not listed
        ids = ids_of({"pkg.mod.A": 1, "pkg.new.X": 1})
        self.assertEqual(budget.over_budget(ids, seconds, 4), "")
        self.assertNotEqual(budget.over_budget(ids, seconds, 3.9), "")

    def test_a_file_with_no_seconds_for_the_suite_fails_and_names_the_file(self):
        ids = ids_of({"pkg.mod.A": 2, "pkg.mod.B": 1})
        for label, path in self.paths.items():
            with self.subTest(file=label):
                text = budget.over_budget(ids, load_durations(path), 10**9)
                self.assertNotEqual(text, "")
                self.assertIn("durations.json", text)

    def test_a_file_that_lists_one_collected_class_is_enough(self):
        ids = ids_of({"pkg.mod.A": 2, "pkg.mod.B": 1})
        self.assertEqual(budget.over_budget(ids, {"pkg.mod.A": 1.0}, 10**9), "")


class Message(unittest.TestCase):
    """AC-3: the estimate, the budget, the classes without a time, the ten slowest and the
    steps."""

    @classmethod
    def setUpClass(cls):
        # 13 recorded classes of one test each, 10 to 130 s: 910 s, 70 s a test.
        # 17 classes of two tests each without a time: 34 * 70 = 2380 s more, 3290 s in all.
        cls.seconds = {"pkg.mod.C%02d" % i: 10.0 * i for i in range(1, 14)}
        counts = dict.fromkeys(cls.seconds, 1)
        counts.update({"pkg.new.N%02d" % i: 2 for i in range(1, 18)})
        cls.ids = ids_of(counts)
        cls.text = budget.over_budget(cls.ids, cls.seconds, 3000)

    def test_the_fixture_is_over_3000_and_within_3290(self):
        self.assertEqual(estimate_of(self.ids, self.seconds), 3290.0)
        self.assertNotEqual(self.text, "")
        self.assertEqual(budget.over_budget(self.ids, self.seconds, 3290), "")

    def test_it_gives_the_estimate_the_budget_and_the_classes_without_a_time(self):
        self.assertRegex(self.text, r"\b3290\b")
        self.assertRegex(self.text, r"\b3000\b")
        self.assertRegex(self.text, r"\b17\b")

    def test_it_lists_the_ten_slowest_recorded_classes_and_no_other(self):
        named = set(re.findall(r"pkg\.\w+\.\w+", self.text))
        self.assertEqual(named, {"pkg.mod.C%02d" % i for i in range(4, 14)})

    def test_the_steps_come_in_the_order_of_the_criterion(self):
        lower = self.text.lower()
        record = self.text.find(COMMAND)
        cheaper = lower.find("cheaper")
        approval = lower.find("approval")
        shards = lower.find("shard")
        for label, at in (("record", record), ("cheaper", cheaper), ("approval", approval)):
            self.assertGreaterEqual(at, 0, "%s is not in the message:\n%s" % (label, self.text))
        self.assertGreaterEqual(shards, 0, self.text)
        self.assertLess(record, cheaper, self.text)
        self.assertLess(cheaper, approval, self.text)
        self.assertLess(cheaper, shards, self.text)


class RecordedForThisChange(unittest.TestCase):
    """AC-4: the committed file is the recording of this change, and the budget follows it."""

    def setUp(self):
        self.data = committed()
        if any(name.startswith(__name__ + ".") for name in self.data):
            self.skipTest("tests/durations.json has been recorded again since this change")

    def test_it_lists_the_classes_of_the_recording(self):
        self.assertEqual(len(self.data), RECORDED_CLASSES)
        modules = {name.rsplit(".", 1)[0] for name in self.data}
        for module in NEWER:
            if not os.path.isfile(os.path.join(ROOT, *module.split(".")) + ".py"):
                continue  # a later change removed it
            with self.subTest(module=module):
                self.assertIn(module, modules)

    def test_the_budget_is_a_quarter_over_the_recorded_total(self):
        total = sum(self.data.values())
        self.assertAlmostEqual(total, RECORDED_SECONDS, delta=1.0)
        self.assertEqual(budget.BUDGET_S % 100, 0)
        # the nearest 100 to 1.25 times the total, whichever way a tie goes
        self.assertLessEqual(abs(budget.BUDGET_S - 1.25 * total), 50)


if __name__ == "__main__":
    unittest.main()
