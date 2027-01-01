"""Review of feature/pr-fold-split: the collapsed part of a PR's text is up to four blocks.

AC-1 the blocks, in their order, each of its own; AC-2 bold titles, two with their number; AC-3
what the first and the last hold; AC-4 nothing is lost, changed or doubled; AC-5 no empty block;
AC-6 what is visible without a click; AC-7 tools/backfill_archive.py reads the four forms.

The text is the one `pr.pr_body` builds, which `gh pr create` and every `gh pr edit` get."""

import re
import unittest
from collections import Counter
from types import SimpleNamespace

from revali import changedoc
from revali.pr import pr_body
from revali.state import State
from tools import backfill_archive

FRONT = "---\ntitle: Add mul\nkind: feature\nauthor_model: writer\n---\n\n"
REQUEST = "## Request\nthe words of the user\n\n"
GOAL = "## Goal\nMultiply.\n\n1. first\n   - nested\n\n"
ACS = (
    "## Acceptance criteria\nOn integers:\n\n"
    + "".join("- AC-%d: mul works for case %d\n" % (n, n) for n in range(1, 14))
    + "\n"
)
SCOPE = "## Out of scope\nDivision.\n\n"
DEPS = "## Dependencies\nnone\n\n"
NOTES = "## Notes for later\n```\nx = mul(2, 3)\n\n    y = 4\n```\n\n"
IMPACT = "## Impact on users\nCalls to mul work.\n\n"
WHAT = "## What\nAdded mul.\n\n- one more thing\n\n"
WHY = "## Why\nIt was missing.\n\n"
RELATED = "## Related\n- #207: fixes the low finding of its round 2\n\n"
CHECKED = "## How it was checked\nRan the suite.\n\n| test | result |\n|---|---|\n| a | ok |\n\n"
OPEN = "## How it was checked\nRan the suite.\nOn macOS: unverified, no machine.\n\n"

TOP = IMPACT + WHAT + WHY + RELATED
# in another order than the PR's text, with the Request in the middle
SCATTERED = (
    FRONT + CHECKED + DEPS + WHY + REQUEST + NOTES + ACS + RELATED + GOAL + WHAT + SCOPE + IMPACT
)
# a closed block: its bold title, the blank line GitHub needs to render Markdown, its text
BLOCK = re.compile(r"<details>\n<summary><b>([^<\n]+)</b></summary>\n\n(.*?)\n</details>\n", re.S)
STATUS = "## revali status\n"


def text_of(change, rounds=0):
    """The PR's text for `change`: before the first review round, or after `rounds` of them."""
    state = None
    if rounds:
        state = State(stage="ready_to_merge", last_verdict="PASS")
        state.rounds = [
            {"round": n, "verdict": "APPROVE", "model": "m", "cost_usd": 0.5, "data": {}}
            for n in range(1, rounds + 1)
        ]
    return pr_body(SimpleNamespace(doc=changedoc.parse(change)), state)


def joined(*sections):
    return "\n\n".join(section.strip() for section in sections)


