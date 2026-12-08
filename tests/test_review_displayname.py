"""fix/author-model-display-name: an author model written as a display name is placed on
its ladder tier (AC-1 to AC-4).

Black-box against revali.models (tier_index, resolve), plus one dry run that shows the
foreign-ladder reason reaches the user for an `author_model` read from change.md.
"""

import re
import unittest

from revali import EXIT_OK
from revali.models import DIAGNOSER, REVIEWER, resolve, tier_index
from tests.helpers import ROOT, RepoCase, run_cli  # noqa: F401  (sys.path setup)

CLAUDE = ["haiku", "sonnet", "opus", "fable"]
GEMINI = ["gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"]
CHANGE = ".revali/feature__mul/change.md"


class DisplayNamesOnTheLadder(unittest.TestCase):
    """AC-1"""

    def test_neon_written_four_ways(self):
        for name in (
            "Gemini 4 Neon (Medium)",
            "Gemini 4 Neon",
            "gemini_4_neon",
            "GEMINI-4-NEON-HIGH",
        ):
            with self.subTest(name=name):
                self.assertEqual(tier_index(name, GEMINI), 1)

    def test_runs_of_spaces(self):
        self.assertEqual(tier_index("Gemini  4   Carbon", GEMINI), 2)

    def test_every_tier_is_reachable_by_its_display_name(self):
        # the index is the tier's own, not the first or the last of the ladder
        self.assertEqual(tier_index("Gemini 4 Hydrogen", GEMINI), 0)
        self.assertEqual(tier_index("Gemini 4 Neon", GEMINI), 1)
        self.assertEqual(tier_index("Gemini 4 Carbon", GEMINI), 2)

    def test_spaces_and_underscores_mixed(self):
        # the goal: a name that differs from the tier only in case, spaces or underscores
        self.assertEqual(tier_index("Gemini_4 Neon", GEMINI), 1)
        self.assertEqual(tier_index("  gemini 4_CARBON  ", GEMINI), 2)

    def test_the_id_still_matches(self):
        self.assertEqual(tier_index("gemini-4-neon", GEMINI), 1)
        self.assertEqual(tier_index("gemini-4-carbon", GEMINI), 2)


class AutoFromADisplayName(unittest.TestCase):
    """AC-2"""

    AUTHOR = "Gemini 4 Neon (Medium)"

    def test_reviewer_is_one_tier_above(self):
        r = resolve(REVIEWER, "auto", "auto", self.AUTHOR, GEMINI)
        self.assertEqual(r.model, "gemini-4-carbon")
        self.assertEqual(r.reason, "auto: one tier above author Gemini 4 Neon (Medium)")

    def test_diagnosis_is_one_tier_below(self):
        r = resolve(DIAGNOSER, "auto", "auto", self.AUTHOR, GEMINI)
        self.assertEqual(r.model, "gemini-4-hydrogen")
        self.assertEqual(r.reason, "auto: one tier below author Gemini 4 Neon (Medium)")

    def test_the_reason_quotes_the_author_as_written(self):
        # not the tier name, not a lower-cased or hyphenated copy of the author's text
        for role in (REVIEWER, DIAGNOSER):
            reason = resolve(role, "auto", "auto", self.AUTHOR, GEMINI).reason
            self.assertTrue(reason.endswith("author Gemini 4 Neon (Medium)"), reason)
            self.assertNotIn("gemini-4-neon", reason)
            self.assertNotIn("not on the ladder", reason)


class DisplayNameOnAnotherLadder(unittest.TestCase):
    """AC-3"""

    def test_reviewer_takes_the_top_tier_and_says_why(self):
        r = resolve(REVIEWER, "auto", "auto", "Gemini 4 Neon", CLAUDE, [GEMINI])
        self.assertEqual(r.model, "fable")
        self.assertIn("author Gemini 4 Neon is on another engine's ladder", r.reason)
        self.assertNotIn("not on the ladder", r.reason)

    def test_a_name_on_neither_ladder_is_not_foreign(self):
        r = resolve(REVIEWER, "auto", "auto", "Gemini 4", CLAUDE, [GEMINI])
        self.assertEqual(r.model, "fable")
        self.assertNotIn("another engine", r.reason)
        self.assertIn("not on the ladder", r.reason)


class ForeignDisplayNameInADryRun(RepoCase):
    """AC-3 through the command: `author_model` read from change.md, the other engine's
    ladder read from the configuration."""

    def test_dry_run_names_the_other_ladder(self):
        self.write(
            "revali.toml",
            self.read("revali.toml")
            + '\n[engines.other]\ntiers = ["vendor-2-small", "vendor-2-large"]\n',
        )
        self.commit_all("another engine's ladder")
        text = self.read(CHANGE)
        self.write(
            CHANGE,
            re.sub(r"author_model: .*", "author_model: Vendor 2 Large (High)", text, count=1),
        )
        code, out = run_cli(["run", "--dry-run"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn(
            "reviewer fable (auto: author Vendor 2 Large (High) is on another engine's ladder",
            out,
        )
        self.assertNotIn("Vendor 2 Large (High) is not on the ladder", out)


class NamesFromBeforeTheChange(unittest.TestCase):
    """AC-4: a regression guard, so these hold on the base branch too."""

    def test_matched_names_keep_their_tier(self):
        self.assertEqual(tier_index("claude-fable-5", CLAUDE), 3)
        self.assertEqual(tier_index("opus", CLAUDE), 2)
        self.assertEqual(tier_index("Claude-Sonnet-5", CLAUDE), 1)
        self.assertEqual(tier_index("claude-haiku-4-5-20251001", CLAUDE), 0)
        self.assertEqual(tier_index("Claude Opus 5.5", CLAUDE), 2)

    def test_names_on_no_tier_stay_unknown(self):
        self.assertIsNone(tier_index("fixture", CLAUDE))
        self.assertIsNone(tier_index("", CLAUDE))
        self.assertIsNone(tier_index("gpt-5", CLAUDE))
        self.assertIsNone(tier_index("Gemini 4", GEMINI))
        self.assertIsNone(tier_index("", GEMINI))
        self.assertIsNone(tier_index("fixture", GEMINI))

    def test_unknown_author_still_gets_the_unknown_reason(self):
        r = resolve(REVIEWER, "auto", "auto", "Gemini 4", GEMINI)
        self.assertEqual(r.model, "gemini-4-carbon")
        self.assertIn("author model Gemini 4 is not on the ladder", r.reason)
        r = resolve(DIAGNOSER, "auto", "auto", "Gemini 4", GEMINI)
        self.assertEqual(r.model, "gemini-4-neon")


if __name__ == "__main__":
    unittest.main()
