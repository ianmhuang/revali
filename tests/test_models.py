import unittest

from revali.models import DIAGNOSER, REVIEWER, resolve, tier_index
from tests.helpers import ROOT  # noqa: F401  (sys.path setup)

TIERS = ["haiku", "sonnet", "opus", "fable"]
OTHER = [["gpt-5-mini", "gpt-5"]]
GEMINI = ["gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"]  # tiers of several words


class TierLookupTests(unittest.TestCase):
    def test_substring_and_exact(self):
        self.assertEqual(tier_index("claude-fable-5", TIERS), 3)
        self.assertEqual(tier_index("opus", TIERS), 2)
        self.assertEqual(tier_index("Claude-Sonnet-5", TIERS), 1)
        self.assertEqual(tier_index("claude-haiku-4-5-20251001", TIERS), 0)

    def test_unknown(self):
        self.assertIsNone(tier_index("fixture", TIERS))
        self.assertIsNone(tier_index("", TIERS))
        self.assertIsNone(tier_index("gpt-5", TIERS))

    def test_display_names(self):  # fix/author-model-display-name AC-1
        for name in (
            "Gemini 4 Neon (Medium)",
            "Gemini 4 Neon",
            "gemini_4_neon",
            "GEMINI-4-NEON-HIGH",
        ):
            self.assertEqual(tier_index(name, GEMINI), 1, name)
        self.assertEqual(tier_index("Gemini  4   Carbon", GEMINI), 2)
        self.assertEqual(tier_index("gemini-4-hydrogen-low", GEMINI), 0)

    def test_names_matched_before_keep_their_tier(self):  # AC-4
        self.assertEqual(tier_index("Claude Opus 5.5", TIERS), 2)
        self.assertIsNone(tier_index("Gemini 4", GEMINI))
        self.assertIsNone(tier_index("gemini 4", GEMINI))
        self.assertIsNone(tier_index("Neon", GEMINI))


class AutoResolutionTests(unittest.TestCase):
    def test_reviewer_one_above(self):
        r = resolve(REVIEWER, "auto", "auto", "claude-opus-5", TIERS)
        self.assertEqual(
            (r.model, r.fallback), ("fable", "")
        )  # feature/usage-limit AC-8: a Reviewer has no auto fallback
        self.assertIn("one tier above", r.reason)

    def test_reviewer_capped_at_top(self):
        r = resolve(REVIEWER, "auto", "auto", "claude-fable-5", TIERS)
        self.assertEqual(r.model, "fable")
        self.assertIn("already at the top", r.reason)

    def test_reviewer_unknown_author_is_top(self):
        r = resolve(REVIEWER, "auto", "auto", "fixture", TIERS)
        self.assertEqual(r.model, "fable")
        self.assertIn("not on the ladder", r.reason)
        r = resolve(REVIEWER, "auto", "auto", "", TIERS)
        self.assertEqual(r.model, "fable")
        self.assertIn("not given", r.reason)

    def test_reviewer_foreign_author_is_top(self):
        r = resolve(REVIEWER, "auto", "auto", "gpt-5", TIERS, OTHER)
        self.assertEqual(r.model, "fable")
        self.assertIn("another engine", r.reason)

    def test_display_name_author(self):  # fix/author-model-display-name AC-2
        author = "Gemini 4 Neon (Medium)"
        r = resolve(REVIEWER, "auto", "auto", author, GEMINI)
        self.assertEqual(r.model, "gemini-4-carbon")
        self.assertEqual(r.reason, "auto: one tier above author Gemini 4 Neon (Medium)")
        r = resolve(DIAGNOSER, "auto", "auto", author, GEMINI)
        self.assertEqual(r.model, "gemini-4-hydrogen")
        self.assertEqual(r.reason, "auto: one tier below author Gemini 4 Neon (Medium)")

    def test_display_name_on_another_ladder(self):  # AC-3
        r = resolve(REVIEWER, "auto", "auto", "Gemini 4 Neon", TIERS, [GEMINI])
        self.assertEqual(r.model, "fable")
        self.assertEqual(
            r.reason,
            "auto: author Gemini 4 Neon is on another engine's ladder, using the top tier",
        )

    def test_diagnoser_one_below(self):
        r = resolve(DIAGNOSER, "auto", "auto", "claude-fable-5", TIERS)
        self.assertEqual((r.model, r.fallback), ("opus", "sonnet,haiku"))
        r = resolve(DIAGNOSER, "auto", "auto", "claude-sonnet-5", TIERS)
        self.assertEqual((r.model, r.fallback), ("haiku", ""))

    def test_diagnoser_floor_and_unknown(self):
        r = resolve(DIAGNOSER, "auto", "auto", "claude-haiku-4-5", TIERS)
        self.assertEqual(r.model, "haiku")
        self.assertIn("already at the bottom", r.reason)
        r = resolve(DIAGNOSER, "auto", "auto", "fixture", TIERS)
        self.assertEqual(r.model, "opus")
        self.assertIn("one below the top", r.reason)

    def test_explicit_model_passes_through(self):
        r = resolve(REVIEWER, "sonnet", "auto", "claude-fable-5", TIERS)
        self.assertEqual((r.model, r.fallback, r.reason), ("sonnet", "", ""))  # AC-8
        r = resolve(REVIEWER, "sonnet", "opus", "claude-fable-5", TIERS)
        self.assertEqual((r.model, r.fallback), ("sonnet", "opus"))
        r = resolve(DIAGNOSER, "claude-opus-5", "auto", "", TIERS)
        self.assertEqual((r.model, r.fallback), ("claude-opus-5", "sonnet,haiku"))

    def test_explicit_model_off_ladder_has_no_auto_fallback(self):
        r = resolve(REVIEWER, "my-finetune", "auto", "", TIERS)
        self.assertEqual((r.model, r.fallback), ("my-finetune", ""))

    def test_single_tier_ladder(self):
        r = resolve(REVIEWER, "auto", "auto", "anything", ["only"])
        self.assertEqual((r.model, r.fallback), ("only", ""))
        with self.assertRaises(ValueError):
            resolve(REVIEWER, "auto", "auto", "x", [])


if __name__ == "__main__":
    unittest.main()
