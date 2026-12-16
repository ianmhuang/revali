"""A command that `procs.run` can cancel gets its whole input (M3.58).

`Popen.communicate()` was retried every 0.25 s to look at the cancel event. On POSIX, Python
3.11 and 3.12 stop sending the input once a call has timed out, so a Reviewer that started to
read later than that waited for the rest of a prompt larger than the pipe until its timeout.
"""

import os
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from revali import EXIT_OK, procs
from revali.state import State
from tests.helpers import RepoCase, claude_entry, run_cli

BIG = "0123456789" * 30_000  # several times what a pipe holds
SLOW_READER = (
    "import sys, time\n"
    "time.sleep(1)\n"
    "text = sys.stdin.read()\n"  # returns at end of file only
    "print(len(text), text[-10:])\n"
)
DEAF = "import time; time.sleep(60)"


def run(code, **kw):
    kw.setdefault("cancel", threading.Event())
    return procs.run([sys.executable, "-c", code], **kw)


class WholeInput(unittest.TestCase):
    """AC-1, AC-5"""

    def test_a_command_that_reads_late_gets_all_of_it(self):
        res = run(SLOW_READER, input_text=BIG, timeout=30)
        self.assertEqual((res.returncode, res.stdout.split()), (0, ["300000", "0123456789"]))

    def test_the_input_does_not_depend_on_communicate(self):
        # AC-5: where communicate() has been fixed the test above passes on the old code too,
        # so this one takes communicate() away: whatever a Python does there cannot matter
        with mock.patch.object(
            subprocess.Popen, "communicate", side_effect=AssertionError("communicate() used")
        ):
            res = run(SLOW_READER, input_text=BIG, timeout=30)
        self.assertEqual((res.returncode, res.stdout.split()), (0, ["300000", "0123456789"]))

    def test_an_empty_input_is_an_immediate_end_of_file(self):
        res = run("import sys; print(repr(sys.stdin.read()))", input_text="", timeout=30)
        self.assertEqual((res.returncode, res.stdout.strip()), (0, "''"))


class UnreadInput(unittest.TestCase):
    """AC-3, AC-4"""

    def test_a_command_that_exits_without_reading_keeps_its_result(self):
        code = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(7)"
        res = run(code, input_text=BIG, timeout=30)
        self.assertEqual(
            (res.returncode, res.stdout.strip(), res.stderr.strip()), (7, "out", "err")
        )
        self.assertFalse(res.stopped)

    def assert_stopped(self, error, **kw):
        started = []
        popen = subprocess.Popen

        def record(*args, **kwargs):
            started.append(popen(*args, **kwargs))
            return started[-1]

        start = time.monotonic()
        with mock.patch.object(procs.subprocess, "Popen", side_effect=record):
            with self.assertRaises(error):
                run(DEAF, input_text=BIG, **kw)
        self.assertLess(time.monotonic() - start, 25)
        self.assertIsNotNone(started[0].poll())  # no child left behind

    def test_a_timeout_stops_it(self):
        self.assert_stopped(procs.ProcTimeout, timeout=1)

    def test_a_cancel_stops_it(self):
        cancel = threading.Event()
        timer = threading.Timer(1, cancel.set)
        timer.start()
        self.addCleanup(timer.cancel)
        self.assert_stopped(procs.ProcCancelled, cancel=cancel)

    def test_a_command_that_cannot_start_is_reported(self):
        missing = os.path.join(os.path.dirname(os.path.abspath(__file__)), "no-such-program")
        with self.assertRaises(procs.ExeNotFound):
            procs.run([missing], input_text=BIG, cancel=threading.Event())


class ReviewerThatReadsLate(RepoCase):
    """AC-2"""

    runner = "fake"

    def test_the_run_ends_with_its_verdict(self):
        filler = "".join("# %04d %s\n" % (n, "x" * 1500) for n in range(60))
        self.write("src/filler.py", filler)
        self.commit_all("a change whose prompt is over 64 KB")
        self.runner_scenario({"default": 0})
        self.claude(claude_entry(read_delay=1))
        real, cancels = procs.run, []

        def seen(cmd, *args, **kw):
            if kw.get("input_text"):
                cancels.append(kw.get("cancel"))
                kw["timeout"] = 30  # a prompt cut short fails here, not after 20 minutes
            return real(cmd, *args, **kw)

        with mock.patch("revali.engines.claude.run", side_effect=seen):
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIsNotNone(cancels[0])  # the session ran beside the baseline
        self.assertEqual(State.load(self.rdir()).rounds[0]["verdict"], "APPROVE")
        with open(
            os.path.join(self.rdir(), "logs", "prompt-r1-1.md"), encoding="utf-8", newline=""
        ) as fh:
            prompt = fh.read()
        self.assertGreater(len(prompt.encode("utf-8")), 64 * 1024)
        self.assertEqual(self.fake_calls("claude")[0]["prompt"], prompt)


if __name__ == "__main__":
    unittest.main()
