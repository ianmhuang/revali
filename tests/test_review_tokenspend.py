"""Reviewer acceptance tests for feature/engine-seam-2: tokens shown where a round or a
session has no price (AC-5), and the two tools that spend money on an engine that reports
tokens (AC-6). The claude engine stands in for such an engine by patching what it reports.
Round 2 adds the cases round 1 found in the tools."""

import contextlib
import io
import json
import os
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK
from revali.engines.claude import ClaudeEngine
from revali.pr import pr_body
from revali.preflight import locate
from revali.state import State, cost_per_round
from tests.helpers import RepoCase, claude_entry, run_cli
from tests.test_bench_tool import BenchCase, answer, bench, finding
from tests.test_doc_audit import AuditCase
from tests.test_parallel_baseline import DISCARDED_NOTE, ParallelCase

ORIGINAL_RUN = ClaudeEngine.run
CAP = 4000  # the token budget of one session in the bench tests


def reporting(tokens):
    """The claude engine's run, reporting `tokens` and no price."""

    def run(self, request, log=None):
        result = ORIGINAL_RUN(self, request, log)
        result.cost, result.tokens = 0.0, tokens
        return result

    return run


@contextlib.contextmanager
def unpriced(tokens=0):
    """The claude engine as one that reports tokens, no price, and holds a token budget."""
    with (
        mock.patch.object(ClaudeEngine, "priced", False),
        mock.patch.object(ClaudeEngine, "token_budget", True),
        mock.patch.object(ClaudeEngine, "run", reporting(tokens)),
    ):
        yield


def per_round_line(out):
    lines = [ln.strip() for ln in out.splitlines() if ln.strip().startswith("cost per round")]
    assert lines, out
    return lines[-1]


def table_row(body, round_no):
    rows = [ln for ln in body.splitlines() if ln.startswith("| %d |" % round_no)]
    assert len(rows) == 1, body
    return rows[0]


class RunSummaries(RepoCase):
    """AC-5: `cost per round` and the rounds table of the PR body"""

    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def test_a_round_without_a_price_shows_its_tokens(self):
        self.claude(claude_entry(cost=0.0))
        with mock.patch.object(ClaudeEngine, "run", reporting(3456)):
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        line = per_round_line(out)
        self.assertIn("r1 3,456 tokens", line)
        self.assertNotIn("$0.00", line)
        row = table_row(pr_body(locate(self.repo), State.load(self.rdir())), 1)
        self.assertIn("3,456 tokens", row)
        self.assertNotIn("$0.00", row)

    def test_a_priced_run_reads_as_before(self):
        self.claude(claude_entry(cost=0.42))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        line = per_round_line(out)
        self.assertEqual(line, "cost per round: r1 $0.42")
        row = table_row(pr_body(locate(self.repo), State.load(self.rdir())), 1)
        self.assertTrue(row.endswith("| $0.42 |"), row)

    def test_rounds_of_both_kinds_each_show_their_own(self):
        state = State(
            rounds=[
                {"round": 1, "verdict": "CHANGES_REQUESTED", "model": "m", "tokens": 1200},
                {"round": 2, "verdict": "APPROVE", "model": "m", "cost_usd": 0.75},
            ],
            validations=[{"round": 2, "cost_usd": 0.0, "tokens": 900}],
            cost_usd=0.75,
            tokens=2100,
        )
        line = cost_per_round(state)
        self.assertIn("r1 1,200 tokens", line)
        self.assertIn("r2 $0.75", line)
        self.assertIn("diagnosis 900 tokens", line)
        self.assertNotIn("$0.00", line)
        self.assertNotIn("other", line)
        body = pr_body(locate(self.repo), state)
        self.assertIn("1,200 tokens", table_row(body, 1))
        self.assertNotIn("$", table_row(body, 1))
        self.assertTrue(table_row(body, 2).endswith("| $0.75 |"), body)

    def test_a_session_outside_the_rounds_shows_its_tokens(self):
        state = State(rounds=[{"round": 1, "cost_usd": 0.0, "tokens": 5000}], tokens=7500)
        line = cost_per_round(state)
        self.assertIn("r1 5,000 tokens", line)
        self.assertIn("other 2,500 tokens", line)
        self.assertNotIn("$0.00", line)

    def test_no_tokens_reads_exactly_as_before(self):
        state = State(
            rounds=[{"cost_usd": 1.5}, {"cost_usd": 0.0}],
            validations=[{"cost_usd": 0.3}],
            cost_usd=2.05,
        )
        self.assertEqual(
            cost_per_round(state),
            "cost per round: r1 $1.50, r2 $0.00; diagnosis $0.30; other $0.25",
        )


