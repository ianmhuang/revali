"""Acceptance tests for feature/doc-length, AC-4, AC-8 and AC-9: in a file where many paragraphs
changed only the rewritten ones are named; the reviewer's checklist has an item on the form of a
document and the prompt version says so; revali's own style test and the reminder measure one text
alike, and the record of what was too long only went down.

AC-9 is about how two parts of the repository agree, so it is tested on their functions.
"""

import os
import re
import unittest

from revali import PROMPT_VERSION, doclength
from tests import test_doc_style
from tests.helpers import ROOT

# RECORD of tests/test_doc_style.py before this change
BEFORE = {
    "CONVENTIONS.md": {"item": 279},
    "docs/commands.md": {"paragraph": 129},
    "docs/configuration.md": {"paragraph": 3245, "item": 788, "section": 659, "page": 7774},
    "docs/files.md": {"paragraph": 191, "cell": 749, "page": 1140},
    "docs/overview.md": {"item": 8, "cell": 47, "diagram": 21},
    "docs/releasing.md": {"paragraph": 822, "item": 200, "cell": 24, "section": 397, "page": 1335},
    "docs/sandbox.md": {"paragraph": 1331, "section": 20, "page": 1159},
    "docs/side-effects.md": {"paragraph": 36, "item": 3036, "section": 1647, "page": 3326},
    "docs/workflow.md": {"paragraph": 3286, "item": 7, "section": 384, "page": 5371},
}


class OneMeasure(unittest.TestCase):
    """AC-9"""

    def test_the_style_test_and_the_reminder_name_the_same_text(self):
        plain = " ".join(["word"] * 79)
        for text in (
            plain + " - more\n",  # 80 words and a dash
            plain + " one more\n",
            "\u5b57" * 130 + "\n",
            "\u5b57" * 150 + "\n",
            "- %s [x](a_(b).md)\n" % " ".join(["word"] * 60),
            "a | b\n---|---\nx | %s\n" % " ".join(["word"] * 41),
            "~~~\n%s\n~~~\n" % " ".join(["word"] * 200),
            "- %s\n" % " ".join(["word"] * 50) * 31,
        ):
            with self.subTest(text=text[:40]):
                style = test_doc_style.over_limits(text)
                own = sorted(
                    (line, kind, size)
                    for kind, places in style.items()
                    if kind in ("paragraph", "item", "cell", "page")
                    for line, size, _ in places
                )
                told = sorted((x.line, x.kind, x.size) for x in doclength.grown(text))
                self.assertEqual(own, told)

    def test_no_number_on_record_went_up_and_none_was_added(self):
        for page, limits in test_doc_style.RECORD.items():
            for limit, now in limits.items():
                with self.subTest(page=page, limit=limit):
                    self.assertLessEqual(now, BEFORE.get(page, {}).get(limit, 0))


class ManyRewritten(unittest.TestCase):
    """AC-4, in a file where many long paragraphs changed at once (round 2 F1)"""

    def test_the_rewritten_ones_are_named_and_the_corrected_ones_are_not(self):
        common = ["the"] * 30  # in every paragraph, and not enough to make one the other's origin
        old, new, rewritten = [], [], []
        for n in range(30):
            own = ["old%d" % n] * 69
            old.append(" ".join(own + common + ["typo"]))  # 100 words
            if n % 2:
                new.append(" ".join(own + common + ["fixed"]))
            else:
                new.append(" ".join(["new%d" % n] * 75 + common))
                rewritten.append((1 + 2 * n, "paragraph", 105))
        found = doclength.grown("\n\n".join(new) + "\n", "\n\n".join(old) + "\n", page=False)
        self.assertEqual([(x.line, x.kind, x.size) for x in found], rewritten)


class ChecklistItem(unittest.TestCase):
    """AC-8"""

    def test_an_item_on_the_form_of_documents_that_is_low(self):
        path = os.path.join(ROOT, "checklists", "default.md")
        with open(path, encoding="utf-8", newline="") as fh:
            items = re.split(r"(?m)^(?=\d+\. )", fh.read())[1:]
        about = [x for x in items if re.search(r"\btable\b", x) and re.search(r"\bdiagram\b", x)]
        self.assertEqual(len(about), 1, items)
        self.assertRegex(about[0], r"\blow\b")
        self.assertGreater(int(PROMPT_VERSION), 31)
