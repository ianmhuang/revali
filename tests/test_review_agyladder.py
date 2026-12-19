"""Review tests for feature/agy-ladder-docs: the agy ladder revali ships, and what `auto`
gives a role on agy with it.

AC-1: `[engines.agy] tiers` is helium, carbon, neon (weakest first; hydrogen had helium's
place until feature/agy-helium) and `tier_effort` is
what it was. With `model = "auto"` an author who is not on the agy ladder (a Claude model,
or none) gets a Reviewer on `gemini-4-neon` at `high` and a diagnosis on `gemini-4-carbon`
at `medium`, and so does one on `gemini-4-hydrogen`, which is no longer on it; an author on
`gemini-helium` gets a Reviewer on `gemini-4-carbon`.

The table is read from defaults.toml. The roles are seen through the command: preflight
asks `agy models` for `<model>-<effort>` of each role on agy, so a listing that holds one id
only passes exactly when that id is the role's. `agy` is the stand-in of
tests/test_review_agypreflight.py, which starts no session.
"""

import os
import tomllib
import unittest

from revali import EXIT_ERROR, EXIT_OK, models
from tests.helpers import ROOT, git, run_cli
from tests.test_review_agypreflight import LISTED, PreflightCase, listing

HELIUM, CARBON, NEON = "gemini-helium", "gemini-4-carbon", "gemini-4-neon"
HYDROGEN = "gemini-4-hydrogen"  # off the ladder since feature/agy-helium
REVIEW_ON_AGY = '[review]\nengine = "agy"\nbudget_tokens = 1000\n'
VALIDATE_ON_AGY = '[validate]\nengine = "agy"\nbudget_tokens = 1000\n'
CLAUDE_AUTHOR = "claude-opus-5-5"


def shipped_engines():
    with open(os.path.join(ROOT, "defaults.toml"), "rb") as fh:
        return tomllib.load(fh)["engines"]


class ShippedTable(unittest.TestCase):
    """AC-1: the table itself, and the rule of `auto` applied to it."""

    def setUp(self):
        tables = shipped_engines()
        self.agy = tables["agy"]
        self.foreign = [tables["claude"]["tiers"]]

    def resolve(self, role, author):
        return models.resolve(role, "auto", "auto", author, self.agy["tiers"], self.foreign)

    def test_the_order_weakest_first(self):
        self.assertEqual(self.agy["tiers"], [HELIUM, CARBON, NEON])

    def test_the_effort_levels_are_what_they_were(self):
        self.assertEqual(self.agy["tier_effort"], {CARBON: "medium"})
        self.assertEqual(self.agy["effort"], "high")

    def test_an_author_who_is_not_on_the_ladder(self):
        for author in (CLAUDE_AUTHOR, "Claude Opus 5.5", "", HYDROGEN):
            with self.subTest(author=author):
                self.assertEqual(self.resolve(models.REVIEWER, author).model, NEON)
                self.assertEqual(self.resolve(models.DIAGNOSER, author).model, CARBON)

    def test_a_helium_author_gets_a_carbon_reviewer_and_a_helium_diagnosis(self):
        for author in (HELIUM, "gemini-helium-high", "Gemini Helium (High)"):
            with self.subTest(author=author):
                self.assertEqual(self.resolve(models.REVIEWER, author).model, CARBON)
                self.assertEqual(self.resolve(models.DIAGNOSER, author).model, HELIUM)

    def test_the_diagnosis_of_a_carbon_author_is_helium(self):
        self.assertEqual(self.resolve(models.REVIEWER, CARBON).model, NEON)
        self.assertEqual(self.resolve(models.DIAGNOSER, CARBON).model, HELIUM)