class DiscardedAnswer(ParallelCase):
    """AC-5: the note when the failed baseline discards the reviewer's answer"""

    def notes(self, out):
        lines = [ln for ln in out.splitlines() if DISCARDED_NOTE in ln]
        self.assertTrue(lines, out)
        return lines

    def failing_baseline(self):
        self.runner(baseline_exit=1, hold=True, extra={"delay_after_block_s": {"baseline": 1.0}})

    def test_a_session_without_a_price_names_its_tokens(self):
        self.failing_baseline()
        self.claude(self.reviewer(cost=0.0))
        with mock.patch.object(ClaudeEngine, "run", reporting(98765)):
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        notes = self.notes(out)
        self.assertTrue([n for n in notes if "98,765 tokens" in n], out)
        for note in notes:
            self.assertNotIn("$0.00", note)

    def test_a_priced_session_names_its_cost(self):
        self.failing_baseline()
        self.claude(self.reviewer(cost=0.42))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        priced = [n for n in self.notes(out) if "$0.42" in n]
        self.assertTrue(priced, out)
        for note in priced:
            self.assertNotIn("tokens", note)


class BenchTokens(BenchCase):
    """AC-6: review_bench holds cases on an engine without a price to --budget-tokens"""

    def setUp(self):
        super().setUp()
        self.user_config(
            "[review]\nbudget_tokens = %d\n[validate]\nbudget_tokens = %d\n" % (CAP, CAP)
        )

    def user_config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def bench(self, *argv, tokens=2500, token_engine=True, resume=False):
        where = ["--resume", self.out] if resume else ["--cases", self.cases, "--out", self.out]
        out = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(out))
            if token_engine:
                stack.enter_context(unpriced(tokens))
            try:
                code = bench.main(where + list(argv))
            except SystemExit as exc:
                code = exc.code
        results = {}
        path = os.path.join(self.out, "results.json")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                results = json.load(fh)
        return code, out.getvalue(), {c["case"]: c for c in results.get("cases", [])}

    def two_cases(self):
        self.make_case("a-one")
        self.make_case("b-two")
        self.claude(claude_entry(answer(finding()), cost=0.0))

    def test_cases_inside_the_budget_run_and_are_counted_in_tokens(self):
        self.two_cases()
        code, out, cases = self.bench("--budget-tokens", "8000")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.fake_calls("claude")), 2)
        for name in ("a-one", "b-two"):
            self.assertEqual(cases[name]["outcome"], "caught-strict", out)
            self.assertEqual((cases[name]["tokens"], cases[name]["charged_tokens"]), (2500, 2500))
            self.assertEqual(cases[name]["effort"], "high")  # AC-1: the resolved level
        self.assertIn("5,000", out)  # the summary counts both sessions' tokens

    def test_a_session_whose_cap_would_pass_the_budget_is_not_run(self):
        self.two_cases()
        # 2,500 spent + the next session's cap 4,000 > 6,000
        code, out, cases = self.bench("--budget-tokens", "6000")
        self.assertEqual(code, 1, out)
        self.assertEqual(cases["a-one"]["outcome"], "caught-strict", out)
        self.assertEqual(cases["b-two"]["outcome"], "not-run", out)
        self.assertIn("6,000", cases["b-two"]["message"])
        self.assertEqual(len(self.fake_calls("claude")), 1)

    def test_the_first_session_needs_room_for_its_cap_too(self):
        self.two_cases()
        code, out, cases = self.bench("--budget-tokens", "3999")
        self.assertEqual(code, 1, out)
        self.assertEqual([c["outcome"] for c in cases.values()], ["not-run", "not-run"], out)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_a_failed_session_without_a_count_is_charged_its_cap(self):
        self.make_case("a-one")
        self.make_case("b-two")
        self.claude(claude_entry(answer(finding()), exit=1, is_error=True, cost=0.0))
        # the cap of the failed session counts: 4,000 + 4,000 > 7,000
        code, out, cases = self.bench("--budget-tokens", "7000", tokens=0)
        self.assertEqual(code, 1, out)
        self.assertEqual(cases["a-one"]["outcome"], "error", out)
        self.assertEqual((cases["a-one"]["tokens"], cases["a-one"]["charged_tokens"]), (0, CAP))
        self.assertEqual(cases["b-two"]["outcome"], "not-run", out)
        self.assertEqual(len(self.fake_calls("claude")), 1)

    def test_a_failure_after_the_session_started_is_charged_its_cap(self):  # round 1 F3
        self.two_cases()
        # the session's raw answer cannot be kept: a directory stands where its copy goes
        os.makedirs(os.path.join(self.out, "a-one", "review.raw.json"))
        code, out, cases = self.bench("--budget-tokens", "7000")
        self.assertEqual(code, 1, out)
        self.assertEqual(cases["a-one"]["outcome"], "error", out)
        self.assertEqual(cases["a-one"]["charged_tokens"], CAP)
        # what it may have spent counts: 4,000 + the next session's cap 4,000 > 7,000
        self.assertEqual(cases["b-two"]["outcome"], "not-run", out)
        self.assertEqual(len(self.fake_calls("claude")), 1)

    def test_dollars_nearly_spent_do_not_hold_a_token_case(self):  # round 1 F4
        self.two_cases()
        code, out, cases = self.bench(
            "--budget-usd", "0.01", "--session-budget-usd", "5", "--budget-tokens", "8000"
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(
            [cases[n]["outcome"] for n in ("a-one", "b-two")], ["caught-strict"] * 2, out
        )
        self.assertEqual(len(self.fake_calls("claude")), 2)

    def test_a_resume_counts_the_tokens_of_the_earlier_invocation(self):
        self.two_cases()
        code, out, cases = self.bench("--budget-tokens", "6000")
        self.assertEqual(cases["b-two"]["outcome"], "not-run", out)
        code, out, cases = self.bench("--budget-tokens", "6400", resume=True)
        self.assertEqual(code, 1, out)  # 2,500 of the first invocation + 4,000 > 6,400
        self.assertEqual(cases["b-two"]["outcome"], "not-run", out)
        self.assertEqual(len(self.fake_calls("claude")), 1)
        code, out, cases = self.bench("--budget-tokens", "6500", resume=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(cases["b-two"]["outcome"], "caught-strict", out)
        self.assertEqual(cases["a-one"]["tokens"], 2500)
        self.assertEqual(len(self.fake_calls("claude")), 2)

    def test_a_token_case_without_a_token_budget_stops_before_its_session(self):
        self.two_cases()
        code, out, cases = self.bench("--budget-usd", "10")
        self.assertEqual(code, 1, out)
        self.assertIn("--budget-tokens", out)
        self.assertEqual(cases["a-one"]["outcome"], "not-run", out)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_the_token_budget_must_be_above_zero(self):
        self.two_cases()
        for value in ("0", "-5"):
            with self.subTest(value=value):
                code, out, _ = self.bench("--budget-tokens", value)
                self.assertEqual(code, 2, out)
                self.assertIn("--budget-tokens", out)
                self.assertNotIn("unrecognized", out)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_a_priced_case_is_still_held_to_dollars(self):
        self.user_config("")
        self.make_case("a-usd")
        self.claude(claude_entry(answer(finding())))
        code, out, cases = self.bench("--budget-tokens", "100000", token_engine=False)
        self.assertEqual(code, 1, out)
        self.assertIn("--budget-usd", out)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_a_priced_run_counts_no_tokens(self):
        self.user_config("")
        self.make_case("a-usd")
        self.claude(claude_entry(answer(finding())))
        code, out, cases = self.bench("--budget-usd", "10", token_engine=False)
        self.assertEqual(code, 0, out)
        self.assertEqual(cases["a-usd"]["cost"], 0.5)
        summary = [ln for ln in out.splitlines() if ln.startswith("caught:")]
        self.assertEqual(len(summary), 1, out)
        self.assertIn("cost $0.50", summary[0])
        self.assertNotIn("tokens", summary[0])


class DocAudit(AuditCase):
    """AC-6: doc_audit has a dollar budget only"""

    def user_config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def token_budgets(self):
        self.user_config("[review]\nbudget_tokens = 1000\n[validate]\nbudget_tokens = 1000\n")

    def test_an_engine_without_a_price_stops_before_the_first_session(self):
        self.token_budgets()
        with unpriced():
            code, out = self.run_audit("--budget-usd", "5")
        self.assertEqual(code, 1, out)
        self.assertIn("tokens", out)
        self.assertIn("claude", out)  # the engine it cannot audit with
        self.assertEqual(self.fake_calls("claude"), [])
        self.assertFalse(os.path.isfile(os.path.join(self.out, "results.json")))

    def test_a_dry_run_starts_no_session_and_still_lists_the_documents(self):
        # round 1: the refusal is for the sessions the dollar budget cannot hold
        self.token_budgets()
        with unpriced():
            code, out = self.run_audit("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertIn("docs/guide.md", out)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_an_effort_auto_without_a_level_stops_before_the_first_session(self):
        # round 1 F5 (AC-1): the session is never started with an empty level
        self.user_config('[engines.claude]\neffort = ""\n')
        code, out = self.run_audit("--budget-usd", "5")
        self.assertEqual(code, 1, out)
        self.assertIn("review.effort", out)
        self.assertEqual(self.fake_calls("claude"), [])
        self.assertFalse(os.path.isfile(os.path.join(self.out, "results.json")))
