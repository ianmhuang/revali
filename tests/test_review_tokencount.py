"""Acceptance tests for feature/engine-groundwork, AC-3 and AC-4: the tokens of a session its
engine cannot price are counted per round, per validation and for the branch, and shown; a
branch whose sessions are all priced reads as it did in 0.9.0.

Black box through `revali run --foreground`, `status`, `merge` and `stats` with the fake gh,
claude and runner. No engine in the tree reports tokens yet, so the claude engine stands in for
one: its `run` is wrapped and the result (or the error) it hands back carries a token count,
per role. Numbers are matched with or without a thousands separator: the AC fixes the label,
not the grouping.
"""

import glob
import json
import os
import re
import unittest
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK, STATE_VERSION
from revali.engines.base import EngineResult
from revali.engines.claude import ClaudeEngine
from revali.preflight import Stop
from revali.state import State, read_history
from tests.helpers import RepoCase, approve_response, claude_entry, run_cli

ORIGINAL_RUN = ClaudeEngine.run
LABEL = "tokens without a price"


def labelled(count):
    """The label followed by `count`, grouped by thousands or not."""
    digits = "{:,}".format(count).replace(",", ",?")
    return re.compile(r"%s\D{0,4}%s(?![\d,])" % (re.escape(LABEL), digits))


def reporting(by_role, failing=()):
    """The claude engine's run as an engine without a price would report it: the session of
    each role in `by_role` used that many tokens; a role in `failing` fails after using them."""

    def run(self, request, log=None):
        tokens = by_role.get(request.role, 0)
        if request.role in failing:
            raise Stop(EXIT_ERROR, "the %s session failed" % request.role, tokens=tokens)
        result = ORIGINAL_RUN(self, request, log)
        result.tokens = tokens
        return result

    return run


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

    def run_with(self, run, expect=EXIT_OK):
        with mock.patch.object(ClaudeEngine, "run", run):
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, expect, out)
        self.assertNotIn("Traceback", out)
        return out

    def state(self):
        state = State.load(self.rdir())
        self.assertIsNotNone(state)
        return state

    def history(self):
        rows = read_history(os.path.join(self.home, "history.jsonl"))
        self.assertTrue(rows, "no history row")
        return rows

    def comments(self):
        paths = sorted(glob.glob(os.path.join(self.rdir(), "logs", "comment-*.md")))
        self.assertTrue(paths, "no PR comment was written")
        text = []
        for path in paths:
            with open(path, encoding="utf-8", newline="") as fh:
                text.append(fh.read())
        return "\n".join(text)

    def review_md(self, n=1):
        with open(os.path.join(self.rdir(), "review-%d.md" % n), encoding="utf-8") as fh:
            return fh.read()


class TheSeamCarriesTokens(unittest.TestCase):
    """AC-3: the engine result and the error of a failed session"""

    def test_a_stop_carries_tokens_and_none_by_default(self):
        self.assertEqual(Stop(EXIT_ERROR, "failed").tokens, 0)
        self.assertEqual(Stop(EXIT_ERROR, "failed", tokens=42).tokens, 42)

    def test_an_engine_result_carries_tokens_and_none_by_default(self):
        fields = EngineResult.__dataclass_fields__
        self.assertIn("tokens", fields)
        self.assertEqual(fields["tokens"].default, 0)


class ReviewAndDiagnosisTokens(Case):
    """AC-3, AC-4: both roles' sessions count, each in its own record"""

    def failing_validation(self, run):
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        self.claude(claude_entry(), claude_entry(diagnosis(), write_tests=False))
        return self.run_with(run, expect=EXIT_ACTION)

    def test_the_round_and_the_validation_each_record_their_own(self):
        out = self.failing_validation(reporting({"reviewer": 1000, "diagnoser": 250}))
        state = self.state()
        self.assertEqual(state.tokens, 1250)
        self.assertEqual([r["tokens"] for r in state.rounds], [1000])
        self.assertEqual(len(state.validations), 1, state.validations)
        validation = state.validations[0]
        self.assertEqual(validation["tokens"], 250)
        self.assertEqual([p["tokens"] for p in validation["platforms"]], [250])
        # the run's log, printed in the foreground: a `run:` line with the branch's count
        logged = [ln for ln in out.splitlines() if "run:" in ln and labelled(1250).search(ln)]
        self.assertTrue(logged, out)
        code, status = run_cli(["status"])
        self.assertEqual(code, EXIT_OK, status)
        self.assertRegex(status, labelled(1250))
        self.assertEqual(self.history()[-1]["tokens"], 1250)

    def test_a_failed_diagnosis_still_counts_what_it_used(self):
        self.failing_validation(reporting({"diagnoser": 40}, failing=("diagnoser",)))
        state = self.state()
        self.assertEqual([r["tokens"] for r in state.rounds], [0])
        self.assertEqual(state.validations[0]["tokens"], 40)
        self.assertEqual(state.tokens, 40)
        code, status = run_cli(["status"])
        self.assertRegex(status, labelled(40))
        self.assertEqual(self.history()[-1]["tokens"], 40)

    def test_a_failed_reviewer_session_counts_without_a_round(self):
        self.claude(claude_entry())
        self.run_with(reporting({"reviewer": 77}, failing=("reviewer",)), expect=EXIT_ERROR)
        state = self.state()
        self.assertEqual(state.rounds, [])
        self.assertEqual(state.tokens, 77)
        self.assertEqual(self.history()[-1]["tokens"], 77)


