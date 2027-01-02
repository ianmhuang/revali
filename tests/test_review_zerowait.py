"""Acceptance tests for ci-faster-jobs, AC-8 and AC-9: what `test_zero_looks_once_and_returns`
(tests/test_wait_timeout.py) takes for a sleep of `revali wait --timeout 0`.

The test is run as it is, twice: while something else in the process sleeps during the wait, as
`subprocess` does while it waits for a child, and with a `revali wait` that sleeps itself."""

import time
import unittest
from unittest import mock

from revali import pipeline

NAME = "tests.test_wait_timeout.Accepted.test_zero_looks_once_and_returns"


def run_the_test():
    result = unittest.TestResult()
    unittest.defaultTestLoader.loadTestsFromName(NAME).run(result)
    return result


class ZeroWait(unittest.TestCase):
    def test_only_a_sleep_of_wait_itself_fails_it(self):
        # AC-8: the state is read during the wait, and that other part sleeps through the time
        # module, not through pipeline's own name for it
        load = pipeline.State.load
        slept = []

        def load_after_a_sleep(*args, **kwargs):
            slept.append(time.sleep(0))
            return load(*args, **kwargs)

        with mock.patch.object(pipeline.State, "load", load_after_a_sleep):
            result = run_the_test()
        self.assertEqual(result.testsRun, 1)
        self.assertTrue(slept, "nothing slept during the wait")
        self.assertEqual(result.errors + result.failures, [])

        # AC-9
        wait = pipeline.cmd_wait

        def wait_that_sleeps(args):
            pipeline.time.sleep(0)
            return wait(args)

        with mock.patch.object(pipeline, "cmd_wait", wait_that_sleeps):
            result = run_the_test()
        self.assertEqual(result.testsRun, 1)
        self.assertEqual(result.errors, [])
        self.assertEqual(len(result.failures), 1, "a wait that sleeps passes")


if __name__ == "__main__":
    unittest.main()
