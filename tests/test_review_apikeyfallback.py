"""Acceptance tests for feature/api-key-fallback, review round 1: a claude session that hits
the subscription's usage limit runs again on the API key the variable `[engines.claude]
api_key_env` names. Black box through `revali run --foreground` and `revali status` with the
fake gh, claude and runner; the fake claude logs the SHA-256 of the `ANTHROPIC_API_KEY` it was
started with, never the value. The engine's own entry point is used once, for the sessions a
tool starts one after another in one process."""

import hashlib
import json
import os
import subprocess
import sys

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK, engines
from revali.config import load_project_config, load_user_config
from revali.engines import claude as claude_engine
from revali.engines.base import EngineRequest
from revali.state import State
from tests.helpers import ROOT, RepoCase, claude_entry, run_cli

VAR = "REVALI_REVIEW_FALLBACK_VAR"
VALUE = "revali-review-value-SENTINEL-5d2e80b7"  # not shaped like a real key
DIGEST = hashlib.sha256(VALUE.encode("utf-8")).hexdigest()
# a line that counts the sessions on the key and gives their cost
COUNT = r"(?m)^.*API key.*\b%s\b.*\$%s"


def limit(cost=1.14):
    """The result object of a session that reached the subscription's usage limit."""
    payload = {
        "type": "result",
        "subtype": "success",
        "is_error": True,
        "num_turns": 8,
        "total_cost_usd": cost,
        "terminal_reason": "api_error",
        "api_error_status": 429,
        "api_error_type": "rate_limit_error",
        "api_error": "usage_limit_reached",
        "result": "You've hit your Fable limit, resets Jan 5, 9am (UTC).",
        "modelUsage": {"claude-fable-5": {"costUSD": cost}},
        "permission_denials": [],
    }
    return {"exit": 1, "raw_stdout": json.dumps(payload)}


def overloaded():
    payload = {
        "type": "result",
        "subtype": "success",
        "is_error": True,
        "num_turns": 1,
        "total_cost_usd": 0.0,
        "terminal_reason": "api_error",
        "api_error_status": 529,
        "result": "API Error: Overloaded",
        "modelUsage": {},
    }
    return {"exit": 1, "raw_stdout": json.dumps(payload)}


def failed(cost=0.2):
    return claude_entry(is_error=True, exit=1, write_tests=False, cost=cost)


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
        "introduced_by": "unknown",
        "recommendation": "return a * b",
    }


def as_a_new_process():
    """The tests share one process; a new one starts on the login with nothing counted."""
    claude_engine.forget_api_key()
    engines.base.take_api_key_spend()


class KeyCase(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ.pop("ANTHROPIC_API_KEY", None)  # the machine's own must not decide
        os.environ.pop(VAR, None)
        as_a_new_process()
        self.addCleanup(as_a_new_process)

    def name_the_variable(self, name=VAR):
        path = os.path.join(self.home, "config.toml")
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write('[engines.claude]\napi_key_env = "%s"\n' % name)

    def keys(self):
        """Per claude session, the digest of the key it was started with; "" for none."""
        return [c.get("api_key_sha256", "") for c in self.fake_calls("claude")]

    def run_it(self, expected):
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, expected, out)
        self.assertNotIn("Traceback", out)
        return out

    def lines(self, text, *parts):
        return [ln for ln in text.splitlines() if all(p in ln for p in parts)]


class NoVariableNamed(KeyCase):
    """AC-1"""

    def test_the_default_names_none_and_the_limit_stops_the_run(self):
        cfg = load_project_config(self.repo, load_user_config())
        self.assertEqual(engines.for_role(cfg, "review").cfg.api_key_env, "")
        os.environ[VAR] = VALUE  # set, but nothing names it
        self.claude(limit(), claude_entry())
        out = self.run_it(EXIT_ERROR)
        self.assertIn("reviewer model fable hit its usage limit", out)
        self.assertEqual(self.keys(), [""])  # one session, none started again
        self.assertNotIn("API key", out)
        state = State.load(self.rdir())
        self.assertEqual(state.stage, "error")
        self.assertAlmostEqual(state.cost_usd, 1.14)

    def test_an_empty_name_written_out_is_the_same(self):
        self.name_the_variable("")
        os.environ[VAR] = VALUE
        self.claude(limit(), claude_entry())
        out = self.run_it(EXIT_ERROR)
        self.assertIn("reviewer model fable hit its usage limit", out)
        self.assertEqual(self.keys(), [""])
        self.assertNotIn("API key", out)


