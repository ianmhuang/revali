"""Review of feature/pr-readability: the section `Related` and preflight's reminders.

AC-7 the line in the merge commit, and an item in another form; AC-8 what preflight names about
the title and `What`, that it stays at exit 0, and `[docs] check = false`."""

import re
import unittest
from types import SimpleNamespace

from revali import EXIT_OK, changedoc, mergetext
from revali.config import PrCfg
from revali.state import State
from tests.helpers import RepoCase, run_cli

CHANGE = ".revali/feature__mul/change.md"
WHAT = "Added `mul(a, b)` to `src/calc.py`.\n"
LONG_TITLE = "Add " + "m" * 69  # 73 characters
SECTIONS = "## What\nAdded mul.\n\n## Why\nIt was missing.\n\n"


def commit_lines(related=""):
    """The items of the commit's first paragraph, unwrapped."""
    front = "---\ntitle: T\nkind: feature\nauthor_model: writer\n---\n\n"
    cfg = SimpleNamespace(
        pr=PrCfg(release_labels=["minor", "patch"], kind_labels={"feature": "minor"})
    )
    state = State(
        rounds=[{"round": 1, "model": "m", "data": {}}],
        validations=[{"platforms": [{"name": "linux", "result": "PASS"}]}],
    )
    doc = changedoc.parse(front + SECTIONS + related)
    text = mergetext.compose(cfg, doc, state, [], {1: "claude"}).body
    return [" ".join(item.split()) for item in re.split(r"(?m)^- ", text.split("\n\n")[0])[1:]]


class InTheMergeCommit(unittest.TestCase):
    """AC-7"""

    def test_one_item_stands_between_why_and_checked(self):
        lines = commit_lines("## Related\n- #207: fixes the low finding of its round 2\n")
        self.assertIn("Related: #207 (fixes the low finding of its round 2)", lines)
        at = [line.split(":")[0] for line in lines]
        self.assertEqual(at[at.index("Why") :], ["Why", "Related", "Checked"])

    def test_several_and_another_form(self):
        lines = commit_lines(
            "## Related\n- #207: completes it\n- owner/repo#12: needs it\n- see #99 as well\n"
        )
        self.assertIn("Related: #207 (completes it); owner/repo#12 (needs it)", lines)
        self.assertNotIn("99", " ".join(lines))

    def test_no_line_without_the_section(self):
        self.assertFalse([line for line in commit_lines() if line.startswith("Related")])


class InPreflight(RepoCase):
    """AC-7, AC-8"""

    def preflight(self, title="", what="", more=""):
        text = self.read(CHANGE)
        if title:
            text = text.replace("title: Add mul to calc", "title: " + title)
        if what:
            self.assertIn(WHAT, text)
            text = text.replace(WHAT, what)
        self.write(CHANGE, text + more)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        # without the clock, whose digits could pass for a count
        return [re.sub(r"\[\d\d:\d\d:\d\d\]", "", line) for line in out.splitlines()]

    def named(self, lines, *parts):
        return [line for line in lines if all(re.search(p, line) for p in parts)]

    def test_all_that_is_over_is_named(self):
        items = "".join("- item\n  - below it\n" for _ in range(6))
        lines = self.preflight(
            title=LONG_TITLE,
            what="Added mul for AC-1.\n\n" + items,
            more="\n## Related\n- #1: completes it\n- see #99 as well\n",
        )
        self.assertTrue(self.named(lines, r"(?i)title", r"\b73\b"), lines)
        self.assertTrue(self.named(lines, r"\bWhat\b", r"\b6\b"), lines)
        self.assertTrue(self.named(lines, r"\bWhat\b", r"\bAC-1\b"), lines)
        self.assertTrue(self.named(lines, r"Related", r"see #99 as well"), lines)
        self.assertFalse(self.named(lines, r"#1: completes it"), lines)

    def test_at_the_limits_nothing_is_said(self):
        self.write(CHANGE, self.read(CHANGE).replace("- AC-2:", "- AC-2 (real):"))
        before = self.preflight()
        items = "".join("- item\n  - below it\n" for _ in range(5))
        lines = self.preflight(
            title=LONG_TITLE[:-1],
            what="AC-2: tried, as expected.\n\n" + items,
            more="\n## Related\n- #1: completes it\n",
        )
        self.assertEqual(len(lines), len(before), lines)
        self.assertFalse(self.named(lines, r"\bWhat\b"), lines)
        self.assertFalse(self.named(lines, r"\b72\b"), lines)

    def test_docs_check_false_turns_them_off(self):
        self.write("revali.toml", self.read("revali.toml") + "\n[docs]\ncheck = false\n")
        self.commit_all("no reminders about text")
        lines = self.preflight(title=LONG_TITLE, what="AC-1\n\n" + "- item\n" * 6)
        self.assertFalse(self.named(lines, r"\b73\b"), lines)
        self.assertFalse(self.named(lines, r"\bWhat\b"), lines)


if __name__ == "__main__":
    unittest.main()
