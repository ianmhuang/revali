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


LADDER = ["gemini-4-hydrogen", "gemini-4-carbon", "gemini-4-neon"]


class Ladder(unittest.TestCase):
    """AC-1 (the shipped file), AC-2 (its description)"""

    def test_defaults_toml(self):
        with open(os.path.join(ROOT, "defaults.toml"), "rb") as fh:
            agy = tomllib.load(fh)["engines"]["agy"]
        self.assertEqual(agy["tiers"], LADDER)
        self.assertEqual(agy["tier_effort"], {"gemini-4-carbon": "medium"})
        self.assertNotIn("first guess", raw("defaults.toml"))

    def test_configuration_md(self):
        text = flat(raw("docs", "configuration.md"))
        self.assertIn(
            '`[engines.agy] tiers` (default `["gemini-4-hydrogen", "gemini-4-carbon", '
            '"gemini-4-neon"]`, weakest first) is its ladder, so `auto` gives the Reviewer of a '
            "Claude developer `gemini-4-neon` and the diagnosis `gemini-4-carbon`.",
            text,
        )
        self.assertNotIn("first guess", text)


class Pairing(unittest.TestCase):
    """docs/release-rules-agy-notes AC-6: which engine reviews which Developer, and the models
    `auto` picks when agy does both"""

    def test_the_recommendation(self):
        text = flat(raw("docs", "configuration.md"))
        self.assertIn(
            "take the Reviewer from the other vendor, as models of one vendor may share blind "
            "spots. That is the reason for the advice, not a measured gain.",
            text,
        )
        self.assertIn(
            'For a Claude Developer set `[review] engine = "agy"` and `[review] budget_tokens`; '
            'for an agy Developer keep the default, `engine = "claude"`.',
            text,
        )
        self.assertIn(
            "With agy for both, develop on `gemini-4-neon`: `auto` then gives a `gemini-4-neon` "
            "Reviewer",
            text,
        )
        self.assertIn("A `gemini-4-hydrogen` Developer gets `gemini-4-carbon`", text)
        self.assertIn(
            "`budget_tokens = 3000000` is a value to start from: revali's own trials of the agy "
            "Reviewer ran with it, and it has not been tuned.",
            text,
        )

    def test_the_models_are_what_auto_picks(self):
        for author, reviewer in (
            ("gemini-4-neon", "gemini-4-neon"),
            ("gemini-4-hydrogen", "gemini-4-carbon"),
        ):
            with self.subTest(author=author):
                picked = models.resolve(models.REVIEWER, "auto", "auto", author, LADDER)
                self.assertEqual(picked.model, reviewer)


class LoginNotVerified(unittest.TestCase):
    """AC-3"""

    def test_macos_and_linux_keyrings(self):
        text = flat(raw("docs", "configuration.md"))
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
        self.text = raw("README.md")
        self.flat = flat(self.text)

    def rows(self):
        table = self.text.split("**What it does.**", 1)[1].split("**Why separate sessions.**")[0]
        return [line for line in table.splitlines() if line.startswith("| ")]

    def test_two_new_rows(self):
        rows = self.rows()
        engine = [r for r in rows if "agy" in r]
        key = [r for r in rows if "api_key_env" in r]
        self.assertEqual(len(engine), 1, rows)
        self.assertEqual(len(key), 1, rows)
        for row in engine + key:
            self.assertTrue(
                row.rstrip().endswith("[docs/configuration.md](docs/configuration.md) |")
            )
        self.assertIn("Gemini", engine[0])
        self.assertIn("tokens", engine[0])
        for words in ("claude engine only", "off by default", "Console organization"):
            self.assertIn(words, key[0])

    def test_requirements_name_either_cli(self):
        section = flat(h2(self.text, "Requirements"))
        self.assertNotIn("- Claude Code CLI on PATH (`claude`), for the reviewer", section)
        self.assertIn("`claude`", section)
        self.assertIn("`agy`", section)
        self.assertIn("for the engine the project configures", section)

    def test_what_a_run_does_names_no_engine_flag(self):
        section = flat(h2(self.text, "Usage"))
        self.assertNotIn("claude -p", section)

    def test_the_sequence_diagram_names_the_engine(self):
        diagram = self.text.split("```mermaid", 1)[1].split("```", 1)[0]
        self.assertIn("participant B as Reviewer (claude or agy)", diagram)
        self.assertIn("diagnosis session on the [validate] engine", diagram)  # r1 follow-up


class NoSingleEngine(unittest.TestCase):
    """AC-7"""

    def test_the_engine_keys(self):
        text = flat(raw("docs", "configuration.md"))
        self.assertIn(
            "`[review] engine` and `[validate] engine` name the CLI that runs the session "
            "(`claude` or `agy`;",
            text,
        )

    def test_workflow_why_separate_sessions(self):
        section = flat(h2(raw("docs", "workflow.md"), "Why separate sessions"))
        self.assertNotIn("where a second vendor would plug in", section)
        self.assertNotIn("the user's own Claude Code settings or instructions unless", section)
        self.assertIn("`~/.gemini/GEMINI.md`", section)


if __name__ == "__main__":
    unittest.main()
