"""Reviewer acceptance tests for feature/prompt-followups.

AC-1: the Reviewer's prompt, as revali renders it, no longer says the Reviewer has not seen
the author's reasoning; its opening says the Reviewer has not seen the author's session and
that the author's account reaches it through change.md (request, acceptance criteria, What
and Why) and, in a re-review, through the author's response to the previous round.
AC-2: the diagnosis prompt of a validation that failed in `new_test` names every
`[validate] guard_tests` file that step ran, says they belong to the project's suite, are
listed under that key and were not written by the Reviewer, and says the base rerun leaves
them out; a validation that ran no guard (none configured, the only guard is a Reviewer
file, or the step that failed is `test`) gets no guard text.
AC-3: PROMPT_VERSION is at least 23.

Black box through `revali run --foreground` with the fake gh, claude and runner; the prompts
are read from `logs/`, where revali writes what each session received."""

import json
import re
import unittest

from revali import EXIT_ACTION, EXIT_OK, PROMPT_VERSION
from tests.helpers import RepoCase, approve_response, claude_entry, run_cli

RDIR = ".revali/feature__mul"
LOGS = RDIR + "/logs"
REVIEWER_FILE = "tests/test_review_mul.py"
REGISTRY = "tests/test_registry.py"
LAYOUT = "tests/checks/test_layout.py"
GUARD_TEXT = """import unittest


class Registered(unittest.TestCase):
    def test_every_test_file_is_registered(self):
        pass
"""
FILES_HEADING = "## Test files written by the reviewer"
OUTPUT_HEADING = "## Output of the failed step"


def finding():
    return {
        "id": "F1",
        "file": "src/calc.py",
        "line": 3,
        "severity": "high",
        "kind": "correctness",
        "text": "mul ignores negative numbers",
        "suggestion": "handle them",
    }


def diagnoser():
    data = {
        "summary": "the registration guard does not list the new test file",
        "cause": "test",
        "introduced_by": "branch",
        "failures": [
            {
                "test": "Registered.test_every_test_file_is_registered",
                "cause": "test",
                "introduced_by": "branch",
                "note": "not registered",
            }
        ],
        "recommendation": "register the file",
    }
    return claude_entry(data, write_tests=False)


def flat(text):
    return " ".join(text.split())


class Case(RepoCase):
    """The fixture with two committed guard files and `new_test = "run-new {files}"`."""

    def setUp(self):
        super().setUp()
        self.write(REGISTRY, GUARD_TEXT)
        self.write(LAYOUT, GUARD_TEXT)
        toml, n = re.subn(
            r"^new_test = .*$", 'new_test = "run-new {files}"', self.read("revali.toml"), flags=re.M
        )
        self.assertEqual(n, 1, toml)
        self.write("revali.toml", toml)
        self.commit_all("guards and a new_test that names its files")

    def validate_keys(self, **keys):
        """Add the keys to the fixture's [validate] table and commit."""
        toml = self.read("revali.toml")
        self.assertIn("[validate]\n", toml)
        lines = "".join("%s = %s\n" % (k, json.dumps(v)) for k, v in keys.items())
        self.write("revali.toml", toml.replace("[validate]\n", "[validate]\n" + lines, 1))
        self.commit_all("configure validation")

    def go(self, expected):
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, expected, out)
        self.assertNotIn("Traceback", out)
        return out

    def new_test_cmd(self, label):
        found = [c for c in self.fake_calls("runner") if c["label"] == label]
        self.assertEqual(len(found), 1, [c["label"] for c in self.fake_calls("runner")])
        return found[0]["cmds"].get("new_test")

    def diagnosis_prompt(self):
        prompt = self.read(LOGS + "/prompt-diagnose-1.md")
        # nothing is left unfilled, whatever the validation ran
        self.assertNotRegex(prompt, r"\$[a-z_]+")
        return prompt

    def files_part(self, prompt):
        """What the prompt says between the heading of the reviewer's test files and the
        failed step's output: the failed command line is not in it."""
        self.assertIn(FILES_HEADING, prompt)
        self.assertIn(OUTPUT_HEADING, prompt)
        return prompt.split(FILES_HEADING, 1)[1].split(OUTPUT_HEADING, 1)[0]


class ReviewerPromptOpening(Case):
    """AC-1"""

    def test_the_opening_names_the_session_and_change_md(self):
        self.claude(claude_entry())
        self.go(EXIT_OK)
        prompt = self.read(LOGS + "/prompt-r1-1.md")
        self.assertIn("# What you are reviewing", prompt)
        opening = flat(prompt.split("# What you are reviewing", 1)[0])
        self.assertNotIn("reasoning", opening)
        self.assertIn("You did not write", opening)
        self.assertIn("have not seen the author's session", opening)
        self.assertIn("change.md", opening)
        for part in ("request", "acceptance criteria", "What and Why"):
            self.assertIn(part, opening)

    def test_a_re_review_opening_names_the_response_the_prompt_carries(self):
        """AC-1 as amended after round 1: from round 2 the prompt carries response-<n>.md,
        so the opening names it as the second way the author's account arrives."""
        cr = approve_response(verdict="CHANGES_REQUESTED", findings=[finding()])
        ok = approve_response(
            previous_findings=[{"id": "F1", "status": "resolved", "note": "fixed"}]
        )
        self.claude(claude_entry(cr), claude_entry(ok, write_tests=False))
        self.go(EXIT_ACTION)
        self.write("src/calc.py", self.read("src/calc.py") + "\n# handles negatives\n")
        self.commit_all("handle negative numbers")
        self.write(RDIR + "/response-1.md", "- F1: fixed: negative factors are handled now\n")
        self.go(EXIT_OK)
        prompt = self.read(LOGS + "/prompt-r2-1.md")
        # the premise: the round-2 prompt carries the author's response
        self.assertIn("negative factors are handled now", prompt)
        opening = flat(prompt.split("# What you are reviewing", 1)[0])
        self.assertNotIn("reasoning", opening)
        self.assertIn("have not seen the author's session", opening)
        self.assertIn("change.md", opening)
        self.assertIn("re-review", opening)
        self.assertIn("author's response to the previous round", opening)


