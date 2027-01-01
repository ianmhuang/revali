"""docs/model-comparison: the pages that say which model suits which role. The first is short
(docs/model-comparison-pages AC-1), the other two hold the measurements. Their tables are
complete and add up (AC-1), every role has its three answers (AC-2), the limits and the way it
was measured are there (AC-3, AC-4), and the settings it gives are ones revali accepts."""

import os
import re
import unittest

from revali.config import load_defaults, parse_project_config
from revali.doclength import blocks, page_words
from tests.helpers import ROOT
from tests.test_doc_style import RECORD

ROLES = ("Reviewer", "Diagnosis", "Writing the tests", "Developer", "The whole pipeline")
PAGES = ("model-comparison.md", "model-measurements.md", "model-measurements-more.md")
MODEL = re.compile(r"`((?:claude|gemini|gpt)-[a-z0-9.-]+)`")
PROJECT = '[project]\nconfig_version = 1\n[validate.linux]\nnew_test = "pytest tests"\n'


def section(text, title):
    return text.split("\n## %s\n" % title, 1)[1].split("\n## ", 1)[0].split("\n# ", 1)[0]


def table(text):
    """The first table of `text`: one dict per row, header -> cell."""
    lines = []
    for line in text.splitlines():
        if line.startswith("|"):
            lines.append([c.strip() for c in line.strip("|").split("|")])
        elif lines:
            break
    return [dict(zip(lines[0], row, strict=True)) for row in lines[2:]]


