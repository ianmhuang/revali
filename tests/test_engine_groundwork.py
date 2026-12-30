"""feature/engine-groundwork (M3.28.3a): the seam is made ready for an engine that reports
tokens instead of money. Black box through `revali run --foreground` with the fake gh, claude
and runner; the claude engine stands in for a token engine by patching what it reports."""

import glob
import json
import os
import tempfile
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK, PROMPT_VERSION, STATE_VERSION, engines
from revali.config import load_project_config, load_user_config
from revali.engines.base import UsageLimit
from revali.engines.claude import EFFORTS, ClaudeEngine
from revali.pipeline import _stop_noted
from revali.preflight import Stop
from revali.state import State, read_history
from revali.validate import with_note
from tests.helpers import ROOT, RepoCase, claude_entry, git, rmtree_force, run_cli
from tests.test_bench_tool import BenchCase, answer, bench, finding

ORIGINAL_RUN = ClaudeEngine.run


def reporting(tokens):
    """The claude engine's run, reporting `tokens` as an engine without a price would."""

    def run(self, request, log=None):
        result = ORIGINAL_RUN(self, request, log)
        result.tokens = tokens
        return result

    return run


def read_file(*parts):
    with open(os.path.join(*parts), encoding="utf-8", newline="") as fh:
        return fh.read()


class Case(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def user_config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def ready(self, tokens=0):
        self.claude(claude_entry())
        with mock.patch.object(ClaudeEngine, "run", reporting(tokens)):
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        return out

    def comments(self):
        paths = sorted(glob.glob(os.path.join(self.rdir(), "logs", "comment-*.md")))
        self.assertTrue(paths)
        return "\n".join(read_file(p) for p in paths)

    def history(self):
        return read_history(os.path.join(self.home, "history.jsonl"))


class PromptsNameNoEngine(unittest.TestCase):
    """AC-1"""

    def test_the_prompts_say_your_file_tools(self):
        for name in ("review.md", "diagnose.md"):
            with self.subTest(prompt=name):
                text = read_file(ROOT, "prompts", name)
                self.assertNotIn("Read tool", text)
                self.assertNotIn("(Read, Grep, Glob)", text)
                self.assertIn("your\nfile tools" if name == "diagnose.md" else "your file", text)
        self.assertGreaterEqual(int(PROMPT_VERSION), 24)

    def test_a_diagnosis_with_only_a_shell_may_read_through_it(self):
        """fix/diagnosis-shell-reads: Codex has no file tool, and "you cannot run anything"
        made it answer without reading a file."""
        text = " ".join(read_file(ROOT, "prompts", "diagnose.md").split())
        self.assertIn(
            "with your file tools, or, where your only tool is a shell, with shell commands that "
            "only read; you cannot run the tests or the program.",
            text,
        )
        self.assertNotIn("cannot run anything", text)
        self.assertGreaterEqual(int(PROMPT_VERSION), 31)


class TokenBudgetKeys(Case):
    """AC-2"""

    def test_the_default_is_no_token_budget(self):
        cfg = load_project_config(self.repo, load_user_config())
        self.assertEqual((cfg.review.budget_tokens, cfg.validate.budget_tokens), (0, 0))

    def test_a_negative_or_non_integer_value_is_refused(self):
        for role in ("review", "validate"):
            for value in ("-1", '"5"', "1.5"):
                with self.subTest(role=role, value=value):
                    self.user_config("[%s]\nbudget_tokens = %s\n" % (role, value))
                    code, out = run_cli(["preflight"])
                    self.assertEqual(code, EXIT_ERROR, out)
                    self.assertIn("budget_tokens", out)
                    self.assertIn(role, out)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_a_budget_the_engine_cannot_hold_stops_every_entry(self):
        for role in ("review", "validate"):
            self.user_config("[%s]\nbudget_tokens = 5000\n" % role)
            for argv in (["preflight"], ["run", "--dry-run"], ["run", "--foreground"]):
                with self.subTest(role=role, argv=argv):
                    code, out = run_cli(argv)
                    self.assertEqual(code, EXIT_ERROR, out)
                    self.assertIn(
                        "%s.budget_tokens is 5000, but the claude engine cannot hold a session "
                        "to a token budget" % role,
                        out,
                    )
        self.assertEqual(self.fake_calls("claude"), [])

    def test_the_budget_reaches_the_engine(self):
        self.user_config("[review]\nbudget_tokens = 5000\n")
        seen = []

        def run(engine, request, log=None):
            seen.append(request.budget_tokens)
            return ORIGINAL_RUN(engine, request, log)

        self.claude(claude_entry())
        with mock.patch.object(ClaudeEngine, "token_budget", True):
            with mock.patch.object(ClaudeEngine, "run", run):
                code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(seen, [5000])
        self.assertIn("budget 5,000 tokens", out)  # the run's log, in the foreground

    def test_the_keys_are_in_the_defaults_and_the_template(self):
        for path in (("defaults.toml",), ("templates", "revali.toml")):
            with self.subTest(path=path):
                self.assertEqual(read_file(ROOT, *path).count("budget_tokens = 0"), 2)
        self.assertIn("budget_tokens", read_file(ROOT, "docs", "configuration.md"))


class TokensAreCounted(Case):
    """AC-3, AC-4: a session the engine cannot price"""

    def test_the_tokens_are_recorded_and_shown(self):
        out = self.ready(tokens=1234)
        label = "tokens without a price: 1,234"
        state = State.load(self.rdir())
        self.assertEqual(state.tokens, 1234)
        self.assertEqual([r["tokens"] for r in state.rounds], [1234])
        self.assertEqual([v["tokens"] for v in state.validations], [0])
        self.assertIn(label, out)  # READY TO MERGE
        code, status = run_cli(["status"])
        self.assertIn(label, status)
        lines = out.splitlines()  # the run's log, in the foreground
        timing = [i for i, ln in enumerate(lines) if "run: timing" in ln][-1]
        self.assertIn("run: " + label, lines[timing - 1])
        comment = self.comments()  # a private repository: review-1.md itself
        self.assertIn("\ntokens: 1234\n", comment)  # the header
        self.assertIn("APPROVE\n\n%s\n" % label, comment)  # and labelled, below the heading
        self.assertIn("tokens: 1234\n", read_file(self.rdir(), "review-1.md"))
        self.assertEqual(self.history()[-1]["tokens"], 1234)
        code, stats = run_cli(["stats"])
        self.assertIn("tokens without a price |", stats)
        self.assertIn(" 1,234 |", stats)
        code, merged = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, merged)
        self.assertIn(label, merged)
        self.assertEqual(self.history()[-1]["tokens"], 1234)

    def test_a_public_repository_summary_names_them(self):
        self.scenario({"visibility": "PUBLIC"})
        self.ready(tokens=1234)
        self.assertIn("tokens without a price: 1,234", self.comments())

    def test_a_failed_session_still_counts_its_tokens(self):
        def run(engine, request, log=None):
            raise Stop(EXIT_ERROR, "the session failed", tokens=77)

        self.claude(claude_entry())
        with mock.patch.object(ClaudeEngine, "run", run):
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertEqual(State.load(self.rdir()).tokens, 77)
        code, status = run_cli(["status"])
        self.assertIn("tokens without a price: 77", status)


