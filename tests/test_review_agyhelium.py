"""Review tests for feature/agy-helium: `gemini-helium` has the bottom place of agy's ladder,
where `gemini-4-hydrogen` was, and what `auto` gives each Developer with it.

AC-1: the shipped `[engines.agy] tiers` is helium, carbon, neon (weakest first), and Helium's
`auto` effort is `high`. AC-2: a Helium Developer gets a Carbon Reviewer and a Helium
diagnosis, and the diagnosis of a Carbon Developer is Helium. AC-3: a Hydrogen Developer gets
a Neon Reviewer and a Carbon diagnosis, and a role set to Hydrogen by name still passes
preflight. AC-4: the id `gemini-helium-high` and the display name `Gemini Helium (High)` are
on Helium's tier. Round 2: a user file that gives Hydrogen an `auto` level in `[engines.agy]
tier_effort`, valid while Hydrogen was a tier, still loads and sets the level of a role set to
Hydrogen by name; a name that never was a tier is still refused there.

The table is read from defaults.toml. The roles are seen through the command: preflight asks
`agy models` for `<model>-<effort>` of each role on agy, so it passes with a listing of a few
ids exactly when those are the roles' ids, and names the role whose id is missing. `agy` is
the stand-in of tests/test_review_agypreflight.py, which starts no session.
"""

import os
import tomllib
import unittest

from revali import EXIT_ERROR, EXIT_OK, models
from tests.helpers import ROOT, git, run_cli
from tests.test_review_agypreflight import PreflightCase, listing

HELIUM, CARBON, NEON = "gemini-helium", "gemini-4-carbon", "gemini-4-neon"
HYDROGEN = "gemini-4-hydrogen"
REVIEW_ON_AGY = '[review]\nengine = "agy"\nbudget_tokens = 1000\n'
VALIDATE_ON_AGY = '[validate]\nengine = "agy"\nbudget_tokens = 1000\n'
# a user file written while Hydrogen was a tier: a level of its own for it, Carbon's kept
HYDROGEN_LEVEL = (
    "[engines.agy]\n"
    'tier_effort = { "gemini-4-hydrogen" = "xhigh", "gemini-4-carbon" = "medium" }\n'
)
# every id an agy that knows the four models offers
OFFERED = tuple(
    "%s-%s" % (model, level)
    for model, levels in (
        (NEON, ("high", "xhigh", "medium", "low")),
        (CARBON, ("medium", "high", "low")),
        (HELIUM, ("high", "xhigh", "medium", "low")),
        (HYDROGEN, ("high", "xhigh", "medium", "low")),
    )
    for level in levels
)


def shipped_engines():
    with open(os.path.join(ROOT, "defaults.toml"), "rb") as fh:
        return tomllib.load(fh)["engines"]


class ShippedLadder(unittest.TestCase):
    """The table revali ships, and the rule of `auto` applied to it."""

    def setUp(self):
        tables = shipped_engines()
        self.tiers = tables["agy"]["tiers"]
        self.foreign = [tables["claude"]["tiers"]]

    def pick(self, role, author):
        return models.resolve(role, "auto", "auto", author, self.tiers, self.foreign).model

    def test_helium_carbon_neon_weakest_first(self):
        """AC-1"""
        self.assertEqual(self.tiers, [HELIUM, CARBON, NEON])

    def test_helium_ids_and_display_names_are_on_heliums_tier(self):
        """AC-4: the id with its level and the display name, and the other levels' too"""
        self.assertIn(HELIUM, self.tiers)
        place = self.tiers.index(HELIUM)
        for name in (
            HELIUM,
            "gemini-helium-high",
            "Gemini Helium (High)",
            "gemini-helium-xhigh",
            "Gemini Helium (Low)",
        ):
            with self.subTest(name=name):
                self.assertEqual(models.tier_index(name, self.tiers), place)

    def test_a_helium_developer(self):
        """AC-2, AC-4: a Carbon Reviewer and a Helium diagnosis, however the model is named"""
        for author in (HELIUM, "gemini-helium-high", "Gemini Helium (High)"):
            with self.subTest(author=author):
                self.assertEqual(self.pick(models.REVIEWER, author), CARBON)
                self.assertEqual(self.pick(models.DIAGNOSER, author), HELIUM)

    def test_a_carbon_developer(self):
        """AC-2: the diagnosis is one tier below, which is Helium now; the Reviewer stays
        Neon"""
        for author in (CARBON, "gemini-4-carbon-medium", "Gemini 4 Carbon (Medium)"):
            with self.subTest(author=author):
                self.assertEqual(self.pick(models.DIAGNOSER, author), HELIUM)
                self.assertEqual(self.pick(models.REVIEWER, author), NEON)

    def test_a_hydrogen_developer(self):
        """AC-3: a Neon Reviewer and a Carbon diagnosis"""
        for author in (HYDROGEN, "gemini-4-hydrogen-high", "Gemini 4 Hydrogen (High)"):
            with self.subTest(author=author):
                self.assertEqual(self.pick(models.REVIEWER, author), NEON)
                self.assertEqual(self.pick(models.DIAGNOSER, author), CARBON)

    def test_no_developer_gets_a_weaker_reviewer_than_the_old_ladder_gave(self):
        """The goal behind AC-2 and AC-3: for every Developer the old ladder knew, the
        Reviewer is the model it was or one that stands above it on the ladder."""
        before = {HYDROGEN: CARBON, CARBON: NEON, NEON: NEON, "claude-opus-5-5": NEON, "": NEON}
        self.assertEqual(self.tiers[-1], NEON)
        changed = []
        for author, was in before.items():
            with self.subTest(author=author):
                now = self.pick(models.REVIEWER, author)
                self.assertGreaterEqual(self.tiers.index(now), self.tiers.index(was))
                if now != was:
                    changed.append(author)
        self.assertEqual(changed, [HYDROGEN])  # Carbon became Neon for it, and nothing else


