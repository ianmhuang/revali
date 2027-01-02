"""ci/even-shards (M3.96.3.4.4): the seconds `tests/run_parallel.py` records for a test class
include its setUpClass and tearDownClass, and what a run prints and counts stays as it was."""

import io
import json
import os
import re
import tempfile
import types
import unittest
from unittest import mock

from tests import run_parallel
from tests.helpers import rmtree_force
from tests.test_shard_durations import Tree

# the class fixtures take minutes by a clock the module itself moves, so nothing waits
SLOW_FIXTURES = """
import time
import unittest

real = time.monotonic
ahead = [0]
time.monotonic = lambda: real() + ahead[0]


class SlowSetUp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ahead[0] += 1000

    def test_one(self):
        pass

    def test_two(self):
        pass


class SlowTearDown(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        ahead[0] += 5000

    def test_one(self):
        pass


class Plain(unittest.TestCase):
    def test_one(self):
        pass
"""


class Clock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now


def case(name, clock, setup=0.0, test=0.0, teardown=0.0, tests=2, fail=None):
    """A test class whose parts take these seconds of `clock`; `fail` maps a part to the
    type of exception it raises."""
    fail = fail or {}

    def part(key, seconds):
        def run(_self):
            clock.now += seconds
            if key in fail:
                raise fail[key]("no")

        return run

    body = {"test_%d" % i: part("test", test) for i in range(tests)}
    body["setUpClass"] = classmethod(part("setUpClass", setup))
    body["tearDownClass"] = classmethod(part("tearDownClass", teardown))
    return type(name, (unittest.TestCase,), dict(body, __module__=__name__, __qualname__=name))


def cases_of(*classes):
    return [cls(name) for cls in classes for name in sorted(vars(cls)) if name.startswith("test_")]


def run(suite, resultclass):
    out = io.StringIO()
    result = unittest.TextTestRunner(stream=out, verbosity=1, resultclass=resultclass).run(suite)
    return result, re.sub(r"in \d+\.\d+s", "in Ns", out.getvalue())


class Seconds(unittest.TestCase):
    """AC-1: what is in a class's seconds."""

    def setUp(self):
        self.clock = Clock()
        patched = mock.patch.object(run_parallel, "time", self.clock)
        patched.start()
        self.addCleanup(patched.stop)

    def seconds(self, *classes):
        result, _ = run(run_parallel.TimedSuite(cases_of(*classes)), run_parallel.TimedResult)
        return {name.rsplit(".", 1)[1]: value for name, value in result.class_seconds().items()}

    def test_setup_tests_and_teardown_all_count(self):
        one = case("One", self.clock, setup=10, test=1, teardown=5)
        self.assertEqual(self.seconds(one), {"One": 17.0})

    def test_each_class_gets_its_own_fixtures_and_no_other(self):
        classes = [
            case("One", self.clock, setup=10, test=1, teardown=5),
            case("Two", self.clock, test=2),
            case("Three", self.clock, setup=100, test=3, tests=1),
        ]
        self.assertEqual(self.seconds(*classes), {"One": 17.0, "Two": 4.0, "Three": 103.0})

    def test_module_fixtures_belong_to_no_class(self):
        def module(_seconds):
            def fixture():
                self.clock.now += _seconds

            return fixture

        fixtures = types.ModuleType("with_fixtures")
        fixtures.setUpModule, fixtures.tearDownModule = module(50), module(70)
        one = case("One", self.clock, setup=10, test=1, teardown=5)
        one.__module__ = "with_fixtures"
        with mock.patch.dict("sys.modules", with_fixtures=fixtures):
            self.assertEqual(self.seconds(one), {"One": 17.0})
        self.assertEqual(self.clock.now, 137.0)

    def test_a_class_that_ran_no_test_has_no_seconds(self):
        for error in (ValueError, unittest.SkipTest):
            with self.subTest(error=error):
                broken = case("Broken", self.clock, setup=10, fail={"setUpClass": error})
                before = case("Before", self.clock, test=3, tests=1)
                after = case("After", self.clock, setup=1, test=1, tests=1)
                # nor do its neighbours get what its setUpClass took
                self.assertEqual(self.seconds(before, broken, after), {"Before": 3.0, "After": 2.0})


class SameRun(unittest.TestCase):
    """AC-2: counts, output and verdict are those of the suite unittest itself builds."""

    def test_whatever_part_fails_or_skips(self):
        clock = Clock()
        for error in (ValueError, unittest.SkipTest, AssertionError):
            for part in ("setUpClass", "test", "tearDownClass"):
                with self.subTest(part=part, error=error):
                    classes = [
                        case("Before", clock),
                        case("Broken", clock, fail={part: error}),
                        case("After", clock),
                    ]
                    plain, text = run(
                        unittest.TestSuite(cases_of(*classes)), unittest.TextTestResult
                    )
                    timed, timed_text = run(
                        run_parallel.TimedSuite(cases_of(*classes)), run_parallel.TimedResult
                    )
                    self.assertEqual(timed_text, text)
                    self.assertEqual(timed.testsRun, plain.testsRun)
                    self.assertEqual(timed.wasSuccessful(), plain.wasSuccessful())
                    self.assertEqual(run_parallel.counts_of(timed), run_parallel.counts_of(plain))


class Recorded(unittest.TestCase):
    """AC-1 through the script: what `--durations-out` writes."""

    def test_the_file_has_the_fixtures_seconds(self):
        tree = Tree({"test_fixtures": SLOW_FIXTURES})
        self.addCleanup(rmtree_force, tree.root)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "measured.json")
            code, out = tree.run("-j", "1", "--durations-out", path)
            self.assertEqual(code, 0, out)
            with open(path, "r", encoding="utf-8") as fh:
                seconds = json.load(fh)
        name = "tests.test_fixtures.%s"
        self.assertEqual(
            sorted(seconds), [name % "Plain", name % "SlowSetUp", name % "SlowTearDown"]
        )
        self.assertAlmostEqual(seconds[name % "SlowSetUp"], 1000, delta=60)
        self.assertAlmostEqual(seconds[name % "SlowTearDown"], 5000, delta=60)
        self.assertLess(seconds[name % "Plain"], 60)


if __name__ == "__main__":
    unittest.main()
