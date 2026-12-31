"""Reviewer acceptance tests for feature/engine-seam-2, round 1: effort "auto" (AC-1), the
engine asked about each planned session (AC-2) and the token budget an engine without a
price needs (AC-3). Black box through `revali preflight` and `revali run` with the fake gh,
claude and runner; the claude engine stands in for an engine without a price by patching
what it says about itself."""

import contextlib
import os
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK
from revali.engines.claude import ClaudeEngine
from tests.helpers import RepoCase, claude_entry, run_cli

ENTRIES = (["preflight"], ["run", "--dry-run"], ["run", "--foreground"])
# the engine's level, and one tier with a level of its own
TIERED = '[engines.claude]\neffort = "medium"\ntier_effort = { %s }\n'
# the Reviewer on another model than the diagnosis: the fixture's author gives both opus
TOP_FABLE = 'reviewer_top = "fable"\n'


class Case(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def user_config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def logged(self, out):
        """What a command printed, and what it wrote to the branch's log."""
        text = out
        path = os.path.join(self.rdir(), "logs", "revali.log")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                text += fh.read()
        return text

    def reviewer_argv(self):
        calls = self.fake_calls("claude")
        self.assertTrue(calls, "no claude session ran")
        return calls[0]["argv"]

    def effort_passed(self):
        argv = self.reviewer_argv()
        return argv[argv.index("--effort") + 1]

    def run_ready(self, *extra):
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"] + list(extra))
        self.assertEqual(code, EXIT_OK, out)
        return self.logged(out)

    def refused(self, argv, *expected):
        code, out = run_cli(argv)
        self.assertEqual(code, EXIT_ERROR, out)
        for text in expected:
            self.assertIn(text, out)
        return out


class EffortAuto(Case):
    """AC-1: a role at "auto" runs at its engine's level for the model"""

    def test_claude_runs_at_the_level_of_0_9_0_and_the_log_names_it(self):
        text = self.run_ready()
        self.assertEqual(self.effort_passed(), "high")
        self.assertIn("effort high", text)
        self.assertNotIn("effort auto", text)

    def test_auto_follows_the_level_the_engine_table_names(self):
        self.user_config('[engines.claude]\neffort = "medium"\n')
        text = self.run_ready()
        self.assertEqual(self.effort_passed(), "medium")
        self.assertIn("effort medium", text)
        self.assertNotIn("effort auto", text)
        self.assertNotIn("effort high", text)

    def test_a_tier_of_its_own_runs_at_its_level(self):
        # the fixture's Reviewer runs on reviewer_top, opus
        self.user_config(TIERED % 'opus = "max"')
        text = self.run_ready()
        argv = self.reviewer_argv()
        self.assertEqual(argv[argv.index("--model") + 1], "opus")
        self.assertEqual(self.effort_passed(), "max")
        self.assertIn("effort max", text)

    def test_a_tier_level_is_for_that_tier_only(self):
        self.user_config(TIERED % 'haiku = "low"')
        self.run_ready()
        self.assertEqual(self.effort_passed(), "medium")

    def test_a_level_written_for_the_role_is_used_as_written(self):
        self.user_config(
            '[review]\neffort = "low"\n[engines.claude]\neffort = "medium"\n'
            'tier_effort = { opus = "max" }\n'
        )
        text = self.run_ready()
        self.assertEqual(self.effort_passed(), "low")
        self.assertIn("effort low", text)

    def test_a_level_in_the_project_file_is_used_as_written(self):
        toml = self.read("revali.toml")
        self.assertIn("[review]\n", toml)
        self.write("revali.toml", toml.replace("[review]\n", '[review]\neffort = "xhigh"\n', 1))
        self.commit_all("the project names its effort")
        self.user_config('[engines.claude]\neffort = "medium"\n')
        self.run_ready()
        self.assertEqual(self.effort_passed(), "xhigh")


class DiagnosisEffort(Case):
    """AC-1: `[validate] effort` at "auto" follows the model the diagnosis runs on"""

    def levels(self):
        """model -> effort of the Reviewer's session and of the diagnosis after it."""
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        self.claude(
            claude_entry(), claude_entry(is_error=True, exit=1, cost=0.25, write_tests=False)
        )
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)
        calls = self.fake_calls("claude")
        self.assertGreaterEqual(len(calls), 2, out)
        found = {}
        for call in calls[:2]:
            argv = call["argv"]
            found[argv[argv.index("--model") + 1]] = argv[argv.index("--effort") + 1]
        return found, self.logged(out)

    def test_each_session_runs_at_the_level_of_its_own_tier(self):
        # the Reviewer runs on fable, the diagnosis one tier below, on opus
        self.user_config(TIERED % 'opus = "low"' + TOP_FABLE)
        found, text = self.levels()
        self.assertEqual(found, {"fable": "medium", "opus": "low"})
        self.assertIn("effort low", text)
        self.assertNotIn("effort auto", text)

    def test_a_level_written_for_the_diagnosis_is_used_as_written(self):
        self.user_config('[validate]\neffort = "max"\n' + TIERED % 'opus = "low"' + TOP_FABLE)
        found, text = self.levels()
        self.assertEqual(found, {"fable": "medium", "opus": "max"})
        self.assertIn("effort max", text)


