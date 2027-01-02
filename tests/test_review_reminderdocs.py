"""Acceptance tests: a preflight reminder missing from the workflow page or the skill is found."""

import unittest

from tests import test_docs_complete as docs

PAGE, SKILL = "docs/workflow/change.md", "skill/SKILL.md"


class ReminderDocs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.names = docs.called_reminders(docs.read("revali/preflight.py"))
        cls.page, cls.skill = docs.read(PAGE), docs.read(SKILL)

    def without(self, text, begin):
        """`text` without the line that starts with `begin`."""
        kept = [line for line in text.split("\n") if not line.startswith(begin)]
        self.assertLess(len(kept), len(text.split("\n")), begin)
        return "\n".join(kept)

    def assert_reported(self, name, rel, page, skill):
        problems = docs.unlisted(self.names, page, skill)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(name, problems[0])
        self.assertIn(rel, problems[0])

    def test_the_documents_list_all_of_them(self):
        self.assertIn("remind_badges", self.names)
        self.assertEqual(docs.unlisted(self.names, self.page, self.skill), [])

    def test_each_row_and_each_item_is_needed(self):
        for name in self.names:
            rows, items = docs.REMINDERS[name]
            for row in rows:
                with self.subTest(name, row=row):
                    page = self.without(self.page, "| " + row)
                    self.assert_reported(name, PAGE, page, self.skill)
            for item in items:
                with self.subTest(name, item=item):
                    skill = self.without(self.skill, "- " + item)
                    self.assert_reported(name, SKILL, self.page, skill)

    def test_a_row_in_another_section_does_not_count(self):
        for name in ("remind_badges", "remind_doc_length", "remind_test_edits"):
            begin = "| " + docs.REMINDERS[name][0][0]
            moved = self.without(self.page, begin) + "\n## Elsewhere\n\n%s | text |\n" % begin
            with self.subTest(name):
                self.assert_reported(name, PAGE, moved, self.skill)


if __name__ == "__main__":
    unittest.main()
