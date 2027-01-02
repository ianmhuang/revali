"""Acceptance tests for ci/even-shards (M3.96.3.4.4), AC-1 and AC-2, through the script.

AC-1: `tests/run_parallel.py --durations-out FILE` on a throwaway tree whose class and module
fixtures move the clock of the worker forward by known amounts, so nothing waits. What the
file gives each class is its own setUpClass, tests and tearDownClass and nothing else.

AC-2: on a tree with a setUpClass that fails, one that skips and a tearDownClass that fails,
the runner counts, prints and ends as `python -m unittest` does on the same classes, which is
what it did before the change.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

from tests.helpers import ROOT, rmtree_force

RUNNER = os.path.join(ROOT, "tests", "run_parallel.py")
SLACK = 60  # seconds a loaded machine may add to a class; the fixtures below move 200 and more

CLOCK = """import time

_real = time.monotonic
_moved = [0.0]
time.monotonic = lambda: _real() + _moved[0]


def ahead(seconds):
    _moved[0] += seconds


class Slow:
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ahead(800)
"""

# every class has two tests, so the one worker runs them in the order of their names
FIRST = """import unittest

from tests import clock


class Case1Both(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        clock.ahead(1000)

    @classmethod
    def tearDownClass(cls):
        clock.ahead(2000)

    def test_0(self):
        clock.ahead(200)

    def test_1(self):
        clock.ahead(200)


class Case2Plain(unittest.TestCase):
    def test_0(self):
        pass

    def test_1(self):
        pass


class Case3Inherited(clock.Slow, unittest.TestCase):
    def test_0(self):
        pass

    def test_1(self):
        pass


class Case4TearDown(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        clock.ahead(4000)

    def test_0(self):
        pass

    def test_1(self):
        pass
"""

SECOND = """import unittest

from tests import clock


def setUpModule():
    clock.ahead(10000)


def tearDownModule():
    clock.ahead(20000)


class Case5InModule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        clock.ahead(1600)

    def test_0(self):
        pass

    def test_1(self):
        pass
"""

THIRD = """import unittest


class Case6Last(unittest.TestCase):
    def test_0(self):
        pass

    def test_1(self):
        pass
"""

EXPECTED = {
    "tests.test_a.Case1Both": 3400,  # 1000 + 2 * 200 + 2000
    "tests.test_a.Case2Plain": 0,
    "tests.test_a.Case3Inherited": 800,
    "tests.test_a.Case4TearDown": 4000,
    "tests.test_b.Case5InModule": 1600,  # not the 10000 and 20000 of its module
    "tests.test_c.Case6Last": 0,
}

MIXED = """import unittest

from tests import clock


class Case1Good(unittest.TestCase):
    def test_0(self):
        pass

    def test_1(self):
        pass


class Case2FailsSetUp(Case1Good):
    @classmethod
    def setUpClass(cls):
        clock.ahead(3000)
        raise ValueError("no set up today")


class Case3SkipsSetUp(Case1Good):
    @classmethod
    def setUpClass(cls):
        clock.ahead(5000)
        raise unittest.SkipTest("not on this machine")


class Case4FailsTearDown(Case1Good):
    @classmethod
    def tearDownClass(cls):
        clock.ahead(500)
        raise ValueError("no tear down today")


class Case5After(Case1Good):
    @classmethod
    def setUpClass(cls):
        clock.ahead(1000)
"""


def without_times(text):
    return re.sub(r"in \d+\.\d+s", "in Ns", text)


def summary(text):
    """(tests run, verdict line) of a unittest-style summary."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    found = re.match(r"Ran (\d+) tests? in ", lines[-2]) if len(lines) > 1 else None
    if not found:
        raise AssertionError("no summary in the output:\n%s" % text)
    return int(found.group(1)), lines[-1]


class TreeCase(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="revali class fixtures "))
        self.addCleanup(rmtree_force, self.root)
        self.start = os.path.join(self.root, "tests")
        os.mkdir(self.start)
        self.out_file = os.path.join(self.root, "measured.json")

    def write(self, **modules):
        for name, text in dict(modules, __init__="", clock=CLOCK).items():
            path = os.path.join(self.start, name + ".py")
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)

    def python(self, *args):
        """Exit code and output of this interpreter in the tree, none of CI's settings on."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("RUN_PARALLEL_")}
        res = subprocess.run(
            [sys.executable] + list(args),
            cwd=self.root,
            env=env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        return res.returncode, res.stdout + res.stderr

    def runner(self, *names):
        """The runner on the tree with one worker: exit code, output, recorded seconds."""
        code, out = self.python(
            *(RUNNER, "-s", self.start, "-t", self.root, "-j", "1"),
            *("--durations-out", self.out_file),
            *names,
        )
        with open(self.out_file, "r", encoding="utf-8") as fh:
            return code, out, json.load(fh)

    def check_seconds(self, seconds, expected):
        self.assertEqual(sorted(seconds), sorted(expected))
        for name, value in expected.items():
            with self.subTest(cls=name):
                self.assertGreaterEqual(seconds[name], value - 0.1)
                self.assertLess(seconds[name], value + SLACK)


class RecordedSeconds(TreeCase):
    """AC-1"""

    def test_a_class_has_its_own_fixtures_and_no_others(self):
        self.write(test_a=FIRST, test_b=SECOND, test_c=THIRD)
        code, out, seconds = self.runner()
        self.assertEqual(code, 0, out)
        self.assertEqual(summary(out), (12, "OK"))
        self.check_seconds(seconds, EXPECTED)


class BrokenFixtures(TreeCase):
    """AC-2"""

    def test_counts_output_and_exit_code_are_those_of_unittest(self):
        self.write(test_m=MIXED)
        cases = (
            # a failed setUpClass, a skipped one and a failed tearDownClass
            (
                1,
                {
                    "Case1Good": 0,
                    "Case2FailsSetUp": None,
                    "Case3SkipsSetUp": None,
                    "Case4FailsTearDown": 500,
                    "Case5After": 1000,
                },
            ),
            # a skipped one alone leaves the run green
            (0, {"Case1Good": 0, "Case3SkipsSetUp": None, "Case5After": 1000}),
        )
        for exit_code, classes in cases:
            with self.subTest(classes=list(classes)):
                names = ["tests.test_m." + name for name in classes]
                plain_code, plain = self.python("-m", "unittest", *names)
                code, out, seconds = self.runner(*names)
                self.assertEqual((plain_code, code), (exit_code, exit_code), out)
                self.assertEqual(summary(out), summary(plain))
                self.assertIn("skipped=1", summary(out)[1])
                if exit_code:
                    self.assertIn("errors=2", summary(out)[1])
                    # the worker's output is reprinted: tracebacks and all, as unittest's
                    self.assertIn(without_times(plain).strip(), without_times(out))
                # a class that ran no test is not recorded, and its neighbours do not get
                # what its setUpClass took
                expected = {
                    "tests.test_m." + name: value
                    for name, value in classes.items()
                    if value is not None
                }
                self.check_seconds(seconds, expected)


if __name__ == "__main__":
    unittest.main()
