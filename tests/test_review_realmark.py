"""Reviewer's acceptance tests for feature/real-evidence-review (M3.77): an acceptance
criterion marked `(real)` asks for a try on the real thing, the review prompt then says which
criteria they are, where they go and how the recorded result is judged, and a change without
such a mark gets the prompt it got before."""

import os
import re
import unittest

from revali import PROMPT_VERSION, changedoc
from revali.preflight import preflight
from revali.review import build_prompt
from revali.state import State
from tests.helpers import RepoCase

HOW = "\n# How to review"
KINDS = ("feature", "fix", "docs")
SEVEN = "\n".join(
    [
        "- AC-1 (real): the totals of two real ledgers match the bank's statement",
        "- AC-2 (real, PR #30 F1): a live session answers within the limit",
        "- AC-3 (PR #30 F1, real): the mark stands after another note",
        "- AC-4: mul with zero returns zero",
        "- AC-5 (PR #30 F1): a note without the mark",
        "- AC-6 (real PDFs): more than the mark in one part",
        "- AC-7 (unreal): a longer word than the mark",
    ]
)


def flat(text):
    return " ".join(text.split())


def instructions(prompt):
    """What the prompt tells the Reviewer to do: everything after change.md and the diff."""
    _, found, tail = prompt.partition(HOW)
    assert found, "the prompt has no 'How to review' heading"
    return tail


def step3(prompt):
    return re.search(r"(?ms)^3\. Check every AC.*?(?=^4\. )", instructions(prompt)).group(0)


def tests_part(prompt):
    found = re.search(r"(?ms)^## Tests you must write.*?(?=^## Checklist)", instructions(prompt))
    return found.group(0)


def ids(text):
    return set(re.findall(r"AC-\d+", text))


