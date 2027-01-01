"""The items of `## Related` in change.md, and what preflight counts as an item of What. The
merge commit's line and the other reminders are in test_review_relatedprs.py."""

import unittest

from revali import EXIT_OK, changedoc
from tests.helpers import RepoCase, run_cli
from tests.test_merge_message import body, doc

CHANGE = ".revali/feature__mul/change.md"
SECTIONS = "## What\nAdded mul.\n\n## Why\nIt was missing.\n\n"


class Items(unittest.TestCase):
    def test_the_two_forms_and_a_wrapped_item(self):
        items, other = changedoc.related_items(
            "- #207: fixes the low finding\n  of its round 2\n* me/proj.x#12: needs it\n"
        )
        self.assertEqual(
            items,
            [("#207", "fixes the low finding of its round 2"), ("me/proj.x#12", "needs it")],
        )
        self.assertEqual(other, [])

    def test_what_has_another_form(self):
        for line in (
            "- 207: no sign",
            "- #207",
            "- #207:",
            "- #207 fixes it",
            "- see #207: it",
            "- https://github.com/me/proj/pull/207: a link",
            "#207: no bullet",
        ):
            with self.subTest(line):
                items, other = changedoc.related_items("- #1: fine\n\n" + line + "\n")
                self.assertEqual(items, [("#1", "fine")])
                self.assertEqual(other, [line])

    def test_a_comment_and_nothing(self):
        self.assertEqual(changedoc.related_items("<!-- - #1: x\n- y -->\n"), ([], []))
        self.assertEqual(changedoc.related_items(""), ([], []))


class InTheMergeCommit(unittest.TestCase):
    def test_no_line_without_a_usable_item(self):
        for text in (body(), body(doc(SECTIONS + "## Related\n- see #2\n"))):
            self.assertNotIn("Related", text)


class Reminders(RepoCase):
    def preflight(self, what):
        text = self.read(CHANGE).replace("Added `mul(a, b)` to `src/calc.py`.\n", what)
        self.assertIn(what, text)
        self.write(CHANGE, text)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        return out

    def test_a_long_what_that_is_an_indented_list(self):
        out = self.preflight(what="  - item\n" * 6)
        self.assertRegex(out, r"PR text: .*What .*6 items.*5")

    def test_code_and_comments_do_not_count(self):
        what = "Adds mul.\n\n```\n" + "- x\n" * 9 + "```\n<!-- AC-1 -->\n"
        self.assertNotIn("PR text", self.preflight(what=what))


if __name__ == "__main__":
    unittest.main()
