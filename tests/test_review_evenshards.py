"""Acceptance tests for ci/even-shards (M3.96.3.4.4), AC-3 to AC-6: the two committed files of
class times, the shards they give this repository's suite, and the budget.

AC-3: both files against the classes the suite collects. Later changes add classes and may
remove a few, so the comparison has a margin; the 1918 classes are those of the recording.

AC-4, AC-5: for each system, the number of shards in the workflow's matrix and the worker count
the AC gives. The suite is listed once and split by the runner's own functions; the two Ubuntu
shards are also listed by the script, with the variable CI sets.

AC-6: the budget against the recorded total. Once the file is recorded again it lists this
module, and only the check that tests/test_time_budget.py compares the two stays.
"""

import functools
import json
import math
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

from tests import run_parallel
from tests import test_time_budget as budget
from tests.helpers import ROOT

RUNNER = os.path.join(ROOT, "tests", "run_parallel.py")
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "test.yml")
WINDOWS_FILE = "durations.json"
LINUX_FILE = "durations-linux.json"
RECORDED_CLASSES = 1918
RECORDED_SECONDS = 9532  # change.md, How it was checked

# system: (workers, class times), AC-4 and AC-9
SYSTEMS = {
    "windows": (4, WINDOWS_FILE),
    "macos": (6, LINUX_FILE),
    "ubuntu": (8, LINUX_FILE),
}


def class_of(test_id):
    return test_id.rsplit(".", 1)[0]


def recorded(name):
    with open(os.path.join(ROOT, "tests", name), "r", encoding="utf-8") as fh:
        return json.load(fh)


@functools.lru_cache(maxsize=None)
def listed(shard="", durations=""):
    """What `tests/run_parallel.py --list` prints here with these two variables."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("RUN_PARALLEL_")}
    env.update(RUN_PARALLEL_SHARD=shard, RUN_PARALLEL_DURATIONS=durations)
    res = subprocess.run(
        [sys.executable, RUNNER, "--list"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        raise AssertionError("--list: exit %d\n%s" % (res.returncode, res.stderr))
    return tuple(line.strip() for line in res.stdout.splitlines() if line.strip())


def shard_counts():
    """{system: N} of the `shards: N` its jobs have in the workflow's matrix."""
    with open(WORKFLOW, "r", encoding="utf-8") as fh:
        text = fh.read()
    out = {}
    for system, entry in re.findall(r"- os: (\w+)-latest\n((?: +(?!- )\w+: [^\n]+\n)+)", text):
        out.setdefault(system, set()).add(int(re.search(r"shards: (\d+)", entry).group(1)))
    return {system: counts.pop() for system, counts in out.items() if len(counts) == 1}


class RecordedClasses(unittest.TestCase):
    """AC-3"""

    def test_both_files_list_the_suite_of_the_recording(self):
        collected = {class_of(tid) for tid in listed()}
        for name in (WINDOWS_FILE, LINUX_FILE):
            with self.subTest(file=name):
                data = recorded(name)
                for cls, value in data.items():
                    self.assertIsInstance(value, (int, float), cls)
                    self.assertTrue(math.isfinite(value) and value >= 0, cls)
                self.assertGreaterEqual(len(collected & set(data)), 0.95 * RECORDED_CLASSES)
                gone = sorted(set(data) - collected)
                self.assertLessEqual(len(gone), 0.05 * len(data), gone[:20])


class EvenShards(unittest.TestCase):
    """AC-4, AC-5"""

    @classmethod
    def setUpClass(cls):
        cls.suite = listed()
        cls.shards = shard_counts()

    def split(self, system):
        """The shards of a system, and the weight of each class there."""
        weights = run_parallel.class_weights(
            self.suite,
            run_parallel.load_durations(os.path.join(ROOT, "tests", SYSTEMS[system][1])),
        )
        self.assertIsNotNone(weights, "no recorded seconds for %s" % system)
        n = self.shards[system]
        parts = [run_parallel.select_shard(self.suite, k, n, weights) for k in range(1, n + 1)]
        return parts, weights

    def test_the_longest_worker_is_within_a_tenth_of_the_mean(self):
        self.assertEqual(set(self.shards), set(SYSTEMS))
        for system, (workers, _name) in SYSTEMS.items():
            with self.subTest(system=system):
                parts, weights = self.split(system)
                loads = []
                for part in parts:
                    for ids in run_parallel.shard(part, workers, weights):
                        seconds = [weights[name] for name in {class_of(tid) for tid in ids}]
                        loads.append((sum(seconds), max(seconds)))
                self.assertEqual(len(loads), workers * len(parts))
                mean = sum(load for load, _ in loads) / len(loads)
                self.assertGreater(mean, 0)
                # 0.01 s: the precision of the recorded seconds
                over = [pair for pair in loads if pair[0] > max(1.1 * mean, pair[1] + 0.01)]
                self.assertEqual(over, [], "mean %.2f s" % mean)

    def test_the_shards_of_each_system_hold_every_test_once(self):
        self.assertGreater(len(self.suite), 1000)
        self.assertEqual(len(set(self.suite)), len(self.suite))
        for system in SYSTEMS:
            with self.subTest(system=system):
                parts, _weights = self.split(system)
                self.assertTrue(all(parts), "a shard with no test")
                self.assertEqual(sorted(t for part in parts for t in part), sorted(self.suite))

    def test_the_script_makes_the_same_shards_with_the_variable_ci_sets(self):
        parts, _weights = self.split("ubuntu")
        self.assertEqual(len(parts), 2)
        by_script = [listed("%d/2" % k, LINUX_FILE) for k in (1, 2)]
        self.assertEqual([sorted(part) for part in by_script], [sorted(part) for part in parts])
        self.assertEqual(sorted(by_script[0] + by_script[1]), sorted(self.suite))


class Budget(unittest.TestCase):
    """AC-6"""

    def test_the_budget_is_a_quarter_over_this_recording(self):
        data = recorded(WINDOWS_FILE)
        if any(name.startswith(__name__ + ".") for name in data):
            return  # recorded again since: the next test says what still holds
        total = sum(data.values())
        self.assertAlmostEqual(total, RECORDED_SECONDS, delta=1)
        self.assertEqual(budget.BUDGET_S % 100, 0)
        self.assertLessEqual(abs(budget.BUDGET_S - 1.25 * total), 50)
        self.assertLess(budget.BUDGET_S, 16200)

    def test_a_budget_far_above_the_recorded_total_is_noticed(self):
        suite = unittest.defaultTestLoader.loadTestsFromModule(budget)
        result = unittest.TestResult()
        # its tests that start a process are about a budget that is too low
        no_process = mock.patch("subprocess.run", side_effect=unittest.SkipTest("no process here"))
        far = 2 * sum(recorded(WINDOWS_FILE).values())
        with mock.patch.object(budget, "BUDGET_S", far), no_process:
            suite.run(result)
        self.assertEqual(result.errors, [])
        self.assertEqual(len(result.failures), 1, result.failures)
        self.assertIn("BUDGET_S", result.failures[0][1])


if __name__ == "__main__":
    unittest.main()