class MarkedCriteria(RepoCase):
    def setUp(self):
        super().setUp()
        with open(self.change_md(), encoding="utf-8", newline="") as fh:
            self.plain = fh.read()
        self.assertEqual(self.plain.count("- AC-2:"), 1)
        self.assertEqual(self.plain.count("kind: feature"), 1)

    def variant(self, notes=None, kind="feature"):
        """The fixture's change.md with a note on some ACs and another kind."""
        text = self.plain.replace("kind: feature", "kind: %s" % kind)
        for ac_id, note in (notes or {}).items():
            self.assertEqual(text.count("- %s:" % ac_id), 1)
            text = text.replace("- %s:" % ac_id, "- %s (%s):" % (ac_id, note))
        return text

    def with_acs(self, lines):
        section = "## Acceptance criteria\n%s\n\n" % lines
        text, count = re.subn(r"(?ms)^## Acceptance criteria\n.*?(?=^## )", section, self.plain)
        self.assertEqual(count, 1)
        return text

    def context(self):
        ctx = preflight(self.repo)
        ctx.log = None
        return ctx

    def render(self, ctx, text, round_no=1):
        ctx.doc = changedoc.parse(text)
        return build_prompt(ctx, State(), self.rdir(), round_no)

    def test_a_mark_in_change_md_reaches_the_prompt_for_every_kind(self):
        """AC-1: the id, `not_testable`, the reasons and the stand-in rule, read from the file"""
        with open(self.change_md(), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(self.variant({"AC-2": "real"}))
        ctx = self.context()
        prompt = build_prompt(ctx, State(), self.rdir(), 1)
        self.assertEqual(ids(instructions(prompt)), {"AC-2"})
        self.assertIn("AC-2", step3(prompt))
        for kind in KINDS:
            with self.subTest(kind=kind):
                before = flat(tests_part(self.render(ctx, self.variant(kind=kind))))
                self.assertNotIn("AC-2", before)
                part = flat(tests_part(self.render(ctx, self.variant({"AC-2": "real"}, kind))))
                rule = re.search(r"AC-2\b.*?stand-in does not cover", part)
                self.assertIsNotNone(rule, part)
                self.assertRegex(rule.group(0), r"^AC-2\b[^.]*`not_testable`")
                self.assertIn("result", rule.group(0))
                self.assertIn("unverified:", rule.group(0))

    def test_only_a_note_part_that_is_the_mark_counts(self):
        """AC-1: `real` alone, before or after another part; not inside a longer part"""
        ctx = self.context()
        self.assertEqual(ids(instructions(self.render(ctx, self.plain))), set())
        prompt = self.render(ctx, self.with_acs(SEVEN))
        marked = {"AC-1", "AC-2", "AC-3"}
        self.assertEqual(ids(instructions(prompt)), marked)
        self.assertEqual(ids(step3(prompt)), marked)
        self.assertEqual(ids(tests_part(prompt)), marked)
        # every criterion is still in the description the Reviewer reads
        self.assertLessEqual({"AC-%d" % n for n in range(1, 8)}, ids(prompt.partition(HOW)[0]))

    def test_each_record_has_its_own_consequence(self):
        """AC-2: agrees, contradicts, missing or less, unverified"""
        ctx = self.context()
        before = flat(step3(self.render(ctx, self.plain)))
        self.assertNotIn("`medium`", before)
        step = flat(step3(self.render(ctx, self.variant({"AC-2": "real"}))))
        self.assertTrue(step.startswith(before), step)
        rules = step[len(before) :]
        self.assertIn("`What`", rules)
        keys = {
            "agrees": "agrees",
            "contradicts": "contradicts",
            "missing": "no result",
            "unverified": '`What` says "unverified"',
        }
        starts = {name: rules.find(words) for name, words in keys.items()}
        self.assertNotIn(-1, starts.values(), rules)
        cuts = sorted(starts.values()) + [len(rules)]
        part = {name: rules[at : cuts[cuts.index(at) + 1]] for name, at in starts.items()}
        self.assertIn("no finding", part["agrees"])
        self.assertNotIn("`correctness`", part["agrees"])
        self.assertIn("`correctness` / `high`", part["contradicts"])
        self.assertIn("only that it ran", part["missing"])
        self.assertIn("less", part["missing"])
        self.assertIn("`correctness` / `medium`", part["missing"])
        self.assertNotIn("`high`", part["missing"])
        self.assertIn("no finding", part["unverified"])
        self.assertIn("`summary`", part["unverified"])
        self.assertNotIn("`correctness`", part["unverified"])

    def test_without_a_mark_the_prompt_is_the_one_from_before(self):
        """AC-3: the places the rules go render to nothing, for each kind and round, and a note
        that is not the mark leaves the instructions as they are"""
        ctx = self.context()
        built_in = ctx.review_prompt
        with open(built_in, encoding="utf-8", newline="") as fh:
            template = fh.read()
        stripped, count = re.subn(r"\$real_[a-z_]+", "", template)
        self.assertGreaterEqual(count, 1)
        without = os.path.join(self.tmp, "review-without.md")
        with open(without, "w", encoding="utf-8", newline="") as fh:
            fh.write(stripped)
        for kind in KINDS:
            for round_no in (1, 2):
                with self.subTest(kind=kind, round=round_no):
                    text = self.variant({"AC-1": "PR #30 F1"}, kind)
                    ctx.review_prompt = built_in
                    now = self.render(ctx, text, round_no)
                    ctx.review_prompt = without
                    self.assertEqual(now, self.render(ctx, text, round_no))
                    self.assertNotIn("$real", now)
                    self.assertNotIn("real thing", instructions(now))
        ctx.review_prompt = built_in
        plain = instructions(self.render(ctx, self.plain))
        for note in ("really", "real PDFs", "unreal", "PR #30 F1"):
            with self.subTest(note=note):
                other = instructions(self.render(ctx, self.variant({"AC-2": note})))
                self.assertEqual(other, plain)


class Version(unittest.TestCase):
    def test_the_prompt_version_is_30_or_later(self):
        """AC-5"""
        self.assertGreaterEqual(int(PROMPT_VERSION), 30)


if __name__ == "__main__":
    unittest.main()
