"""Reviewer acceptance tests for feature/merge-commit-text, rounds 1 and 2: the PR body opens with
what users notice, change.md may say it in a section of its own, and the backfill tool reads
the new body.

AC-7 the PR body: Impact on users, What and Why first, in that order and in full; the rest of
     change.md (no Request) and the status table inside collapsed blocks; a missing or
     empty section is not shown at the top; with none of the three the body is what it was
AC-8 `## Impact on users` is in the template, and preflight says the same with it as without
AC-9 tools/backfill_archive.py rebuilds change.md from a body in the old and in the new form

The body is the one `pr.pr_body` builds, which `gh pr create` and every `gh pr edit` get; the
tool runs as the process it is, against a gh that lists the PRs.
"""

import os
import re
import unittest
from types import SimpleNamespace

from revali import EXIT_OK, changedoc
from revali.pr import pr_body, strip_request
from revali.state import State
from tests import test_backfill_archive as backfill
from tests.helpers import ROOT, RepoCase, run_cli

FRONT = "---\ntitle: Add mul\nkind: feature\nauthor_model: m\n---\n\n"
REQUEST = "## Request\nplease add mul, quietly\n\n"
GOAL = "## Goal\n`mul` multiplies two integers.\n\n"
ACS = "## Acceptance criteria\n- AC-1: mul(a, b) is the product\n- AC-2: zero gives zero\n\n"
SCOPE = "## Out of scope\nDivision.\n\n"
DEPS = "## Dependencies\nnone\n\n"
IMPACT = "## Impact on users\nCalls to `mul` work now.\n\nNothing has to be changed.\n\n"
WHAT = "## What\nAdded `mul(a, b)`.\n\n- `src/calc.py`: the function\n- `tests/`: tests\n\n"
# the keys changedoc gives the sections a PR body holds (the Request never is on the PR)
ON_THE_PR = {"goal", "acceptance", "out_of_scope", "dependencies", "impact_on_users", "what", "why"}
WHY = "## Why\nThe calculator only had add and sub.\n\nUsers asked twice.\n\n"
# the order of the template, and one with the three scattered
TEMPLATE_ORDER = FRONT + REQUEST + GOAL + ACS + SCOPE + DEPS + IMPACT + WHAT + WHY
OTHER_ORDER = FRONT + REQUEST + WHY + GOAL + WHAT + ACS + SCOPE + DEPS + IMPACT
ROUNDS = [{"round": 1, "verdict": "APPROVE", "model": "m", "cost_usd": 0.5}]
RESULT = "**Ready to merge. 1 review round; not validated; last round: no findings**"
TABLE_ROW = "| 1 | APPROVE | m | $0.50 |"
# a collapsed block: its title, and what it holds. GitHub renders Markdown in it only after a
# blank line
BLOCK = re.compile(r"<details>\n<summary><b>([^<\n]+)</b></summary>\n\n(.*?)\n</details>\n", re.S)


def body_of(text, rounds=()):
    """The PR body for change.md `text`: at `gh pr create` without rounds, after a round with."""
    ctx = SimpleNamespace(doc=changedoc.parse(text))
    state = State(rounds=list(rounds), stage="ready_to_merge") if rounds else None
    return pr_body(ctx, state)


def top_of(body):
    """What stands above the collapsed blocks."""
    return body.split("<details", 1)[0]


