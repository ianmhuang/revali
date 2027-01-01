"""feature/reviewer-top: `[engines.<name>] reviewer_top`, the highest tier `auto` gives the
Reviewer (AC-1 to AC-6), and the pages that say so (AC-7, AC-8)."""

import os
import re
import unittest

from revali.config import ConfigError, load_defaults, parse_project_config
from revali.models import DIAGNOSER, REVIEWER, resolve
from tests.helpers import ROOT

TIERS = ["haiku", "sonnet", "opus", "fable"]
PROJECT = '[project]\nconfig_version = 1\n[validate.linux]\nnew_test = "pytest tests"\n'


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", newline="") as fh:
        return fh.read()


def flat(*parts):
    return " ".join(read(*parts).split())


def parsed(text="", user=None):
    return parse_project_config(PROJECT + text, defaults=load_defaults(), user_sections=user)


def reviewer(author, top="opus", tiers=TIERS, requested="auto", foreign=()):
    return resolve(REVIEWER, requested, "auto", author, tiers, foreign, reviewer_top=top)


class AutoPick(unittest.TestCase):
    def test_the_reviewer_of_each_developer(self):  # AC-1
        for author, model in (
            ("claude-opus-5-6", "opus"),
            ("claude-fable-5-2", "opus"),
            ("gpt-6.2-sol", "opus"),
            ("somebody", "opus"),
            ("", "opus"),
            ("claude-sonnet-5-6", "opus"),
            ("claude-haiku-5-5", "sonnet"),
        ):
            with self.subTest(author=author):
                picked = reviewer(author, foreign=[["gpt-6.2-sol"]])
                self.assertEqual((picked.model, picked.fallback), (model, ""))

    def test_the_reason_names_the_limit_only_where_it_limits(self):  # AC-6
        for author, reason in (
            ("claude-opus-5-6", "auto: reviewer_top is opus (author claude-opus-5-6)"),
            ("claude-fable-5-2", "auto: reviewer_top is opus (author claude-fable-5-2)"),
            ("", "auto: author model not given, using reviewer_top opus"),
            ("claude-sonnet-5-6", "auto: one tier above author claude-sonnet-5-6"),
            ("claude-haiku-5-5", "auto: one tier above author claude-haiku-5-5"),
        ):
            with self.subTest(author=author):
                self.assertEqual(reviewer(author).reason, reason)

    def test_empty_or_the_top_tier_is_the_rule_without_a_limit(self):  # AC-3, AC-4
        for top in ("", "fable"):
            for author, model, words in (
                ("claude-opus-5-6", "fable", "one tier above"),
                ("claude-fable-5-2", "fable", "already at the top"),
                ("", "fable", "using the top tier"),
            ):
                with self.subTest(top=top, author=author):
                    picked = reviewer(author, top)
                    self.assertEqual(picked.model, model)
                    self.assertIn(words, picked.reason)

    def test_a_named_model_is_not_limited(self):  # AC-4
        picked = reviewer("claude-opus-5-6", requested="fable")
        self.assertEqual((picked.model, picked.reason), ("fable", ""))

    def test_the_diagnosis_does_not_know_the_limit(self):  # AC-2
        for author in ("claude-fable-5-2", "claude-opus-5-6", "claude-haiku-5-5", "", "x"):
            with self.subTest(author=author):
                self.assertEqual(
                    resolve(DIAGNOSER, "auto", "auto", author, TIERS, reviewer_top="sonnet"),
                    resolve(DIAGNOSER, "auto", "auto", author, TIERS),
                )


class Configuration(unittest.TestCase):
    def test_the_defaults(self):  # AC-3
        tops = {name: eng.reviewer_top for name, eng in parsed().engines.items()}
        self.assertEqual(tops, {"claude": "opus", "agy": "", "codex": ""})

    def test_a_name_off_the_ladder_is_an_error(self):  # AC-5
        table = {"engines": {"claude": {"reviewer_top": "opsu"}}}
        for where, call in (
            ("project", lambda: parsed('[engines.claude]\nreviewer_top = "opsu"\n')),
            ("user", lambda: parsed(user=table)),
        ):
            with self.subTest(where=where):
                with self.assertRaises(ConfigError) as caught:
                    call()
                text = str(caught.exception)
                self.assertIn("engines.claude.reviewer_top", text)
                self.assertIn("opsu", text)
                self.assertIn("haiku, sonnet, opus, fable", text)

    def test_a_ladder_of_ones_own_without_opus_still_works(self):
        # a configuration written before the key existed must not become an error
        cfg = parsed('[engines.claude]\ntiers = ["claude-sonnet-5-6", "claude-fable-5-2"]\n')
        self.assertEqual(cfg.engines["claude"].reviewer_top, "")
        cfg = parsed('[engines.claude]\ntiers = ["sonnet", "opus"]\n')
        self.assertEqual(cfg.engines["claude"].reviewer_top, "opus")

    def test_both_layers_can_set_it(self):  # AC-4
        user = {"engines": {"claude": {"reviewer_top": "fable"}}}
        self.assertEqual(parsed(user=user).engines["claude"].reviewer_top, "fable")
        text = '[engines.claude]\nreviewer_top = "sonnet"\n'
        self.assertEqual(parsed(text, user).engines["claude"].reviewer_top, "sonnet")


class Pages(unittest.TestCase):
    def test_the_readme_sentence(self):  # AC-7
        text = flat("README.md")
        self.assertRegex(text, r"The Reviewer is Opus by default[^.]*\[docs/model-comparison\.md\]")

    def test_the_note(self):  # AC-7
        text = read("docs", "model-comparison.md")
        note = re.search(r"^> \[!NOTE\]\n((?:>.*\n)+)", text, re.M)
        self.assertIsNotNone(note)
        self.assertLess(note.start(), text.index("\n## Suggestions\n"))
        words = " ".join(note.group(1).replace(">", " ").split())
        for part in (
            "2.2.0",
            "50",
            "46",
            "a third of the price",
            "within chance",
            "blind spots",
            '`reviewer_top = "fable"`',
        ):
            with self.subTest(part=part):
                self.assertIn(part, words)

    def test_when_fable_is_worth_using(self):  # AC-8
        section = read("docs", "model-comparison.md").split("\n## When to use Fable\n", 1)[1]
        section = " ".join(section.split("\n## ", 1)[0].split())
        self.assertIn("not measured", section)
        self.assertIn('`[review] model = "fable"`', section)
        self.assertIn("--reviewer-model fable", section)

    def test_the_rule_is_told_where_it_was(self):  # AC-8
        for page in (
            ("docs", "configuration.md"),
            ("docs", "overview.md"),
            ("docs", "workflow.md"),
            ("templates", "revali.toml"),
            ("defaults.toml",),
        ):
            with self.subTest(page=page):
                self.assertIn("reviewer_top", read(*page))


if __name__ == "__main__":
    unittest.main()