class RebuiltStopsKeepWhatTheyCarry(unittest.TestCase):
    """What (carry-over fix): the helpers that rebuild a stop with more text keep its
    `cost_unknown` and `tokens`."""

    def test_each_helper(self):
        limit = UsageLimit("review", "fable", "resets at 5pm", "raw.json", 0.25)
        limit.cost_unknown, limit.tokens = True, 99
        plain = Stop(EXIT_ERROR, "first\nrest", cost=0.25, cost_unknown=True, tokens=99)
        rebuilt = {
            "with_advice": limit.with_advice("run again later"),
            "with_note": with_note(plain, "a note"),
            "_stop_noted": _stop_noted(plain, "a note"),
        }
        for name, stop in rebuilt.items():
            with self.subTest(helper=name):
                self.assertIsNot(stop, limit if name == "with_advice" else plain)
                self.assertEqual((stop.cost, stop.cost_unknown, stop.tokens), (0.25, True, 99))
        self.assertIsInstance(rebuilt["with_advice"], UsageLimit)


class PricedSessionsReadAsBefore(Case):
    """AC-3, AC-4: at 0 tokens nothing mentions them"""

    def test_no_token_text_anywhere(self):
        out = self.ready()
        state = State.load(self.rdir())
        self.assertEqual(state.tokens, 0)
        self.assertEqual([r["tokens"] for r in state.rounds], [0])
        self.assertEqual([v["tokens"] for v in state.validations], [0])
        code, status = run_cli(["status"])
        for text in (out, status, self.comments()):
            self.assertNotIn("tokens without a price", text)
        self.assertNotIn("\ntokens:", read_file(self.rdir(), "review-1.md"))
        self.assertNotIn("tokens", self.history()[-1])
        code, stats = run_cli(["stats"])
        self.assertNotIn("tokens", stats)
        code, merged = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, merged)
        self.assertNotIn("tokens", merged)
        self.assertNotIn("tokens", self.history()[-1])