class EveryAttemptOfARound(Case):
    """AC-3: a round's entry is what its sessions used, the one sent back included"""

    def test_two_attempts_add_up(self):
        thin = approve_response(
            tests=[
                {
                    "path": "tests/test_review_mul.py",
                    "purpose": "product",
                    "covers": ["AC-1"],
                    "expected": "mul(3,4)=12 per AC-1",
                }
            ]
        )
        self.claude(claude_entry(thin), claude_entry())  # AC-2 uncovered: sent back once
        self.run_with(reporting({"reviewer": 300}))
        self.assertEqual(len(self.fake_calls("claude")), 2)
        state = self.state()
        self.assertEqual(len(state.rounds), 1)
        self.assertEqual(state.rounds[0]["tokens"], 600)
        self.assertEqual(state.tokens, 600)


class ShownWhereTheCostIs(Case):
    """AC-4: above 0, every summary names the count under the label"""

    def test_ready_merge_stats_and_the_history_rows(self):
        self.claude(claude_entry())
        out = self.run_with(reporting({"reviewer": 23456}))
        ready = out[out.index("READY TO MERGE") :]
        self.assertRegex(ready, labelled(23456))
        self.assertEqual(self.history()[-1]["tokens"], 23456)
        # the PR's round comment, review-1.md itself on a private repository: under the label
        self.assertRegex(self.comments(), labelled(23456))
        self.assertRegex(self.review_md(), labelled(23456))
        code, stats = run_cli(["stats"])
        self.assertEqual(code, EXIT_OK, stats)
        table = [ln for ln in stats.splitlines() if ln.startswith("|")]
        self.assertIn(LABEL, table[0])
        self.assertRegex(table[-1], r"\b23,?456\b")
        self.assertEqual(table[0].count("|"), table[-1].count("|"))
        code, merged = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, merged)
        self.assertRegex(merged[merged.index("MERGED") :], labelled(23456))
        rows = [r for r in self.history() if r.get("stage") == "merged"]
        self.assertTrue(rows, self.history())
        self.assertEqual(rows[-1]["tokens"], 23456)

    def test_the_round_comment_of_a_public_repository(self):
        self.scenario({"visibility": "PUBLIC"})
        self.claude(claude_entry())
        self.run_with(reporting({"reviewer": 23456}))
        self.assertRegex(self.comments(), labelled(23456))


class PricedSessionsOnly(Case):
    """AC-3, AC-4: the claude engine reports 0, and at 0 everything reads as in 0.9.0"""

    def test_nothing_mentions_tokens(self):
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        state = self.state()
        self.assertEqual(state.tokens, 0)
        self.assertEqual([r["tokens"] for r in state.rounds], [0])
        self.assertEqual([v["tokens"] for v in state.validations], [0])
        # the lines of 0.9.0, with nothing between them
        self.assertIn(
            "\n  cost: $0.50, models: claude-fable-5\n  cost per round: r1 $0.50\n"
            "  merge with: revali merge; the PR is no longer a draft",
            out,
        )
        code, status = run_cli(["status"])
        self.assertIn("round: 1, fixes: 0, cost: $0.50\n", status)
        for text in (out, status, self.comments()):
            self.assertNotIn(LABEL, text)
        self.assertNotRegex(self.review_md(), r"(?m)^tokens:")
        self.assertNotIn("tokens", self.history()[-1])
        code, stats = run_cli(["stats"])
        self.assertNotIn("tokens", stats)
        header = [ln for ln in stats.splitlines() if ln.startswith("| repo")]
        self.assertEqual(len(header), 1, stats)
        self.assertTrue(header[0].endswith("| mean rounds | cost |"), header[0])
        code, merged = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, merged)
        self.assertNotIn("tokens", merged)
        self.assertNotIn("tokens", self.history()[-1])


class AStateWrittenBy090(Case):
    """AC-3: version 12, with `round` and without any token count"""

    def test_it_loads_and_the_next_save_drops_round(self):
        old = {
            "version": 12,
            "branch": "feature/mul",
            "base": "main",
            "stage": "needs_action",
            "round": 2,
            "fixes": 1,
            "cost_usd": 1.5,
            "api_key_sessions": 0,
            "api_key_cost_usd": 0.0,
            "last_verdict": "CHANGES_REQUESTED",
            "rounds": [{"round": 1, "verdict": "CHANGES_REQUESTED", "cost_usd": 1.5}],
            "validations": [],
        }
        path = State.path(self.rdir())
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(old, fh)
        code, status = run_cli(["status"])
        self.assertEqual(code, EXIT_OK, status)
        self.assertIn("round: 1, fixes: 1, cost: $1.50", status)
        self.assertNotIn("tokens", status)
        state = self.state()
        self.assertEqual((state.tokens, state.fixes, state.cost_usd), (0, 1, 1.5))
        self.assertFalse(hasattr(state, "round"))
        state.save(self.rdir())
        with open(path, encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(STATE_VERSION, 13)
        self.assertEqual((saved["version"], saved["tokens"]), (13, 0))
        self.assertNotIn("round", saved)


if __name__ == "__main__":
    unittest.main()
