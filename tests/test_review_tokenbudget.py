"""Acceptance tests for feature/engine-groundwork, AC-2: `[review] budget_tokens` and
`[validate] budget_tokens`.

Black box through `revali preflight`, `run --dry-run` and `run --foreground` with the fake gh,
claude and runner. The keys are set in the user's `config.toml` where a test tries several
values (nothing to commit between them) and in the project's committed revali.toml where one
value is enough. The claude engine cannot hold a session to a token budget, so for the path
that needs an engine that can, its `token_budget` attribute is switched on and the requests it
is handed are recorded.
"""

import os
import unittest
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK
from revali.config import load_project_config, load_user_config
from revali.engines.claude import ClaudeEngine
from tests.helpers import RepoCase, claude_entry, run_cli

ORIGINAL_RUN = ClaudeEngine.run
ENTRIES = (["preflight"], ["run", "--dry-run"], ["run", "--foreground"])
ROLES = ("review", "validate")


def diagnosis():
    return {
        "summary": "mul returns a + b instead of a * b, so the product test fails.",
        "cause": "code",
        "failures": [
            {
                "test": "tests/test_review_mul.py::MulTests::test_product",
                "cause": "code",
                "note": "expected 12, got 7",
            }
        ],
        "introduced_by": "branch",
        "recommendation": "return a * b",
    }


class Case(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def user_budget(self, **values):
        """`budget_tokens = <literal>` under each role named, in the user's config.toml."""
        text = "".join("[%s]\nbudget_tokens = %s\n\n" % item for item in values.items())
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def project_budget(self, **values):
        """The same in the project's revali.toml, committed. Once per test, before any run."""
        text = self.read("revali.toml")
        self.assertNotIn("budget_tokens", text)
        for role, literal in values.items():
            head = "[%s]\n" % role
            self.assertIn(head, text)
            text = text.replace(head, head + "budget_tokens = %s\n" % literal, 1)
        self.write("revali.toml", text)
        self.commit_all("set the token budget")

    def told(self, out):
        """The lines of `out` about the key, as one string."""
        lines = [ln for ln in out.splitlines() if "budget_tokens" in ln]
        self.assertTrue(lines, out)
        self.assertNotIn("unknown key", out)  # refused for its value, not as an unknown key
        self.assertNotIn("Traceback", out)
        return " ".join(lines)

    def recorded(self):
        """A stand-in for the engine's run that notes the token budget of each request."""
        seen = {}

        def run(engine, request, log=None):
            seen[request.role] = request.budget_tokens
            return ORIGINAL_RUN(engine, request, log)

        return seen, run

    def failing_validation(self):
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        self.claude(claude_entry(), claude_entry(diagnosis(), write_tests=False))


class TheDefault(Case):
    def test_no_token_budget(self):
        cfg = load_project_config(self.repo, load_user_config())
        self.assertEqual(cfg.review.budget_tokens, 0)
        self.assertEqual(cfg.validate.budget_tokens, 0)

    def test_the_claude_engine_holds_none(self):
        self.assertIs(ClaudeEngine.token_budget, False)

    def test_an_explicit_zero_is_no_budget(self):
        self.project_budget(review="0", validate="0")
        seen, run = self.recorded()
        self.claude(claude_entry())
        with mock.patch.object(ClaudeEngine, "run", run):
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(seen, {"reviewer": 0})


class AValueThatIsNotACount(Case):
    def test_negative_and_non_integer_values_are_configuration_errors(self):
        for role in ROLES:
            for literal in ("-1", "-5000", "2.5", '"5000"', "true"):
                with self.subTest(role=role, value=literal):
                    self.user_budget(**{role: literal})
                    code, out = run_cli(["preflight"])
                    self.assertEqual(code, EXIT_ERROR, out)
                    self.assertIn(role, self.told(out))
        self.assertEqual(self.fake_calls("claude"), [])

    def test_a_negative_value_stops_the_run_too(self):
        self.user_budget(validate="-1")
        for argv in (["run", "--dry-run"], ["run", "--foreground"]):
            with self.subTest(argv=argv):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_ERROR, out)
                self.assertIn("validate", self.told(out))
        self.assertEqual(self.fake_calls("claude"), [])

    def test_a_negative_value_in_the_project_file(self):
        self.project_budget(review="-1")
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("review", self.told(out))


class ABudgetTheEngineCannotHold(Case):
    def test_every_entry_stops_and_names_the_role_and_the_engine(self):
        for role, other in (ROLES, ROLES[::-1]):
            self.user_budget(**{role: "5000"})
            for argv in ENTRIES:
                with self.subTest(role=role, argv=argv):
                    code, out = run_cli(argv)
                    self.assertEqual(code, EXIT_ERROR, out)
                    told = self.told(out)
                    self.assertIn(role, told)
                    self.assertIn("claude", told)
                    self.assertNotIn("%s.budget_tokens" % other, told)
        self.assertEqual(self.fake_calls("claude"), [])
        self.assertFalse(os.path.exists(os.path.join(self.rdir(), "review-1.md")))

    def test_both_roles_are_named_when_both_set_one(self):
        self.user_budget(review="5000", validate="700")
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        told = self.told(out)
        for role in ROLES:
            self.assertIn(role, told)
        self.assertIn("claude", told)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_the_project_file_is_checked_the_same_way(self):
        self.project_budget(validate="700")
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        told = self.told(out)
        self.assertIn("validate", told)
        self.assertIn("claude", told)
        self.assertEqual(self.fake_calls("claude"), [])


class AnEngineThatHoldsOne(Case):
    def run_holding(self):
        seen, run = self.recorded()
        with mock.patch.object(ClaudeEngine, "token_budget", True):
            with mock.patch.object(ClaudeEngine, "run", run):
                code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)  # the validation failed and was diagnosed
        return seen

    def test_each_role_s_budget_reaches_its_session(self):
        self.project_budget(review="5000", validate="700")
        self.failing_validation()
        self.assertEqual(self.run_holding(), {"reviewer": 5000, "diagnoser": 700})

    def test_one_role_s_budget_is_not_the_other_s(self):
        self.user_budget(review="5000")
        self.failing_validation()
        self.assertEqual(self.run_holding(), {"reviewer": 5000, "diagnoser": 0})


if __name__ == "__main__":
    unittest.main()
