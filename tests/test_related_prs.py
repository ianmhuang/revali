"""`## Related` in change.md: the line in the merge commit, and what preflight names; and
preflight's reminders about a long title and a long What."""

import unittest

from revali import EXIT_OK, changedoc
from tests.helpers import RepoCase, run_cli
from tests.test_merge_message import body, bullets, doc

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
    def of(self, related):
        return bullets(body(doc(SECTIONS + "## Related\n" + related)))

    def test_between_why_and_checked(self):
        found = self.of("- #207: fixes the low finding of its round 2\n")
        self.assertEqual(found[3], "- Related: #207 (fixes the low finding of its round 2)")
        self.assertEqual([b.split(":")[0] for b in found[2:]], ["- Why", "- Related", "- Checked"])

    def test_several_and_one_in_another_form(self):
        found = self.of("- #1: a\n- see #2\n- me/proj#3: b\n")
        self.assertEqual(found[3], "- Related: #1 (a); me/proj#3 (b)")

    def test_no_line_without_a_usable_item(self):
        for text in (body(), body(doc(SECTIONS + "## Related\n- see #2\n"))):
            self.assertNotIn("Related", text)


class Reminders(RepoCase):
    def preflight(self, title="", what="", more="", config=""):
        text = self.read(CHANGE)
        if title:
            text = text.replace("title: Add mul to calc", "title: " + title)
        if what:
            text = text.replace("Added `mul(a, b)` to `src/calc.py`.\n", what)
        self.write(CHANGE, text + more)
        if config:
            self.write("revali.toml", self.read("revali.toml") + config)
            self.commit_all("config")
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        return out

    def test_nothing_over_says_nothing(self):
        five = "Adds mul.\n\n" + "".join("- item %d\n  - below it\n" % i for i in range(5))
        out = self.preflight(title="x" * 72, what=five)
        self.assertNotIn("PR text", out)

    def test_a_long_title(self):
        out = self.preflight(title="x" * 73)
        self.assertRegex(out, r"PR text: .*title .*73 characters.*72")

    def test_a_long_what(self):
        out = self.preflight(what="".join("- item %d\n" % i for i in range(6)))
        self.assertRegex(out, r"PR text: .*What .*6 items.*5")

    def test_an_ac_id_in_what(self):
        out = self.preflight(what="Adds mul (AC-1, AC-2).\n\n- AC-1 is done\n")
        self.assertRegex(out, r"PR text: .*What .*AC-1, AC-2")

    def test_a_real_one_may_be_named(self):
        self.write(CHANGE, self.read(CHANGE).replace("- AC-2:", "- AC-2 (real):"))
        self.assertNotIn("PR text", self.preflight(what="AC-2: tried it, 4 products.\n"))

    def test_code_and_comments_do_not_count(self):
        what = "Adds mul.\n\n```\n" + "- x\n" * 9 + "```\n<!-- AC-1 -->\n"
        self.assertNotIn("PR text", self.preflight(what=what))

    def test_docs_check_turns_them_off(self):
        out = self.preflight(
            title="x" * 90, what="AC-1\n" + "- i\n" * 9, config="\n[docs]\ncheck = false\n"
        )
        self.assertNotIn("PR text", out)

    def test_a_related_item_in_another_form_is_named(self):
        out = self.preflight(more="\n## Related\n- #1: a\n- see #2\n")
        self.assertIn("Related: ", out)
        after = out.split("Related: ")[1]
        self.assertIn("- see #2", after)
        self.assertIn("ok: ", after)
        self.assertNotIn("- #1: a", out)


if __name__ == "__main__":
    unittest.main()
