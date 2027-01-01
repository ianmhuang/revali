"""feature/agy-ladder-docs: the README and the docs describe two engines (claude, agy),
the agy ladder as shipped, and what is not verified about agy's login.

Documents are read with their whitespace folded, so a rewrap does not matter but dropping
a statement does."""

import os
import re
import tomllib
import unittest

from revali import models
from tests.helpers import ROOT


def raw(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", newline="") as fh:
        return fh.read()


def flat(text):
    return " ".join(text.split())


def h2(text, title):
    m = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % re.escape(title), text, re.M | re.S)
    return m.group(1) if m else None


LADDER = ["gemini-helium", "gemini-4-carbon", "gemini-4-neon"]


class Ladder(unittest.TestCase):
    """AC-1 (the shipped file), AC-2 (its description)"""

    def test_defaults_toml(self):
        with open(os.path.join(ROOT, "defaults.toml"), "rb") as fh:
            agy = tomllib.load(fh)["engines"]["agy"]
        self.assertEqual(agy["tiers"], LADDER)
        self.assertEqual(agy["tier_effort"], {"gemini-4-carbon": "medium"})
        self.assertNotIn("first guess", raw("defaults.toml"))

    def test_configuration_md(self):
        text = flat(raw("docs", "configuration", "agy.md"))
        self.assertIn(
            '`[engines.agy] tiers` (default `["gemini-helium", "gemini-4-carbon", '
            '"gemini-4-neon"]`, weakest first) is its ladder, so `auto` gives the Reviewer of a '
            "Claude developer `gemini-4-neon` and the diagnosis `gemini-4-carbon`.",
            text,
        )
        self.assertNotIn("first guess", text)
        # feature/agy-helium AC-5: what Helium's place rests on; docs/model-comparison: it has
        # been measured since, and the ladder is the same
        self.assertIn("Helium is at the bottom on Google's word", text)
        self.assertIn(
            "What revali measured since is below; it has not changed the order.",
            text,
        )
        self.assertNotIn("revali has not measured it", text + raw("defaults.toml"))
        self.assertNotIn("has not compared these models", text)


class Pairing(unittest.TestCase):
    """docs/release-rules-agy-notes AC-6: which engine reviews which Developer, and the models
    `auto` picks when agy does both. docs/agy-reviewer-fallback changed the advice: Claude
    reviews, agy is the fallback"""

    def test_the_recommendation(self):
        text = flat(raw("docs", "configuration", "agy.md"))
        self.assertIn(
            'Which engine for the Reviewer: keep the default, `engine = "claude"`, whichever tool '
            "the Developer is. agy is the fallback for when Claude is not available: its usage "
            "limit is reached, or there is no Claude login. revali does not switch to it by "
            'itself: set `[review] engine = "agy"` and `[review] budget_tokens`. The diagnosis '
            'runs on an engine of its own, so set `[validate] engine = "agy"` and `[validate] '
            "budget_tokens` too, or it stays on Claude.",
            text,
        )
        self.assertIn("To go back to Claude, set both `budget_tokens` to 0 again", text)
        self.assertNotIn("take the Reviewer from the other vendor", text)
        self.assertIn(
            "With agy for both, develop on `gemini-4-carbon` or `gemini-4-neon`: `auto` then "
            "gives a `gemini-4-neon` Reviewer",
            text,
        )
        self.assertIn("A `gemini-helium` Developer gets `gemini-4-carbon`", text)
        self.assertIn(
            "`gemini-4-hydrogen` is not on the ladder: a Developer on it gets what a Claude "
            "developer gets",
            text,
        )
        self.assertIn(
            "`budget_tokens = 3000000` is a value to start from: revali's own trials of the agy "
            "Reviewer ran with it, and it has not been tuned.",
            text,
        )

    def test_the_evidence_and_its_limits(self):
        text = flat(raw("docs", "configuration", "agy.md"))
        # docs/model-comparison AC-5: the comparison on ten cases gave way to the one on 18
        for part in (
            "made from 2026-12-29 to 2027-01-01: "
            "[docs/model-comparison.md](../model-comparison.md)",
            "with revali's prompts of today and 18 known bugs, three runs each",
            "| `claude-fable-5-2` | `high` | 46 | 0.22 |",
            "| `gemini-4-neon` | `xhigh` | 45 | 0.19 |",
            "| `gemini-4-carbon` | `medium` | 38 | 0.15 |",
            "| `gemini-4-neon` | `high` | 34 | 0.09 |",
            "| `gemini-helium` | `high` | 34 | 0.11 |",
            "It caught one bug fewer than the mark set for a stand-in, 46.",
            "Ten of the 18 bugs were first found by a Claude Reviewer, which favours Claude, and "
            "the prompts were tuned on Claude only.",
        ):
            with self.subTest(part=part):
                self.assertIn(part, text)
        for gone in ("2026-12-16", "7, 5 and 5", "of 10 |"):
            self.assertNotIn(gone, text)

    def test_the_overview_calls_agy_the_fallback(self):
        rows = [
            ln for ln in raw("docs", "overview.md").splitlines() if ln.startswith("| Reviewer and")
        ]
        self.assertEqual(len(rows), 1)
        claude, agy, _ = [c.strip() for c in rows[0].strip("|").split("|")][1:]
        self.assertIn("the default", claude)
        self.assertIn("as the fallback when Claude is not available", agy)
        self.assertIn("(configuration/agy.md)", agy)

    def test_the_bench_readme_says_which_wordings_count(self):
        text = flat(raw("bench", "README.md"))
        self.assertIn("Only the wordings listed here are recognised.", text)

    def test_the_models_are_what_auto_picks(self):
        for author, reviewer in (
            ("gemini-4-neon", "gemini-4-neon"),
            ("gemini-4-carbon", "gemini-4-neon"),
            ("gemini-helium", "gemini-4-carbon"),
            ("gemini-4-hydrogen", "gemini-4-neon"),
        ):
            with self.subTest(author=author):
                picked = models.resolve(models.REVIEWER, "auto", "auto", author, LADDER)
                self.assertEqual(picked.model, reviewer)


