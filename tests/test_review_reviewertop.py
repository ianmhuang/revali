"""feature/reviewer-top AC-1 to AC-6: `[engines.<name>] reviewer_top`, the highest tier `auto`
gives the Reviewer. The picks go through the resolution the review and validate stages share,
on parsed configurations; what a run records and refuses goes through the CLI with the fake
gh, claude and runner."""

import os
import re
import unittest
from types import SimpleNamespace

from revali import EXIT_ERROR, EXIT_OK
from revali.config import load_defaults, parse_project_config
from revali.preflight import planned_session
from tests.helpers import RepoCase, claude_entry, run_cli

CHANGE = ".revali/feature__mul/change.md"
LOG = ".revali/feature__mul/logs/revali.log"
REVIEW_1 = ".revali/feature__mul/review-1.md"
COMMENT_1 = ".revali/feature__mul/logs/comment-review-1.md"
OPUS = "claude-opus-5-6"
PROJECT = '[project]\nconfig_version = 1\n[validate.linux]\nnew_test = "pytest tests"\n'
ON = '[review]\nengine = "%s"\nbudget_tokens = 9\n[validate]\nengine = "%s"\nbudget_tokens = 9\n'


def config(text=""):
    return parse_project_config(PROJECT + text, defaults=load_defaults())


def picks(cfg, author):
    """The models (Reviewer, diagnosis) a run with this configuration and author plans."""
    ctx = SimpleNamespace(cfg=cfg, doc=SimpleNamespace(author_model=author), reviewer_model="")
    return tuple(planned_session(ctx, role).model for role in ("review", "validate"))


class WhatAutoPicks(unittest.TestCase):
    def assert_picks(self, cfg, expected):
        for author, pair in expected.items():
            with self.subTest(author=author):
                self.assertEqual(picks(cfg, author), pair)

    def test_the_default_on_claude(self):  # AC-1, AC-2
        self.assert_picks(
            config(),
            {
                OPUS: ("opus", "sonnet"),
                "claude-fable-5-2": ("opus", "opus"),
                "gpt-6.2-sol": ("opus", "opus"),
                "gemini-4-neon": ("opus", "opus"),
                "": ("opus", "opus"),
                "claude-sonnet-5-6": ("opus", "haiku"),
                "claude-haiku-5-5": ("sonnet", "haiku"),
            },
        )

    def test_the_lowest_limit_leaves_the_diagnosis_alone(self):  # AC-2, AC-3
        self.assert_picks(
            config('[engines.claude]\nreviewer_top = "haiku"\n'),
            {
                OPUS: ("haiku", "sonnet"),
                "claude-fable-5-2": ("haiku", "opus"),
                "claude-haiku-5-5": ("haiku", "haiku"),
                "": ("haiku", "opus"),
            },
        )

    def test_agy_and_codex_have_no_limit(self):  # AC-3
        for engine, expected in (
            (
                "agy",
                {
                    OPUS: ("gemini-4-neon", "gemini-4-carbon"),
                    "gemini-4-neon": ("gemini-4-neon", "gemini-4-carbon"),
                    "gemini-helium": ("gemini-4-carbon", "gemini-helium"),
                },
            ),
            (
                "codex",
                {
                    OPUS: ("gpt-6.3-astra", "gpt-6.2-sol"),
                    "gpt-6.2-sol": ("gpt-6.3-astra", "gpt-6.1-terra"),
                    "gpt-6-luna": ("gpt-6.1-terra", "gpt-6-luna"),
                },
            ),
        ):
            with self.subTest(engine=engine):
                cfg = config(ON % (engine, engine))
                self.assertEqual(cfg.engines[engine].reviewer_top, "")
                self.assert_picks(cfg, expected)

    def test_the_key_works_on_another_engine(self):  # AC-3
        text = ON % ("codex", "codex") + '[engines.codex]\nreviewer_top = "gpt-6.1-terra"\n'
        self.assert_picks(config(text), {OPUS: ("gpt-6.1-terra", "gpt-6.2-sol")})


class Case(RepoCase):
    def setUp(self):
        super().setUp()
        self.set_author(OPUS)

    def set_author(self, model):
        text = self.read(CHANGE)
        self.write(CHANGE, re.sub(r"author_model: .*", "author_model: " + model, text, count=1))

    def user_config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)


class TheRecordsSayTheLimit(Case):  # AC-6
    def reviewed(self):
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        argv = self.fake_calls("claude")[0]["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "opus")

    def assert_limit(self, text):
        self.assertIn("reviewer_top", text)
        self.assertNotIn("one tier above", text)

    def test_log_header_and_the_comment_of_a_private_repository(self):
        self.reviewed()
        spawned = [ln for ln in self.read(LOG).splitlines() if "reviewer opus" in ln]
        self.assertTrue(spawned)
        self.assert_limit(spawned[0])
        reasons = [ln for ln in self.read(REVIEW_1).splitlines() if ln.startswith("model_reason:")]
        self.assertEqual(len(reasons), 1)
        self.assert_limit(reasons[0])
        self.assert_limit(self.read(COMMENT_1))

    def test_the_comment_of_a_public_repository(self):
        self.scenario({"visibility": "PUBLIC"})
        self.reviewed()
        self.assert_limit(self.read(COMMENT_1))

    def test_the_public_comment_for_a_developer_on_no_ladder(self):
        # round 2: the limit is reached another way when the author's tier is unknown
        self.set_author("somebody")
        self.scenario({"visibility": "PUBLIC"})
        self.reviewed()
        self.assert_limit(self.read(COMMENT_1))


class TheWaysBackToFable(Case):  # AC-4
    def test_each_of_them(self):
        limit = '[engines.claude]\nreviewer_top = "%s"\n'
        for name, text, option in (
            ("the key", limit % "fable", ()),
            ("a named model", '[review]\nmodel = "fable"\n' + limit % "sonnet", ()),
            ("the option", limit % "sonnet", ("--reviewer-model", "fable")),
        ):
            with self.subTest(way=name):
                self.user_config(text)
                code, out = run_cli(["run", "--dry-run", *option])
                self.assertEqual(code, EXIT_OK, out)
                self.assertIn("run reviewer fable", out)
                self.assertNotIn("reviewer_top", out)


class ANameOffTheLadder(Case):  # AC-5
    def test_preflight_and_run_stop(self):
        self.user_config('[engines.claude]\nreviewer_top = "opsu"\n')
        for argv in (["preflight"], ["run", "--foreground"]):
            with self.subTest(argv=argv):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_ERROR, out)
                lines = [ln for ln in out.splitlines() if "reviewer_top" in ln]
                self.assertTrue(lines, out)
                for word in ("opsu", "haiku", "sonnet", "opus", "fable"):
                    self.assertIn(word, lines[0])
        self.assertEqual(self.fake_calls("gh") + self.fake_calls("claude"), [])


if __name__ == "__main__":
    unittest.main()