class EffortRefused(Case):
    """AC-1: what stops preflight with exit 1"""

    def test_auto_as_the_engine_level(self):
        self.user_config('[engines.claude]\neffort = "auto"\n')
        self.refused(["preflight"], "engines.claude.effort")

    def test_auto_as_a_tier_level(self):
        self.user_config('[engines.claude]\ntier_effort = { opus = "auto" }\n')
        self.refused(["preflight"], "engines.claude.tier_effort", "opus")

    def test_a_tier_the_engine_does_not_have(self):
        self.user_config('[engines.claude]\ntier_effort = { krypton = "low" }\n')
        self.refused(["preflight"], "engines.claude.tier_effort", "krypton")

    def test_a_role_at_auto_on_an_engine_without_a_level(self):
        self.user_config('[engines.claude]\neffort = ""\n')
        for argv in ENTRIES:
            with self.subTest(argv=argv):
                out = self.refused(argv, "review.effort", "validate.effort")
                self.assertIn("auto", out)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_each_role_is_checked_on_its_own(self):
        self.user_config('[engines.claude]\neffort = ""\n[review]\neffort = "low"\n')
        out = self.refused(["preflight"], "validate.effort")
        self.assertNotIn("review.effort", out)
        self.user_config('[engines.claude]\neffort = ""\n[validate]\neffort = "low"\n')
        out = self.refused(["preflight"], "review.effort")
        self.assertNotIn("validate.effort", out)

    def test_roles_with_a_written_level_need_no_engine_level(self):
        self.user_config(
            '[engines.claude]\neffort = ""\n[review]\neffort = "low"\n'
            '[validate]\neffort = "medium"\n'
        )
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)


