"""feature/engine-seam-2 (M3.28.3b): the second half of the engine-neutral groundwork for an
engine that reports tokens instead of money. The claude engine stands in for such an engine
by patching what it reports (`priced`, `token_budget`, the tokens of a result), as
tests/test_engine_groundwork.py does."""

import contextlib
import io
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK, engines, procs
from revali.config import EngineCfg, UserConfig, load_project_config
from revali.engines.claude import ClaudeEngine
from revali.state import State, cost_per_round, cost_text
from tests.helpers import ROOT, RepoCase, claude_entry, run_cli
from tests.test_bench_tool import BenchCase, answer, bench, finding
from tests.test_doc_audit import AuditCase
from tests.test_parallel_baseline import DISCARDED_NOTE, ParallelCase

ORIGINAL_RUN = ClaudeEngine.run
PY = sys.executable


def reporting(tokens):
    """The claude engine's run, reporting `tokens` and no price, as an unpriced engine would."""

    def run(self, request, log=None):
        result = ORIGINAL_RUN(self, request, log)
        result.cost, result.tokens = 0.0, tokens
        return result

    return run


@contextlib.contextmanager
def unpriced(tokens=0):
    """The claude engine as an engine that reports tokens and holds a token budget."""
    with (
        mock.patch.object(ClaudeEngine, "priced", False),
        mock.patch.object(ClaudeEngine, "token_budget", True),
        mock.patch.object(ClaudeEngine, "run", reporting(tokens)),
    ):
        yield


class Case(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def user_config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def logged(self, out):
        """What a command printed and what it wrote to the branch's log."""
        path = os.path.join(self.rdir(), "logs", "revali.log")
        text = out
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                text += fh.read()
        return text


# ---- AC-1: effort "auto" ----------------------------------------------------------------


class EffortAuto(unittest.TestCase):
    """AC-1"""

    def test_the_defaults(self):
        cfg = load_project_config(ROOT, UserConfig(), local=False)  # not the machine's files
        self.assertEqual((cfg.review.effort, cfg.validate.effort), ("auto", "auto"))
        self.assertEqual(cfg.engines["claude"].effort, "high")
        self.assertEqual(cfg.engines["claude"].tier_effort, {})
        claude = engines.get_engine("claude", cfg.engines["claude"])
        for model in ("haiku", "opus", "claude-fable-5", "not-on-the-ladder"):
            self.assertEqual(claude.effort_for("auto", model), "high", model)
        self.assertEqual(claude.effort_for("AUTO", "opus"), "high")

    def test_a_tier_of_its_own_and_a_written_level(self):
        cfg = EngineCfg(
            name="claude",
            tiers=["haiku", "sonnet", "opus", "fable"],
            effort="high",
            tier_effort={"opus": "medium"},
        )
        engine = ClaudeEngine(cfg)
        self.assertEqual(engine.effort_for("auto", "claude-opus-5-5"), "medium")
        self.assertEqual(engine.effort_for("auto", "claude-fable-5"), "high")
        self.assertEqual(engine.effort_for("low", "claude-opus-5-5"), "low")


class EffortChecked(Case):
    """AC-1: what an engine table may say about effort"""

    def test_bad_values(self):
        for text, expect in (
            ('[engines.claude]\neffort = "auto"\n', "engines.claude.effort must name an effort"),
            ('[engines.claude]\neffort = ""\n', 'review.effort is "auto", but [engines.claude]'),
            (
                '[engines.claude]\ntier_effort = { "argon" = "low" }\n',
                "engines.claude.tier_effort names argon",
            ),
            (
                '[engines.claude]\ntier_effort = { "opus" = "auto" }\n',
                "engines.claude.tier_effort.opus must name an effort level",
            ),
        ):
            with self.subTest(text=text):
                self.user_config(text)
                code, out = run_cli(["preflight"])
                self.assertEqual(code, EXIT_ERROR, out)
                self.assertIn(expect, out)

    def test_a_written_level_needs_no_engine_level(self):
        self.user_config(
            '[engines.claude]\neffort = ""\n[review]\neffort = "low"\n'
            '[validate]\neffort = "low"\n'
        )
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)