class TheSessionRunsAgain(KeyCase):
    """AC-2"""

    def setUp(self):
        super().setUp()
        self.name_the_variable()
        os.environ[VAR] = VALUE

    def test_once_more_with_the_same_request_and_the_key_in_the_child_only(self):
        self.claude(limit(), claude_entry(cost=0.5), claude_entry(cost=9.0))
        out = self.run_it(EXIT_OK)
        calls = self.fake_calls("claude")
        self.assertEqual(len(calls), 2, out)  # once more, not twice
        self.assertEqual(self.keys(), ["", DIGEST])
        self.assertEqual(calls[0]["argv"], calls[1]["argv"])
        self.assertEqual(calls[0]["prompt"], calls[1]["prompt"])
        self.assertNotIn("ANTHROPIC_API_KEY", os.environ)  # revali's own stays as it was
        self.assertIn("READY TO MERGE", out)
        state = State.load(self.rdir())
        self.assertEqual(state.stage, "ready_to_merge")
        self.assertEqual(len(state.rounds), 1)  # the second session's answer is the round

    def test_the_log_names_the_limit_and_the_variable(self):
        self.claude(limit(), claude_entry(cost=0.5))
        out = self.run_it(EXIT_OK)
        said = self.lines(out, "limit", "API key", VAR)
        self.assertTrue(said, out)
        self.assertNotIn(VALUE, out)


class TheRestStartsOnTheKey(KeyCase):
    """AC-3"""

    def setUp(self):
        super().setUp()
        self.name_the_variable()
        os.environ[VAR] = VALUE

    def in_a_process(self):
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "revali.py"), "run", "--foreground"],
            cwd=self.repo,
            env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1"),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
        )

    def test_the_diagnosis_of_the_same_run_starts_on_the_key(self):
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        answer = claude_entry(diagnosis(), write_tests=False, cost=0.25)
        self.claude(limit(), claude_entry(cost=0.5), answer)
        out = self.run_it(EXIT_ACTION)
        # three sessions: the diagnosis did not try the login first
        self.assertEqual(self.keys(), ["", DIGEST, DIGEST], out)

    def test_the_next_process_starts_on_the_login_again(self):
        self.claude(limit(), claude_entry(cost=0.5))
        first = self.in_a_process()
        self.assertEqual(first.returncode, EXIT_OK, first.stdout + first.stderr)
        self.assertEqual(self.keys(), ["", DIGEST])
        self.write("src/calc.py", self.read("src/calc.py") + "\n# another round\n")
        self.commit_all("another round")
        self.claude(claude_entry(cost=0.5))
        second = self.in_a_process()
        keys = self.keys()
        self.assertEqual(len(keys), 3, second.stdout + second.stderr)
        self.assertEqual(keys[2], "", second.stdout + second.stderr)

    def test_a_tools_next_session_starts_on_the_key(self):
        """tools/doc_audit.py and tools/review_bench.py run one session after another through
        the engine, in one process."""
        cfg = load_project_config(self.repo, load_user_config())

        def session(tag):
            request = EngineRequest(
                role="auditor",
                prompt="prompt " + tag,
                schema_text="{}",
                model="fable",
                fallback_model="",
                effort="high",
                budget_usd=1.0,
                timeout_s=120,
                cwd=self.tmp,
                raw_path=os.path.join(self.tmp, "audit-%s.raw.json" % tag),
                read_only=True,
            )
            return engines.for_role(cfg, "review").run(request)

        self.claude(
            limit(cost=0.3),
            claude_entry(write_tests=False, cost=0.5),
            claude_entry(write_tests=False, cost=0.7),
        )
        first = session("one")
        second = session("two")
        self.assertEqual(self.keys(), ["", DIGEST, DIGEST])
        self.assertAlmostEqual(first.cost, 0.8)  # both attempts
        self.assertAlmostEqual(second.cost, 0.7)


