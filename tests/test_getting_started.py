"""docs/getting-started: the page that leads from nothing to the first review (AC-1), what is left
of the sections it took from docs/workflow.md (AC-4) and how a reader gets there (AC-5)."""

import re
import unittest

from tests.test_install_docs import flat, h2, raw


class GettingStarted(unittest.TestCase):
    def setUp(self):
        self.text = raw("docs", "getting-started.md")
        self.top = self.text.split("\n## ", 1)[0]

    def test_at_most_seven_steps_each_with_its_command(self):  # AC-1
        steps = re.split(r"^(\d+)\. ", self.top, flags=re.M)
        self.assertEqual(steps[1::2], [str(n) for n in range(1, len(steps) // 2 + 1)])
        self.assertLessEqual(len(steps) // 2, 7)
        for step in steps[2::2]:
            self.assertRegex(step, r"\n   ```\n   \S")
        self.assertIn("   /revali\n", steps[-1])

    def test_what_a_newcomer_has_to_know_comes_in_time(self):  # PR #197 round 1 F1, F2, F3
        intro, rest = self.top.split("\n1. ", 1)
        self.assertIn("type `python3` for `python`", flat(intro))
        fifth, last = rest.split("\n5. ", 1)[1], rest.split("\n7. ", 1)[1]
        self.assertIn("`base_branch`", fifth.split("\n6. ", 1)[0])
        self.assertNotIn("git add -A", rest)
        # round 2 F1: init writes another entry file for another tool
        self.assertIn("for agy `GEMINI.md` in place of `CLAUDE.md`, for Codex neither", flat(fifth))
        self.assertIn("(side-effects.md)", last.split("/revali\n", 1)[0])

    def test_another_tool_is_sent_to_its_page(self):  # AC-1
        third, fourth = re.split(r"^[345]\. ", self.top, flags=re.M)[1:3]
        self.assertIn("/.claude/skills/revali", third)
        self.assertIn("[for agy or Codex](author-tools.md)", third)
        self.assertIn("`--author agy` or `--author codex`", flat(fourth))

    def test_the_steps_and_the_details_give_the_same_commands(self):  # AC-1
        details = self.text[len(self.top) :]
        fenced = re.findall(r"^   ```\n(.*?)^   ```", self.top, flags=re.M | re.S)
        commands = [x.strip() for block in fenced for x in block.splitlines()]
        shared = [c for c in commands if "<revali dir>" in c or "skills" in c]
        self.assertEqual(len(shared), 6, shared)
        for command in shared:
            self.assertIn(command.replace("-C <revali dir> tag", "tag"), details)


class WhereItWas(unittest.TestCase):
    def test_the_old_sections_lead_to_the_new_pages(self):  # AC-4
        text = raw("docs", "workflow.md")
        for title, links in (
            ("Installing revali", ("getting-started.md#installing-revali", "author-tools.md")),
            ("Project setup", ("getting-started.md#project-setup",)),
        ):
            section = h2(text, title)
            self.assertLess(len(section.split()), 50)
            for link in links:
                self.assertIn("](%s)" % link, section)

    def test_the_readme_leads_there_from_its_quick_start(self):  # AC-5
        start = h2(raw("README.md"), "Getting started")
        self.assertIn("(docs/getting-started.md)", start)
        self.assertIn("(docs/author-tools.md)", start)
        self.assertNotIn("workflow.md#", start)


if __name__ == "__main__":
    unittest.main()
