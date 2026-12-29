"""release/2.1.0: what the 2.1.0 changelog section says, that the sections below it were not
touched, and that README names Codex as a Developer."""

import hashlib
import re
import unittest

from tests.test_changelog import read, section, unwrap

OLDER_SHA256 = "fc38f6d920c639722a007409ccc4557068d9fa1cf1cc0d31e65c9a26babde58f"


class Section210(unittest.TestCase):
    def setUp(self):
        self.text = read("CHANGELOG.md")
        self.raw = section(self.text, "2.1.0") or ""
        self.body = unwrap(self.raw)

    def test_it_names_its_prs_and_no_other(self):
        named = {int(n) for n in re.findall(r"#(\d+)", self.body)}
        self.assertEqual(named, set(range(180, 185)))

    def test_what_each_pr_did(self):
        entries = [unwrap(e) for e in self.raw.split("\n- ")[1:]]
        for needle, pr in (
            ('`engine = "codex"`', "#181"),
            ("`revali init --author codex`", "#183"),
            ("`[engines.<name>] keep_env`", "#182"),
            ("`GH_TOKEN` for example", "#182"),
            ("low findings and no `hint:` line", "#183"),
        ):
            with self.subTest(needle=needle, pr=pr):
                self.assertTrue(any(needle in e and pr in e for e in entries))

    def test_who_has_to_change_something(self):
        steps = self.body.split("Upgrading from 2.0.0:")[1].split("Known issues:")[0]
        self.assertIn("`AZURE_CLIENT_SECRET`, lists it in `[engines.claude] keep_env`", steps)

    def test_known_issues_say_what_codex_was_not_tried_on(self):
        known = self.body.split("Known issues:")[1]
        self.assertIn("Codex as the Reviewer has not been compared with Claude yet", known)
        self.assertIn("not on macOS", known)

    def test_the_older_sections_are_as_they_were(self):
        older = self.text[self.text.index("## 2.0.0 - ") :]
        self.assertEqual(hashlib.sha256(older.encode("utf-8")).hexdigest(), OLDER_SHA256)


class Readme(unittest.TestCase):
    def test_the_developer_role_names_codex(self):
        self.assertIn(
            "- **Developer**: the authoring session (Claude Code, agy, Codex, or you)",
            read("docs/overview.md"),
        )


if __name__ == "__main__":
    unittest.main()