class RolesAtPreflight(PreflightCase):
    """AC-1 through the command: the id preflight looks for is the role's model at its
    resolved effort."""

    def author(self, model):
        with open(self.change_md(), encoding="utf-8", newline="") as fh:
            text = fh.read()
        changed = text.replace("author_model: fixture", "author_model: %s" % model)
        self.assertNotEqual(changed, text)
        with open(self.change_md(), "w", encoding="utf-8", newline="") as fh:
            fh.write(changed)
        if git(["status", "--porcelain"], self.repo).strip():
            self.commit_all("the author model is %s" % model)

    def offered(self, *ids):
        self.cli(models_out=listing(ids))

    def passes_with_only(self, wanted):
        """Preflight passes when agy lists `wanted` and nothing else."""
        self.offered(wanted)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)

    def stops_without(self, wanted):
        """Preflight stops when agy lists every id but `wanted`; what it printed."""
        self.offered(*[m for m in LISTED if m != wanted])
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        return out

    def test_the_reviewer_of_a_claude_author_is_neon_at_high(self):
        self.author(CLAUDE_AUTHOR)
        self.user_config(REVIEW_ON_AGY)
        self.passes_with_only("gemini-4-neon-high")
        out = self.stops_without("gemini-4-neon-high")
        self.assertRegex(out, r"reviewer[^\n]*gemini-4-neon(?![\w-])[^\n]*\bhigh\b")

    def test_the_reviewer_of_an_author_on_no_ladder_is_neon_at_high(self):
        # the fixture's `author_model: fixture` is on neither engine's ladder
        self.user_config(REVIEW_ON_AGY)
        self.passes_with_only("gemini-4-neon-high")
        code, out = run_cli(["run", "--dry-run"])
        self.assertEqual(code, EXIT_OK, out)
        out = self.stops_without("gemini-4-neon-high")
        self.assertRegex(out, r"reviewer[^\n]*gemini-4-neon(?![\w-])[^\n]*\bhigh\b")

    def test_the_diagnosis_of_a_claude_author_is_carbon_at_medium(self):
        self.author(CLAUDE_AUTHOR)
        self.user_config(VALIDATE_ON_AGY)
        self.passes_with_only("gemini-4-carbon-medium")
        out = self.stops_without("gemini-4-carbon-medium")
        self.assertRegex(out, r"diagnos\w*[^\n]*gemini-4-carbon(?![\w-])[^\n]*\bmedium\b")

    def test_both_roles_of_a_claude_author(self):
        self.author(CLAUDE_AUTHOR)
        self.user_config(REVIEW_ON_AGY + VALIDATE_ON_AGY)
        self.offered("gemini-4-neon-high", "gemini-4-carbon-medium")
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        # neon is the Reviewer's and carbon the diagnosis's, not the other way round
        out = self.stops_without("gemini-4-neon-high")
        self.assertRegex(out, r"reviewer[^\n]*gemini-4-neon(?![\w-])[^\n]*\bhigh\b")
        self.assertNotIn("diagnoser would run on", out)
        out = self.stops_without("gemini-4-carbon-medium")
        self.assertRegex(out, r"diagnos\w*[^\n]*gemini-4-carbon(?![\w-])[^\n]*\bmedium\b")
        self.assertNotIn("reviewer would run on", out)

    def test_the_reviewer_of_a_helium_author_is_carbon(self):
        self.author(HELIUM)
        self.user_config(REVIEW_ON_AGY)
        self.passes_with_only("gemini-4-carbon-medium")
        out = self.stops_without("gemini-4-carbon-medium")
        self.assertRegex(out, r"reviewer[^\n]*gemini-4-carbon(?![\w-])[^\n]*\bmedium\b")

    def test_the_diagnosis_of_a_helium_author_is_helium_at_high(self):
        self.author("Gemini Helium (High)")
        self.user_config(VALIDATE_ON_AGY)
        self.passes_with_only("gemini-helium-high")

    def test_a_hydrogen_author_gets_neon_and_a_carbon_diagnosis(self):
        self.author(HYDROGEN)
        self.user_config(REVIEW_ON_AGY + VALIDATE_ON_AGY)
        self.offered("gemini-4-neon-high", "gemini-4-carbon-medium")
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)

    def test_hydrogen_set_by_name_still_runs(self):
        self.user_config(REVIEW_ON_AGY + 'model = "%s"\n' % HYDROGEN)
        self.passes_with_only("gemini-4-hydrogen-high")


if __name__ == "__main__":
    unittest.main()
