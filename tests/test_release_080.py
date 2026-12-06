"""release/0.8.0: the 0.8.0 changelog section (AC-2 to AC-6). The version itself is pinned
in the tests docs/releasing.md names. Documents are read with their whitespace folded, so a
rewrap does not matter but dropping a statement does. Headings are looked up, never taken by
position, so a newer section does not break these tests."""

import hashlib
import os
import re
import tomllib
import unittest

from revali import PROMPT_VERSION
from tests.helpers import ROOT

NEW = "## 0.8.0 - 2026-12-06"
PREVIOUS = "## 0.7.3 - 2026-12-03"
# every PR merged between v0.7.3 and this change (`git log --oneline v0.7.3..main`)
RELEASE_PRS = [130, 131, 132, 133, 134]
# sha256 of CHANGELOG.md from the 0.7.3 heading to the end, as v0.7.3 has it. A deliberate
# edit of a released section updates this hash.
RELEASED_SHA256 = "b72bf3e621347ec88ca7e42fa75663bf8dbe30392bab115d2d72882f6bfcf086"
# sha256 of the preamble, CHANGELOG.md up to its first section whichever release that is,
# as v0.7.3 has it
PREAMBLE_SHA256 = "5bd589852800d0c0b8380e264e8c2ff86e7ec7eacd1d239100447f28ab786b0d"


def raw(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", newline="") as fh:
        return fh.read()


def flat(*parts):
    return " ".join(raw(*parts).split())


def section_080():
    text = raw("CHANGELOG.md")
    return text.split("\n%s\n" % NEW, 1)[1].split("\n## ", 1)[0]


def part(name):
    """The lines of the 0.8.0 section from the line that starts with `name` to the next
    blank line, folded."""
    body = section_080()
    start = body.index("\n" + name)
    return " ".join(body[start:].split("\n\n", 1)[0].split())


def bullet(text, start):
    """The bullet of a folded part that starts with `start`, up to the next bullet."""
    i = text.index("- " + start)
    return text[i:].split(" - ", 1)[0]


class Placement(unittest.TestCase):
    """AC-2, AC-3"""

    def test_the_new_section_is_directly_above_0_7_3(self):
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
        named = {int(n) for n in re.findall(r"#(\d+)\b", section_080())}
        self.assertEqual(sorted(set(RELEASE_PRS) - named), [], "PRs left out")
        self.assertEqual(sorted(named - set(RELEASE_PRS)), [], "PRs not of this release")

    def test_opens_with_one_lead_sentence(self):
        lead = " ".join(section_080().strip().split("\n\n", 1)[0].split())
        self.assertEqual(len(re.findall(r"\.(\s|$)", lead)), 1, lead)
        for word in ("without the user's own", "5-minute prompt cache", "guard tests"):
            self.assertIn(word, lead)


class Upgrading(unittest.TestCase):
    """AC-4"""

    def setUp(self):
        self.text = part("Upgrading from 0.7.3")

    def test_user_context(self):
        text = bullet(self.text, "New key `[review] user_context` (#131)")
        for needle in (
            "default `false`",
            "`--setting-sources project,local`",
            "`tools/doc_audit.py`",
            "not `~/.claude/CLAUDE.md` or `~/.claude/settings.json`",
            "permissions, hooks and sandbox settings stop applying",
            "`true` keeps the 0.7.3 behaviour",
            "user checklist",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_cache_ttl(self):
        text = bullet(self.text, "New key `[review] cache_ttl` (#131)")
        for needle in ('default `"5m"`', "`FORCE_PROMPT_CACHING_5M=1`", '`"default"`'):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_the_two_preflight_checks(self):
        text = bullet(self.text, "Two new preflight checks (#131)")
        for needle in (
            "`revali run`, `revali preflight` and `run --dry-run` with exit 1",
            "names the keys, not their values",
            "a `checklist` in `~/.revali/config.toml` that names no file",
            "sets `[review] user_context = true` before its first run on 0.8.0",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_guard_tests(self):
        text = bullet(self.text, "New key `[validate] guard_tests` (#130)")
        for needle in (
            "default `[]`",
            "added to its `{files}` after the Reviewer's",
            "also when the baseline is reused",
            "the base rerun and the review stage's smoke run leave them out",
            "`tests.md` section",
            "has no `{files}`",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_prompt_version(self):
        text = bullet(self.text, "PROMPT_VERSION goes from 22 to 23 (#132)")
        self.assertIn("has not seen the author's session", text)
        self.assertIn("names the guard files", text)
        # review round 1, follow-up 1
        self.assertIn("own `[validate] prompt` can take that text", text)
        self.assertIn("`$guard_tests`", text)
        self.assertIn("$guard_tests", flat("prompts", "diagnose.md"))

    def test_unchanged(self):
        text = bullet(self.text, "Unchanged:")
        for needle in ("`defaults.toml` apart from those three keys", "exit codes", "`state.json`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)


class WhatTheSectionSaysIsTheCode(unittest.TestCase):
    """AC-4: the defaults and the prompt version the section names"""

    def test_the_three_defaults(self):
        with open(os.path.join(ROOT, "defaults.toml"), "rb") as fh:
            defaults = tomllib.load(fh)
        self.assertIs(defaults["review"]["user_context"], False)
        self.assertEqual(defaults["review"]["cache_ttl"], "5m")
        self.assertEqual(defaults["validate"]["guard_tests"], [])

    def test_the_prompt_version(self):
        # "23" when 0.8.0 is released; a later bump keeps the released section true for
        # its own release
        self.assertGreaterEqual(int(PROMPT_VERSION), 23)

    def test_the_engine_flag_and_variable(self):
        engine = flat("revali", "engines", "claude.py")
        self.assertIn('"project,local"', engine)
        self.assertIn("FORCE_PROMPT_CACHING_5M", engine)


class OtherParts(unittest.TestCase):
    """AC-5"""

    def test_review_names_the_bench(self):
        text = part("Review:")
        for needle in (
            "18-case bench",
            "16 cases strictly and 16 loosely",
            "none dropped",
            # review round 1, F1
            "On the 15 cases both runs completed the new defaults cost $52.15 against $55.07",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_tools(self):
        text = part("Tools:")
        for needle in (
            "`--user-context` / `--no-user-context` and `--cache-ttl`",
            "a `--resume` without names runs only those cases (#133)",
            # review round 1, F1
            "`tools/doc_audit.py` runs the settings check before it starts",
            "before a session is paid for (#133)",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_documentation_and_the_audit(self):
        text = part("Documentation:")
        self.assertIn("every third release", text)
        self.assertIn("this release is not", text)
        # not audited: neither of the forms docs/releasing.md keeps for an audited release
        self.assertNotIn("audit:", section_080())
        self.assertNotIn("audit found nothing", section_080())

    def test_known_issues(self):
        self.assertEqual(part("Known issues"), "Known issues: - None.")


if __name__ == "__main__":
    unittest.main()