class LoginNotVerified(unittest.TestCase):
    """AC-3"""

    def test_macos_and_linux_keyrings(self):
        text = flat(raw("docs", "configuration", "agy.md"))
        self.assertIn(
            "agy's login has been checked on Windows (the Credential Manager) and on Linux (the "
            "token file) only. On macOS agy may keep it in the Keychain, and on a Linux desktop "
            "with a keyring (GNOME Keyring and the like) it may not write the token file; "
            "neither is verified. Either way preflight finds no login and stops with exit 1 "
            "before anything is pushed, so no session runs without the hook.",
            text,
        )


class Readme(unittest.TestCase):
    """AC-5, AC-6"""

    def setUp(self):
        self.text = raw("docs", "overview.md")

    def rows(self):
        table = h2(self.text, "What it does")
        return [line for line in table.splitlines() if line.startswith("| ")]

    def test_two_new_rows(self):
        rows = self.rows()
        engine = [r for r in rows if "agy" in r]
        key = [r for r in rows if "api_key_env" in r]
        self.assertEqual(len(engine), 1, rows)
        self.assertEqual(len(key), 1, rows)
        page = "configuration/api-key.md"
        for name in ("agy", "codex"):
            self.assertIn(
                "[docs/configuration/%s.md](configuration/%s.md)" % (name, name), engine[0]
            )
        self.assertTrue(
            key[0].rstrip().endswith("[docs/%s](%s#the-api-key-switch) |" % (page, page))
        )
        self.assertIn("Gemini", engine[0])
        self.assertIn("tokens", engine[0])
        for words in ("claude engine only", "off by default", "Console organization"):
            self.assertIn(words, key[0])

    def test_requirements_name_either_cli(self):
        section = flat(h2(raw("README.md"), "Requirements"))
        self.assertNotIn("- Claude Code CLI on PATH (`claude`), for the reviewer", section)
        self.assertIn("`claude`", section)
        self.assertIn("`agy`", section)
        self.assertIn("for the engine the project configures", section)

    def test_what_a_run_does_names_no_engine_flag(self):
        section = flat(raw("docs", "commands.md"))
        self.assertNotIn("claude -p", section)

    def test_the_sequence_diagram_names_the_engine(self):
        diagram = self.text.split("```mermaid", 1)[1].split("```", 1)[0]
        self.assertIn("participant B as Reviewer (claude, agy or codex)", diagram)
        self.assertIn("diagnosis session on the [validate] engine", diagram)  # r1 follow-up


class NoSingleEngine(unittest.TestCase):
    """AC-7"""

    def test_the_engine_keys(self):
        text = flat(raw("docs", "configuration.md"))
        self.assertIn(
            "`[review] engine` and `[validate] engine` name the CLI that runs the session "
            "(`claude`, `agy` or `codex`;",
            text,
        )

    def test_workflow_why_separate_sessions(self):
        section = flat(h2(raw("docs", "workflow.md"), "Why separate sessions"))
        self.assertNotIn("where a second vendor would plug in", section)
        self.assertNotIn("the user's own Claude Code settings or instructions unless", section)
        self.assertIn("`~/.gemini/GEMINI.md`", section)


if __name__ == "__main__":
    unittest.main()
