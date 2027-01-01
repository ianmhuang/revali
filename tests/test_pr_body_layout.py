"""The PR body starts with what users notice; the rest of change.md is collapsed below it
(feature/merge-commit-text)."""

import os
import re
import sys
import unittest

from revali import EXIT_OK, changedoc
from revali.pr import FOLD_END, FOLD_START, lay_out, strip_request
from tests.helpers import ROOT, RepoCase, claude_entry, run_cli

sys.path.insert(0, os.path.join(ROOT, "tools"))
import backfill_archive  # noqa: E402

FRONT = "---\ntitle: Add mul\nkind: feature\nauthor_model: m\n---\n\n"
GOAL = "## Goal\ng\n\n"
ACS = "## Acceptance criteria\n- AC-1: works for integers\n\n"
WHAT = "## What\nw one\n\n- w two\n\n"
WHY = "## Why\ny\n\n"
IMPACT = "## Impact on users\nCalls to mul work.\n\n"
STATUS = "## revali status\n\n| round |\n|---|\n| 1 |\n"


class LayOut(unittest.TestCase):
    """AC-7"""

    def test_the_three_first_in_order_and_in_full_whatever_the_order_in_change_md(self):
        for text in (
            FRONT + WHY + GOAL + WHAT + ACS + IMPACT,
            FRONT + GOAL + ACS + IMPACT + WHAT + WHY,
        ):
            body = lay_out(text, STATUS)
            self.assertTrue(body.startswith(IMPACT + WHAT + WHY + FOLD_START), body)
            self.assertIn(FRONT + GOAL + ACS.rstrip() + "\n\n" + STATUS, body)
            self.assertTrue(body.endswith(FOLD_END + "\n"), body)
            for once in (IMPACT, WHAT, WHY, GOAL, ACS.rstrip(), STATUS):
                self.assertEqual(body.count(once.rstrip()), 1, once)

    def test_a_missing_or_empty_section_is_not_shown_at_the_top(self):
        body = lay_out(FRONT + GOAL + WHAT + "## Why\n\n## Impact on users\n\n", "")
        self.assertTrue(body.startswith(WHAT + FOLD_START), body)

    def test_none_of_the_three_leaves_the_body_as_it_was(self):
        self.assertEqual(lay_out(FRONT + GOAL + ACS, ""), FRONT + GOAL + ACS.rstrip() + "\n")
        self.assertEqual(
            lay_out(FRONT + GOAL + ACS, STATUS),
            FRONT + GOAL + ACS.rstrip() + "\n\n" + STATUS + "\n",
        )

    def test_a_blank_line_follows_the_summary_line(self):
        # GitHub renders Markdown inside <details> only after a blank line
        self.assertTrue(FOLD_START.endswith("</summary>\n\n"))

    def test_heading_spellings_and_crlf(self):
        text = (FRONT + GOAL + "##  what \nw\n\n## WHY\ny\n").replace("\n", "\r\n")
        body = lay_out(text, "")
        self.assertTrue(body.startswith("##  what \r\nw\r\n\r\n## WHY\r\ny\r\n"), repr(body))


class OnThePr(RepoCase):
    def bodies(self, verb):
        calls = self.fake_calls("gh")
        return [c["body"] for c in calls if c["argv"][:2] == ["pr", verb] and "body" in c]

    def test_created_and_edited(self):  # AC-7
        text = self.read(".revali/feature__mul/change.md")
        self.write(".revali/feature__mul/change.md", text + "\n" + IMPACT)
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        numbers = "1 review round; %s; last round: no findings**\n\n"
        heads = (  # nothing above the sections at first, then exactly the result line
            "",
            "**Validation running. " + numbers % "not validated",
            "**Ready to merge. " + numbers % "last validation passed",
        )
        sent = self.bodies("create") + self.bodies("edit")
        for head, body in zip(heads, sent, strict=True):
            self.assertTrue(body.startswith(head + IMPACT + "## What\nAdded `mul(a, b)`"), body)
            self.assertNotIn("## Request", body)
            self.assertLess(body.index("## Why"), body.index(FOLD_START))
            self.assertLess(body.index(FOLD_START), body.index("## Goal"))
        last = self.bodies("edit")[-1]
        self.assertLess(last.index("## Goal"), last.index("## revali status"))
        self.assertLess(last.index("stage: `"), last.index(FOLD_END))


class ImpactSection(RepoCase):
    """AC-8"""

    def preflight(self):
        code, out = run_cli(["preflight"])
        return code, re.sub(r"\[\d\d:\d\d:\d\d\]", "[time]", out)

    def test_with_or_without_it_preflight_says_the_same(self):
        code, before = self.preflight()
        self.assertEqual(code, EXIT_OK, before)
        self.assertNotIn("Impact on users", before)
        text = self.read(".revali/feature__mul/change.md")
        self.write(".revali/feature__mul/change.md", text + "\n" + IMPACT)
        self.assertEqual(self.preflight(), (code, before))

    def test_the_template_describes_it(self):
        with open(os.path.join(ROOT, "templates", "change.md"), encoding="utf-8") as fh:
            document = changedoc.parse(fh.read())
        self.assertIn("optional", document.section("impact_on_users").lower())


class Backfill(unittest.TestCase):
    """AC-9"""

    def rebuilt(self, body):
        self.assertTrue(backfill_archive.is_revali_pr(body))
        return backfill_archive.split_body(body)

    def test_the_new_form_gives_every_section_back(self):
        text = strip_request(FRONT + "## Request\nr\n\n" + GOAL + ACS + IMPACT + WHAT + WHY)
        for body in (lay_out(text, STATUS), lay_out(text, STATUS).replace("\n", "\r\n")):
            change, status = self.rebuilt(body)
            self.assertTrue(change.startswith("---\ntitle: Add mul\n"))
            self.assertEqual(changedoc.parse(change).sections, changedoc.parse(text).sections)
            self.assertNotIn("details>", change)
            self.assertNotIn("revali status", change)
            self.assertEqual(status, STATUS)

    def test_the_new_form_without_a_table(self):
        change, status = self.rebuilt(lay_out(FRONT + GOAL + WHAT, ""))
        self.assertEqual(
            changedoc.parse(change).sections, {"goal": "g", "what": "w one\n\n- w two"}
        )
        self.assertEqual(status, "")

    def test_the_old_form(self):
        change, status = self.rebuilt(FRONT + GOAL + WHAT + STATUS)
        self.assertEqual(change, (FRONT + GOAL + WHAT).rstrip() + "\n")
        self.assertEqual(status, STATUS)

    def test_another_body_with_a_collapsed_block_is_not_revalis(self):
        self.assertFalse(
            backfill_archive.is_revali_pr("## What\nx\n\n<details><summary>more</summary>\n\nx\n")
        )


if __name__ == "__main__":
    unittest.main()