class EffortReachesTheSession(Case):
    """AC-1: the session and the log get the resolved level"""

    def test_claude_runs_at_high_and_the_log_says_so(self):
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        argv = self.fake_calls("claude")[0]["argv"]
        self.assertEqual(argv[argv.index("--effort") + 1], "high")
        self.assertIn("via claude (effort high, budget $", self.logged(out))

    def test_a_tier_level_reaches_the_session(self):
        self.user_config('[engines.claude]\ntier_effort = { "fable" = "medium" }\n')
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        argv = self.fake_calls("claude")[0]["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "fable")
        self.assertEqual(argv[argv.index("--effort") + 1], "medium")


# ---- AC-2: preflight asks the engine about each planned session -------------------------


class PlannedSessions(Case):
    """AC-2"""

    def record(self):
        calls = []

        def session_problems(engine, role, model, effort, fallback, cache_ttl):
            calls.append((role, model, effort, fallback, cache_ttl))
            if model == "refused-model":
                return ["the engine does not offer %s" % model], []
            return [], ["note for %s" % role]

        return calls, mock.patch.object(ClaudeEngine, "session_problems", session_problems)

    def test_each_role_with_its_resolved_model_and_effort(self):
        calls, patch = self.record()
        with patch:
            code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(
            calls,
            [
                ("reviewer", "fable", "high", "", "5m"),
                ("diagnoser", "opus", "high", "sonnet,haiku", "5m"),
            ],
        )
        self.assertIn("note: note for reviewer", self.logged(out))

    def test_the_reviewer_model_of_the_run(self):
        calls, patch = self.record()
        with patch:
            code, out = run_cli(["run", "--dry-run", "--reviewer-model", "refused-model"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("the engine does not offer refused-model", out)
        self.assertEqual(calls[0][:2], ("reviewer", "refused-model"))


# ---- AC-3: an engine without a price needs a token budget --------------------------------


class TokenBudgetRequired(Case):
    """AC-3"""

    def test_zero_stops_every_entry(self):
        with unpriced():
            for argv in (["preflight"], ["run", "--dry-run"], ["run", "--foreground"]):
                with self.subTest(argv=argv):
                    code, out = run_cli(argv)
                    self.assertEqual(code, EXIT_ERROR, out)
                    self.assertIn("review.budget_tokens is 0, but the claude engine reports", out)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_a_budget_passes(self):
        self.user_config("[review]\nbudget_tokens = 1000\n[validate]\nbudget_tokens = 1000\n")
        with unpriced():
            code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)

    def test_a_priced_engine_is_unchanged(self):
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)


# ---- AC-4: procs.run_stream ---------------------------------------------------------------

LINES = (
    "import sys,time\nfor i in range(%d):\n"
    "    print('line', i, flush=True)\n    time.sleep(%s)\n"
)


LINGER = "import os, time\nprint('up', flush=True)\nos.close(1)\ntime.sleep(30)\n"


class RunStream(unittest.TestCase):
    """AC-4"""

    def script(self, n, pause):
        return [PY, "-c", LINES % (n, pause)]

    def test_every_line_reaches_the_callback(self):
        seen = []
        res = procs.run_stream(self.script(3, 0), lambda line: seen.append(line) or False)
        self.assertEqual(seen, ["line 0", "line 1", "line 2"])
        self.assertEqual(res.returncode, 0)
        self.assertFalse(res.stopped)
        self.assertEqual(res.stdout.splitlines(), seen)

    def test_the_callback_stops_the_command(self):
        started = time.monotonic()
        res = procs.run_stream(self.script(50, 0.2), lambda line: line == "line 2")
        self.assertTrue(res.stopped)
        self.assertLess(time.monotonic() - started, 6)  # not the script's 10 s
        self.assertIn("line 2", res.stdout)
        self.assertNotIn("line 40", res.stdout)

    def test_standard_input_and_error(self):
        code = (
            "import sys; data = sys.stdin.read(); print(len(data)); "
            "sys.stderr.write('e'); sys.exit(3)"
        )
        res = procs.run_stream([PY, "-c", code], lambda line: False, input_text="x" * 200000)
        self.assertEqual(res.stdout.strip(), "200000")
        self.assertEqual(res.stderr, "e")
        self.assertEqual(res.returncode, 3)

    def test_a_timeout_carries_what_was_read(self):
        with self.assertRaises(procs.ProcTimeout) as cm:
            procs.run_stream(self.script(50, 0.2), lambda line: False, timeout=1.0)
        self.assertIn("line 0", cm.exception.stdout)

    def test_a_cancel_carries_what_was_read(self):
        cancel = threading.Event()
        threading.Timer(1.0, cancel.set).start()
        with self.assertRaises(procs.ProcCancelled) as cm:
            procs.run_stream(self.script(50, 0.2), lambda line: False, cancel=cancel)
        self.assertIn("line 0", cm.exception.stdout)

    def test_cancelled_before_it_starts(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(procs.ProcCancelled):
            procs.run_stream(self.script(1, 0), lambda line: False, cancel=cancel)

    def test_a_callback_that_raises_ends_the_command(self):  # PR round 1 F1
        started = []
        real = subprocess.Popen

        def popen(*args, **kw):
            started.append(real(*args, **kw))
            return started[-1]

        def on_line(line):
            raise ValueError("cannot parse %s" % line)

        with mock.patch.object(procs.subprocess, "Popen", side_effect=popen):
            with self.assertRaises(ValueError):
                procs.run_stream(self.script(50, 0.2), on_line)
        self.assertIsNotNone(started[0].poll())

    def test_a_command_that_closed_its_output_still_times_out(self):  # PR round 1 F2
        begun = time.monotonic()
        with self.assertRaises(procs.ProcTimeout) as cm:
            procs.run_stream([PY, "-c", LINGER], lambda line: False, timeout=2.0)
        self.assertLess(time.monotonic() - begun, 20)  # not the script's 30 s
        self.assertIn("up", cm.exception.stdout)

    def test_a_command_that_closed_its_output_can_be_cancelled(self):  # PR round 1 F2
        cancel = threading.Event()
        threading.Timer(1.5, cancel.set).start()
        with self.assertRaises(procs.ProcCancelled):
            procs.run_stream([PY, "-c", LINGER], lambda line: False, cancel=cancel)

    def ends(self, **kw):
        """How many times run_stream ended its command, and what it raised."""
        with mock.patch.object(procs, "_end", wraps=procs._end) as end:
            with self.assertRaises(BaseException) as cm:
                procs.run_stream(self.script(50, 0.2), **kw)
        return end.call_count, cm.exception

    # feature/agy-read-limits AC-1 (#140 r2 F8): a timeout or a cancel ends the command once
    def test_a_timeout_ends_the_command_once(self):
        count, exc = self.ends(on_line=lambda line: False, timeout=1.0)
        self.assertIsInstance(exc, procs.ProcTimeout)
        self.assertEqual(count, 1)

    def test_a_cancel_ends_the_command_once(self):
        cancel = threading.Event()
        threading.Timer(1.0, cancel.set).start()
        count, exc = self.ends(on_line=lambda line: False, cancel=cancel)
        self.assertIsInstance(exc, procs.ProcCancelled)
        self.assertEqual(count, 1)

    def test_a_proc_error_from_the_callback_still_ends_the_command(self):
        """Only run_stream's own timeout and cancel have ended the command already."""

        def on_line(line):
            raise procs.ProcError("raised by the callback")

        count, exc = self.ends(on_line=on_line)
        self.assertEqual(str(exc), "raised by the callback")
        self.assertEqual(count, 1)


# ---- AC-5: tokens instead of $0.00 -------------------------------------------------------


class TokenDisplays(unittest.TestCase):
    """AC-5"""

    def test_cost_text(self):
        self.assertEqual(cost_text(1.234), "$1.23")
        self.assertEqual(cost_text(0.0, 12345), "12,345 tokens")
        self.assertEqual(cost_text(0.5, 10), "$0.50 + 10 tokens")

    def test_cost_per_round(self):
        state = State(
            rounds=[{"cost_usd": 0.0, "tokens": 5000}, {"cost_usd": 0.0, "tokens": 7000}],
            validations=[{"cost_usd": 0.0, "tokens": 900}],
            cost_usd=0.0,
            tokens=12900,
        )
        self.assertEqual(
            cost_per_round(state),
            "cost per round: r1 5,000 tokens, r2 7,000 tokens; diagnosis 900 tokens",
        )
        state.tokens = 15000
        self.assertTrue(cost_per_round(state).endswith("; other 2,100 tokens"))

    def test_a_priced_run_reads_as_before(self):
        state = State(rounds=[{"cost_usd": 1.5}, {"cost_usd": 0.25}], cost_usd=2.0)
        self.assertEqual(cost_per_round(state), "cost per round: r1 $1.50, r2 $0.25; other $0.25")


class PrBodyTable(Case):
    """AC-5"""

    def test_the_rounds_table(self):
        from revali.pr import pr_body
        from revali.preflight import locate

        ctx = locate(self.repo)
        state = State(
            rounds=[
                {"round": 1, "verdict": "APPROVE", "model": "m", "cost_usd": 0.0, "tokens": 4321},
                {"round": 2, "verdict": "APPROVE", "model": "m", "cost_usd": 0.75},
            ]
        )
        body = pr_body(ctx, state)
        self.assertIn("| 1 | APPROVE | m | 4,321 tokens |", body)
        self.assertIn("| 2 | APPROVE | m | $0.75 |", body)


class DiscardedAnswer(ParallelCase):
    """AC-5: the note when the parallel baseline fails after the reviewer answered"""

    def test_the_note_names_tokens(self):
        self.runner(baseline_exit=1, hold=True, extra={"delay_after_block_s": {"baseline": 1.0}})
        self.claude(self.reviewer(cost=0.0))
        with mock.patch.object(ClaudeEngine, "run", reporting(2222)):
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn(DISCARDED_NOTE + " (2,222 tokens counted in the run's tokens)", out)

    def test_a_priced_answer_reads_as_before(self):
        self.runner(baseline_exit=1, hold=True, extra={"delay_after_block_s": {"baseline": 1.0}})
        self.claude(self.reviewer(cost=0.42))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn(DISCARDED_NOTE + " ($0.42 counted in the run's cost)", out)


# ---- AC-6: the tools --------------------------------------------------------------------


class BenchTokens(BenchCase):
    """AC-6: review_bench holds cases on an unpriced engine to --budget-tokens"""

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write("[review]\nbudget_tokens = 4000\n[validate]\nbudget_tokens = 4000\n")

    def bench(self, *argv, tokens=2500):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), unpriced(tokens):
            try:
                code = bench.main(["--cases", self.cases, "--out", self.out] + list(argv))
            except SystemExit as exc:
                code = exc.code
        results = {}
        path = os.path.join(self.out, "results.json")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                results = json.load(fh)
        return code, out.getvalue(), {c["case"]: c for c in results.get("cases", [])}, results

    def test_a_token_case_is_counted_in_tokens(self):
        self.make_case("a-tok")
        self.claude(claude_entry(answer(finding()), cost=0.0))
        code, out, cases, results = self.bench("--budget-tokens", "10000")
        self.assertEqual(code, 0, out)
        r = cases["a-tok"]
        self.assertEqual(r["outcome"], "caught-strict")
        self.assertEqual((r["tokens"], r["charged_tokens"], r["cost"]), (2500, 2500, 0.0))
        self.assertEqual(r["effort"], "high")  # AC-1: resolved, never "auto"
        self.assertEqual(results["budget_tokens"], 10000)
        self.assertIn("; tokens 2,500;", out)

    def test_a_token_case_needs_a_token_budget(self):
        self.make_case("a-tok")
        code, out, cases, _ = self.bench("--budget-usd", "10")
        self.assertEqual(code, 1, out)
        self.assertEqual(cases["a-tok"]["outcome"], "not-run")
        self.assertIn("reports tokens, not money: give --budget-tokens", out)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_a_session_that_would_pass_the_budget_is_not_run(self):
        self.make_case("a-tok")
        code, out, cases, _ = self.bench("--budget-tokens", "3000")
        self.assertEqual(code, 1, out)
        self.assertIn(
            "0 tokens spent + this session's cap 4,000 would pass the budget 3,000",
            cases["a-tok"]["message"],
        )
        self.assertEqual(self.fake_calls("claude"), [])

    def test_a_failed_session_without_a_count_charges_its_cap(self):
        self.make_case("a-tok")
        self.claude(claude_entry(answer(finding()), exit=1, is_error=True, cost=0.0))
        code, out, cases, results = self.bench("--budget-tokens", "10000", tokens=0)
        r = cases["a-tok"]
        self.assertEqual(r["outcome"], "error", out)
        self.assertEqual((r["tokens"], r["charged_tokens"]), (0, 4000))
        self.assertIn(
            "tokens unknown; the session cap 4,000 counts against the budget", r["message"]
        )

    def test_one_budget_is_required(self):
        code, out, _, _ = self.bench()
        self.assertEqual(code, 2)
        self.assertIn("--budget-usd or --budget-tokens is required", out)

    def test_a_priced_case_still_needs_dollars(self):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write("")
        self.make_case("a-usd")
        self.claude(claude_entry(answer(finding())))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = bench.main(["--cases", self.cases, "--out", self.out, "--budget-tokens", "100"])
        self.assertEqual(code, 1, out.getvalue())
        self.assertIn("prices its sessions: give --budget-usd", out.getvalue())

    def test_dollars_spent_do_not_hold_a_token_case(self):  # PR round 1 F4
        self.make_case("a-tok")
        self.claude(claude_entry(answer(finding()), cost=0.0))
        code, out, cases, _ = self.bench(
            "--budget-usd", "0.01", "--session-budget-usd", "5", "--budget-tokens", "10000"
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(cases["a-tok"]["outcome"], "caught-strict")

    def test_a_failure_after_the_session_charges_its_cap(self):  # PR round 1 F3
        self.make_case("a-tok")
        self.claude(claude_entry(answer(finding()), cost=0.0))
        with mock.patch.object(bench, "_keep_raw", side_effect=OSError("disk full")):
            code, out, cases, _ = self.bench("--budget-tokens", "10000")
        r = cases["a-tok"]
        self.assertEqual(r["outcome"], "error", out)
        self.assertIn("disk full", r["message"])
        self.assertEqual((r["tokens"], r["charged_tokens"]), (0, 4000))


class DocAuditRefuses(AuditCase):
    """AC-6"""

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write("[review]\nbudget_tokens = 1000\n[validate]\nbudget_tokens = 1000\n")

    def test_an_engine_without_a_price(self):
        with unpriced():
            code, out = self.run_audit("--budget-usd", "5")
        self.assertEqual(code, 1, out)
        self.assertIn("reports tokens, not money", out)
        self.assertFalse(os.path.exists(self.out))
        self.assertEqual(self.fake_calls("claude"), [])

    def test_a_dry_run_spends_nothing_and_passes(self):  # PR round 1, scope
        with unpriced():
            code, out = self.run_audit("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_an_auto_effort_with_no_level_stops(self):  # PR round 1 F5
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write('[engines.claude]\neffort = ""\n')
        code, out = self.run_audit("--budget-usd", "5")
        self.assertEqual(code, 1, out)
        self.assertIn('review.effort is "auto", but [engines.claude] names no effort', out)
        self.assertEqual(self.fake_calls("claude"), [])


if __name__ == "__main__":
    unittest.main()
