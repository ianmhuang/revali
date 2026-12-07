"""release/0.9.0: the 0.9.0 changelog section (AC-2, AC-3). The version itself is pinned in
the tests docs/releasing.md names. Documents are read with their whitespace folded, so a
rewrap does not matter but dropping a statement does. Headings are looked up, never taken by
position, so a newer section does not break these tests."""

import hashlib
import os
import re
import unittest

from revali import PROMPT_VERSION, STATE_VERSION
from revali.config import load_defaults
from tests.helpers import ROOT

NEW = "## 0.9.0 - 2026-12-07"
PREVIOUS = "## 0.8.0 - 2026-12-06"
# every PR merged between v0.8.0 and this change (`git log --oneline v0.8.0..main`)
RELEASE_PRS = [136, 137]
# sha256 of CHANGELOG.md from the 0.8.0 heading to the end, as v0.8.0 has it. A deliberate
# edit of a released section updates this hash.
RELEASED_SHA256 = "316cdd0967a78eee2311cbbfc4fd12fda30e89d42dc272cce0e930c956464fa0"
# sha256 of the preamble, CHANGELOG.md up to its first section whichever release that is,
# as v0.8.0 has it
PREAMBLE_SHA256 = "5bd589852800d0c0b8380e264e8c2ff86e7ec7eacd1d239100447f28ab786b0d"


def raw(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", newline="") as fh:
        return fh.read()


def section_090():
    text = raw("CHANGELOG.md")
    return text.split("\n%s\n" % NEW, 1)[1].split("\n## ", 1)[0]


def folded():
    return " ".join(section_090().split())


def part(name):
    """The lines of the 0.9.0 section from the line that starts with `name` to the next
    blank line, folded."""
    body = section_090()
    start = body.index("\n" + name)
    return " ".join(body[start:].split("\n\n", 1)[0].split())


class Placement(unittest.TestCase):
    """AC-2, AC-3"""

    def test_the_new_section_is_directly_above_0_8_0(self):
        headings = [line for line in raw("CHANGELOG.md").split("\n") if line.startswith("## ")]
        self.assertEqual(headings.count(NEW), 1)
        self.assertEqual(headings[headings.index(NEW) + 1], PREVIOUS)

    def test_the_preamble_and_released_sections_are_unchanged(self):
        text = raw("CHANGELOG.md")
        released = text[text.index(PREVIOUS) :]
        self.assertEqual(hashlib.sha256(released.encode("utf-8")).hexdigest(), RELEASED_SHA256)
        preamble = text[: text.index("\n## ") + 1]
        self.assertEqual(hashlib.sha256(preamble.encode("utf-8")).hexdigest(), PREAMBLE_SHA256)

    def test_every_pr_of_the_release_and_no_other(self):
        named = {int(n) for n in re.findall(r"#(\d+)\b", section_090())}
        self.assertEqual(sorted(set(RELEASE_PRS) - named), [], "PRs left out")
        self.assertEqual(sorted(named - set(RELEASE_PRS)), [], "PRs not of this release")

    def test_opens_with_one_lead_sentence(self):
        lead = " ".join(section_090().strip().split("\n\n", 1)[0].split())
        self.assertEqual(len(re.findall(r"\.(\s|$)", lead)), 1, lead)
        self.assertIn("API key", lead)


class Upgrading(unittest.TestCase):
    """AC-2"""

    def setUp(self):
        self.text = part("Upgrading from 0.8.0:")

    def test_the_new_key(self):
        for words in (
            "`[engines.claude] api_key_env`",
            '`""`',
            "the name of an environment variable",
            "`ANTHROPIC_API_KEY`",
            "is not retried",
            "0.8.0 refuses",
            "`<name>-subscription.raw.json`",
        ):
            self.assertIn(words, self.text)

    def test_the_state_layout(self):
        self.assertIn("STATE_VERSION 11 to 12", self.text)
        self.assertIn("`api_key_sessions`", self.text)
        self.assertIn("read as it is, with both at zero", self.text)
        # review-1 F1: the summary line is in run.log; the history row has no such field
        self.assertIn("a `run: API key` line before the `run: timing` line", self.text)
        self.assertNotIn("history", self.text)

    def test_unchanged(self):
        self.assertIn("Unchanged: the exit codes, PROMPT_VERSION (23)", self.text)


class WhatTheSectionSaysIsTheCode(unittest.TestCase):
    """AC-2: the facts the section states hold in the code it ships with."""

    def test_the_default_and_the_versions(self):
        self.assertEqual(load_defaults()["engines"]["claude"]["api_key_env"], "")
        # 12 and "23" when 0.9.0 is released; a later bump keeps the released section true
        # for its own release
        self.assertGreaterEqual(STATE_VERSION, 12)
        self.assertGreaterEqual(int(PROMPT_VERSION), 23)


class OtherParts(unittest.TestCase):
    """AC-2"""

    def test_the_tests_change(self):
        self.assertIn("#136", part("Tests:"))

    def test_the_audit(self):
        text = folded()
        self.assertIn("0.8.0 was not audited", text)
        self.assertIn("the next release is", text)
        self.assertNotIn("audit found", text)

    def test_known_issues(self):
        self.assertTrue(section_090().rstrip().endswith("Known issues:\n- None."))


if __name__ == "__main__":
    unittest.main()
