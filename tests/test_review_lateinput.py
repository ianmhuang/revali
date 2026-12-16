"""Reviewer acceptance tests for fix/stdin-resend, AC-1, AC-3, AC-4 and AC-5: a command run by
`procs.run` with `cancel` gets its whole input, however late it starts to read.

Whether a retried `Popen.communicate()` goes on sending the input depends on the Python the
tests run on. `retry_loses_the_input` takes that difference away: under it a second
`communicate()` after a timeout fails at once, the way it can never finish on an affected one.
"""

import hashlib
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from revali import procs
from tests.helpers import rmtree_force

PY = sys.executable
LIMIT_S = 60  # no passing test waits this long
LATE_READER = (
    "import hashlib, sys, time\n"
    "time.sleep(1)\n"
    "text = sys.stdin.read()\n"
    "print(len(text), hashlib.sha256(text.encode('utf-8')).hexdigest())\n"
)
# says that it is up, never reads its input, and leaves `late` behind unless it is stopped
NEVER_READS = (
    "import sys, time\n"
    "open(sys.argv[1], 'w').close()\n"
    "time.sleep(10)\n"
    "open(sys.argv[2], 'w').close()\n"
    "time.sleep(60)\n"
)


def retry_loses_the_input():
    real = subprocess.Popen.communicate

    def communicate(self, input=None, timeout=None):
        if timeout is not None and getattr(self, "review_timed_out", False):
            raise AssertionError("communicate() retried after a timeout: the input may be lost")
        try:
            return real(self, input, timeout)
        except subprocess.TimeoutExpired:
            self.review_timed_out = True
            raise

    return mock.patch.object(subprocess.Popen, "communicate", communicate)


def expected(text):
    return [str(len(text)), hashlib.sha256(text.encode("utf-8")).hexdigest()]


class LateReader(unittest.TestCase):
    """AC-1, AC-5"""

    def read_late(self, text):
        res = procs.run(
            [PY, "-c", LATE_READER], input_text=text, timeout=LIMIT_S, cancel=threading.Event()
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout.split()

    def test_all_of_a_large_input_and_then_end_of_file(self):
        text = "".join("%06d" % n for n in range(50000))
        self.assertEqual(len(text), 300000)
        self.assertEqual(self.read_late(text), expected(text))

    def test_it_does_not_rest_on_a_retried_communicate(self):
        text = "".join("%06d" % n for n in range(50000))
        with retry_loses_the_input():
            self.assertEqual(self.read_late(text), expected(text))

    def test_characters_of_several_bytes(self):
        text = "aé漢" * 100000
        with retry_loses_the_input():
            self.assertEqual(self.read_late(text), expected(text))


class UnreadInput(unittest.TestCase):
    """AC-3, AC-4"""

    BIG = "z" * 300000

    def test_an_exit_without_reading_is_the_commands_own_result(self):
        code = "import sys; print('answer'); sys.stderr.write('note'); sys.exit(3)"
        res = procs.run(
            [PY, "-c", code], input_text=self.BIG, timeout=LIMIT_S, cancel=threading.Event()
        )
        self.assertEqual(
            (res.returncode, res.stdout.strip(), res.stderr.strip()), (3, "answer", "note")
        )

    def test_an_exit_after_reading_a_part(self):
        code = "import os, sys; n = len(os.read(0, 10)); print(n); sys.stdout.flush(); os._exit(4)"
        res = procs.run(
            [PY, "-c", code], input_text=self.BIG, timeout=LIMIT_S, cancel=threading.Event()
        )
        self.assertEqual((res.returncode, res.stdout.strip()), (4, "10"))

    def markers(self):
        tmp = tempfile.mkdtemp(prefix="revali lateinput ")
        self.addCleanup(rmtree_force, tmp)
        return os.path.join(tmp, "up"), os.path.join(tmp, "late")

    def assert_stopped(self, up, late):
        self.assertTrue(os.path.exists(up), "the command never started")
        # it writes `late` 10 s after `up`; past that point only a stopped one has not
        time.sleep(max(0.0, os.path.getmtime(up) + 12 - time.time()))
        self.assertFalse(os.path.exists(late), "the command ran on")

    def test_a_timeout_stops_a_command_that_has_not_read(self):
        up, late = self.markers()
        with self.assertRaises(procs.ProcTimeout):
            procs.run(
                [PY, "-c", NEVER_READS, up, late],
                input_text=self.BIG,
                timeout=6,
                cancel=threading.Event(),
            )
        self.assert_stopped(up, late)

    def test_a_cancel_stops_a_command_that_has_not_read(self):
        up, late = self.markers()
        cancel = threading.Event()

        def fire():
            end = time.monotonic() + 30
            while time.monotonic() < end and not os.path.exists(up):
                time.sleep(0.05)
            cancel.set()

        threading.Thread(target=fire, daemon=True).start()
        with self.assertRaises(procs.ProcCancelled):
            procs.run(
                [PY, "-c", NEVER_READS, up, late],
                input_text=self.BIG,
                timeout=LIMIT_S,
                cancel=cancel,
            )
        self.assert_stopped(up, late)

    def test_a_command_that_cannot_start(self):
        up, _late = self.markers()  # nothing creates it
        with self.assertRaises(procs.ExeNotFound):
            procs.run([up], input_text=self.BIG, timeout=LIMIT_S, cancel=threading.Event())


if __name__ == "__main__":
    unittest.main()