class Blocks(unittest.TestCase):
    def split(self, text):
        """(what is visible, [(title, held text)]); nothing may stand between or after the
        blocks, and none may hold another."""
        above = text.split("<details", 1)[0]
        below = text[len(above) :]
        self.assertEqual(BLOCK.sub("", below).strip(), "", text)
        blocks = [(title, held.strip()) for title, held in BLOCK.findall(below)]
        self.assertEqual(text.count("<details"), len(blocks), text)
        self.assertEqual(text.count("</details>"), len(blocks), text)
        return above.strip(), blocks

    def test_four_blocks_by_topic_with_their_numbers(self):
        """AC-1, AC-2, AC-3, AC-6"""
        text = text_of(SCATTERED, rounds=3)
        above, blocks = self.split(text)
        self.assertEqual(len(blocks), 4, text)
        (goal, in_goal), (acs, in_acs), (how, in_how), (last, in_last) = blocks
        self.assertEqual(goal, "Goal and scope")
        self.assertEqual(acs, "Acceptance criteria (13)")
        self.assertEqual(how, "How it was checked")
        self.assertTrue(last.startswith("Review rounds (3)"), last)
        # Goal, scope, dependencies and the section with no other place, in the author's order
        self.assertEqual(in_goal, joined(DEPS, NOTES, GOAL, SCOPE))
        self.assertEqual(in_acs, ACS.strip())
        self.assertEqual(in_how, CHECKED.strip())
        self.assertTrue(in_last.startswith(joined(FRONT, STATUS)), in_last)
        for number in (1, 2, 3):
            self.assertIn("| %d | APPROVE | m | $0.50 |" % number, in_last)
        # without a click: the result line and the four sections, nothing else
        result, rest = above.split("\n", 1)
        self.assertRegex(result, r"^\*\*Ready to merge\..*3 review rounds.*\*\*$")
        self.assertEqual(rest.strip(), TOP.strip())

    def test_every_line_is_there_once(self):
        """AC-4: also for a section that comes twice and one with a heading of unusual spelling"""
        odd = "##  OUT of Scope\nRoots.\n\n## Notes for later\nsecond note\n\n"
        source = SCATTERED + odd
        text = text_of(source)
        self.assertEqual(len(self.split(text)[1]), 4, text)
        own = re.compile(r"</?details>|<summary>.*</summary>")
        sent = Counter(ln for ln in text.split("\n") if ln and not own.fullmatch(ln))
        written = Counter(ln for ln in source.replace(REQUEST, "").split("\n") if ln)
        self.assertEqual(sent, written)
        for section in (GOAL, ACS, SCOPE, DEPS, NOTES, CHECKED, IMPACT, WHAT, WHY, RELATED):
            self.assertEqual(text.count(section.strip()), 1, section)
        # a file with CRLF gives the same text
        crlf = text_of(source.replace("\n", "\r\n"))
        self.assertEqual(crlf.replace("\r\n", "\n"), text)

    def test_a_block_without_content_is_left_out(self):
        """AC-5"""
        cases = {
            "no such section": (FRONT + GOAL + ACS + WHAT, ["Goal", "Acceptance"]),
            "only its heading": (
                FRONT + GOAL + ACS + WHAT + "## How it was checked\n\n",
                ["Goal", "Acceptance"],
            ),
            "no goal and no scope": (FRONT + ACS + WHAT + CHECKED, ["Acceptance", "How"]),
            "no criteria": (FRONT + GOAL + WHAT + CHECKED, ["Goal", "How"]),
        }
        for name, (change, wanted) in cases.items():
            with self.subTest(name):
                above, blocks = self.split(text_of(change, rounds=1))
                self.assertEqual(above.split("\n", 1)[1].strip(), WHAT.strip())
                self.assertEqual([title.split()[0] for title, _ in blocks], [*wanted, "Review"])
                for title, held in blocks:
                    self.assertTrue(held, title)

    def test_before_the_first_round_the_last_block_has_the_front_matter_alone(self):
        """AC-3, AC-5"""
        above, blocks = self.split(text_of(SCATTERED))
        self.assertEqual(len(blocks), 4)
        self.assertEqual(blocks[-1][1], FRONT.strip())
        self.assertTrue(above.startswith(IMPACT.strip()), above)

    def test_what_is_unverified_is_visible_and_nothing_to_show_collapses_nothing(self):
        """AC-6"""
        above, blocks = self.split(text_of(SCATTERED.replace(CHECKED, OPEN), rounds=1))
        self.assertEqual(above.split("\n", 1)[1].strip(), joined(TOP, OPEN))
        names = [title.split()[0] for title, _ in blocks]
        self.assertEqual(names, ["Goal", "Acceptance", "Review"])
        for _, held in blocks:
            self.assertNotIn("How it was checked", held)
        plain = text_of(FRONT + REQUEST + GOAL + ACS + CHECKED + "## What\n\n", rounds=1)
        self.assertNotIn("<details", plain)
        self.assertIn(joined(FRONT, GOAL, ACS, CHECKED), plain)


