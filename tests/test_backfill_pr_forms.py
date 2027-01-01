"""tools/backfill_archive.py reads the three forms a PR text has had: change.md as it is, with a
collapsed block, and with the result line on top of that."""

import unittest

from revali import changedoc
from revali.pr import FOLD_START, lay_out
from tools import backfill_archive

FRONT = "---\ntitle: Add mul\nkind: feature\n---\n\n"
GOAL = "## Goal\ng\n\n"
ACS = "## Acceptance criteria\n- AC-1: mul(a, b) is the product\n\n"
WHAT = "## What\nw one\n\n- w two\n\n"
WHY = "## Why\ny\n\n"
MORE = "## Related\n- #2: x\n\n## How it was checked\nssh: unverified\n\n"
STATUS = "## revali status\n\n| round |\n|---|\n| 1 |\n"
RESULT = "**Ready to merge. 1 review round; not validated; last round: no findings**"
FIRST_FOLD = "<details>\n<summary>The rest of change.md, and the review rounds</summary>\n\n"


class Forms(unittest.TestCase):
    def check(self, source, body):
        for text in (body, body.replace("\n", "\r\n")):  # GitHub hands CRLF back
            self.assertTrue(backfill_archive.is_revali_pr(text), text)
            change, status = backfill_archive.split_body(text)
            self.assertTrue(change.startswith("---\ntitle: Add mul\n"), change)
            self.assertEqual(changedoc.parse(change).sections, changedoc.parse(source).sections)
            self.assertEqual(status.strip(), STATUS.strip())
            for gone in ("Ready to merge", "details>", "summary>", "revali status"):
                self.assertNotIn(gone, change)

    def test_the_result_line_and_the_block(self):
        source = FRONT + GOAL + ACS + MORE + WHAT + WHY
        self.check(source, lay_out(source, STATUS, RESULT))

    def test_the_result_line_without_a_block(self):
        source = FRONT + GOAL + ACS
        self.check(source, lay_out(source, STATUS, RESULT))

    def test_the_first_form_of_the_block(self):
        source = FRONT + GOAL + ACS + WHAT + WHY
        body = lay_out(source, STATUS).replace(FOLD_START, FIRST_FOLD)
        self.assertIn(FIRST_FOLD, body)
        self.check(source, body)

    def test_change_md_as_it_was(self):
        source = FRONT + GOAL + ACS + WHAT + WHY
        self.check(source, source + STATUS)

    def test_another_pr_is_still_not_one(self):
        for body in ("", "**Ready. x**\n\nhello", "<details>\n<summary>x</summary>\n\nhi"):
            self.assertFalse(backfill_archive.is_revali_pr(body), body)


if __name__ == "__main__":
    unittest.main()
