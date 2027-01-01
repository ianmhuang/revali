"""The collapsed blocks of a PR's text: which there are, what each holds, and that nothing is
lost or doubled."""

import re
import unittest

from revali import changedoc
from revali.pr import lay_out
from tools import backfill_archive

FRONT = "---\ntitle: Add mul\nkind: feature\n---\n\n"
GOAL = "## Goal\ng\n\n"
ACS = "## Acceptance criteria\n- AC-1: works for integers\n- AC-2: works for zero\n\n"
SCOPE = "## Out of scope\nDivision.\n\n"
DEPS = "## Dependencies\nnone\n\n"
NOTES = "## Notes\nof the author\n\n"
WHAT = "## What\nw\n\n"
WHY = "## Why\ny\n\n"
HOW = "## How it was checked\nRan it.\n\n"
OPEN = "## How it was checked\nssh: unverified\n\n"
STATUS = "## revali status\n\n| round |\n|---|\n| 1 |\n"
BLOCK = re.compile(r"<details>\n<summary><b>([^<\n]+)</b></summary>\n\n(.*?)\n\n</details>\n", re.S)


def blocks(body):
    return [(title, text.strip()) for title, text in BLOCK.findall(body)]


def joined(*sections):
    return "".join(sections).strip()


class Blocks(unittest.TestCase):
    def test_each_section_is_in_its_block(self):
        in_order = FRONT + GOAL + ACS + SCOPE + DEPS + NOTES + WHAT + WHY + HOW
        scattered = FRONT + HOW + WHY + GOAL + SCOPE + WHAT + DEPS + ACS + NOTES
        for text in (in_order, scattered):
            body = lay_out(text, STATUS, "**R**", rounds=3)
            self.assertTrue(body.startswith("**R**\n\n" + WHAT + WHY + "<details>\n"), body)
            self.assertEqual(
                blocks(body),
                [
                    ("Goal and scope", joined(GOAL, SCOPE, DEPS, NOTES)),
                    ("Acceptance criteria (2)", ACS.strip()),
                    ("How it was checked", HOW.strip()),
                    ("Review rounds (3), and the header of change.md", joined(FRONT, STATUS)),
                ],
            )
            self.assertEqual(BLOCK.sub("", body).strip(), joined("**R**\n\n", WHAT, WHY))

    def test_an_empty_block_is_left_out(self):
        body = lay_out(FRONT + ACS + WHAT + "## How it was checked\n\n", "")
        self.assertEqual(
            blocks(body),
            [("Acceptance criteria (2)", ACS.strip()), ("Header of change.md", FRONT.strip())],
        )

    def test_what_is_unverified_is_above_and_in_no_block(self):
        body = lay_out(FRONT + GOAL + OPEN + WHAT, STATUS, rounds=1)
        self.assertTrue(body.startswith(WHAT + OPEN + "<details>\n"), body)
        self.assertEqual(body.count("ssh: unverified"), 1)
        self.assertNotIn("How it was checked", [title for title, _ in blocks(body)])

    def test_crlf_sections_keep_their_line_ends(self):
        text = (FRONT + GOAL + ACS + WHAT).replace("\n", "\r\n")
        body = lay_out(text, STATUS, rounds=1)
        self.assertIn("</summary>\n\n## Goal\r\ng\r\n\n</details>\n", body)
        self.assertEqual(
            body.replace("\r\n", "\n"), lay_out(text.replace("\r\n", "\n"), STATUS, rounds=1)
        )


class Rebuilt(unittest.TestCase):
    """tools/backfill_archive.py"""

    def check(self, source, body):
        for text in (body, body.replace("\n", "\r\n")):
            self.assertTrue(backfill_archive.is_revali_pr(text), text)
            change, status = backfill_archive.split_body(text)
            self.assertTrue(change.startswith("---\ntitle: Add mul\n"), change)
            self.assertEqual(changedoc.parse(change).sections, changedoc.parse(source).sections)
            self.assertEqual(status.strip(), STATUS.strip())

    def test_a_section_that_quotes_a_block(self):
        quoting = WHAT + "```\n<details>\n<summary>x</summary>\n\ny\n</details>\n```\n\n"
        for how in (HOW, OPEN):
            source = FRONT + GOAL.replace("g\n", "g </details>\n") + ACS + how + quoting
            self.check(source, lay_out(source, STATUS, rounds=1))

    def test_a_section_in_a_block_that_quotes_the_start_of_one(self):
        for title in ("Goal and scope", "Acceptance criteria (2)", "How it was checked"):
            quote = "```\n<details>\n<summary><b>%s</b></summary>\n\ny\n</details>\n```\n\n" % title
            for source in (
                FRONT + GOAL + ACS + HOW + quote + WHAT,
                FRONT + GOAL + quote + ACS + HOW + WHAT,
                FRONT + GOAL + ACS + HOW + WHAT + quote,
            ):
                with self.subTest(title=title, source=source):
                    self.check(source, lay_out(source, STATUS, rounds=1))

    def test_the_one_block_of_210(self):
        start = (
            "<details>\n<summary><b>Goal, acceptance criteria, scope, and the record of checks "
            "and review rounds</b></summary>\n\n"
        )
        rest = FRONT + GOAL + ACS + HOW + STATUS
        body = (
            "**Ready to merge. 1 review round**\n\n" + WHAT + WHY + start + rest + "\n</details>\n"
        )
        self.check(FRONT + GOAL + ACS + HOW + WHAT + WHY, body)


if __name__ == "__main__":
    unittest.main()
