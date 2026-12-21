"""feature/real-evidence-review (M3.77): an acceptance criterion marked `(real)` asks for a try
on the real thing; the review prompt says where it goes and how to judge the result the author
recorded, and the prompt of a change with no such criterion is the one it was before."""

import os
import re
import unittest

from revali import PROMPT_VERSION, changedoc
from revali.preflight import preflight
from revali.review import APPROVE, ac_gaps, build_prompt, compute_verdict, render_review_md
from revali.state import State
from tests.helpers import RepoCase, approve_response

TOKENS = ("$real_step_section", "$real_tests_section")


def flat(text):
    return " ".join(text.split())


def acs(*lines):
    return changedoc.parse("## Acceptance criteria\n" + "\n".join(lines) + "\n")


class Marker(unittest.TestCase):
    def test_real_is_one_part_of_the_note(self):
        """AC-1"""
        doc = acs(
            "- AC-1 (real): two real PDFs",
            "- AC-2 (real, PR #30 F1): a live session",
            "- AC-3 (PR #30 F1,  Real ): case and spaces do not matter",
            "- AC-4: no note",
            "- AC-5 (PR #30 F1): another note",
            "- AC-6 (really): a longer word",
            "- AC-7 (real PDFs): more than the mark",
        )
        self.assertEqual(doc.real_acs, ["AC-1", "AC-2", "AC-3"])
        self.assertEqual(doc.ac_ids, ["AC-%d" % n for n in range(1, 8)])
        self.assertEqual(doc.acs[0], ("AC-1", "(real) two real PDFs"))

    def test_a_note_that_wraps(self):
        """AC-1: the mark is found in a note that goes on to the next line"""
        doc = acs("- AC-1 (PR #30 F1,", "  real): text")
        self.assertEqual(doc.real_acs, ["AC-1"])


class Prompt(RepoCase):
    def mark(self, *ids):
        with open(self.change_md(), encoding="utf-8", newline="") as f:
            text = f.read()
        for ac_id in ids:
            line = "- %s:" % ac_id
            self.assertEqual(text.count(line), 1)
            text = text.replace(line, "- %s (real):" % ac_id)
        with open(self.change_md(), "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def context(self, kind="feature"):
        ctx = preflight(self.repo)
        ctx.log = None
        ctx.doc.kind = kind
        return ctx

    def rendered(self, kind="feature", round_no=1):
        return build_prompt(self.context(kind), State(), self.rdir(), round_no)

    def test_where_a_marked_criterion_goes_for_every_kind(self):
        """AC-1"""
        self.mark("AC-2")
        for kind in ("feature", "fix", "docs"):
            with self.subTest(kind=kind):
                prompt = self.rendered(kind)
                section = re.search(r"(?ms)^## Tests you must write.*?^## Checklist", prompt)
                text = flat(section.group(0))
                self.assertIn(
                    "AC-2 (a try on the real thing, step 3) goes into `not_testable` "
                    "whatever the change kind",
                    text,
                )
                for reason in ("`tried by the author: ", "`unverified: ", "`not shown: "):
                    self.assertIn(reason, text)
                self.assertIn("A test against a stand-in does not cover it.", text)
                step = flat(re.search(r"(?ms)^3\. Check every AC.*?^4\. ", prompt).group(0))
                self.assertIn("AC-2 asks for a try on the real thing (marked `(real)`", step)

    def test_two_marked_criteria(self):
        """AC-1: every marked id is named"""
        self.mark("AC-1", "AC-2")
        text = flat(self.rendered())
        self.assertIn("AC-1 and AC-2 ask for a try on the real thing", text)
        self.assertIn("AC-1 and AC-2 (a try on the real thing, step 3) go into", text)
        self.assertIn("does not cover them.", text)

    def test_how_the_record_is_judged(self):
        """AC-2: each outcome is tied to its own consequence, in the step that checks the AC"""
        self.mark("AC-2")
        step = re.search(r"(?ms)^3\. Check every AC.*?^4\. ", self.rendered()).group(0)
        outcomes = [flat(part) for part in re.split(r"(?m)^   - ", step)[1:]]
        self.assertEqual(len(outcomes), 4)
        agrees, contradicts, missing, unverified = outcomes
        self.assertRegex(agrees, r"^it agrees.*no finding")
        self.assertRegex(contradicts, r"^it contradicts.*`correctness` / `high`")
        self.assertRegex(missing, r"no result, only that it ran, or less was tried")
        self.assertIn("`correctness` / `medium`", missing)
        self.assertRegex(unverified, r'"unverified".*no finding.*`summary`')

    def test_no_marked_criterion_leaves_the_prompt_as_it_was(self):
        """AC-3: the template without the two placeholders is the prompt of main; with no marked
        AC the rendered prompt is the one that template renders, byte for byte"""
        ctx = self.context()
        with open(ctx.review_prompt, encoding="utf-8", newline="") as f:
            template = f.read()
        for token in TOKENS:
            self.assertEqual(template.count(token), 1, token)
            # each stands at the end of a line, so an empty value adds no line
            self.assertRegex(template, re.escape(token) + r"\n")
        before = template
        for token in TOKENS:
            before = before.replace(token, "")
        path = os.path.join(self.tmp, "before-review.md")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(before)
        for kind in ("feature", "fix", "docs"):
            for round_no in (1, 2):
                with self.subTest(kind=kind, round=round_no):
                    ctx = self.context(kind)
                    now = build_prompt(ctx, State(), self.rdir(), round_no)
                    ctx.review_prompt = path
                    self.assertEqual(now, build_prompt(ctx, State(), self.rdir(), round_no))
                    self.assertNotIn("real thing", now)


class Outcome(unittest.TestCase):
    def test_unverified_is_shown_and_does_not_block(self):
        """AC-1, AC-2: the reason reaches the review file, and the user decides"""
        reason = "unverified: no Python 3.11 at hand"
        data = approve_response(not_testable=[{"ac": "AC-9", "reason": reason}])
        ids = ["AC-1", "AC-9"]
        self.assertEqual(compute_verdict(data, ac_gaps(data, ids), True)[0], APPROVE)
        review = render_review_md(data, APPROVE, [], {}, ids)
        self.assertIn("- AC-9: not testable (%s)" % reason, review)


class Version(unittest.TestCase):
    def test_prompt_version_moved(self):
        """AC-5"""
        self.assertGreaterEqual(int(PROMPT_VERSION), 30)


if __name__ == "__main__":
    unittest.main()
