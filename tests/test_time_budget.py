"""feature/ci-time-budget (M3.76): the suite fails once the recorded time of its tests passes a
budget.

CI slows down one cheap-looking test class at a time: in the 30 days to 2026-12-20 the class
seconds grew by 37% and nothing said so. `BUDGET_S` is the one place that holds the limit. It
is in the seconds of tests/durations.json, the sum over the test classes as the Windows host
recorded them, so it does not depend on the machine the suite runs on.

A class's seconds run from the start of its `setUpClass` to the end of its `tearDownClass`
(`TimedSuite` in tests/run_parallel.py). Module fixtures are not in them, and the budget does
not see what they cost.
"""

import os
import subprocess
import sys
import unittest
from collections import Counter
from typing import Dict, Sequence

from tests.helpers import ROOT
from tests.run_parallel import DURATIONS_FILE, SHARD_ENV, class_of, load_durations

RUNNER = os.path.join(ROOT, "tests", "run_parallel.py")
RECORD = "python tests/run_parallel.py --durations-out tests/%s" % DURATIONS_FILE

# 1.25 times the 9532 s recorded on 2027-01-02, to the nearest 100. Raise it only with the
# user's approval (CONVENTIONS.md, Test time).
BUDGET_S = 11900


def over_budget(ids: Sequence[str], durations: Dict[str, float], budget: float) -> str:
    """Why the suite `ids` does not fit `budget` seconds, or "" when it does. A class the
    durations do not list is estimated from the mean seconds per test of the listed ones (the
    median would be too low: most tests are fast and a few are slow)."""
    counts = Counter(class_of(tid) for tid in ids)
    known = {name: durations[name] for name in counts if name in durations}
    recorded = sum(known.values())
    if not recorded:
        return (
            "tests/%s has no seconds for any collected test class, so the suite's time cannot "
            "be checked. Record it on the idle Windows host: %s" % (DURATIONS_FILE, RECORD)
        )
    per_test = recorded / sum(counts[name] for name in known)
    unlisted = [name for name in counts if name not in known]
    estimate = recorded + per_test * sum(counts[name] for name in unlisted)
    if estimate <= budget:
        return ""
    slowest = sorted(known, key=lambda name: (-known[name], name))[:10]
    return "\n".join(
        [
            "the suite's test time is over its budget: about %.0f s, budget %.0f s"
            % (estimate, budget),
            "%d of %d classes have no recorded time and are estimated at %.2f s per test"
            % (len(unlisted), len(counts), per_test),
            "What to do, in this order:",
            "1. Record the times again, on the idle Windows host: %s" % RECORD,
            "   and with them those of Linux, in tests/durations-linux.json (the docstring of",
            "   tests/run_parallel.py has both commands).",
            "2. Still over: make slow tests cheaper (CONVENTIONS.md, Test time).",
            "3. Only with the user's approval: raise BUDGET_S in tests/test_time_budget.py, and",
            "   add CI shards in .github/workflows/test.yml if the run has become too long.",
            "The slowest recorded classes:",
        ]
        + ["  %7.1f s  %s" % (known[name], name) for name in slowest]
    )


def ids_of(counts: Dict[str, int]):
    return ["%s.test_%d" % (name, i) for name, n in counts.items() for i in range(n)]


class Estimate(unittest.TestCase):
    """AC-1, AC-2: what counts, and where the limit is."""

    def test_the_budget_itself_passes_and_anything_above_it_fails(self):
        ids = ids_of({"m.A": 1, "m.B": 4})
        seconds = {"m.A": 6.0, "m.B": 4.0}
        self.assertEqual(over_budget(ids, seconds, 10), "")
        self.assertIn("about 10 s, budget 9 s", over_budget(ids, seconds, 9))

    def test_an_unlisted_class_weighs_its_tests_times_the_mean(self):
        # 12 s over 4 listed tests is 3 s a test (their median per class is 1.5), so 12 + 2 * 3
        ids = ids_of({"m.A": 1, "m.B": 1, "m.C": 2, "m.New": 2})
        seconds = {"m.A": 9.0, "m.B": 1.5, "m.C": 1.5}
        self.assertEqual(over_budget(ids, seconds, 18), "")
        text = over_budget(ids, seconds, 17.9)
        self.assertIn("about 18 s", text)
        self.assertIn("1 of 4 classes have no recorded time", text)

    def test_a_class_that_is_gone_does_not_count(self):
        seconds = {"m.A": 2.0, "m.Gone": 500.0}
        self.assertEqual(over_budget(ids_of({"m.A": 1}), seconds, 2), "")
        self.assertNotIn("m.Gone", over_budget(ids_of({"m.A": 1}), seconds, 1))

    def test_no_usable_seconds_fail_instead_of_passing(self):
        ids = ids_of({"m.A": 1})
        missing = load_durations(os.path.join(ROOT, "tests", "no such file.json"))
        for seconds in (missing, {}, {"m.Other": 5.0}, {"m.A": 0.0}):
            with self.subTest(durations=seconds):
                text = over_budget(ids, seconds, 1000)
                self.assertIn("no seconds for any collected test class", text)
                self.assertIn(RECORD, text)


class Message(unittest.TestCase):
    """AC-3: the failure says what to do."""

    def test_the_ten_slowest_and_the_steps_in_order(self):
        seconds = {"m.C%02d" % i: float(i) for i in range(1, 13)}
        text = over_budget(ids_of(dict.fromkeys(seconds, 1)), seconds, 1)
        listed = [ln.split()[-1] for ln in text.split("\n") if " s  m.C" in ln]
        self.assertEqual(listed, ["m.C%02d" % i for i in range(12, 2, -1)])
        steps = [text.index(part) for part in (RECORD, "cheaper", "approval", "CI shards")]
        self.assertEqual(steps, sorted(steps))


class ThisSuite(unittest.TestCase):
    """AC-1, AC-4: the suite as it is now."""

    def test_the_suite_is_within_its_budget(self):
        res = subprocess.run(
            [sys.executable, RUNNER, "--list"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            cwd=ROOT,
            env={k: v for k, v in os.environ.items() if k != SHARD_ENV},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        ids = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        self.assertGreater(len(ids), 1000)
        durations = load_durations(os.path.join(ROOT, "tests", DURATIONS_FILE))
        problem = over_budget(ids, durations, BUDGET_S)
        if problem:
            self.fail(problem)

    def test_the_budget_is_at_most_a_quarter_over_the_recorded_total(self):
        # a recording that got faster lowers the budget, or what was won may be lost unseen
        total = sum(load_durations(os.path.join(ROOT, "tests", DURATIONS_FILE)).values())
        limit = round(1.25 * total / 100) * 100
        self.assertLessEqual(BUDGET_S, limit, "lower BUDGET_S to %d" % limit)


if __name__ == "__main__":
    unittest.main()
