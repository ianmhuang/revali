"""Acceptance tests for fix/diagnosis-shell-reads.

AC-1  the diagnosis prompt as revali renders it lets a session whose only tool is a shell read
      the repository with shell commands that only read, tells every session not to run the
      tests or the program, still says "your file tools", and names no engine and no engine's
      tool.
AC-2  PROMPT_VERSION is 31.

Black box through `revali run --foreground` with the fake gh, claude and runner: a validation
that fails gets a diagnosis, and the prompt is read from `logs/prompt-diagnose-1.md`, where
revali writes what it hands the session. Only the part before the facts of the run is looked
at (up to the line that names the branch), since change.md and the logs below it are the
project's words. On the base branch that part says "you cannot run anything" and offers no
shell, and PROMPT_VERSION is 30.
"""

import re
import unittest

from revali import EXIT_ACTION, PROMPT_VERSION
from revali.engines import ENGINES
from tests.helpers import RepoCase, claude_entry, run_cli

PROMPT = ".revali/feature__mul/logs/prompt-diagnose-1.md"
TEST_ID = "tests/test_review_mul.py::MulTests::test_product"
DIAGNOSIS = {
    "summary": "mul adds instead of multiplying",
    "cause": "code",
    "introduced_by": "branch",
    "failures": [{"test": TEST_ID, "cause": "code", "introduced_by": "branch", "note": "12 != 7"}],
    "recommendation": "return a * b",
}
# the products behind the engines, beside the engines' own names
VENDOR_WORDS = ("Claude", "Gemini", "Antigravity", "GPT", "OpenAI", "Anthropic")
# what the prompt called the file tools before it was made engine-neutral, and the name one
# engine gives its shell
TOOL_NAMES = ("Read tool", "Grep", "Glob", "Bash")
FORBIDS = r"(cannot|may not|must not|do not) run "


def whole_word(word):
    return re.compile(r"(?<![\w-])%s(?![\w-])" % re.escape(word), re.I)


class DiagnosisPromptAsRendered(RepoCase):
    """AC-1"""

    def role_part(self):
        """What the rendered prompt tells the session about itself, whitespace folded."""
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        self.claude(claude_entry(), claude_entry(DIAGNOSIS, write_tests=False))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertNotIn("Traceback", out)
        prompt = self.read(PROMPT)
        self.assertIn("Branch `", prompt)
        return " ".join(prompt.split("Branch `", 1)[0].split())

    def test_a_shell_only_session_may_read_and_no_session_runs_the_tests(self):
        part = self.role_part()
        with self.subTest("the file tools are still offered"):
            self.assertIn("your file tools", part)
        with self.subTest("a session whose only tool is a shell reads through it"):
            self.assertIn("only tool is a shell", part)
            self.assertIn("shell commands that only read", part)
        with self.subTest("commands are no longer forbidden altogether"):
            self.assertNotRegex(part, FORBIDS + r"(anything|any command)")
        with self.subTest("no session runs the tests or the program"):
            self.assertRegex(part, FORBIDS + r"the tests or the program")
        for name in tuple(ENGINES) + VENDOR_WORDS:
            with self.subTest("names no engine", word=name):
                self.assertNotRegex(part, whole_word(name))
        for name in TOOL_NAMES:
            with self.subTest("names no engine's tool", tool=name):
                self.assertNotIn(name, part)


class Version(unittest.TestCase):
    """AC-2"""

    def test_prompt_version_is_31_or_later(self):
        # later changes to the prompt move it on, so the number is a floor here
        self.assertRegex(PROMPT_VERSION, r"^\d+$")
        self.assertGreaterEqual(int(PROMPT_VERSION), 31)


if __name__ == "__main__":
    unittest.main()
