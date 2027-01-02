"""Reviewer acceptance tests for feature/stats-quality: what real runs over the sample repository
write into their history rows: the causes of a failed validation (AC-4), the criteria (AC-5) and
the added lines in both modes of `[review] tests` (AC-6), and what a review that starts over
leaves for the one-round count (AC-2).

On the base branch no row holds any of these fields."""

import os
import unittest

from revali.state import read_history
from tests.helpers import TEST_REVIEW_MUL, approve_response, claude_entry, git, run_cli
from tests.test_every_platform import PlatformCase, diagnosis


class RowCase(PlatformCase):
    def last_row(self):
        return read_history(os.path.join(self.home, "history.jsonl"))[-1]

    def finish(self, expected):
        code, out = self.go()
        self.assertEqual(code, expected, out)
        return self.last_row()


class Causes(RowCase):
    def test_only_the_platform_that_failed_is_named(self):  # AC-4
        self.platforms()
        self.runner_scenario({"default": 0, "results": {"validate-r1-windows": {"new_test": 1}}})
        answer = {**diagnosis(), "cause": "env"}
        self.claude(claude_entry(), claude_entry(answer, write_tests=False))
        row = self.finish(2)
        self.assertEqual(row["failed_causes"], ["env"])
        self.assertEqual(row["kind"], "feature")

    def test_no_diagnosis_is_unknown_and_a_passing_run_names_none(self):  # AC-4, AC-2
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        self.claude(claude_entry(), claude_entry({}, write_tests=False))  # fits no schema
        self.assertEqual(self.finish(2)["failed_causes"], ["unknown"])

        self.runner_scenario({"default": 0})
        self.write("src/calc.py", self.read("src/calc.py") + "\n# fixed\n")
        self.commit_all("fix")
        self.claude(claude_entry(write_tests=False))
        row = self.finish(0)
        self.assertEqual(row["rounds"], 2)
        self.assertFalse(row.get("failed_causes"))

        code, out = run_cli(["stats", "--quality"])
        self.assertEqual(code, 0, out)
        self.assertIn("unknown 1", out)
        self.assertIn("| 0/1 |", out)  # two rounds are not one


class StartedOver(RowCase):
    def test_a_round_before_a_rewrite_of_the_branch_counts(self):  # AC-2
        finding = {
            "id": "F1",
            "file": "src/calc.py",
            "line": 1,
            "severity": "high",
            "kind": "correctness",
            "text": "wrong",
            "suggestion": "fix it",
        }
        self.claude(
            claude_entry(approve_response(verdict="CHANGES_REQUESTED", findings=[finding])),
            claude_entry(),
        )
        self.finish(2)
        git(["reset", "-q", "--hard", "HEAD~1"], self.repo)  # the reviewer's commit is gone
        self.write("src/calc.py", self.read("src/calc.py") + "\n# fixed\n")
        self.commit_all("fix")
        self.assertEqual(self.finish(0)["rounds"], 1)  # the row counts from 1 again
        code, out = run_cli(["stats", "--quality"])
        self.assertEqual(code, 0, out)
        self.assertIn("| 0/1 |", out)


class CriteriaAndLines(RowCase):
    def ready_row(self, mode):
        """A run whose branch adds, beside the 4 lines of mul and the line of the mode: 3 lines
        of code, 5 of a test, two Markdown files and a file `[review] exclude` names (*.lock)."""
        toml = self.read("revali.toml")
        self.assertIn('exclude = ["*.lock"]\n', toml)
        self.write("revali.toml", toml.replace("[review]\n", '[review]\ntests = "%s"\n' % mode, 1))
        self.write("src/extra.py", "A = 1\nB = 2\nC = 3\n")
        self.write("tests/test_extra.py", "# 1\n# 2\n# 3\n# 4\n# 5\n")
        self.write("GUIDE.md", "# Guide\n\nText.\n")
        self.write("tests/NOTES.md", "# Notes\n\nText.\n")
        self.write("deps.lock", "one\n" * 50)
        self.commit_all("more files")
        answer = approve_response(not_testable=[{"ac": "AC-2", "reason": "documentation"}])
        answer["tests"][0]["covers"] = ["AC-1"]
        self.claude(claude_entry(answer))
        return self.finish(0)

    def check(self, row):
        self.assertEqual(row["kind"], "feature")
        self.assertEqual((row["acs"], row["acs_untested"]), (2, 1))
        mine = len(TEST_REVIEW_MUL.splitlines())
        self.assertEqual(row["reviewer_test_lines"], mine)
        self.assertEqual(row["test_lines"], 5 + mine)
        self.assertEqual(row["code_lines"], 4 + 1 + 3)

    def test_the_reviewers_tests_in_the_branch(self):  # AC-5, AC-6
        self.check(self.ready_row("commit"))
        self.assertTrue(self.exists("tests/test_review_mul.py"))

    def test_the_reviewers_tests_in_the_archive(self):  # AC-5, AC-6
        self.check(self.ready_row("archive"))
        self.assertFalse(self.exists("tests/test_review_mul.py"))


if __name__ == "__main__":
    unittest.main()
