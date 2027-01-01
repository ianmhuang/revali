"""Review of feature/pr-readability: the text of the PR.

AC-1 the bold result line on top of it, from the first review round on and never before one;
AC-2 what follows it in full and what is in the collapsed blocks; AC-3 `How it was checked`
is in a block unless it says `unverified`; AC-10 the backfill tool reads the three forms the
text has had.

The text is taken from `pr.pr_body`, or from what the fake gh received in a run."""

import os
import re
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK, changedoc
from revali.pr import pr_body
from revali.state import State
from tests.helpers import RepoCase, _quote, claude_entry, run_cli
from tools import backfill_archive

FRONT = "---\ntitle: Add mul\nkind: feature\nauthor_model: writer\n---\n\n"
REQUEST = "## Request\nthe words of the user\n\n"
GOAL = "## Goal\nMultiply.\n\n"
ACS = "## Acceptance criteria\n- AC-1: mul(a, b) is the product\n\n"
SCOPE = "## Out of scope\nDivision.\n\n"
IMPACT = "## Impact on users\nCalls to mul work.\n\n"
WHAT = "## What\nAdded mul.\n\n- one more thing\n\n"
WHY = "## Why\nIt was missing.\n\n"
RELATED = "## Related\n- #207: fixes the low finding of its round 2\n\n"
CHECKED = "## How it was checked\nRan the suite, 12 passed.\n\n"
OPEN = "## How it was checked\nRan the suite.\nOn macOS: unverified, no machine.\n\n"
WHOLE = FRONT + REQUEST + CHECKED + GOAL + RELATED + ACS + WHY + SCOPE + WHAT + IMPACT

PR = {"number": 7, "url": "https://github.example/me/sample/pull/7", "title": "Add mul to calc"}


def a_round(number, *severities):
    found = [{"id": "F%d" % i, "severity": s} for i, s in enumerate(severities, 1)]
    return {
        "round": number,
        "verdict": "CHANGES_REQUESTED",
        "model": "m",
        "cost_usd": 0.5,
        "data": {"findings": found},
    }


def text_of(change=WHOLE, stage="ready_to_merge", verdict="PASS", rounds=None, results=("PASS",)):
    state = State(stage=stage, last_verdict=verdict)
    state.rounds = [a_round(1)] if rounds is None else rounds
    state.validations = [{"result": r, "round": len(state.rounds)} for r in results]
    return pr_body(SimpleNamespace(doc=changedoc.parse(change)), state)


def first_line(text):
    return text.split("\n", 1)[0]


def squeezed(*sections):
    return "\n\n".join(s.strip() for s in sections)


class ResultLine(unittest.TestCase):
    """AC-1"""

    def test_one_bold_line_with_the_numbers_after_the_result(self):
        rounds = [a_round(1, "high"), a_round(2, "low", "medium", "low")]
        text = text_of(rounds=rounds, results=("FAIL", "PASS"))
        line = first_line(text)
        self.assertRegex(line, r"^\*\*[^*]+\*\*$")
        self.assertRegex(line, r"(?i)ready to merge.*2 review rounds.*passed.*1 medium.*2 low")
        self.assertNotIn("high", line)
        self.assertEqual(text.split("\n", 2)[1], "", text)
        failed = first_line(text_of(stage="needs_action", verdict="FAIL", results=("FAIL",)))
        self.assertRegex(failed, r"validation[^;]*failed")

    def test_every_result_has_wording_of_its_own(self):
        cases = {
            "ready": ("ready_to_merge", "PASS"),
            "review running": ("review", "CHANGES_REQUESTED"),
            "validation running": ("validate", "APPROVE"),
            "changes requested": ("needs_action", "CHANGES_REQUESTED"),
            "question": ("needs_action", "NEEDS_INFO"),
            "validation failed": ("needs_action", "FAIL"),
            "human": ("needs_human", "CHANGES_REQUESTED"),
            "stopped": ("stopped", "APPROVE"),
            "error": ("error", "APPROVE"),
        }
        # the numbers are the same in all of them, so the lines differ in the result alone
        lines = {name: first_line(text_of(stage=s, verdict=v)) for name, (s, v) in cases.items()}
        for name, line in lines.items():
            self.assertRegex(line, r"^\*\*.+\*\*$", name)
        self.assertEqual(len(set(lines.values())), len(cases), lines)

    def test_no_line_before_the_first_round(self):
        text = text_of(stage="review", verdict="", rounds=[], results=())
        self.assertTrue(text.startswith("## Impact on users\n"), text)