class AFailureOnTheKey(KeyCase):
    """AC-4"""

    def setUp(self):
        super().setUp()
        self.name_the_variable()
        os.environ[VAR] = VALUE

    def test_a_failed_session_is_not_tried_again_and_both_costs_count(self):
        self.claude(limit(), failed(cost=0.2), claude_entry())
        out = self.run_it(EXIT_ERROR)
        self.assertEqual(self.keys(), ["", DIGEST], out)
        self.assertTrue(self.lines(out, "reviewer session failed", "API key", VAR), out)
        self.assertAlmostEqual(State.load(self.rdir()).cost_usd, 1.34)

    def test_a_limit_on_the_key_stops_as_a_usage_limit(self):
        self.claude(limit(cost=1.0), limit(cost=0.25), claude_entry())
        out = self.run_it(EXIT_ERROR)
        self.assertEqual(self.keys(), ["", DIGEST], out)
        self.assertTrue(self.lines(out, "hit its usage limit", "API key", VAR), out)
        self.assertAlmostEqual(State.load(self.rdir()).cost_usd, 1.25)

    def test_a_later_session_that_fails_on_the_key_is_not_tried_again(self):
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        self.claude(limit(), claude_entry(cost=0.5), failed(cost=0.1), claude_entry())
        out = self.run_it(EXIT_ACTION)  # the validation FAIL stands without a diagnosis
        self.assertEqual(self.keys(), ["", DIGEST, DIGEST], out)
        self.assertTrue(self.lines(out, "unavailable", "API key", VAR), out)
        self.assertAlmostEqual(State.load(self.rdir()).cost_usd, 1.74)


class NamedButNotSet(KeyCase):
    """AC-5"""

    def setUp(self):
        super().setUp()
        self.name_the_variable()

    def test_the_limit_stops_the_run_and_says_the_variable_is_not_set(self):
        self.claude(limit(), claude_entry())
        out = self.run_it(EXIT_ERROR)
        self.assertEqual(self.keys(), [""], out)
        self.assertTrue(self.lines(out, "hit its usage limit", VAR, "not set"), out)
        self.assertAlmostEqual(State.load(self.rdir()).cost_usd, 1.14)

    def test_an_empty_value_is_not_set(self):
        os.environ[VAR] = ""
        self.claude(limit(), claude_entry())
        out = self.run_it(EXIT_ERROR)
        self.assertEqual(self.keys(), [""], out)
        self.assertTrue(self.lines(out, "hit its usage limit", VAR, "not set"), out)

    def test_preflight_notes_it_and_the_run_goes_on(self):
        self.claude(claude_entry())
        out = self.run_it(EXIT_OK)
        self.assertTrue(self.lines(out, "note", VAR, "not set"), out)
        self.assertEqual(self.keys(), [""])

    def test_no_note_when_the_variable_is_set(self):
        os.environ[VAR] = VALUE
        self.claude(claude_entry())
        out = self.run_it(EXIT_OK)
        self.assertEqual(self.lines(out, VAR), [], out)


class OtherFailuresStayOnTheLogin(KeyCase):
    """AC-6"""

    def setUp(self):
        super().setUp()
        self.name_the_variable()
        os.environ[VAR] = VALUE

    def test_an_overloaded_model(self):
        self.claude(overloaded(), claude_entry())
        out = self.run_it(EXIT_ERROR)
        self.assertIn("is overloaded", out)
        self.assertEqual(self.keys(), [""], out)
        self.assertNotIn("API key", out)

    def test_a_failed_session(self):
        self.claude(failed(), claude_entry())
        out = self.run_it(EXIT_ERROR)
        self.assertIn("reviewer session failed", out)
        self.assertEqual(self.keys(), [""], out)
        self.assertNotIn("API key", out)

    def test_a_later_session_after_such_a_failure_is_on_the_login_too(self):
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        self.claude(claude_entry(cost=0.5), overloaded(), claude_entry())
        out = self.run_it(EXIT_ACTION)
        self.assertEqual(self.keys(), ["", ""], out)