class RolesAtPreflight(PreflightCase):
    """The same pairs through `revali preflight`, with the effort each model runs at."""

    def author(self, model):
        with open(self.change_md(), encoding="utf-8", newline="") as fh:
            text = fh.read()
        changed = text.replace("author_model: fixture", "author_model: %s" % model)
        self.assertNotEqual(changed, text)
        with open(self.change_md(), "w", encoding="utf-8", newline="") as fh:
            fh.write(changed)
        if git(["status", "--porcelain"], self.repo).strip():
            self.commit_all("the author model is %s" % model)

    def passes_with_only(self, *ids):
        """Preflight passes when agy lists `ids` and nothing else."""
        self.cli(models_out=listing(ids))
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)

    def stops_without(self, wanted):
        """Preflight stops when agy lists every id but `wanted`; what it printed."""
        self.cli(models_out=listing([m for m in OFFERED if m != wanted]))
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        return out

    def test_the_diagnosis_of_a_helium_developer_is_helium_at_high(self):
        """AC-1 (Helium's `auto` level), AC-2"""
        self.author(HELIUM)
        self.user_config(VALIDATE_ON_AGY)
        self.passes_with_only("gemini-helium-high")
        # the other levels of Helium are offered, and none of them is taken for `auto`
        out = self.stops_without("gemini-helium-high")
        self.assertRegex(out, r"diagnos\w*[^\n]*gemini-helium(?![\w-])[^\n]*\bhigh\b")

    def reviewer_is_carbon_at_medium(self, author):
        self.author(author)
        self.user_config(REVIEW_ON_AGY)
        self.passes_with_only("gemini-4-carbon-medium")
        out = self.stops_without("gemini-4-carbon-medium")
        self.assertRegex(out, r"reviewer[^\n]*gemini-4-carbon(?![\w-])[^\n]*\bmedium\b")

    def test_the_reviewer_of_a_developer_on_the_id_gemini_helium_high(self):
        """AC-2, AC-4: the Developer written as agy's id, with its level"""
        self.reviewer_is_carbon_at_medium("gemini-helium-high")

    def test_the_reviewer_of_a_developer_on_the_display_name(self):
        """AC-2, AC-4: the Developer written as the display name"""
        self.reviewer_is_carbon_at_medium("Gemini Helium (High)")

    def test_both_roles_of_a_helium_developer(self):
        """AC-2: Carbon is the Reviewer's and Helium the diagnosis's, not the other way
        round"""
        self.author(HELIUM)
        self.user_config(REVIEW_ON_AGY + VALIDATE_ON_AGY)
        self.passes_with_only("gemini-4-carbon-medium", "gemini-helium-high")
        out = self.stops_without("gemini-4-carbon-medium")
        self.assertRegex(out, r"reviewer[^\n]*gemini-4-carbon(?![\w-])[^\n]*\bmedium\b")
        out = self.stops_without("gemini-helium-high")
        self.assertRegex(out, r"diagnos\w*[^\n]*gemini-helium(?![\w-])[^\n]*\bhigh\b")

    def test_the_diagnosis_of_a_carbon_developer_is_helium(self):
        """AC-2: it was `gemini-4-hydrogen`, which is offered here and not asked for"""
        self.author(CARBON)
        self.user_config(REVIEW_ON_AGY + VALIDATE_ON_AGY)
        self.passes_with_only("gemini-4-neon-high", "gemini-helium-high")
        out = self.stops_without("gemini-helium-high")
        self.assertRegex(out, r"diagnos\w*[^\n]*gemini-helium(?![\w-])[^\n]*\bhigh\b")

    def test_a_hydrogen_developer_gets_neon_and_a_carbon_diagnosis(self):
        """AC-3"""
        self.author(HYDROGEN)
        self.user_config(REVIEW_ON_AGY + VALIDATE_ON_AGY)
        self.passes_with_only("gemini-4-neon-high", "gemini-4-carbon-medium")
        # Neon is the Reviewer's and Carbon the diagnosis's
        out = self.stops_without("gemini-4-neon-high")
        self.assertRegex(out, r"reviewer[^\n]*gemini-4-neon(?![\w-])[^\n]*\bhigh\b")
        out = self.stops_without("gemini-4-carbon-medium")
        self.assertRegex(out, r"diagnos\w*[^\n]*gemini-4-carbon(?![\w-])[^\n]*\bmedium\b")

    def test_roles_set_to_hydrogen_by_name_beside_the_new_ladder(self):
        """AC-3: a Reviewer set to `gemini-4-hydrogen` passes preflight, at `high`, while the
        `auto` diagnosis of the same run is the new ladder's (Helium for a Helium Developer);
        then the diagnosis set to it by name too."""
        self.author(HELIUM)
        self.user_config(REVIEW_ON_AGY + 'model = "%s"\n' % HYDROGEN + VALIDATE_ON_AGY)
        self.passes_with_only("gemini-4-hydrogen-high", "gemini-helium-high")
        out = self.stops_without("gemini-4-hydrogen-high")
        self.assertRegex(out, r"reviewer[^\n]*gemini-4-hydrogen(?![\w-])[^\n]*\bhigh\b")
        by_name = 'model = "%s"\n' % HYDROGEN
        self.user_config(REVIEW_ON_AGY + by_name + VALIDATE_ON_AGY + by_name)
        self.passes_with_only("gemini-4-hydrogen-high")

    def test_a_level_written_for_hydrogen_while_it_was_a_tier(self):
        """AC-3 (round 1, F1): a user file that gives Hydrogen an `auto` level of its own was
        valid while Hydrogen was a tier. It still loads, and a Reviewer set to Hydrogen by
        name runs at that level, beside the new ladder's diagnosis of a Helium Developer."""
        self.author(HELIUM)
        self.user_config(
            HYDROGEN_LEVEL + REVIEW_ON_AGY + 'model = "%s"\n' % HYDROGEN + VALIDATE_ON_AGY
        )
        self.passes_with_only("gemini-4-hydrogen-xhigh", "gemini-helium-high")
        out = self.stops_without("gemini-4-hydrogen-xhigh")
        self.assertRegex(out, r"reviewer[^\n]*gemini-4-hydrogen(?![\w-])[^\n]*\bxhigh\b")

    def test_auto_picks_no_hydrogen_though_a_level_names_it(self):
        """AC-3: with that file a Hydrogen Developer still gets Neon and a Carbon diagnosis,
        at their own levels; and a level for a name that never was a tier is refused as
        before, so a misspelled tier does not pass for one that left the ladder."""
        self.author(HYDROGEN)
        self.user_config(HYDROGEN_LEVEL + REVIEW_ON_AGY + VALIDATE_ON_AGY)
        self.passes_with_only("gemini-4-neon-high", "gemini-4-carbon-medium")
        misspelled = '[engines.agy]\ntier_effort = { "gemini-4-hydrogne" = "xhigh" }\n'
        self.user_config(misspelled + REVIEW_ON_AGY + VALIDATE_ON_AGY)
        self.cli(models_out=listing(OFFERED))
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("gemini-4-hydrogne", out)


if __name__ == "__main__":
    unittest.main()
