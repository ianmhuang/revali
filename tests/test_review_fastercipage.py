"""docs/faster-ci, AC-1: the page on making CI faster exists, and the README and the page on the
CI checks the merge waits for lead to it. Only the links are checked, not the wording."""

import os
import re
import unittest

from tests.helpers import ROOT

PAGE = os.path.join(ROOT, "docs", "faster-ci.md")


def linked_files(rel):
    """The files the Markdown document `rel` links to with relative links."""
    path = os.path.join(ROOT, *rel.split("/"))
    with open(path, "r", encoding="utf-8", newline="") as fh:
        targets = re.findall(r"\]\(([^)\s]+)\)", fh.read())
    return {
        os.path.normpath(os.path.join(os.path.dirname(path), *target.split("#")[0].split("/")))
        for target in targets
        if "://" not in target and not target.startswith("#")
    }


class ThePage(unittest.TestCase):
    def test_it_exists(self):
        self.assertTrue(os.path.isfile(PAGE))

    def test_the_readme_and_the_page_on_ci_checks_link_to_it(self):
        for rel in ("README.md", "docs/configuration/pull-requests.md"):
            with self.subTest(document=rel):
                self.assertIn(os.path.normpath(PAGE), linked_files(rel))


if __name__ == "__main__":
    unittest.main()
