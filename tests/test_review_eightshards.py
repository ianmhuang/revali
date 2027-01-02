"""Acceptance tests for feature/ci-windows-8-shards (M3.75.1).

AC-1: the workflow's matrix, read from its text with the standard library (no YAML library),
holds eight `windows-latest` jobs whose shard is 1..8 of 8, beside the four Ubuntu and three
macOS shard jobs it had; lint is on one Ubuntu job, push is the only trigger and `fail-fast`
is false. Since ci-faster-jobs (AC-7, author's change) Windows is eleven jobs, 1..11 of 11,
and macOS five; the classes keep their names, which tests/durations.json records.

AC-2, AC-4: each Windows job's `RUN_PARALLEL_SHARD` value is handed to
`tests/run_parallel.py --list` on this repository. The lists are the whole suite, no
test twice and no list empty, and by the seconds `tests/durations.json` records the heaviest
list is at most 1.1 times their mean.

AC-3: `tests/durations.json` against the classes the suite collects. The count of 1696
classes is the one change.md gives for the recording. A test class added after the recording
(this file's own, and those of later changes) is not in the file, and a later change may
remove one, so the whole suite is compared with a margin and only the reviewer-written
modules the file knows are compared exactly: those are not edited once they are committed.
"""

import functools
import json
import math
import os
import re
import statistics
import subprocess
import sys
import unittest
from collections import Counter

from tests.helpers import ROOT

RUNNER = os.path.join(ROOT, "tests", "run_parallel.py")
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "test.yml")
COMMITTED = os.path.join(ROOT, "tests", "durations.json")
VAR = "RUN_PARALLEL_SHARD"
ELEVEN = sorted("%d/11" % k for k in range(1, 12))
# the classes the suite collected when the file was recorded (change.md, What)
RECORDED_CLASSES = 1696


def workflow_text():
    with open(WORKFLOW, "r", encoding="utf-8", newline="") as fh:
        return fh.read().replace("\r\n", "\n")


def code_lines(text):
    """The lines of the workflow that are not blank and not a comment."""
    return [ln for ln in text.split("\n") if ln.strip() and not ln.lstrip().startswith("#")]


def indent_of(line):
    return len(line) - len(line.lstrip())


def under(lines, head):
    """The lines indented below the first line that reads `head`."""
    at = next(i for i, ln in enumerate(lines) if ln.strip() == head)
    out = []
    for ln in lines[at + 1 :]:
        if indent_of(ln) <= indent_of(lines[at]):
            break
        out.append(ln)
    return out


def matrix_legs(text):
    """The `include:` entries of the matrix, as dicts of strings, in the file's order."""
    legs = []
    for ln in under(code_lines(text), "include:"):
        item = ln.split(" #", 1)[0].strip()
        if item.startswith("- "):
            legs.append({})
            item = item[2:].strip()
        key, _, value = item.partition(":")
        legs[-1][key.strip()] = value.strip().strip("\"'")
    return legs


def on(legs, system):
    return [leg for leg in legs if leg.get("os", "").startswith(system)]


def shard_values(legs):
    return sorted("%s/%s" % (leg.get("shard"), leg.get("shards")) for leg in legs)


def class_of(test_id):
    return test_id.rsplit(".", 1)[0]


def module_of(class_id):
    return class_id.rsplit(".", 1)[0]