class Layout(unittest.TestCase):
    """AC-7"""

    def test_the_three_come_first_in_order_and_in_full_and_the_rest_is_collapsed(self):
        for name, text in (("template order", TEMPLATE_ORDER), ("scattered", OTHER_ORDER)):
            with self.subTest(name):
                body = body_of(text, ROUNDS)
                self.assertEqual(body.count("<details"), 3, body)
                self.assertEqual(body.count("</details>"), 3, body)
                top = top_of(body)
                # nothing but the result and the three, whole, one blank line apart
                self.assertEqual(
                    top.strip(), "\n\n".join(s.strip() for s in (RESULT, IMPACT, WHAT, WHY)), body
                )
                self.assertTrue(body.startswith(RESULT + "\n\n## Impact on users\n"), body)
                self.assertEqual(BLOCK.sub("", body[len(top) :]).strip(), "", body)
                goal, acs, last = BLOCK.findall(body)
                self.assertEqual(goal, ("Goal and scope", (GOAL + SCOPE + DEPS).strip() + "\n"))
                self.assertEqual(acs, ("Acceptance criteria (2)", ACS.strip() + "\n"))
                self.assertEqual(last[0], "Review rounds (1), and the header of change.md")
                self.assertTrue(last[1].startswith(FRONT + "## revali status\n"), body)
                for row in (TABLE_ROW, "stage: `ready_to_merge`"):
                    self.assertIn(row, last[1])
                for gone in ("## Request", "please add mul, quietly"):
                    self.assertNotIn(gone, body)
                for once in ("## Impact on users", "## What", "## Why", "## Goal", TABLE_ROW):
                    self.assertEqual(body.count(once), 1, once)

    def test_the_body_at_pr_creation_is_laid_out_the_same_without_a_table(self):
        body = body_of(TEMPLATE_ORDER)
        self.assertEqual(
            top_of(body).strip(), "\n\n".join(s.strip() for s in (IMPACT, WHAT, WHY)), body
        )
        self.assertEqual(
            BLOCK.findall(body),
            [
                ("Goal and scope", (GOAL + SCOPE + DEPS).strip() + "\n"),
                ("Acceptance criteria (2)", ACS.strip() + "\n"),
                ("Header of change.md", FRONT.strip() + "\n"),
            ],
        )
        self.assertNotIn("revali status", body)
        self.assertNotIn("## Request", body)

    def test_only_a_section_that_says_something_is_at_the_top_and_none_changes_nothing(self):
        # Why and Impact on users are there and empty: What alone opens the body
        body = body_of(FRONT + REQUEST + GOAL + ACS + WHAT + "## Why\n\n## Impact on users\n\n")
        self.assertEqual(top_of(body).strip(), WHAT.strip(), body)
        self.assertIn(GOAL.strip(), body.split("<details", 1)[1])
        # What and Impact on users are missing: Why alone
        body = body_of(FRONT + REQUEST + GOAL + ACS + WHY, ROUNDS)
        self.assertEqual(top_of(body).strip(), RESULT + "\n\n" + WHY.strip(), body)
        self.assertNotIn("## What", body)
        self.assertNotIn("## Impact on users", body)
        # none of the three: change.md without its Request, then the table, nothing collapsed;
        # after a round the result stands above it
        plain = FRONT + REQUEST + GOAL + ACS + SCOPE + DEPS
        kept = strip_request(plain).strip()
        self.assertEqual(body_of(plain), kept + "\n")
        with_table = body_of(plain, ROUNDS)
        self.assertTrue(
            with_table.startswith(RESULT + "\n\n" + kept + "\n\n## revali status\n"), with_table
        )
        self.assertIn(TABLE_ROW, with_table)
        # below the result, to the last byte what revali sent before this change (round 1, F5)
        self.assertEqual(
            with_table,
            RESULT
            + "\n\n"
            + kept
            + "\n\n## revali status\n\n| round | verdict | model | cost |\n|---|---|---|---|\n"
            + TABLE_ROW
            + "\n\nstage: `ready_to_merge`\n\n",
        )
        for tag in ("<details", "</details>", "<summary"):
            self.assertNotIn(tag, with_table)


class ImpactSection(RepoCase):
    """AC-8"""

    def preflight(self):
        code, out = run_cli(["preflight"])
        out = re.sub(r"\[\d\d:\d\d:\d\d\]", "[time]", out)
        return code, re.sub(r"\b\d+(?:\.\d+)?\s?(?:ms|s|min)\b", "<took>", out)

    def test_the_template_has_the_section_and_preflight_says_the_same_with_it(self):
        with open(os.path.join(ROOT, "templates", "change.md"), encoding="utf-8") as fh:
            template = changedoc.parse(fh.read())
        self.assertTrue(template.section("impact_on_users"), sorted(template.sections))
        code, before = self.preflight()
        self.assertEqual(code, EXIT_OK, before)
        text = self.read(".revali/feature__mul/change.md")
        self.assertNotIn("Impact on users", text)
        self.write(".revali/feature__mul/change.md", text + "\n" + IMPACT)
        self.assertEqual(self.preflight(), (code, before))


class Backfill(backfill.BackfillCase):
    """AC-9"""

    def test_change_md_comes_back_from_the_old_and_from_the_new_form(self):
        new = body_of(TEMPLATE_ORDER, ROUNDS)
        self.assertIn("<details", new)
        # what revali sent before: change.md without its Request, then the table
        old = (
            strip_request(TEMPLATE_ORDER).strip()
            + "\n\n## revali status\n\n| round | verdict | model | cost |\n|---|---|---|---|\n"
            + TABLE_ROW
            + "\n\nstage: `merged`\n"
        )
        self.prs(
            {
                "me/proj": [
                    # GitHub hands a body edited on the web back with CRLF
                    backfill.pr(1, "feature/new", new.replace("\n", "\r\n")),
                    backfill.pr(2, "feature/bare", body_of(TEMPLATE_ORDER)),  # no round yet
                    backfill.pr(3, "feature/old", old),
                ]
            }
        )
        code, out, err = self.run_tool("me/proj")
        self.assertEqual(code, 0, err)
        wanted = changedoc.parse(strip_request(TEMPLATE_ORDER)).sections
        self.assertEqual(set(wanted), ON_THE_PR)
        for name in ("1-feature__new", "2-feature__bare", "3-feature__old"):
            with self.subTest(name):
                path = os.path.join(self.dest(name), "change.md")
                self.assertTrue(os.path.isfile(path), out)
                change = backfill.read(path)
                rebuilt = changedoc.parse(change)
                self.assertEqual(rebuilt.sections, wanted)
                self.assertEqual(
                    (rebuilt.title, rebuilt.kind, rebuilt.author_model), ("Add mul", "feature", "m")
                )
                for gone in ("revali status", TABLE_ROW, "<details", "</details>", "<summary"):
                    self.assertNotIn(gone, change)


if __name__ == "__main__":
    unittest.main()