class Backfill(unittest.TestCase):
    """AC-7"""

    def test_the_four_forms_give_the_same_change_md(self):
        new = text_of(SCATTERED, rounds=2)
        self.assertEqual(new.count("<details>"), 4, new)
        result = new.split("\n", 1)[0] + "\n\n"
        table = STATUS + new.split(STATUS)[1].split("</details>")[0].rstrip() + "\n"
        rest = FRONT + GOAL + ACS + SCOPE + DEPS + NOTES + CHECKED
        of_210 = (
            "<details>\n<summary><b>Goal, acceptance criteria, scope, and the record of checks "
            "and review rounds</b></summary>\n\n"
        )
        of_188 = "<details>\n<summary>The rest of change.md, and the review rounds</summary>\n\n"
        forms = {
            "four blocks": new,
            "#210": result + TOP + of_210 + rest + table + "\n</details>\n",
            "#188": TOP + of_188 + rest + table + "\n</details>\n",
            "no block": rest + TOP + table,
        }
        wanted = changedoc.parse(SCATTERED.replace(REQUEST, ""))
        for name, body in forms.items():
            for eol in ("\n", "\r\n"):  # GitHub hands a text edited on the web back with CRLF
                with self.subTest(form=name, eol=eol):
                    text = body.replace("\n", eol)
                    self.assertTrue(backfill_archive.is_revali_pr(text))
                    change, status = backfill_archive.split_body(text)
                    self.assertTrue(change.startswith(FRONT), change)
                    doc = changedoc.parse(change)
                    self.assertEqual(doc.sections, wanted.sections)
                    self.assertEqual(doc.acs, wanted.acs)
                    self.assertEqual(status.strip(), table.strip())
                    for gone in ("details>", "summary>", "Ready to merge", "revali status"):
                        self.assertNotIn(gone, change)

    def test_change_md_comes_back_before_the_first_round_and_without_some_blocks(self):
        for change in (SCATTERED, FRONT + ACS + WHAT, FRONT + GOAL + WHY + OPEN):
            with self.subTest(change):
                body = text_of(change)
                self.assertGreater(body.count("<details>"), 1, body)
                self.assertTrue(backfill_archive.is_revali_pr(body))
                rebuilt, status = backfill_archive.split_body(body)
                self.assertEqual(status, "")
                self.assertNotIn("details>", rebuilt)
                wanted = changedoc.parse(change.replace(REQUEST, ""))
                self.assertEqual(changedoc.parse(rebuilt).sections, wanted.sections)

    def test_a_section_that_quotes_a_block_comes_back_whole(self):
        """Round 1, F1: the quote is in a block or above them, and names any of the four."""
        titles = (
            "Goal and scope",
            "Acceptance criteria (13)",
            "How it was checked",
            "Review rounds (2), and the header of change.md",
        )
        for title in titles:
            quote = (
                "```\n<details>\n<summary><b>%s</b></summary>\n\nheld\n</details>\n```\n" % title
            )
            for section in (GOAL, ACS, CHECKED, WHAT):
                with self.subTest(quoted=title, inside=section.split("\n", 1)[0]):
                    change = SCATTERED.replace(section, section + quote + "\nAfter it.\n\n")
                    body = text_of(change, rounds=2)
                    self.assertIn("<summary><b>How it was checked</b></summary>\n\n## How", body)
                    rebuilt, status = backfill_archive.split_body(body)
                    self.assertTrue(rebuilt.startswith(FRONT), rebuilt)
                    wanted = changedoc.parse(change.replace(REQUEST, ""))
                    self.assertEqual(changedoc.parse(rebuilt).sections, wanted.sections)
                    self.assertTrue(status.startswith(STATUS), status)
                    self.assertNotIn("details>", status)


if __name__ == "__main__":
    unittest.main()
