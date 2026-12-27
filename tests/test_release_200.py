"""release/2.0.0: what the 2.0.0 changelog section says, and that the sections below it were
not touched."""

import hashlib
import re
import unittest

from revali import PROMPT_VERSION, STATE_VERSION
from tests.test_changelog import read, section, unwrap

OLDER_SHA256 = "2073a81a0796bc677ae2fe2be0c3d6875e73b165688e4f81c588f7aee886930f"


class Section200(unittest.TestCase):
    def setUp(self):
        self.text = read("CHANGELOG.md")
        self.raw = section(self.text, "2.0.0") or ""
        self.body = unwrap(self.raw)

    def part(self, start, end):
        return self.body.split(start)[1].split(end)[0]

    def test_it_names_its_prs_and_no_other(self):
        named = {int(n) for n in re.findall(r"#(\d+)", self.body)}
        self.assertEqual(named, set(range(167, 179)))

    def test_it_opens_with_the_incompatible_change(self):
        first = unwrap(self.raw.strip().split("\n\n")[0])
        self.assertTrue(first.startswith("Not compatible with 1.2.0: `api_key_env`"), first)
        self.assertIn("`.git/revali.toml` (#171)", first)

    def test_the_steps_to_move(self):
        steps = self.part("Upgrading from 1.2.0, in this order:", "Added:")
        for needle in (
            "Delete every `api_key_env` line from `~/.revali/config.toml`",
            "create `.git/revali.toml`",
            "`git rev-parse --git-common-dir`",
            "`## Changes go through revali`",
            "templates/AGENTS-snippet.md",
            "`$real_step_section` and `$real_tests_section`",
            "STATE_VERSION (13) is the same",
            "PROMPT_VERSION goes from 29 to 30",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, steps)
        self.assertGreaterEqual(int(PROMPT_VERSION), 30)
        self.assertGreaterEqual(STATE_VERSION, 13)

    def test_what_each_pr_did(self):
        entries = [unwrap(e) for e in self.raw.split("\n- ")[1:]]
        for needle, pr in (
            ("`[merge] required_checks`", "#167"),
            ("`[engines.<name>] retired_tiers`", "#169"),
            ("now gets a Neon Reviewer (it was Carbon) and a Carbon diagnosis", "#169"),
            ("longer than the text around them", "#170"),
            ("marked `(real)`", "#175"),
            ("marked `(real)`", "#176"),
            ("authorize a named item", "#178"),
            ("`gh pr checks` that fails", "#167"),
        ):
            with self.subTest(needle=needle, pr=pr):
                self.assertTrue(any(needle in e and pr in e for e in entries))

    def test_known_issues(self):
        known = self.body.split("Known issues:")[1]
        self.assertIn("agy 1.6.1 or newer the line a finding names can be one off", known)
        self.assertIn("On macOS preflight may find no login", known)
        self.assertIn("`selfcheck.md`", known)

    def test_the_older_sections_are_as_they_were(self):
        older = self.text[self.text.index("## 1.2.0 - ") :]
        self.assertEqual(hashlib.sha256(older.encode("utf-8")).hexdigest(), OLDER_SHA256)


if __name__ == "__main__":
    unittest.main()
