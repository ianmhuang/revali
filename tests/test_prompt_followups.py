"""M3.49.10: the Reviewer's prompt says it has not seen the author's session and gets the
author's account only through change.md (AC-1); the diagnosis prompt names the
`[validate] guard_tests` files the failed new_test step ran and says the base rerun leaves
them out (AC-2); PROMPT_VERSION moves to 23 (AC-3); the docs say the diagnosis is told
(AC-4)."""

import os
import unittest

from revali import PROMPT_VERSION
from revali.validate import _guards_for_prompt
from tests.helpers import run_cli
from tests.test_guard_tests import GUARD, LOGS, GuardCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEADING = "## Guard tests that ran with them"


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8", newline="") as fh:
        return fh.read()


class ReviewerPromptOpening(GuardCase):  # AC-1
    def test_the_rendered_prompt_names_the_session_and_change_md(self):
        self.configure([])
        run_cli(["run", "--foreground"])
        prompt = self.read(LOGS + "/prompt-r1-1.md")
        opening = " ".join(prompt[:600].split())
        self.assertNotIn("author's reasoning", prompt)
        self.assertIn("you have not seen the author's session", opening)
        self.assertIn("reaches you only through change.md", opening)
        self.assertIn("the author's What and Why", opening)

    def test_the_documents_use_the_same_terms(self):
        for rel in ("README.md", "docs/workflow.md"):
            text = " ".join(read(rel).split())
            self.assertIn("not the Developer's session", text, rel)
            self.assertNotIn("author's reasoning", text, rel)


class DiagnosisNamesTheGuards(GuardCase):  # AC-2
    def diagnosis_prompt(self, guards, failing_step="new_test"):
        self.configure(guards, reuse_baseline=False)
        self.runner_scenario({"default": 0, "results": {"validate-r1": {failing_step: 1}}})
        run_cli(["run", "--foreground"])
        return self.read(LOGS + "/prompt-diagnose-1.md")

    def test_a_failed_new_test_with_a_guard(self):
        prompt = self.diagnosis_prompt([GUARD])
        self.assertIn(HEADING, prompt)
        section = prompt.split(HEADING, 1)[1].split("\n## ", 1)[0]
        self.assertIn("- " + GUARD, section)
        self.assertIn("`[validate] guard_tests`", section)
        self.assertIn("the reviewer did not write them", section)
        self.assertIn("The failed `new_test` step also ran", " ".join(section.split()))
        self.assertIn(
            "The base rerun runs the reviewer's test files only, never the guards", section
        )
        # the section sits under the reviewer's test files, before the failed step's output
        self.assertLess(
            prompt.index("## Test files written by the reviewer"), prompt.index(HEADING)
        )
        self.assertLess(prompt.index(HEADING), prompt.index("## Output of the failed step"))

    def test_no_guard_configured(self):
        prompt = self.diagnosis_prompt([])
        self.assertNotIn(HEADING, prompt)
        self.assertNotIn("guard", prompt.lower())
        self.assertNotIn("$guard_tests", prompt)

    def test_a_failed_suite_step_ran_no_guard(self):
        prompt = self.diagnosis_prompt([GUARD], failing_step="test")
        self.assertNotIn(HEADING, prompt)
        self.assertNotIn("$guard_tests", prompt)

    def test_a_guard_that_is_a_reviewer_file_adds_nothing(self):
        # guard_files drops a guard the reviewer's files already name, so the outcome
        # carries no guard and the prompt no section
        self.assertEqual(_guards_for_prompt([]), "")
        self.assertIn("- tests/b.py", _guards_for_prompt(["tests/b.py"]))


class PromptVersion(unittest.TestCase):  # AC-3
    def test_bumped(self):
        self.assertGreaterEqual(int(PROMPT_VERSION), 23)


class Documented(unittest.TestCase):  # AC-4
    def test_the_diagnosis_inputs_list_the_guards(self):
        for rel in ("README.md", "docs/workflow.md"):
            text = " ".join(read(rel).split())
            self.assertIn("the `[validate] guard_tests` files that ran with them", text, rel)
        text = " ".join(read("docs/configuration.md").split())
        self.assertIn("and so does the diagnosis prompt when the failed step is `new_test`", text)
        self.assertIn("the base rerun leaves them out", text)


if __name__ == "__main__":
    unittest.main()
