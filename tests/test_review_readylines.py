"""feature/reviewer-test-edits: what the READY TO MERGE summary says the tests and checks did not
cover (AC-10 to AC-12)."""

import unittest
from unittest import mock

from revali import EXIT_OK, readynotes
from revali.procs import ProcTimeout
from tests.helpers import RepoCase, approve_response, claude_entry, git, run_cli

SKIPPED = """import unittest


class Later(unittest.TestCase):
    @unittest.skip("later")
    def test_one(self):
        pass

    def test_two(self):
        self.skipTest("later")
"""
SUPPRESSED = "import os  # noqa: F401\nimport sys  # noqa: F401\n\nX = 1  # type: ignore\n"


class ReadyLines(RepoCase):
    def ready(self, data=None):
        self.claude(claude_entry(data))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        return out[out.index("READY TO MERGE") :]

    def test_everything_there_is_to_say(self):
        self.write("src/more.py", SUPPRESSED)
        self.write("tests/test_later.py", SKIPPED)
        self.write(".github/workflows/ci.yml", "on: push\n")
        self.write("ruff.toml", "line-length = 100\n")
        self.commit_all("more")
        data = approve_response(not_testable=[{"ac": "AC-2", "reason": "needs a real board"}])
        data["tests"][0]["covers"] = ["AC-1"]
        ready = self.ready(data)
        rows = [row for row in ready.splitlines() if "needs a real board" in row]
        self.assertEqual(len(rows), 1, ready)
        self.assertIn("AC-2", rows[0])
        self.assertNotIn("AC-1", ready)
        self.assertIn("2 skips", ready)
        self.assertIn("3 lint suppressions", ready)
        self.assertIn(".github/workflows/ci.yml", ready)
        self.assertIn("ruff.toml", ready)
        self.assertNotIn("src/more.py", ready)

    def test_nothing_to_say(self):
        ready = self.ready()
        for words in ("no test covers", "skips", "suppression", "CI workflow"):
            self.assertNotIn(words, ready)

    def test_a_git_call_that_times_out_leaves_the_branch_ready(self):
        timeout = ProcTimeout("timed out after 120s: git")
        with mock.patch.object(readynotes, "configuration", side_effect=timeout):
            self.assertIn("revali merge", self.ready())

    def test_the_counts_do_not_depend_on_the_users_diff_tool(self):
        self.write("src/more.py", SUPPRESSED)
        self.commit_all("more")
        git(["config", "diff.external", "echo"], self.repo)
        said = "\n".join(readynotes.lines(approve_response(), ["AC-1"], "main", self.repo))
        self.assertIn("3 lint suppressions", said)


if __name__ == "__main__":
    unittest.main()
