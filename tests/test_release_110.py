"""release/1.1.0: what the 1.1.0 changelog section says (AC-2), and that the sections below it
were not touched (AC-4)."""

import hashlib
import re
import unittest

from tests.test_changelog import read, section, unwrap

OLDER_SHA256 = "772407e5206786c6734d79521c565058f7adec00c4c760b42bd954f3ea390e0f"


class Section110(unittest.TestCase):
    def setUp(self):
        self.text = read("CHANGELOG.md")
        self.body = unwrap(section(self.text, "1.1.0") or "")

    def test_it_names_its_prs_and_no_other(self):
        named = {int(n) for n in re.findall(r"#(\d+)", self.body)}
        self.assertEqual(named, {155, 156, 157})

    def test_it_says_who_the_bug_hit(self):
        fixed = self.body.split("Fixed (#157): ")[1].split("Upgrading from 1.0.0:")[0]
        for needle in (
            "Linux and macOS",
            "Python 3.11, 3.12, 3.13.0 to 3.13.9 or 3.14.0",
            "`[validate] parallel_baseline`, on by default",
            "exit 1",
            "Windows, the agy engine and runs with `parallel_baseline = false` were not affected",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, fixed)

    def test_nothing_has_to_change(self):
        upgrading = self.body.split("Upgrading from 1.0.0:")[1].split("Tools:")[0]
        self.assertIn("Nothing has to change", upgrading)
        self.assertIn("PROMPT_VERSION goes from 28 to 29 (#156)", upgrading)

    def test_the_older_sections_are_as_they_were(self):
        older = self.text[self.text.index("## 1.0.0 - ") :]
        self.assertEqual(hashlib.sha256(older.encode("utf-8")).hexdigest(), OLDER_SHA256)


if __name__ == "__main__":
    unittest.main()