class DiagnosisNamesTheGuards(Case):
    """AC-2: a validation whose failed `new_test` ran guards"""

    def failed_new_test(self, guards):
        self.validate_keys(guard_tests=guards)
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        self.claude(claude_entry(), diagnoser())
        self.go(EXIT_ACTION)
        return self.diagnosis_prompt()

    def test_every_guard_that_ran_is_named_outside_the_command_line(self):
        prompt = self.failed_new_test([REGISTRY, LAYOUT])
        # the premise: the failed step ran both guards, the base rerun neither
        self.assertEqual(
            self.new_test_cmd("validate-r1"), "run-new %s %s %s" % (REVIEWER_FILE, REGISTRY, LAYOUT)
        )
        self.assertEqual(self.new_test_cmd("base-r1"), "run-new " + REVIEWER_FILE)
        part = self.files_part(prompt)
        self.assertIn(REVIEWER_FILE, part)
        self.assertIn(REGISTRY, part)
        self.assertIn(LAYOUT, part)

    def test_it_says_whose_files_they_are_and_which_step_ran_them(self):
        text = flat(self.files_part(self.failed_new_test([REGISTRY])))
        self.assertIn("[validate] guard_tests", text)
        self.assertIn("project", text)  # files of the project's own suite
        self.assertRegex(text, r"(?i)reviewer did not write|not written by the reviewer")
        self.assertIn("new_test", text)

    def test_it_says_the_base_rerun_left_them_out(self):
        text = flat(self.files_part(self.failed_new_test([REGISTRY])))
        sentences = [s.lower() for s in re.split(r"(?<=[.;:])\s+", text)]
        about_base = [s for s in sentences if "base rerun" in s]
        self.assertTrue(about_base, text)
        self.assertTrue(any("guard" in s and "reviewer" in s for s in about_base), about_base)

    def test_the_reviewer_file_is_not_called_a_guard(self):
        prompt = self.failed_new_test([REGISTRY])
        part = self.files_part(prompt)
        # the reviewer's file stays in the reviewer's list, ahead of anything about guards
        first_guard_word = part.lower().index("guard")
        self.assertIn(REVIEWER_FILE, part[:first_guard_word])
        self.assertNotIn(REGISTRY, part[:first_guard_word])


class NoGuardNoText(Case):
    """AC-2: a validation that ran no guard file carries no guard text"""

    def assert_only_the_reviewer_file(self, prompt):
        self.assertEqual(self.files_part(prompt).strip(), "- " + REVIEWER_FILE)
        self.assertNotIn("guard_tests", prompt)
        self.assertNotIn(REGISTRY, prompt)

    def test_none_configured(self):
        self.validate_keys(guard_tests=[])
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        self.claude(claude_entry(), diagnoser())
        self.go(EXIT_ACTION)
        self.assert_only_the_reviewer_file(self.diagnosis_prompt())

    def test_the_only_guard_is_a_reviewer_file(self):
        """Round 1 asks for changes and commits its test file; the author's fix commit lists
        that file as the only guard; round 2 approves and the validation fails in new_test,
        which named the file once, as the reviewer's."""
        cr = approve_response(verdict="CHANGES_REQUESTED", findings=[finding()])
        ok = approve_response(
            previous_findings=[{"id": "F1", "status": "resolved", "note": "fixed"}]
        )
        self.runner_scenario({"default": 0, "results": {"validate-r2": {"new_test": 1}}})
        self.claude(claude_entry(cr), claude_entry(ok, write_tests=False), diagnoser())
        self.go(EXIT_ACTION)
        self.write("src/calc.py", self.read("src/calc.py") + "\n# handles negatives\n")
        self.validate_keys(guard_tests=[REVIEWER_FILE])  # commits the fix with it
        self.write(RDIR + "/response-1.md", "- F1: fixed in the last commit\n")
        self.go(EXIT_ACTION)
        self.assertEqual(self.new_test_cmd("validate-r2"), "run-new " + REVIEWER_FILE)
        prompt = self.diagnosis_prompt()
        self.assertEqual(self.files_part(prompt).strip(), "- " + REVIEWER_FILE)
        self.assertNotIn("guard_tests", prompt)

    def test_a_failed_suite_step_never_reached_the_guards(self):
        self.validate_keys(guard_tests=[REGISTRY], reuse_baseline=False)
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"test": 1}}})
        self.claude(claude_entry(), diagnoser())
        self.go(EXIT_ACTION)
        # the premise: `test` failed, so new_test and the guard with it did not run
        self.assertFalse(self.exists(LOGS + "/validate-r1-new_test.log"))
        self.assert_only_the_reviewer_file(self.diagnosis_prompt())


class PromptVersion(unittest.TestCase):
    """AC-3"""

    def test_it_moved_past_22(self):
        # "23" for this change; a later bump keeps the test true
        self.assertGreaterEqual(int(PROMPT_VERSION), 23)


if __name__ == "__main__":
    unittest.main()
