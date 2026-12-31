"""docs/readme-badges: README.md opens with a centred header: the title, the status badges, the
tool badges and the links to the sections (AC-1), every badge says in text what it shows
(AC-2), the section links follow the headings (AC-3) and no badge repeats the package's
version (AC-4)."""

import os
import re
import unittest

from revali import VERSION
from tests.helpers import ROOT
from tests.test_readme_refresh import slug

OPEN, CLOSE = '<div align="center">\n\n', "\n\n</div>\n\n"
BADGE = re.compile(r"\[!\[([^\]]*)\]\(([^)\s]+)\)\]\(([^)\s]+)\)")
SECTION_LINK = re.compile(r"\[([^\]]+)\]\(#([^)]+)\)")


class Header(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8", newline="") as fh:
            cls.text = fh.read()
        cls.header, cls.body = cls.text.split(CLOSE, 1)
        cls.parts = cls.header[len(OPEN) :].split("\n\n")
        cls.headings = re.findall(r"^## (.+)$", cls.body, re.M)

    def test_the_centred_header_comes_first_and_the_text_after_it(self):  # AC-1
        self.assertTrue(self.text.startswith(OPEN))
        self.assertEqual(len(self.parts), 4, self.parts)
        self.assertEqual(self.parts[0], "# revali")
        self.assertTrue(self.body.startswith("Review, validate, merge: "))
        self.assertNotIn("<div", self.body)

    def test_status_badges_then_tool_badges(self):  # AC-1, AC-2
        said = [[alt for alt, _, _ in BADGE.findall(part)] for part in self.parts[1:3]]
        self.assertEqual(
            said,
            [
                [
                    "test",
                    "release",
                    "license: MIT",
                    "Python 3.11+",
                    "dependencies: none",
                    "platform: Linux, Windows, macOS",
                ],
                ["Claude Code", "Codex", "Antigravity"],
            ],
        )
        for part in self.parts[1:3]:
            self.assertEqual(BADGE.sub("", part).strip(), "")  # badges and nothing else

    def test_every_section_has_its_link_in_order(self):  # AC-3
        links = SECTION_LINK.findall(self.parts[3])
        self.assertEqual(links, [(h, slug(h)) for h in self.headings])
        between = SECTION_LINK.sub("", self.parts[3]).split()
        self.assertEqual(between, ["·"] * (len(links) - 1))  # the links and nothing else

    def test_a_badge_that_links_to_a_section_or_a_file_finds_it(self):  # AC-3
        for alt, _, target in BADGE.findall(self.header):
            if target.startswith("#"):
                self.assertIn(target[1:], [slug(h) for h in self.headings], alt)
            elif not target.startswith("https://"):
                self.assertTrue(os.path.isfile(os.path.join(ROOT, target)), alt)

    def test_no_badge_repeats_the_version(self):  # AC-4
        self.assertNotIn(VERSION, self.header)
        release = [src for alt, src, _ in BADGE.findall(self.header) if alt == "release"]
        self.assertEqual(release, ["https://img.shields.io/github/v/release/ianmhuang/revali"])

    def test_the_python_badge_says_what_requirements_says(self):
        needed = re.search(r"Python (\d+\.\d+)\+", self.body).group(1)
        self.assertIn("[![Python %s+](" % needed, self.header)
        self.assertIn("/python-%s%%2B-" % needed, self.header)


if __name__ == "__main__":
    unittest.main()
