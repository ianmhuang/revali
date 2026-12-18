"""release/1.2.0: what the 1.2.0 changelog section says (AC-2, AC-3, AC-4), and that the
sections below it were not touched (AC-6)."""

import hashlib
import re
import unittest

from revali import PROMPT_VERSION, STATE_VERSION
from tests.test_changelog import read, section, unwrap

OLDER_SHA256 = "3b2597e20bd542470332fba6291fcff7fa9ac2201fd9fa093e5465a6e7689716"


class Section120(unittest.TestCase):
    def setUp(self):
        self.text = read("CHANGELOG.md")
        self.body = unwrap(section(self.text, "1.2.0") or "")

    def part(self, start, end):
        return self.body.split(start)[1].split(end)[0]

    def test_it_names_its_prs_and_no_other(self):
        named = {int(n) for n in re.findall(r"#(\d+)", self.body)}
        self.assertEqual(named, {159, 160, 161, 162, 163})

    def test_it_says_what_each_pr_did(self):
        expected = {
            "#160": ("`revali stats --by month|version`", "`--since YYYY-MM-DD`", "`--repo"),
            "#161": (
                "`.revali/<branch>/selfcheck.md`",
                "`[review] selfcheck_min_lines` lines (default 300)",
                "`[review] selfcheck = true`",
                "the default `false`",
            ),
            "#162": ("`~/.revali/held/<key>/`",),
            "#163": ("related documents the change leaves untouched", "at most 10"),
            "#159": ("agy is described as the fallback Reviewer",),
        }
        raw = section(self.text, "1.2.0") or ""
        entries = [unwrap(e) for e in raw.split("\n- ")[1:]]
        for pr, needles in expected.items():
            entry = next((e for e in entries if pr in e), "")
            for needle in needles:
                with self.subTest(pr=pr, needle=needle):
                    self.assertIn(needle, entry)

    def test_nothing_has_to_change(self):
        upgrading = self.part("Upgrading from 1.1.0:", "Known issues:")
        self.assertIn("Nothing has to change", upgrading)
        self.assertIn("no flag or exit code changes its meaning", upgrading)
        self.assertIn("PROMPT_VERSION (29)", upgrading)
        self.assertIn("STATE_VERSION (13)", upgrading)
        self.assertGreaterEqual(int(PROMPT_VERSION), 29)
        self.assertGreaterEqual(STATE_VERSION, 13)

    def test_known_issues(self):
        known = self.body.split("Known issues:")[1]
        self.assertNotIn("no measured comparison", known)
        self.assertIn("On macOS preflight may find no login", known)
        self.assertIn("`selfcheck.md`", known)
        self.assertIn("reads a file outside the repository could still read it", known)

    def test_the_older_sections_are_as_they_were(self):
        older = self.text[self.text.index("## 1.1.0 - ") :]
        self.assertEqual(hashlib.sha256(older.encode("utf-8")).hexdigest(), OLDER_SHA256)


if __name__ == "__main__":
    unittest.main()
