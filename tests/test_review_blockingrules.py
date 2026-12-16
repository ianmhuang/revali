"""Reviewer acceptance tests for fix/prompt-blocking-rules.

AC-1: the Severity section of the rendered review prompt says that an existing test change
      that is not justified, a dependency change that is not justified, and an AC that has no
      test and is not in `not_testable` with a reason block the merge, besides findings.
AC-2: in each of those cases revali computes CHANGES_REQUESTED when the Reviewer answered
      APPROVE.
AC-3: PROMPT_VERSION is 29 (or later, once a later change moves it again).

Black box through `revali run --foreground` with the fake gh, claude and runner and real git:
the prompt is the one the fake claude received, the verdict the one revali recorded. Every
run checks both, the rule as the Reviewer read it and what revali then did. The rule is found
by what it must name, not by its exact wording.
"""

import json
import os
import re
import unittest

from revali import EXIT_ACTION, EXIT_OK, PROMPT_VERSION
from tests.helpers import RepoCase, approve_response, claude_entry, run_cli

UNJUSTIFIED = r"`justified: false`|\bnot justified\b|\bunjustified\b"


def blocking_sentences(prompt):
    """The sentences of the prompt's Severity section that say something blocks."""
    found = re.search(r"(?ms)^## Severity\n(.*?)^## ", prompt)
    assert found, "the prompt has no Severity section"
    flat = " ".join(found.group(1).split())
    sentences = re.split(r"(?<=\.)\s+(?=[A-Z`-])", flat)
    return [s for s in sentences if re.search(r"\bblocks?\b", s)]


def covering(*acs):
    """The `tests` list of an answer whose one test file covers `acs`."""
    return [
        {
            "path": "tests/test_review_mul.py",
            "purpose": "product",
            "covers": list(acs),
            "expected": "mul(3, 4) = 12",
        }
    ]


class BlockingRules(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def review(self, *entries):
        """Run the pipeline on the given answers: (exit code, output, prompt, review-1.json)."""
        self.claude(*entries)
        code, out = run_cli(["run", "--foreground"])
        calls = self.fake_calls("claude")
        self.assertEqual(len(calls), len(entries), out)
        review = json.loads(self.read(".revali/feature__mul/review-1.json"))
        self.assertEqual(review["data"]["verdict"], "APPROVE")
        self.assertEqual(review["data"]["findings"], [])
        return code, out, calls[0]["prompt"], review

    def assert_rule(self, prompt, *patterns):
        """AC-1: one blocking sentence of the Severity section matches all `patterns`."""
        sentences = blocking_sentences(prompt)
        self.assertTrue(
            [s for s in sentences if all(re.search(p, s) for p in patterns)],
            "no blocking rule names %s in %s" % (patterns, sentences),
        )

    def assert_blocked(self, code, out, review, named):
        """AC-2: the APPROVE became CHANGES_REQUESTED, for one reason that names `named`."""
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertEqual(review["verdict"], "CHANGES_REQUESTED")
        self.assertEqual(len(review["reasons"]), 1, review["reasons"])
        self.assertIn(named, review["reasons"][0])

    def change_test(self):
        text = self.read("tests/test_calc.py")
        self.write("tests/test_calc.py", text.replace("5)", "6)"))
        self.commit_all("change an existing assertion")

    def test_an_existing_test_change_that_is_not_justified(self):
        self.change_test()
        entry = {"file": "tests/test_calc.py", "justified": False, "reason": "no reason given"}
        code, out, prompt, review = self.review(
            claude_entry(approve_response(test_changes=[entry]))
        )
        self.assert_rule(prompt, "`test_changes`", UNJUSTIFIED)
        self.assert_blocked(code, out, review, "tests/test_calc.py")

    def test_a_dependency_change_that_is_not_justified(self):
        self.write("requirements.txt", "pytest\nrequests\n")
        self.commit_all("a dependency")
        entry = {"file": "requirements.txt", "justified": False, "reason": "not explained"}
        code, out, prompt, review = self.review(
            claude_entry(approve_response(dependencies_changed=[entry]))
        )
        self.assert_rule(prompt, "`dependencies_changed`", UNJUSTIFIED)
        self.assert_blocked(code, out, review, "requirements.txt")

    def test_an_ac_without_a_test_or_a_reason(self):
        """The fixture's AC-2 is in no `covers` list and its `not_testable` reason is blank.
        revali sends the Reviewer back once, so the same answer is given twice."""
        data = approve_response(
            tests=covering("AC-1"), not_testable=[{"ac": "AC-2", "reason": " "}]
        )
        code, out, prompt, review = self.review(
            claude_entry(data), claude_entry(data, write_tests=False)
        )
        self.assert_rule(prompt, r"\bAC\b", "`covers`|\\btests?\\b", "`not_testable`", "reason")
        self.assert_blocked(code, out, review, "AC-2")

    def test_the_rule_about_findings_is_still_there(self):
        """AC-1 says "besides findings": the rule the section had stays beside the new one."""
        code, out, prompt, review = self.review(claude_entry())
        self.assertEqual(code, EXIT_OK, out)
        self.assert_rule(prompt, "`high`", "`medium`", "`correctness`", "`security`")
        self.assert_rule(prompt, "`convention`", "`low` never blocks")
        self.assert_rule(prompt, "`test_changes`|`dependencies_changed`", UNJUSTIFIED)

    def test_justified_entries_and_a_reason_do_not_block(self):
        """The other side of the rule: the same three entries, justified or with a reason,
        leave the APPROVE as it is."""
        self.change_test()
        self.write("requirements.txt", "pytest\nrequests\n")
        self.commit_all("a dependency")
        data = approve_response(
            test_changes=[{"file": "tests/test_calc.py", "justified": True, "reason": "said"}],
            dependencies_changed=[
                {"file": "requirements.txt", "justified": True, "reason": "explained"}
            ],
            tests=covering("AC-1"),
            not_testable=[{"ac": "AC-2", "reason": "needs hardware"}],
        )
        code, out, prompt, review = self.review(claude_entry(data))
        self.assert_rule(prompt, "`not_testable`", "reason")
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual((review["verdict"], review["reasons"]), ("APPROVE", []))


class Version(unittest.TestCase):
    def test_prompt_version_moved_to_29(self):
        """AC-3"""
        self.assertRegex(PROMPT_VERSION, r"^\d+$")
        self.assertGreaterEqual(int(PROMPT_VERSION), 29)


if __name__ == "__main__":
    unittest.main()
