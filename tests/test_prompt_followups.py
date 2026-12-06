"""M3.49.10: the Reviewer's prompt says it has not seen the author's session and gets the
author's account only through change.md and, in a re-review, the author's response (AC-1);
the diagnosis prompt names the `[validate] guard_tests` files the failed new_test step ran
and says the base rerun leaves them out (AC-2); PROMPT_VERSION moves to 23 (AC-3); the docs
say the diagnosis is told (AC-4)."""

import json
import os
import unittest

from revali import PROMPT_VERSION
from revali.preflight import preflight
from revali.review import CHANGES_REQUESTED, build_prompt
from revali.state import State
from revali.validate import _guards_for_prompt, run_validation
from tests.helpers import approve_response, run_cli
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

    def test_a_re_review_names_the_response_it_carries(self):
        # review round 1 F1: from round 2 the prompt also carries response-<n>.md, so the
        # opening must not say change.md is the only channel
        ctx = preflight(self.repo)
        rdir = os.path.join(self.repo, ".revali", "feature__mul")
        os.makedirs(rdir, exist_ok=True)
        prev = {"data": approve_response(verdict=CHANGES_REQUESTED)}
        with open(os.path.join(rdir, "review-1.json"), "w", encoding="utf-8") as fh:
            json.dump(prev, fh)
        with open(os.path.join(rdir, "response-1.md"), "w", encoding="utf-8") as fh:
            fh.write("- F1: wontfix: the AC allows it\n")
        state = State()
        state.rounds.append({"round": 1})
        prompt = build_prompt(ctx, state, rdir, 2)
        opening = " ".join(prompt[:700].split())
        self.assertIn("wontfix: the AC allows it", prompt)
        self.assertIn("in a re-review, the author's response to the previous round", opening)

    def test_the_documents_use_the_same_terms(self):
        for rel in ("README.md", "docs/workflow.md"):
            text = " ".join(read(rel).split())
            self.assertIn("not the Developer's session", text, rel)
            self.assertIn(
                "in a re-review it also gets the Developer's response to the previous round",
                text,
                rel,
            )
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
        # a reviewer may not touch the author's files in its round, so a guard is one of its
        # files only from an earlier round on; the validation is driven with that state:
        # new_test names the file once, the outcome carries no guard, the prompt no text
        self.configure([GUARD], reuse_baseline=False)
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        ctx = preflight(self.repo)
        state = State()
        state.test_files.append(GUARD)
        rdir = os.path.join(self.repo, ".revali", "feature__mul")
        os.makedirs(rdir, exist_ok=True)
        outcome = run_validation(ctx, state, rdir, None)
        self.assertEqual((outcome.failed_step, outcome.guards), ("new_test", []))
        self.assertEqual(self.step_cmd("validate-r1", "new_test"), "run-new " + GUARD)
        prompt = self.read(LOGS + "/prompt-diagnose-1.md")
        self.assertNotIn(HEADING, prompt)
        self.assertNotIn("$guard_tests", prompt)

    def test_the_section_text_for_each_list(self):
        self.assertEqual(_guards_for_prompt([]), "")
        text = _guards_for_prompt(["tests/a.py", "tests/b.py"])
        self.assertIn("- tests/a.py\n- tests/b.py\n", text)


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