class StateFrom090(unittest.TestCase):
    """AC-3: a state.json 0.9.0 wrote loads; its `round` is ignored"""

    def test_version_12_loads(self):
        self.assertEqual(STATE_VERSION, 13)
        self.assertNotIn("round", State.__dataclass_fields__)
        tmp = tempfile.mkdtemp(prefix="revali state 12 ")
        self.addCleanup(rmtree_force, tmp)
        data = {
            "version": 12,
            "branch": "feature/mul",
            "stage": "validate",
            "round": 3,
            "fixes": 2,
            "rounds": [{"round": 1, "verdict": "APPROVE"}],
            "validations": [{"round": 1, "result": "PASS"}],
        }
        with open(State.path(tmp), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh)
        state = State.load(tmp)
        self.assertEqual((state.branch, state.fixes, state.tokens), ("feature/mul", 2, 0))
        state.save(tmp)
        with open(State.path(tmp), encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual((saved["version"], saved["tokens"]), (13, 0))
        self.assertNotIn("round", saved)


class Trailers(Case):
    """AC-5"""

    def message(self):
        return git(["log", "-1", "--format=%B"], self.repo)

    def test_the_claude_commit_names_engine_and_model(self):
        self.ready()
        lines = [ln for ln in self.message().splitlines() if ln]
        self.assertEqual(
            lines[-4:],
            [
                "Co-Authored-By: Claude <noreply@anthropic.com>",
                "Revali-Round: 1",
                "Revali-Engine: claude",
                "Revali-Model: claude-fable-5",
            ],
        )
        self.assertIn("engine: claude\n", read_file(self.rdir(), "review-1.md"))

    def test_an_engine_without_a_co_author_writes_none(self):
        with mock.patch.object(ClaudeEngine, "co_author", ""):
            self.ready()
        message = self.message()
        self.assertNotIn("Co-Authored-By", message)
        self.assertIn("Revali-Round: 1\nRevali-Engine: claude\nRevali-Model: ", message)

    def test_the_docs_say_so(self):
        self.assertIn("`Revali-Engine: <engine>`", read_file(ROOT, "docs", "side-effects.md"))
        self.assertIn("the `engine`", read_file(ROOT, "docs", "files.md"))


class BenchEffortsFromTheEngine(BenchCase):
    """AC-6"""

    def test_the_choices_are_the_engines(self):
        self.assertEqual(bench.EFFORTS, EFFORTS)
        text = read_file(ROOT, "tools", "review_bench.py")
        self.assertNotIn("from revali.engines.claude import", text)

    def test_a_level_the_case_engine_does_not_take(self):
        self.make_case("a-default")
        self.claude(claude_entry(answer(finding())))
        with mock.patch.object(ClaudeEngine, "efforts", ("low",)):
            self.assertEqual(engines.for_role(self.cfg(), "review").efforts, ("low",))
            code, out, cases, _ = self.run_bench("--effort", "high")
        self.assertNotEqual(code, 0, out)
        self.assertIn("--effort high: the claude engine of case a-default takes low", out)
        self.assertEqual(cases["a-default"]["outcome"], "not-run")
        self.assertEqual(cases["a-default"]["effort"], "high")  # round 1 F6: recorded
        self.assertEqual(self.fake_calls("claude"), [])

    def cfg(self):
        return load_project_config(self.repo, load_user_config())


class SkillListsNoTestCommitsInArchiveMode(unittest.TestCase):
    """AC-7"""

    def test_the_side_effect_list(self):
        text = " ".join(read_file(ROOT, "skill", "SKILL.md").split())
        self.assertIn('test commits (none with `[review] tests = "archive"`)', text)


if __name__ == "__main__":
    unittest.main()