class PlannedSessions(Case):
    """AC-2: preflight asks the role's engine about each session it plans"""

    def asked(self, refuse=(), note=""):
        """Patch the claude engine's `session_problems`: record what it is asked, refuse the
        models in `refuse`, and give `note` for every session."""
        calls = []

        def session_problems(engine, role, model, effort, fallback, cache_ttl):
            calls.append({"role": role, "model": model, "effort": effort})
            calls[-1].update(fallback=fallback, cache_ttl=cache_ttl)
            if model in refuse:
                return ["the engine cannot run %s for the %s" % (model, role)], []
            return [], ([note] if note else [])

        return calls, mock.patch.object(ClaudeEngine, "session_problems", session_problems)

    def by_role(self, calls):
        return {c["role"]: c for c in calls}

    def test_both_sessions_with_what_they_resolve_to(self):
        calls, patch = self.asked()
        with patch:
            code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(calls), 2, calls)
        seen = self.by_role(calls)
        # the fixture's author is on no ladder: the Reviewer runs on reviewer_top with no
        # fallback, the diagnosis one tier below the top with the tiers under it as its own
        self.assertEqual(sorted(seen), ["diagnoser", "reviewer"])
        reviewer, diagnoser = seen["reviewer"], seen["diagnoser"]
        self.assertEqual(
            (reviewer["model"], reviewer["effort"], reviewer["fallback"]), ("opus", "high", "")
        )
        self.assertEqual(
            (diagnoser["model"], diagnoser["effort"], diagnoser["fallback"]),
            ("opus", "high", "sonnet,haiku"),
        )
        self.assertEqual({c["cache_ttl"] for c in calls}, {"5m"})

    def test_what_the_configuration_names_is_what_the_engine_is_asked(self):
        self.user_config(
            '[review]\neffort = "low"\nfallback_model = "haiku"\n'
            '[validate]\nmodel = "sonnet"\n'
            '[engines.claude]\ntier_effort = { sonnet = "medium" }\n'
        )
        calls, patch = self.asked()
        with patch:
            code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        seen = self.by_role(calls)
        reviewer, diagnoser = seen["reviewer"], seen["diagnoser"]
        self.assertEqual(
            (reviewer["model"], reviewer["effort"], reviewer["fallback"]),
            ("opus", "low", "haiku"),
        )
        self.assertEqual(diagnoser["model"], "sonnet")
        self.assertEqual(diagnoser["effort"], "medium")  # resolved, never "auto"
        self.assertNotIn("auto", [c["effort"] for c in calls])

    def test_a_problem_stops_every_entry_before_a_session(self):
        self.user_config("[engines.claude]\n" + TOP_FABLE)
        for refuse in ("fable", "opus"):  # the Reviewer's model, then the diagnosis'
            for argv in ENTRIES:
                calls, patch = self.asked(refuse=(refuse,))
                with self.subTest(refuse=refuse, argv=argv), patch:
                    self.refused(argv, "the engine cannot run %s" % refuse)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_a_note_is_logged_and_does_not_stop(self):
        calls, patch = self.asked(note="this session will run without its cache")
        with patch:
            code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("this session will run without its cache", self.logged(out))

    def test_reviewer_model_is_the_model_asked_about(self):
        calls, patch = self.asked(refuse=("sonnet",))
        with patch:
            code, out = run_cli(["run", "--foreground", "--reviewer-model", "sonnet"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("the engine cannot run sonnet", out)
        self.assertEqual([c["model"] for c in calls if c["role"] == "reviewer"], ["sonnet"])
        self.assertEqual(self.fake_calls("claude"), [])  # refused before the run started

    def test_without_the_option_the_same_engine_lets_the_run_through(self):
        calls, patch = self.asked(refuse=("sonnet",))
        self.claude(claude_entry())
        with patch:
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(self.fake_calls("claude")), 1)


@contextlib.contextmanager
def unpriced():
    """The claude engine as one that reports tokens and no price and holds a token budget."""
    with (
        mock.patch.object(ClaudeEngine, "priced", False),
        mock.patch.object(ClaudeEngine, "token_budget", True),
    ):
        yield


class TokenBudgetRequired(Case):
    """AC-3: an engine without a price needs a token budget for each role on it"""

    def test_no_budget_stops_every_entry_and_names_both_keys(self):
        with unpriced():
            for argv in ENTRIES:
                with self.subTest(argv=argv):
                    self.refused(argv, "review.budget_tokens", "validate.budget_tokens")
        self.assertEqual(self.fake_calls("claude"), [])

    def test_the_role_without_a_budget_is_the_one_named(self):
        for has, lacks in (("review", "validate"), ("validate", "review")):
            self.user_config("[%s]\nbudget_tokens = 9000\n" % has)
            with unpriced():
                for argv in ENTRIES:
                    with self.subTest(lacks=lacks, argv=argv):
                        out = self.refused(argv, "%s.budget_tokens" % lacks)
                        self.assertNotIn("%s.budget_tokens" % has, out)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_a_budget_for_both_roles_passes(self):
        self.user_config("[review]\nbudget_tokens = 9000\n[validate]\nbudget_tokens = 500\n")
        with unpriced():
            code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)

    def test_a_priced_engine_needs_none(self):
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("budget_tokens", out)