class Sections(unittest.TestCase):
    """AC-2, AC-3"""

    def split(self, text, *titles):
        """What stands above the collapsed blocks, and the blocks, which have these titles: bold,
        and followed by the blank line GitHub needs to render what is inside."""
        self.assertEqual(text.count("<details>"), len(titles), text)
        self.assertEqual(text.count("</details>"), len(titles), text)
        above, first, inside = text.partition("<details>")
        block = r"<details>\n<summary><b>([^<]+)</b></summary>\n\n.*?</details>\n"
        self.assertEqual(re.findall(block, first + inside, re.S), list(titles))
        self.assertEqual(re.sub(block, "", first + inside, flags=re.S).strip(), "", text)
        return above, inside

    def test_four_sections_then_one_block_with_the_rest(self):
        above, inside = self.split(
            text_of(),
            "Goal and scope",
            "Acceptance criteria (1)",
            "How it was checked",
            "Review rounds (1), and the header of change.md",
        )
        below_line = above.split("\n", 1)[1].strip()
        self.assertEqual(below_line, squeezed(IMPACT, WHAT, WHY, RELATED))
        for section in (GOAL, ACS, SCOPE, CHECKED):
            self.assertIn(section.strip(), inside)
        self.assertIn("| 1 | CHANGES_REQUESTED | m | $0.50 |", inside)
        self.assertNotIn("the words of the user", above + inside)

    def test_unverified_brings_the_whole_section_above_the_block(self):
        above, inside = self.split(
            text_of(WHOLE.replace(CHECKED, OPEN)),
            "Goal and scope",
            "Acceptance criteria (1)",
            "Review rounds (1), and the header of change.md",
        )
        self.assertIn(OPEN.strip(), above)
        self.assertNotIn("How it was checked", inside)
        self.assertLess(above.index("## Related"), above.index("## How it was checked"))


class Backfill(unittest.TestCase):
    """AC-10"""

    def rebuilt(self, body):
        self.assertTrue(backfill_archive.is_revali_pr(body), body)
        change, status = backfill_archive.split_body(body)
        self.assertIn("| 1 | CHANGES_REQUESTED | m | $0.50 |", status)
        self.assertNotIn("Ready to merge", change)
        self.assertNotIn("details>", change)
        return changedoc.parse(change)

    def test_the_three_forms_give_the_same_change_md(self):
        wanted = changedoc.parse(WHOLE)
        del wanted.sections["request"]
        text = text_of()
        table = "## revali status\n" + text.split("## revali status\n")[1].split("</details>")[0]
        rest = FRONT + GOAL + ACS + SCOPE + RELATED + CHECKED
        old_block = "<details>\n<summary>The rest of change.md, and the review rounds</summary>\n\n"
        forms = {
            "new": text,
            "#188": IMPACT + WHAT + WHY + old_block + rest + table + "</details>\n",
            "before": rest + IMPACT + WHAT + WHY + table,
        }
        for name, body in forms.items():
            for eol in ("\n", "\r\n"):
                with self.subTest(form=name, eol=eol):
                    doc = self.rebuilt(body.replace("\n", eol))
                    self.assertEqual(doc.sections, wanted.sections)
                    self.assertEqual((doc.title, doc.kind), ("Add mul", "feature"))


class InRuns(RepoCase):
    """AC-1: what stands on GitHub after a run."""

    def sent(self):
        return [
            call["body"]
            for call in self.fake_calls("gh")
            if call["argv"][:2] in (["pr", "create"], ["pr", "edit"]) and "body" in call
        ]

    def go(self, wanted):
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, wanted, out)
        return out

    def ready(self):
        self.claude(claude_entry())
        self.go(EXIT_OK)
        self.assertRegex(first_line(self.sent()[-1]), r"(?i)^\*\*ready to merge.*\*\*$")

    def test_a_review_that_starts_over_takes_the_old_result_away(self):
        self.ready()
        code, out = run_cli(["reset"])
        self.assertEqual(code, EXIT_OK, out)
        self.scenario({"prs_open": [PR]})
        self.claude(claude_entry(is_error=True, exit=1, write_tests=False))
        self.go(EXIT_ERROR)
        self.assertGreater(len(self.fake_calls("claude")), 1)  # the new round 1 had begun
        # no round since the reset: the PR does not say that it is ready
        self.assertIsNone(re.match(r"\*\*", self.sent()[-1]), self.sent()[-1])

    def test_a_merged_pr_keeps_its_text(self):
        self.ready()
        before = self.sent()
        self.scenario({"prs_all": [dict(PR, state="MERGED")]})
        out = self.go(EXIT_ERROR)
        self.assertIn("PR #7", out)
        self.assertEqual(self.sent(), before)

    def test_stop_says_when_gh_refuses(self):
        """The PR goes on saying that a review runs, so the user has to hear of it."""
        self.ready()
        state = State.load(self.rdir())
        state.stage, state.last_exit = "review", -1  # a run that was killed in its review
        state.save(self.rdir())
        refuses = os.path.join(self.tmp, "refusing_gh.py")
        with open(refuses, "w", encoding="utf-8", newline="\n") as fh:
            fh.write('import sys\n\nsys.exit("HTTP 401: Bad credentials")\n')
        gh = "%s %s" % (_quote(sys.executable), _quote(refuses))
        with mock.patch.dict(os.environ, {"REVALI_GH_CMD": gh}):
            code, out = run_cli(["stop"])
        self.assertEqual(code, EXIT_OK, out)  # the run is stopped either way
        self.assertRegex(out, r"(?i)warning: .*PR body.*401")
        self.assertEqual(State.load(self.rdir()).stage, "stopped")


if __name__ == "__main__":
    unittest.main()
