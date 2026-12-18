"""Reviewer acceptance tests for feature/ac-selfcheck: the rounds and the Reviewer prompt.

AC-2: the check applies only while the branch has no recorded review round; from round 2 on
      nothing about it is printed and nothing stops, even if the file was changed or
      removed.
AC-7: neither the content of `selfcheck.md` nor its name is in the review prompt of any
      round.

Both tests run `revali run --foreground` with the fake Reviewer and read the prompt it was
given. The fixture's change.md has AC-1 and AC-2; its branch adds 4 lines.
"""

import os

from revali import EXIT_ACTION, EXIT_OK
from revali.state import State
from tests.helpers import approve_response, claude_entry, run_cli
from tests.test_review_selfcheckgate import REQUIRED, SelfcheckRepo, summaries

NAME = "selfcheck.md"
WHERE = "WHERE-TOKEN-58213"
WHY = "WHY-TOKEN-90466"
LATER = "LATER-TOKEN-37751"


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


class Rounds(SelfcheckRepo):
    def prompts(self):
        return [call["prompt"] for call in self.fake_calls("claude")]

    def assert_clean(self, prompt):
        for text in (NAME, WHERE, WHY, LATER):
            self.assertNotIn(text, prompt)

    def test_the_file_is_checked_and_stays_out_of_the_prompt(self):
        """AC-7 (and AC-2, AC-6): the project sets neither key and the change is 304 lines,
        so the file the author wrote is checked: the run prints `selfcheck: 2 AC, 1 not
        met`. The one prompt the Reviewer got holds neither a word of the file's two lines
        nor the file's name."""
        self.pad(300)
        self.author_writes("- AC-1: %s; test_mul\n- AC-2: not met: %s\n" % (WHERE, WHY))
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(summaries(out.splitlines()), ["selfcheck: 2 AC, 1 not met"])
        prompts = self.prompts()
        self.assertEqual(len(prompts), 1)
        self.assertIn("AC-2", prompts[0])  # the prompt read is the review's
        self.assert_clean(prompts[0])

    def test_from_round_2_on_the_file_is_neither_asked_for_nor_read(self):
        """AC-2, AC-7: `selfcheck = true`, minimum 0. Round 1 checks the file and requests
        changes. The file is then replaced by text with no AC line: `revali preflight`
        passes and says nothing about it. The file is then removed, though the key
        requires it before round 1: the second run goes through to the end, with no
        summary line and no mention of the file. Neither round's prompt has the file's
        name or anything that was in it."""
        self.review_keys(*REQUIRED)
        self.author_writes("- AC-1: %s; test_mul\n- AC-2: not met: %s\n" % (WHERE, WHY))
        requested = approve_response(verdict="CHANGES_REQUESTED", findings=[finding()])
        approved = approve_response(
            previous_findings=[{"id": "F1", "status": "resolved", "note": "fixed"}]
        )
        self.claude(claude_entry(requested), claude_entry(approved, write_tests=False))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertEqual(summaries(out.splitlines()), ["selfcheck: 2 AC, 1 not met"])
        self.assertEqual(len(State.load(self.rdir()).rounds), 1)

        self.write("src/calc.py", self.read("src/calc.py") + "\n# handles negatives\n")
        self.commit_all("fix negatives")
        self.write(".revali/feature__mul/response-1.md", "- F1: fixed in the last commit\n")
        self.author_writes("nothing checked yet %s\n" % LATER)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(summaries(out.splitlines()), [])
        self.assertNotIn(NAME, out)

        os.remove(self.the_file())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(summaries(out.splitlines()), [])
        self.assertNotIn(NAME, out)
        self.assertEqual(len(State.load(self.rdir()).rounds), 2)
        prompts = self.prompts()
        self.assertEqual(len(prompts), 2)
        for prompt in prompts:
            self.assert_clean(prompt)
