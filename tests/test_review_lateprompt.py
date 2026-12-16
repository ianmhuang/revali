"""Reviewer acceptance test for fix/stdin-resend, AC-2: a whole `revali run` whose `claude`
starts to read a prompt of more than 64 KB only after a second, beside the baseline.

As in test_review_lateinput.py, a `communicate()` retried after a timeout fails at once, so the
result is the same on every Python, the ones where the retry does send the rest included.
"""

import os
import subprocess
import sys
import unittest
from unittest import mock

from revali import EXIT_OK
from revali.state import State
from tests.helpers import CLAUDE_STUB, RepoCase, _quote, claude_entry, run_cli

LATE_CLAUDE = (
    "import runpy, sys, time\n"
    "time.sleep(1)\n"
    "stub = %r\n"
    "sys.argv[0] = stub\n"
    "runpy.run_path(stub, run_name='__main__')\n"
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


class LatePrompt(RepoCase):
    """AC-2"""

    runner = "fake"

    def test_the_run_ends_with_the_verdict_and_the_prompt_arrived_complete(self):
        late = os.path.join(self.tmp, "late_claude.py")
        with open(late, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(LATE_CLAUDE % CLAUDE_STUB)
        os.environ["REVALI_CLAUDE_CMD"] = "%s %s" % (_quote(sys.executable), _quote(late))
        self.write("src/filler.py", "".join("# %04d %s\n" % (n, "x" * 1500) for n in range(80)))
        self.commit_all("a change whose prompt is over 64 KB")
        self.claude(claude_entry())

        with retry_loses_the_input():
            code, out = run_cli(["run", "--foreground"])

        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(State.load(self.rdir()).rounds[0]["verdict"], "APPROVE")
        self.assertIn(
            "baseline started; it runs alongside",
            self.read(".revali/feature__mul/logs/revali.log"),
        )
        calls = self.fake_calls("claude")
        self.assertEqual(len(calls), 1)
        sent = self.read(".revali/feature__mul/logs/prompt-r1-1.md")
        self.assertGreater(len(sent.encode("utf-8")), 64 * 1024)
        self.assertEqual(calls[0]["prompt"], sent)


if __name__ == "__main__":
    unittest.main()