def total(cell):
    return sum(int(n) for n in cell.split(","))


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = {}
        for page in PAGES:
            with open(os.path.join(ROOT, "docs", page), encoding="utf-8", newline="") as fh:
                cls.pages[page] = fh.read()
        cls.text = "\n".join(cls.pages.values())
        cls.flat = " ".join(cls.text.split())
        cls.tables = {role: table(section(cls.text, role)) for role in ROLES}

    def test_the_first_page_is_short(self):  # docs/model-comparison-pages AC-1, AC-3
        first = self.pages[PAGES[0]]
        self.assertLessEqual(page_words(blocks(first)), 320)
        at = [
            first.find(part)
            for part in (
                "| Your situation | Reviewer |",
                '```toml\n[review]\nmodel = "claude-sonnet-5-6"',
                '```toml\n[review]\nengine = "agy"',
                "> [!NOTE]\n> From 2.2.0 on",
                "- **To develop**",
                "- **Limits:**",
                "](model-measurements.md):",
                "](model-measurements-more.md):",
            )
        ]
        self.assertNotIn(-1, at)
        self.assertEqual(at, sorted(at))
        self.assertEqual([p for p in PAGES if "docs/" + p in RECORD], [])

    def test_the_first_page_has_the_numbers_of_the_measurements(self):
        measured = {
            (r["Model"].split(" ")[0], r["Effort"]): (
                r["Caught, of 54"],
                r["USD"],
                r["Median time"],
            )
            for r in self.tables["Reviewer"]
        }
        rows = table(self.pages[PAGES[0]])
        self.assertEqual(len(rows), 4)
        for row, key in zip(
            rows,
            (
                ("`claude-opus-5-6`", "high"),
                ("`claude-sonnet-5-6`", "high"),
                ("`claude-fable-5-2`", "high"),
                ("`gemini-4-neon`", "xhigh"),
            ),
            strict=True,
        ):
            caught, price, time = measured[key]
            with self.subTest(model=key):
                self.assertEqual(row["Known bugs caught, of 54"].split(",")[0], caught)
                self.assertEqual(row["Price of a review"].removesuffix(" more"), "$" + price)
                self.assertEqual(row["Time"].removesuffix(" more"), time)

    def test_every_role_has_a_table_with_price_time_and_runs(self):
        for role, rows in self.tables.items():
            with self.subTest(role=role):
                self.assertGreaterEqual(len(rows), 7)
                for row in rows:
                    self.assertTrue(row["Runs"][0].isdigit(), row)
                    self.assertRegex(row["Median time"], r"^[0-9.]+ (min|s)$")
                    self.assertRegex(row.get("USD") or row["USD per change"], r"^\d+\.\d+$")
                    if role != "The whole pipeline":
                        self.assertIn(row["Effort"], ("medium", "high", "xhigh"))
                        self.assertRegex(row["Model"], MODEL)

    def test_the_sums_are_those_of_the_runs(self):
        for row in self.tables["Reviewer"]:
            with self.subTest(model=row["Model"], effort=row["Effort"]):
                caught = int(row["Caught, of 54"])
                self.assertEqual(total(row["By run"]), caught)
                groups = [v for k, v in row.items() if re.search(r", of (30|6|18)$", k)]
                self.assertEqual(len(groups), 3)
                self.assertEqual(sum(map(int, groups)), caught)
        for row in self.tables["Developer"]:
            with self.subTest(model=row["Model"]):
                self.assertEqual(total(row["By run, of 7"]), int(row["Solved, of 21"]))

    def test_the_configuration_page_has_the_same_numbers(self):
        with open(os.path.join(ROOT, "docs", "configuration", "agy.md"), encoding="utf-8") as fh:
            advice = fh.read().split("The advice rests on", 1)[1]
        here = {
            (r["Model"].split(" ")[0], r["Effort"]): (
                r["Caught, of 54"],
                r["Overrated or wrong, per review"],
            )
            for r in self.tables["Reviewer"]
        }
        rows = table(advice)
        self.assertEqual(len(rows), 6)
        for row in rows:
            model, effort, caught, false = row.values()
            self.assertEqual(here[(model, effort.strip("`"))], (caught, false), model)

    def test_every_role_has_its_three_answers(self):
        first = {
            row["Role"].split(" (")[0]: row for row in table(section(self.text, "Suggestions"))
        }
        self.assertEqual(set(first), set(ROLES))
        for role in ROLES:
            text = section(self.text, role)
            with self.subTest(role=role):
                for answer in (
                    "- **Cheapest with no quality drop: ",
                    "- **Strongest: ",
                    "- **When Claude is not available:",
                ):
                    self.assertEqual(text.count(answer), 1, answer)
        # review round 1 F1: the answer in the section and the one in the first table are the same
        for role, model in (
            ("Reviewer", "`claude-sonnet-5-6`"),
            ("Diagnosis", "`gemini-helium`"),
            ("Developer", "`claude-sonnet-5-6`"),
        ):
            self.assertIn("**Cheapest with no quality drop: %s" % model, section(self.text, role))
            self.assertTrue(first[role]["Cheapest with no quality drop"].startswith(model), role)
        reviewer = " ".join(section(self.text, "Reviewer").split())
        self.assertIn("**When Claude is not available: none reached the mark.**", reviewer)
        self.assertIn("`gemini-4-neon` at `xhigh` caught 45.", reviewer)

    def test_the_limits(self):
        limits = " ".join(section(self.text, "What limits these numbers").split())
        for part in (
            "Ten of the 18 bugs were first found by a Claude Reviewer",
            "tuned on Claude only",
            "Two repositories, both developed with Claude",
            "too easy to tell models apart",
            "The runs are few",
            "https://capy.ai/resources/ai-code-review-benchmark",
            "https://qodex.ai/blog/gemini-4-neon-vs-claude-opus-5-5-vs-gpt-6-2-sol",
        ):
            with self.subTest(part=part):
                self.assertIn(part, limits)
        self.assertNotRegex(self.text, r"(?i)\bworse\b")

    def test_how_it_was_measured(self):
        how = " ".join(section(self.text, "How it was measured").split())
        for part in ("2026-12-29 to 2027-01-01", "1.6.4", "1.6.6", "0.179.0", "2.1.358"):
            self.assertIn(part, how)
        self.assertIn("prompt version 30, and 31", how)
        self.assertIn("without its model's name", how)

    def test_the_models_are_real_names(self):
        tiers = []
        for engine in load_defaults()["engines"].values():
            tiers += engine["tiers"]
        for name in set(MODEL.findall(self.text)):
            family = name.split("-")[1] if name.startswith("claude-") else name
            self.assertIn(family, tiers, name)

    def test_the_settings_are_accepted(self):
        blocks = re.findall(r"```toml\n(.*?)```", self.pages[PAGES[0]], re.S)
        self.assertEqual(len(blocks), 2)
        claude, agy = (parse_project_config(PROJECT + b, defaults=load_defaults()) for b in blocks)
        self.assertEqual(
            (claude.review.engine, claude.review.model), ("claude", "claude-sonnet-5-6")
        )
        self.assertEqual(
            (agy.review.engine, agy.review.model, agy.review.effort),
            ("agy", "gemini-4-neon", "xhigh"),
        )
        self.assertEqual((agy.validate.engine, agy.validate.model), ("agy", "gemini-helium"))
        self.assertGreater(min(agy.review.budget_tokens, agy.validate.budget_tokens), 0)


if __name__ == "__main__":
    unittest.main()
