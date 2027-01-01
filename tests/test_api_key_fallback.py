"""feature/api-key-fallback (M3.53): a claude session that hits the subscription's usage
limit runs again on the API key `[engines.claude] api_key_env` names, and the rest of the
process's sessions start on it. Black box through `revali run --foreground` with the fake gh,
claude and runner, plus the engine itself for what the tools share with a run."""

import contextlib
import hashlib
import io
import json
import os
import unittest

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK, STATE_VERSION, engines
from revali.config import EngineCfg, load_project_config, load_user_config
from revali.engines import claude as claude_engine
from revali.engines.base import EngineRequest, UsageLimit
from revali.preflight import Stop
from revali.state import State
from tests import test_doc_audit
from tests.helpers import ROOT, RepoCase, claude_entry, run_cli, without_status
from tests.test_usage_limit import limit_payload
from tests.test_validate import diagnosis

NAME = "REVALI_TEST_API_KEY"
KEY = "revali-test-key-SENTINEL-7f3a91c2"  # not shaped like a real key: the secret scan blocks one
DIGEST = hashlib.sha256(KEY.encode("utf-8")).hexdigest()


def busy():
    return {
        "exit": 1,
        "write_tests": False,
        "raw_stdout": json.dumps(
            {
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
        ),
    }


def limit(cost=1.14):
    return {"exit": 1, "raw_stdout": limit_payload(cost=cost), "write_tests": False}


def unreadable():
    """A session whose output is not JSON: it reports no cost."""
    return {"exit": 1, "raw_stdout": "not json", "write_tests": False}


def reset_process():
    """What a new process starts with: on the subscription, nothing spent on a key."""
    claude_engine.forget_api_key()
    engines.base.take_api_key_spend()


class Case(RepoCase):
    def setUp(self):
        super().setUp()
        self.setUp_key_state()

    def setUp_key_state(self):
        os.environ.pop("ANTHROPIC_API_KEY", None)  # the machine's own must not decide
        os.environ.pop(NAME, None)
        reset_process()
        self.addCleanup(reset_process)

    def name_the_key(self, name=NAME):
        with open(os.path.join(self.repo, ".git", "revali.toml"), "w", encoding="utf-8") as fh:
            fh.write('[engines.claude]\napi_key_env = "%s"\n' % name)

    def keys(self):
        """Per claude call, the digest of the key it ran on ("" for the subscription)."""
        return [c.get("api_key_sha256", "") for c in self.fake_calls("claude")]


class NoKeyNamed(Case):
    """AC-1"""

    def test_the_default_is_empty(self):
        cfg = load_project_config(self.repo, load_user_config())
        self.assertEqual(engines.for_role(cfg, "review").cfg.api_key_env, "")

    def test_the_limit_stops_the_run_as_before(self):
        os.environ[NAME] = KEY  # set, but not named: nothing reads it
        self.claude(limit(), claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("reviewer model opus hit its usage limit", out)
        self.assertNotIn("API key", without_status(out))
        self.assertEqual(self.keys(), [""])


class RerunOnTheKey(Case):
    """AC-2, AC-8"""

    def setUp(self):
        super().setUp()
        self.name_the_key()
        os.environ[NAME] = KEY

    def run_it(self):
        self.claude(limit(), claude_entry(cost=0.5))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        return out

    def test_the_session_runs_again_on_the_key(self):
        out = self.run_it()
        self.assertEqual(self.keys(), ["", DIGEST])
        first, second = self.fake_calls("claude")
        self.assertEqual(first["argv"], second["argv"])
        self.assertEqual(first["prompt"], second["prompt"])
        self.assertIn(
            "reviewer: model opus hit the subscription's usage limit; running the session "
            "again on the API key from %s" % NAME,
            out,
        )
        self.assertIn("READY TO MERGE", out)

    def test_the_first_answer_is_kept_beside_the_second(self):
        self.run_it()
        logs = os.path.join(self.rdir(), "logs")
        with open(os.path.join(logs, "review-r1-1-subscription.raw.json"), encoding="utf-8") as fh:
            self.assertIn("usage_limit_reached", fh.read())
        with open(os.path.join(logs, "review-r1-1.raw.json"), encoding="utf-8") as fh:
            self.assertNotIn("usage_limit_reached", fh.read())

    def test_both_attempts_are_counted_and_the_key_is_summed_up(self):  # AC-8
        out = self.run_it()
        state = State.load(self.rdir())
        self.assertAlmostEqual(state.cost_usd, 1.64)
        self.assertEqual(state.api_key_sessions, 1)
        self.assertAlmostEqual(state.api_key_cost_usd, 0.5)
        self.assertIn("API key: 1 session, $0.50", out)  # READY TO MERGE
        self.assertIn("run: API key: 1 session, $0.50", out)  # the run's own end line
        code, status = run_cli(["status"])
        self.assertIn("API key: 1 session, $0.50", status)

    def test_without_a_key_session_nothing_is_said(self):  # AC-8
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("API key", without_status(out))
        code, status = run_cli(["status"])
        self.assertNotIn("API key", status)


class TheRestStartsOnTheKey(Case):
    """AC-3"""

    def setUp(self):
        super().setUp()
        self.name_the_key()
        os.environ[NAME] = KEY

    def test_the_diagnosis_after_a_rerun_goes_straight_to_the_key(self):
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        answer = claude_entry(diagnosis(), write_tests=False, cost=0.25)
        self.claude(limit(), claude_entry(cost=0.5), answer)
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertEqual(self.keys(), ["", DIGEST, DIGEST])
        self.assertIn("diagnoser: on the API key from %s" % NAME, out)
        state = State.load(self.rdir())
        self.assertEqual(state.api_key_sessions, 2)
        self.assertAlmostEqual(state.api_key_cost_usd, 0.75)

    def test_a_new_process_starts_on_the_subscription(self):
        self.claude(limit(), claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        reset_process()  # what the next detached run starts from
        engine = claude_engine.ClaudeEngine(_engine_cfg(NAME))
        self.claude(claude_entry(write_tests=False))
        engine.run(_request(self.tmp))
        self.assertEqual(self.keys()[-1], "")


class EngineAcrossSessions(Case):
    """AC-3 for the tools (doc_audit, review_bench): they call the same engine, one session
    after another, in one process."""

    def test_the_second_session_starts_on_the_key(self):
        os.environ[NAME] = KEY
        engine = claude_engine.ClaudeEngine(_engine_cfg(NAME))
        self.claude(limit(cost=0.3), claude_entry(cost=0.5), claude_entry(cost=0.7))
        first = engine.run(_request(self.tmp, "one"))
        self.assertAlmostEqual(first.cost, 0.8)  # both attempts
        second = claude_engine.ClaudeEngine(_engine_cfg(NAME)).run(_request(self.tmp, "two"))
        self.assertAlmostEqual(second.cost, 0.7)
        self.assertEqual(self.keys(), ["", DIGEST, DIGEST])
        self.assertEqual(engines.base.take_api_key_spend(), (2, 1.2))
        self.assertEqual(engines.base.take_api_key_spend(), (0, 0.0))


class FailureOnTheKey(Case):
    """AC-4"""

    def setUp(self):
        super().setUp()
        self.name_the_key()
        os.environ[NAME] = KEY

    def test_any_failure_stops_without_another_try(self):
        self.claude(limit(), claude_entry(is_error=True, exit=1, write_tests=False, cost=0.2))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("reviewer session failed (exit 1)", out)
        self.assertIn("the session ran on the API key from %s" % NAME, out)
        self.assertEqual(self.keys(), ["", DIGEST])
        state = State.load(self.rdir())
        self.assertAlmostEqual(state.cost_usd, 1.34)
        self.assertEqual(state.api_key_sessions, 1)
        self.assertIn("run: API key: 1 session, $0.20", out)

    def test_a_limit_on_the_key_is_a_usage_limit_that_says_so(self):
        self.claude(limit(), limit(cost=0.0))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        line = next(ln for ln in out.splitlines() if "hit its usage limit:" in ln)
        self.assertIn("the session ran on the API key from %s" % NAME, line)
        self.assertIn("nothing is lost", line)
        self.assertEqual(self.keys(), ["", DIGEST])

    def test_a_low_credit_balance_is_reported_as_the_engine_said(self):
        low = {
            "exit": 1,
            "write_tests": False,
            "raw_stdout": json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": True,
                    "total_cost_usd": 0.0,
                    "result": "Credit balance is too low",
                }
            ),
        }
        self.claude(limit(), low)
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("Credit balance is too low", out)
        self.assertIn("the session ran on the API key from %s" % NAME, out)
        self.assertEqual(self.keys(), ["", DIGEST])


class NamedButNotSet(Case):
    """AC-5"""

    def setUp(self):
        super().setUp()
        self.name_the_key()

    def test_the_run_stops_and_says_the_variable_is_not_set(self):
        self.claude(limit(), claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        line = next(ln for ln in out.splitlines() if "hit its usage limit:" in ln)
        self.assertIn("api_key_env names %s, which is not set" % NAME, line)
        self.assertEqual(self.keys(), [""])

    def test_an_empty_value_is_not_set(self):
        os.environ[NAME] = ""
        self.claude(limit(), claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("api_key_env names %s, which is not set" % NAME, out)
        self.assertEqual(self.keys(), [""])

    def test_preflight_notes_it_and_goes_on(self):
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("note: [engines.claude] api_key_env names %s, which is not set" % NAME, out)

    def test_no_note_when_it_is_set(self):
        os.environ[NAME] = KEY
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("api_key_env", out)


class OtherFailuresStayOnTheSubscription(Case):
    """AC-6"""

    def setUp(self):
        super().setUp()
        self.name_the_key()
        os.environ[NAME] = KEY

    def test_an_overloaded_model(self):
        self.claude(busy(), claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("is overloaded", out)
        self.assertEqual(self.keys(), [""])

    def test_a_plain_failure(self):
        self.claude(claude_entry(is_error=True, exit=1, write_tests=False), claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertNotIn("API key", without_status(out))
        self.assertEqual(self.keys(), [""])


class TheKeyIsWrittenNowhere(Case):
    """AC-7"""

    def setUp(self):
        super().setUp()
        self.name_the_key()
        os.environ[NAME] = KEY

    def files_holding_the_key(self):
        found = []
        roots = [os.path.join(self.repo, ".revali"), self.home, self.fake_log]
        for root in roots:
            paths = [root] if os.path.isfile(root) else []
            for dirpath, _, names in os.walk(root):
                paths += [os.path.join(dirpath, n) for n in names]
            for path in paths:
                with open(path, "rb") as fh:
                    if KEY.encode("utf-8") in fh.read():
                        found.append(path)
        return found

    def test_after_a_rerun_and_a_failure_on_the_key(self):
        # a public repository gets the reviewer's PR comments, which the fake gh logs
        self.scenario({"visibility": "PUBLIC"})
        self.claude(limit(), claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn(KEY, out)
        self.claude(claude_entry(is_error=True, exit=1, write_tests=False))
        self.write("src/calc.py", self.read("src/calc.py") + "\n")
        self.commit_all("another round")
        code, out = run_cli(["run", "--foreground"])
        self.assertNotIn(KEY, out)
        self.assertEqual(self.keys()[-1], DIGEST)
        self.assertEqual(self.files_holding_the_key(), [])


class StateFromBefore(Case):
    """AC-8: STATE_VERSION 12 adds the two fields; a state written before them reads as no
    session on the key."""

    def test_version_12_and_an_older_state_reads_as_none(self):
        self.assertGreaterEqual(STATE_VERSION, 12)
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        path = State.path(self.rdir())
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["version"], STATE_VERSION)
        self.assertEqual((data["api_key_sessions"], data["api_key_cost_usd"]), (0, 0.0))
        for name in ("api_key_sessions", "api_key_cost_usd"):
            data.pop(name)
        data["version"] = 11
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh)
        state = State.load(self.rdir())
        self.assertEqual((state.api_key_sessions, state.api_key_cost_usd), (0, 0.0))
        code, status = run_cli(["status"])
        self.assertNotIn("API key", status)


class AKeyInPlaceOfItsName(Case):
    """PR #137 round 1 F1: a value that is not a variable's name is refused, and not
    repeated anywhere."""

    def test_the_run_stops_on_the_configuration_without_echoing_it(self):
        self.name_the_key(KEY)  # the key itself pasted into the setting
        os.environ[NAME] = KEY
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("engines.claude.api_key_env must be the name of an environment", out)
        self.assertNotIn(KEY, out)
        self.assertEqual(self.fake_calls("claude"), [])
        local_file = os.path.join(self.repo, ".git", "revali.toml")  # where the user pasted it
        found = TheKeyIsWrittenNowhere.files_holding_the_key(self)
        self.assertEqual([p for p in found if p != local_file], [])

    def test_names_that_pass_and_names_that_do_not(self):
        from revali.config import ENV_NAME_RE

        for name in ("REVALI_ANTHROPIC_API_KEY", "_k", "a1", "X" * 64):
            self.assertTrue(ENV_NAME_RE.match(name), name)
        for name in ("X" * 65, "1ABC", "MY-KEY", "A B", "A\n", ""):
            self.assertFalse(ENV_NAME_RE.match(name), name)


class WhereTheLoginAttemptIsKept(unittest.TestCase):
    """PR #137 round 1 F2"""

    def test_names_with_dots(self):
        cases = {
            "review-r1-1.raw.json": "review-r1-1-subscription.raw.json",
            "README.md.raw.json": "README.md-subscription.raw.json",
            "diagnose-1-ubuntu-24.04.raw.json": "diagnose-1-ubuntu-24.04-subscription.raw.json",
            "out.json": "out-subscription.json",
        }
        for raw, aside in cases.items():
            folder = os.path.join("logs", "x")
            self.assertEqual(
                claude_engine.aside_path(os.path.join(folder, raw)), os.path.join(folder, aside)
            )


class ToolsSayItAndCountIt(Case):
    """PR #137 round 1 F3, F4: a caller without a log (the tools) is told on standard output;
    doc_audit counts the key; an unknown cost on the key stays unknown."""

    def test_the_engine_prints_the_switch_without_a_log(self):
        os.environ[NAME] = KEY
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            claude_engine.ClaudeEngine(_engine_cfg(NAME)).run(_request(self.tmp))
        self.assertEqual(buf.getvalue(), "")  # no limit, nothing to say
        self.claude(limit(cost=0.3), claude_entry(cost=0.5))
        with contextlib.redirect_stdout(buf):
            claude_engine.ClaudeEngine(_engine_cfg(NAME)).run(_request(self.tmp, "two"))
        out = buf.getvalue()
        self.assertIn(
            "auditor: model fable hit the subscription's usage limit; running the session "
            "again on the API key from %s" % NAME,
            out,
        )
        self.assertIn("auditor: the login attempt's raw output is kept as", out)
        self.assertNotIn(KEY, out)

    def test_an_unknown_cost_on_the_key_keeps_the_known_part(self):  # round 2 F7
        os.environ[NAME] = KEY
        self.claude(limit(cost=0.3), unreadable())
        with self.assertRaises(Stop) as caught:
            claude_engine.ClaudeEngine(_engine_cfg(NAME)).run(_request(self.tmp))
        self.assertAlmostEqual(caught.exception.cost, 0.3)
        self.assertTrue(caught.exception.cost_unknown)
        self.assertIn("the session ran on the API key from %s" % NAME, caught.exception.message)

    def test_a_run_counts_the_login_attempt_when_the_key_reports_nothing(self):  # round 2 F7
        self.name_the_key()
        os.environ[NAME] = KEY
        self.claude(limit(cost=1.14), unreadable())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        state = State.load(self.rdir())
        self.assertAlmostEqual(state.cost_usd, 1.14)
        self.assertEqual(state.api_key_sessions, 1)

    def test_the_bench_charges_the_cap_on_top_of_the_known_part(self):  # round 2 F7
        from tests.test_bench_tool import bench as review_bench

        case = review_bench.Case.__new__(review_bench.Case)
        case.name = "c"
        self.assertAlmostEqual(review_bench._error(case, "m", 0.3, 2.0, True).charged, 2.3)
        self.assertAlmostEqual(review_bench._error(case, "m", 0.3, 2.0).charged, 0.3)
        self.assertAlmostEqual(review_bench._error(case, "m", 0.0, 2.0).charged, 2.0)

    def test_a_known_cost_on_the_key_adds_the_login_attempt(self):
        os.environ[NAME] = KEY
        self.claude(limit(cost=0.3), claude_entry(is_error=True, exit=1, cost=0.2))
        with self.assertRaises(Stop) as caught:
            claude_engine.ClaudeEngine(_engine_cfg(NAME)).run(_request(self.tmp))
        self.assertAlmostEqual(caught.exception.cost, 0.5)


class DocAuditOnTheKey(test_doc_audit.AuditCase):
    """PR #137 round 1 F3: the audit goes on after the limit, says so and counts the key."""

    def setUp(self):
        super().setUp()
        Case.setUp_key_state(self)
        Case.name_the_key(self)
        os.environ[NAME] = KEY

    def test_the_rest_runs_on_the_key_and_the_summary_counts_it(self):
        self.claude(
            limit(cost=0.4),
            claude_entry(test_doc_audit.answer(), write_tests=False, cost=0.5),
            claude_entry(test_doc_audit.answer(), write_tests=False, cost=0.25),
        )
        code, out = self.run_audit("--budget-usd", "10", "--only", "README.md", "CONVENTIONS.md")
        _, by_doc = self.results()
        self.assertEqual(by_doc["README.md"]["status"], "done", out)
        self.assertAlmostEqual(by_doc["README.md"]["cost"], 0.9)
        self.assertEqual(by_doc["CONVENTIONS.md"]["status"], "done")
        self.assertEqual(Case.keys(self), ["", DIGEST, DIGEST])
        self.assertIn("running the session again on the API key from %s" % NAME, out)
        self.assertIn("API key: 2 sessions, $0.75", out)
        self.assertTrue(os.path.isfile(os.path.join(self.out, "README.md-subscription.raw.json")))
        self.assertNotIn(KEY, out)

    def test_an_unknown_cost_on_the_key_charges_the_cap_on_top(self):  # round 2 F7
        self.claude(limit(cost=0.4), unreadable())
        code, out = self.run_audit("--budget-usd", "10", "--only", "README.md")
        _, by_doc = self.results()
        first = by_doc["README.md"]
        self.assertEqual(first["status"], "error", out)
        self.assertAlmostEqual(first["cost"], 0.4)
        self.assertGreater(first["charged"], 0.4 + 0.01)
        self.assertIn("cost unknown", first["message"])


class TimingStaysLast(Case):
    """PR #137 round 1 F5"""

    def test_the_key_line_comes_before_the_timing_line(self):
        self.name_the_key()
        os.environ[NAME] = KEY
        self.claude(limit(), claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        with open(os.path.join(self.rdir(), "logs", "revali.log"), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        self.assertIn("run: timing", lines[-1])
        self.assertIn("run: API key: 1 session, $0.50", lines[-2])


class Docs(unittest.TestCase):
    """AC-9"""

    @staticmethod
    def flat(*parts):
        with open(os.path.join(ROOT, *parts), encoding="utf-8", newline="") as fh:
            return " ".join(fh.read().split())

    def test_configuration(self):
        conf = self.flat("docs", "configuration", "api-key.md")
        self.assertIn("`[engines.claude] api_key_env`", conf)
        self.assertIn("the name of an environment variable, not the key", conf)
        self.assertIn("Console organization", conf)

    def test_workflow(self):
        flow = self.flat("docs", "workflow", "results.md")
        self.assertIn("runs again on the API key", flow)

    def test_defaults_and_template(self):
        self.assertIn('api_key_env = ""', self.flat("defaults.toml"))


def _engine_cfg(name=""):
    return EngineCfg(
        name="claude",
        tiers=["haiku", "sonnet", "opus", "fable"],
        helper_prefix="claude-haiku",
        api_key_env=name,
    )


def _request(tmp, tag="one"):
    return EngineRequest(
        role="auditor",
        prompt="prompt " + tag,
        schema_text="{}",
        model="fable",
        fallback_model="",
        effort="high",
        budget_usd=1.0,
        timeout_s=60,
        cwd=tmp,
        raw_path=os.path.join(tmp, "audit-%s.raw.json" % tag),
        read_only=True,
    )


# what the engine raises is still the stop the callers know
assert issubclass(UsageLimit, Stop)

if __name__ == "__main__":
    unittest.main()
