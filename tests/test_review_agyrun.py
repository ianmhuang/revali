"""Review tests for feature/agy-engine-3: a whole `revali run` whose Reviewer and diagnosis
both run on agy (the stub), for a change a Claude model wrote.

AC-1: `auto` gives the Reviewer `gemini-4-neon` at high and the diagnosis
`gemini-4-carbon` at medium (the ladder of feature/agy-ladder-docs), passed as `--model`
and `--effort`. AC-7: a role on agy without a
token budget stops `preflight`, `run --dry-run` and `run` before any session. AC-10: the
Reviewer's test commit carries the engine and the model and no `Co-Authored-By` line.
"""

import glob
import json
import os
import unittest

from revali import EXIT_ACTION, EXIT_ERROR
from revali.state import State
from tests.helpers import TEST_REVIEW_MUL, approve_response, git, run_cli
from tests.test_review_agysession import AgyCase, content, flag, rules

DIAGNOSIS = {
    "summary": "mul returns a + b instead of a * b.",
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


class RunCase(AgyCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def user_config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def a_claude_author(self):
        with open(self.change_md(), encoding="utf-8", newline="") as fh:
            text = fh.read()
        changed = text.replace("author_model: fixture", "author_model: claude-opus-5-5")
        self.assertNotEqual(changed, text)
        with open(self.change_md(), "w", encoding="utf-8", newline="") as fh:
            fh.write(changed)
        if git(["status", "--porcelain"], self.repo).strip():
            self.commit_all("the author is a Claude model")


class ReviewAndDiagnosisOnAgy(RunCase):
    """AC-1, AC-10"""

    def test_a_failing_validation_reviewed_and_diagnosed_by_agy(self):
        self.a_claude_author()
        self.user_config(
            '[review]\nengine = "agy"\nbudget_tokens = 500000\n'
            '[validate]\nengine = "agy"\nbudget_tokens = 200000\n'
        )
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        self.play(
            {
                "structured_output": approve_response(),
                "step_tokens": [1000, 2345],
                "model": "gemini-4-neon-high",
                "calls": [
                    {
                        "tool": "write_file",
                        "args": {"Path": "tests/test_review_mul.py"},
                        "content": TEST_REVIEW_MUL,
                    }
                ],
            },
            {
                "structured_output": DIAGNOSIS,
                "step_tokens": [500],
                "model": "gemini-4-carbon-medium",
            },
        )
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertEqual(self.fake_calls("claude"), [], "no claude session ran")
        calls = self.sessions()
        self.assertEqual(len(calls), 2, out)
        reviewer, diagnoser = calls
        # AC-1: the models and levels `auto` resolves to for a Claude author
        self.assertEqual(flag(reviewer, "--model"), "gemini-4-neon")
        self.assertEqual(flag(reviewer, "--effort"), "high")
        self.assertEqual(flag(diagnoser, "--model"), "gemini-4-carbon")
        self.assertEqual(flag(diagnoser, "--effort"), "medium")
        # the Reviewer wrote its test through the hook; the diagnosis is read-only
        self.assertEqual([d["decision"] for d in reviewer["decisions"]], ["allow"])
        self.assertIn("write_file(*)", rules(diagnoser, "deny"))
        self.assertIn("command(*)", rules(diagnoser, "deny"))
        self.assertRegex(content(diagnoser), r"(?i)no shell command may run")
        # round 1 F1: the policy above the Reviewer's prompt names the tool it wrote with
        self.assertIn("write_file", content(reviewer).split("\n\n", 1)[0])
        for call in calls:
            self.assertTrue(call["home"])
            self.assertFalse(os.path.exists(call["home"]), "the session home is removed")
        # AC-10: the trailers of the Reviewer's test commit
        message = git(["log", "-1", "--format=%B", "--", "tests"], self.repo)
        self.assertIn("Revali-Engine: agy", message)
        self.assertIn("Revali-Model: gemini-4-neon-high", message)
        self.assertNotIn("Co-Authored-By", message)
        # both sessions are counted in tokens, and the diagnosis is the one agy gave
        self.assertEqual(State.load(self.rdir()).tokens, 3345 + 500)
        paths = glob.glob(os.path.join(self.rdir(), "diagnose-*.json"))
        self.assertEqual(len(paths), 1, paths)
        with open(paths[0], encoding="utf-8") as fh:
            diagnosis = json.load(fh)
        self.assertEqual(diagnosis["data"]["summary"], DIAGNOSIS["summary"])
        self.assertEqual(diagnosis["meta"]["model_requested"], "gemini-4-carbon")
        self.assertEqual(diagnosis["meta"]["model_actual"], "gemini-4-carbon-medium")


class NoTokenBudget(RunCase):
    """AC-7"""

    def test_a_diagnosis_on_agy_without_a_token_budget_stops_every_entry(self):
        self.user_config('[validate]\nengine = "agy"\n')
        for argv in (["preflight"], ["run", "--dry-run"], ["run", "--foreground"]):
            with self.subTest(argv=argv):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_ERROR, out)
                self.assertIn("validate.budget_tokens is 0", out)
                self.assertIn("agy", out)
        self.assertEqual(self.sessions(), [])
        self.assertEqual(self.fake_calls("claude"), [])


if __name__ == "__main__":
    unittest.main()