@functools.lru_cache(maxsize=None)
def listed(value=None):
    """The test ids `tests/run_parallel.py --list` prints here, as a job whose
    RUN_PARALLEL_SHARD is `value` would list them (None: the whole suite)."""
    env = {k: v for k, v in os.environ.items() if k != VAR}
    if value:
        env[VAR] = value
    res = subprocess.run(
        [sys.executable, RUNNER, "--list"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        raise AssertionError("--list (%s): exit %d\n%s" % (value, res.returncode, res.stderr))
    return tuple(line.strip() for line in res.stdout.splitlines() if line.strip())


def recorded():
    with open(COMMITTED, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise AssertionError("tests/durations.json is not a JSON object")
    return data


class EightWindowsJobs(unittest.TestCase):
    """AC-1: the Windows shard jobs, and the rest of the workflow as it was."""

    def setUp(self):
        self.text = workflow_text()
        self.legs = matrix_legs(self.text)
        self.windows = on(self.legs, "windows")

    def test_the_windows_leg_is_shards_one_to_eleven_of_eleven(self):
        self.assertEqual(
            sorted(self.windows, key=lambda leg: int(leg.get("shard", "0"))),
            [
                {"os": "windows-latest", "python": "3.x", "shard": str(k), "shards": "11"}
                for k in range(1, 12)
            ],
        )
        self.assertEqual(shard_values(self.windows), ELEVEN)
        # the job hands its two matrix values to the runner as K/N
        env = [ln.strip() for ln in code_lines(self.text) if ln.strip().startswith(VAR + ":")]
        self.assertEqual(len(env), 1, env)
        self.assertRegex(
            env[0],
            r"matrix\.shard\s*&&\s*format\(\s*'\{0\}/\{1\}'\s*,\s*matrix\.shard\s*,"
            r"\s*matrix\.shards\s*\)",
        )

    def test_the_other_jobs_are_the_ones_there_were(self):
        self.assertEqual(len(self.windows), 11, self.windows)
        self.assertEqual(
            on(self.legs, "ubuntu"),
            [
                {"os": "ubuntu-latest", "python": "3.11", "shard": "1", "shards": "2"},
                {"os": "ubuntu-latest", "python": "3.11", "shard": "2", "shards": "2"},
                {
                    "os": "ubuntu-latest",
                    "python": "3.x",
                    "lint": "true",
                    "shard": "1",
                    "shards": "2",
                },
                {"os": "ubuntu-latest", "python": "3.x", "shard": "2", "shards": "2"},
            ],
        )
        self.assertEqual(
            on(self.legs, "macos"),
            [
                {"os": "macos-latest", "python": "3.x", "shard": str(k), "shards": "5"}
                for k in range(1, 6)
            ],
        )
        # four Ubuntu, eleven Windows and five macOS jobs, and no other
        self.assertEqual(len(self.legs), 20, self.legs)

    def test_lint_the_trigger_and_fail_fast_stay(self):
        self.assertEqual(len(self.windows), 11, self.windows)
        lint = [leg for leg in self.legs if "lint" in leg]
        self.assertEqual(
            [(leg["os"], leg["python"], leg["lint"], leg.get("shard")) for leg in lint],
            [("ubuntu-latest", "3.x", "true", "1")],
        )
        lines = code_lines(self.text)
        # push, with no filter under it, and nothing else
        self.assertEqual([ln.rstrip() for ln in under(lines, "on:")], ["  push:"])
        self.assertNotIn("pull_request", "\n".join(lines))
        strategy = [ln.strip() for ln in under(lines, "strategy:")]
        fail_fast = [ln for ln in strategy if ln.startswith("fail-fast")]
        self.assertEqual(fail_fast, ["fail-fast: false"])


class EightShards(unittest.TestCase):
    """AC-2, AC-4: what the Windows jobs run, taken from the runner's `--list`."""

    @classmethod
    def setUpClass(cls):
        cls.values = shard_values(on(matrix_legs(workflow_text()), "windows"))
        cls.everything = listed()
        cls.parts = [listed(value) for value in cls.values]

    def test_the_eleven_jobs_run_every_test_once_and_none_is_empty(self):
        self.assertEqual(self.values, ELEVEN)
        self.assertGreater(len(self.everything), 1000)
        empty = [v for v, part in zip(self.values, self.parts, strict=True) if not part]
        self.assertEqual(empty, [])
        flat = [tid for part in self.parts for tid in part]
        self.assertEqual(sorted(flat), sorted(self.everything))
        # whole classes: no class is spread over two jobs
        homes = Counter(name for part in self.parts for name in {class_of(t) for t in part})
        self.assertEqual({name: n for name, n in homes.items() if n != 1}, {})

    def test_no_job_is_the_whole_suite(self):
        # a value the runner ignored would list everything eleven times over
        self.assertEqual(self.values, ELEVEN)
        for value, part in zip(self.values, self.parts, strict=True):
            with self.subTest(shard=value):
                self.assertLess(len(part), len(self.everything))

    def test_the_heaviest_job_is_within_a_tenth_of_the_mean(self):
        self.assertEqual(self.values, ELEVEN)
        data = recorded()
        counts = Counter(class_of(tid) for tid in self.everything)
        seconds = {name: float(data[name]) for name in counts if name in data}
        self.assertTrue(seconds)
        # a class added since the recording has no seconds: it weighs what the runner's
        # docstring gives it, its test count times the median seconds per test of the rest
        per_test = statistics.median(seconds[name] / counts[name] for name in seconds)
        weight = {name: seconds.get(name, counts[name] * per_test) for name in counts}
        loads = [sum(weight[name] for name in {class_of(t) for t in part}) for part in self.parts]
        self.assertEqual(len(loads), 11)
        mean = sum(loads) / len(loads)
        self.assertGreater(mean, 0)
        self.assertLessEqual(max(loads), 1.1 * mean, loads)
        # and by the recorded seconds alone, where nearly every class has them
        if len(seconds) >= 0.98 * len(counts):
            alone = [
                sum(seconds.get(name, 0.0) for name in {class_of(t) for t in part})
                for part in self.parts
            ]
            self.assertLessEqual(max(alone), 1.1 * sum(alone) / len(alone), alone)


class RecordedAgain(unittest.TestCase):
    """AC-3: the committed file against the classes the suite collects."""

    @classmethod
    def setUpClass(cls):
        cls.data = recorded()
        cls.collected = {class_of(tid) for tid in listed()}

    def test_the_file_holds_seconds_per_class(self):
        # the file of 2026-11-20 held 1121 classes
        self.assertGreaterEqual(len(self.data), 0.95 * RECORDED_CLASSES)
        for name, value in self.data.items():
            self.assertRegex(name, r"^tests\.\w+\.\w+$")
            self.assertNotIsInstance(value, bool, name)
            self.assertIsInstance(value, (int, float), name)
            self.assertTrue(math.isfinite(value) and value >= 0, "%s: %r" % (name, value))
        # a run of the suite, not a list of names
        self.assertGreater(sum(self.data.values()), 60)

    def test_the_file_lists_the_suite_of_the_recording(self):
        still = self.collected & set(self.data)
        # every class of the recording, less the few a later change may rename or remove
        # (the file of 2026-11-20 listed 1121 of them)
        self.assertGreaterEqual(len(still), 0.95 * RECORDED_CLASSES)
        # and next to none that is gone
        gone = sorted(set(self.data) - self.collected)
        self.assertLessEqual(len(gone), 0.05 * len(self.data), gone[:20])

    def test_the_reviewer_modules_the_file_knows_are_listed_class_for_class(self):
        # a full run records every class of a module or none (a module added later)
        self.assertGreaterEqual(len(self.collected & set(self.data)), 0.95 * RECORDED_CLASSES)
        reviewer = re.compile(r"^tests\.test_review_\w+$")
        known = {module_of(name) for name in self.data if reviewer.match(module_of(name))}
        self.assertGreater(len(known), 200)
        in_file = {name for name in self.data if module_of(name) in known}
        in_suite = {name for name in self.collected if module_of(name) in known}
        self.assertEqual(sorted(in_suite - in_file), [], "collected, not in the file")
        self.assertEqual(sorted(in_file - in_suite), [], "in the file, no longer collected")


if __name__ == "__main__":
    unittest.main()