class TheValueIsWrittenNowhere(KeyCase):
    """AC-7"""

    def setUp(self):
        super().setUp()
        self.name_the_variable()
        os.environ[VAR] = VALUE

    def files_holding_the_value(self):
        """Every file the run left: `.revali/`, the revali home, the fake gh's record of the
        PR body and comments, the rest of the working tree."""
        found = []
        for folder, _, names in os.walk(self.tmp):
            for name in names:
                path = os.path.join(folder, name)
                with open(path, "rb") as fh:
                    if VALUE.encode("utf-8") in fh.read():
                        found.append(path)
        return found

    def test_after_a_rerun_and_a_diagnosis_on_the_key(self):
        self.scenario({"visibility": "PUBLIC"})  # the PR gets the reviewer's comments
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        answer = claude_entry(diagnosis(), write_tests=False, cost=0.25)
        self.claude(limit(), claude_entry(cost=0.5), answer)
        out = self.run_it(EXIT_ACTION)
        self.assertEqual(self.keys(), ["", DIGEST, DIGEST], out)  # the value was in use
        self.assertNotIn(VALUE, out)
        self.assertNotIn(VALUE, run_cli(["status"])[1])
        self.assertTrue(os.path.isfile(os.path.join(self.home, "history.jsonl")))
        self.assertEqual(self.files_holding_the_value(), [])

    def test_after_a_failure_on_the_key(self):
        self.claude(limit(), failed())
        out = self.run_it(EXIT_ERROR)
        self.assertEqual(self.keys(), ["", DIGEST], out)
        self.assertNotIn(VALUE, out)
        self.assertNotIn(VALUE, run_cli(["status"])[1])
        self.assertNotIn(VALUE, run_cli(["wait", "--timeout", "1s"])[1])
        self.assertEqual(self.files_holding_the_value(), [])


class TheSummariesCountTheKey(KeyCase):
    """AC-8"""

    def setUp(self):
        super().setUp()
        self.name_the_variable()
        os.environ[VAR] = VALUE

    def test_ready_to_merge_and_status(self):
        self.claude(limit(), claude_entry(cost=0.5))
        out = self.run_it(EXIT_OK)
        summary = out[out.rindex("READY TO MERGE") :]
        # the summary's own lines, not the log's timestamped ones
        own = [ln for ln in summary.splitlines() if not ln.startswith("[")]
        self.assertRegex("\n".join(own), COUNT % ("1 session", r"0\.50"))
        status = run_cli(["status"])[1]
        self.assertRegex(status, COUNT % ("1 session", r"0\.50"))
        state = State.load(self.rdir())
        self.assertEqual(state.api_key_sessions, 1)
        self.assertAlmostEqual(state.api_key_cost_usd, 0.5)

    def test_a_stopped_run_and_its_status(self):
        self.claude(limit(), failed(cost=0.2))
        out = self.run_it(EXIT_ERROR)
        self.assertRegex(out, COUNT % ("1 session", r"0\.20"))
        self.assertRegex(run_cli(["status"])[1], COUNT % ("1 session", r"0\.20"))

    def test_two_sessions_are_added_up(self):
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        answer = claude_entry(diagnosis(), write_tests=False, cost=0.25)
        self.claude(limit(), claude_entry(cost=0.5), answer)
        out = self.run_it(EXIT_ACTION)
        self.assertRegex(out, COUNT % ("2 sessions", r"0\.75"))
        self.assertRegex(run_cli(["status"])[1], COUNT % ("2 sessions", r"0\.75"))

    def test_nothing_is_said_without_a_session_on_the_key(self):
        self.claude(claude_entry())
        out = self.run_it(EXIT_OK)
        self.assertNotIn("API key", out)
        self.assertNotIn("API key", run_cli(["status"])[1])
