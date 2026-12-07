"""feature/agy-engine-3 (M3.28.3e): the agy engine and its token budget.

The stub (tests/fixtures/fake_bin/agy_stub.py) plays agy's stream-json and puts every tool
call to the hook that hooks.json names, as agy does. Everything agy-specific in the tests
lives in this file and the stub, so removing the engine removes them too (AC-13); the
hook's own tests are tests/test_agy_hook.py."""

import glob
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK, PROMPT_VERSION, engines
from revali.config import EngineCfg, load_project_config, load_user_config
from revali.engines import agy, agy_hook
from revali.engines.base import EngineRequest, SessionCancelled
from revali.preflight import Stop
from revali.state import State, cost_per_round
from tests.helpers import (
    FAKE_BIN,
    ROOT,
    TEST_REVIEW_MUL,
    RepoCase,
    _quote,
    approve_response,
    git,
    run_cli,
)
from tests.test_bench_tool import BenchCase, answer, finding

AGY_STUB = os.path.join(FAKE_BIN, "agy_stub.py")
SECRET = "SECRET-TOKEN-do-not-leak-4242"
BUDGET = 500000


def agy_cfg():
    return EngineCfg(
        name="agy",
        tiers=["gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"],
        effort="high",
        tier_effort={"gemini-4-carbon": "medium"},
    )


def use_fake_agy(case):
    """The fake agy for a RepoCase: a user home holding its login, and the session homes
    made under `case.temp`, so a test can see each one removed."""
    os.environ["REVALI_AGY_CMD"] = "%s %s" % (_quote(sys.executable), _quote(AGY_STUB))
    os.environ["REVALI_POLL_SECONDS"] = "0.01"
    case.user = os.path.join(case.tmp, "user home")
    token = os.path.join(case.user, *agy.TOKEN_PATH)
    os.makedirs(os.path.dirname(token))
    with open(token, "w", encoding="utf-8") as fh:
        fh.write(SECRET)
    patcher = mock.patch.object(agy, "user_home", lambda: case.user)
    patcher.start()
    case.addCleanup(patcher.stop)
    # the session homes land here, so a test can see that every one was removed
    case.temp = os.path.join(case.tmp, "temp dir")
    os.makedirs(case.temp)
    patcher = mock.patch.object(tempfile, "tempdir", case.temp)
    patcher.start()
    case.addCleanup(patcher.stop)


class AgyMixin:
    def agy(self, *entries):
        self.scenario({"agy": list(entries)})
        idx = self.scenario_path + ".agy_idx"
        if os.path.isfile(idx):
            os.remove(idx)

    def sessions(self):
        return self.fake_calls("agy")

    def homes_left(self):
        return glob.glob(os.path.join(self.temp, agy.HOME_PREFIX + "*"))

    def request(self, **kw):
        values = dict(
            role="reviewer",
            prompt="Review the change.",
            schema_text='{"type": "object"}',
            model="gemini-4-carbon",
            fallback_model="",
            effort="medium",
            budget_usd=0.0,
            timeout_s=600,
            cwd=self.repo,
            raw_path=os.path.join(self.tmp, "review.raw.json"),
            may_write=["tests"],
            shell_allow=["git diff", "git log", "git show"],
            user_context=False,
            budget_tokens=BUDGET,
        )
        values.update(kw)
        return EngineRequest(**values)

    def engine(self):
        return agy.AgyEngine(agy_cfg())

    def user_config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def raw(self):
        with open(os.path.join(self.tmp, "review.raw.json"), encoding="utf-8") as fh:
            return fh.read()

    def logged(self, out):
        """What a command printed and what it wrote to the branch's log."""
        path = os.path.join(self.rdir(), "logs", "revali.log")
        text = out
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                text += fh.read()
        return text


class StubCase(AgyMixin, RepoCase):
    def setUp(self):
        super().setUp()
        use_fake_agy(self)


# ---- AC-1: registration, ladder, effort -------------------------------------------------


class Registered(unittest.TestCase):
    """AC-1"""

    def test_agy_is_an_engine_with_its_table(self):
        self.assertIn("agy", engines.available())
        cfg = load_project_config(ROOT, load_user_config())
        table = cfg.engines["agy"]
        self.assertEqual(table.tiers, ["gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"])
        self.assertEqual(table.helper_prefix, "")
        engine = engines.get_engine("agy", table)
        self.assertFalse(engine.priced)
        self.assertTrue(engine.token_budget)
        self.assertEqual(engine.co_author, "")
        self.assertEqual(engine.efforts, ("low", "medium", "high", "xhigh", "max"))

    def test_auto_with_a_claude_author(self):
        from revali import models

        tiers = agy_cfg().tiers
        ladders = [["haiku", "sonnet", "opus", "fable"]]
        reviewer = models.resolve(
            models.REVIEWER, "auto", "auto", "claude-opus-5-5", tiers, ladders
        )
        diagnoser = models.resolve(
            models.DIAGNOSER, "auto", "auto", "claude-opus-5-5", tiers, ladders
        )
        self.assertEqual(reviewer.model, "gemini-4-carbon")
        self.assertEqual(diagnoser.model, "gemini-4-neon")


class EffortAuto(unittest.TestCase):
    """AC-1, the levels"""

    def test_the_defaults(self):
        cfg = load_project_config(ROOT, load_user_config())
        self.assertEqual((cfg.review.effort, cfg.validate.effort), ("auto", "auto"))
        claude = engines.get_engine("claude", cfg.engines["claude"])
        self.assertEqual(claude.effort_for("auto", "opus"), "high")
        self.assertEqual(claude.effort_for("auto", "claude-fable-5"), "high")
        engine = engines.get_engine("agy", cfg.engines["agy"])
        self.assertEqual(engine.effort_for("auto", "gemini-4-carbon"), "medium")
        self.assertEqual(engine.effort_for("auto", "gemini-4-neon"), "high")
        self.assertEqual(engine.effort_for("auto", "gemini-4-hydrogen"), "high")
        self.assertEqual(engine.effort_for("AUTO", "gemini-4-carbon"), "medium")
        self.assertEqual(engine.effort_for("low", "gemini-4-carbon"), "low")  # as written


# ---- AC-2, AC-3, AC-4, AC-5, AC-9: one session ------------------------------------------


class Session(StubCase):
    def first_line(self, **kw):
        self.agy({"structured_output": {}, "step_tokens": [10]})
        self.engine().run(self.request(**kw))
        return json.loads(self.sessions()[-1]["stdin"])["message"]["content"].split("\n")[0]

    def test_the_tool_policy_names_the_hooks_characters(self):
        """AC-9: the characters come from the hook, per platform"""
        line = self.first_line()
        for char in agy_hook.SHELL_CHARS.strip():
            self.assertIn("`%s`" % char, line)
        self.assertIn("`HEAD~1` works", line)
        self.assertIn("inside the repository", line)
        with mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.WINDOWS_CHARS):
            windows = self.first_line()
        self.assertIn("`HEAD~1` works; `^`, `@`, `,`, `%` are refused", windows)
        with mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.POSIX_CHARS):
            posix = self.first_line()
        self.assertIn("`HEAD~1` works)", posix)
        self.assertNotIn("are refused", posix)
        read_only = self.first_line(read_only=True, may_write=[], shell_allow=[])
        self.assertIn("No shell command may run in this session.", read_only)
        self.assertNotIn("HEAD~1", read_only)

    def test_the_prompt_goes_on_standard_input(self):
        """AC-2, AC-9"""
        self.agy({"structured_output": {"ok": True}, "step_tokens": [10]})
        prompt = "Review this. " + "x" * 40000  # past a Windows command line
        result = self.engine().run(self.request(prompt=prompt))
        self.assertEqual(result.data, {"ok": True})
        call = self.sessions()[0]
        self.assertNotIn(prompt, " ".join(call["argv"]))
        self.assertNotIn("-p", call["argv"])
        line = json.loads(call["stdin"])
        self.assertEqual(line["event"], "user")
        self.assertEqual(line["message"]["role"], "user")
        content = line["message"]["content"]
        self.assertTrue(content.startswith("Tool policy for this session:"), content[:200])
        self.assertTrue(content.endswith(prompt))
        self.assertIn("`git diff`", content.split("\n")[0])
        argv = call["argv"]
        for flag, value in (
            ("--input-format", "stream-json"),
            ("--output-format", "stream-json"),
            ("--model", "gemini-4-carbon"),
            ("--effort", "medium"),
            ("--print-timeout", "600s"),
        ):
            self.assertEqual(argv[argv.index(flag) + 1], value, flag)
        self.assertTrue(argv[argv.index("--json-schema") + 1].endswith(agy.SCHEMA_FILE))

    def test_a_model_with_its_effort_gets_no_effort_flag(self):
        """AC-1"""
        self.agy({"structured_output": {}, "step_tokens": [10]})
        self.engine().run(self.request(model="gemini-4-neon-xhigh", effort="high"))
        argv = self.sessions()[0]["argv"]
        self.assertNotIn("--effort", argv)
        self.assertEqual(argv[argv.index("--model") + 1], "gemini-4-neon-xhigh")

    def test_the_session_home(self):
        """AC-3"""
        own = os.path.join(self.user, *agy.INSTRUCTIONS_PATH)
        with open(own, "w", encoding="utf-8") as fh:
            fh.write("the user's own rules\n")
        self.agy({"structured_output": {}, "step_tokens": [10]})
        for user_context in (False, True):
            self.engine().run(self.request(user_context=user_context))
        without, with_own = self.sessions()
        for call in (without, with_own):
            self.assertTrue(call["home"].startswith(self.temp), call["home"])
            self.assertEqual(call["userprofile"], call["home"])
            self.assertEqual(call["no_update"], "true")
            self.assertEqual(call["token_sha256"], hashlib.sha256(SECRET.encode()).hexdigest())
            if os.name != "nt":
                self.assertEqual(call["token_mode"], "0o600")
            for name in (
                ".gemini/antigravity-cli/antigravity-oauth-token",
                ".gemini/config/hooks.json",
                agy.SETTINGS_FILE,
                agy.POLICY_FILE,
                agy.SCHEMA_FILE,
            ):
                self.assertIn(name, call["home_files"])
        self.assertNotIn(".gemini/GEMINI.md", without["home_files"])
        self.assertIn(".gemini/GEMINI.md", with_own["home_files"])
        self.assertNotEqual(without["home"], with_own["home"])
        self.assertEqual(self.homes_left(), [])

    def test_the_token_never_reaches_the_output(self):
        """AC-3"""
        self.agy({"structured_output": {}, "step_tokens": [10], "stderr": "some warning\n"})
        result = self.engine().run(self.request())
        self.assertNotIn(SECRET, result.raw)
        self.assertNotIn(SECRET, self.raw())
        self.agy({"status": "ERROR", "exit": 1, "stderr": 'AGY_ERROR: {"reason": "x"}\n'})
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request())
        self.assertNotIn(SECRET, cm.exception.message)
        self.assertNotIn(SECRET, self.raw())

    def test_not_logged_in(self):
        """AC-3"""
        os.remove(os.path.join(self.user, *agy.TOKEN_PATH))
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request())
        self.assertIn("agy is not logged in", cm.exception.message)
        self.assertEqual(self.sessions(), [])
        self.assertEqual(self.homes_left(), [])

    def test_the_settings(self):
        """AC-4"""
        self.agy({"structured_output": {}, "step_tokens": [10]})
        self.engine().run(self.request())
        self.engine().run(self.request(read_only=True, may_write=[], shell_allow=[]))
        reviewer, read_only = (c["settings"] for c in self.sessions())
        for settings in (reviewer, read_only):
            self.assertEqual(settings["agentMode"], "")
            self.assertEqual(settings["toolPermission"], "request-review")
            for rule in ("read_url(*)", "execute_url(*)", "mcp(*)"):
                self.assertIn(rule, settings["permissions"]["deny"])
        allow = reviewer["permissions"]["allow"]
        self.assertEqual(allow[:3], ["command(git diff)", "command(git log)", "command(git show)"])
        self.assertEqual(allow[3:], ["write_file(%s)" % os.path.join(self.repo, "tests")])
        self.assertNotIn("write_file(*)", reviewer["permissions"]["deny"])
        self.assertEqual(read_only["permissions"]["allow"], [])
        self.assertIn("write_file(*)", read_only["permissions"]["deny"])
        self.assertIn("command(*)", read_only["permissions"]["deny"])

    def test_the_hook_decides_each_call_and_its_denials_are_reported(self):
        """AC-5: every call goes through the command hooks.json names, from a temporary
        directory with a space in its name (the Windows runners' too); the calls a reviewer is
        meant to make pass, any other call and every read outside the repository do not"""
        from revali.review import SHELL_ALLOW

        self.assertIn(" ", self.temp)
        target = os.path.join(self.repo, "tests", "test_review_hook.py")
        allowed = [
            {"tool": "run_command", "args": {"CommandLine": "%s HEAD~1 -- src/calc.py" % p}}
            for p in SHELL_ALLOW
        ]
        allowed += [
            {"tool": "run_command", "args": {"CommandLine": "git diff main...HEAD"}},
            {"tool": "run_command", "args": {"CommandLine": "git log -3", "Cwd": self.repo}},
            {"tool": "read_file", "args": {"Path": "src/calc.py"}},
            {"tool": "read_file", "args": {"Path": os.path.join(self.repo, "src", "calc.py")}},
            {"tool": "list_dir", "args": {"Path": "."}},
            {"tool": "grep_search", "args": {"Path": "src", "Query": "def"}},
            {"tool": "find_by_name", "args": {"SearchDirectory": ".", "Pattern": "*.py"}},
            {"tool": "write_file", "args": {"Path": target}, "content": "# ok\n"},
            {"tool": "edit_file", "args": {"Path": "tests/test_review_hook.py"}, "content": "#\n"},
        ]
        denied = [
            {"tool": "run_command", "args": {"CommandLine": "ls -la"}},
            {"tool": "search_web", "args": {"query": "q"}},
            {"tool": "write_file", "args": {"Path": "src/calc.py"}, "content": "x"},
            {"tool": "read_file", "args": {"Path": os.path.join(self.tmp, "elsewhere.txt")}},
            {"tool": "read_file", "args": {"Path": os.path.join(self.user, *agy.TOKEN_PATH)}},
            {"tool": "list_dir", "args": {"Path": ".."}},
            {"tool": "grep_search", "args": {"Path": self.temp, "Query": "x"}},
        ]
        self.agy({"structured_output": {}, "step_tokens": [10], "calls": allowed + denied})
        before = self.read("src/calc.py")
        result = self.engine().run(self.request(shell_allow=list(SHELL_ALLOW)))
        call = self.sessions()[0]
        self.assertEqual(
            [d["decision"] for d in call["decisions"]],
            ["allow"] * len(allowed) + ["deny"] * len(denied),
            json.dumps(call["decisions"]),
        )
        self.assertEqual(call["policy"]["may_read"], [os.path.abspath(self.repo)])
        self.assertTrue(os.path.isfile(target))
        self.assertEqual(self.read("src/calc.py"), before)
        rows = [d for d in result.denials if d.get("source") == "hook"]
        self.assertEqual([d["tool"] for d in rows], [c["tool"] for c in denied])
        # the session homes' directory is outside the repository, so #142's read limit stops
        # it first; a root inside what may be read is the hook's own test
        self.assertIn("outside the repository", rows[-1]["reason"])

    def test_the_answer_and_its_count(self):
        """AC-7: tokens, no price"""
        self.agy(
            {
                "structured_output": {"verdict": "APPROVE"},
                "step_tokens": [100, 200],
                "total_tokens": 321,
                "model": "gemini-4-carbon-medium",
            }
        )
        result = self.engine().run(self.request())
        self.assertEqual(result.data, {"verdict": "APPROVE"})
        self.assertEqual((result.tokens, result.cost), (321, 0.0))
        self.assertEqual(result.model_actual, "gemini-4-carbon-medium")
        self.assertFalse(result.fallback)


# ---- AC-6, AC-7, AC-8: how a session ends -----------------------------------------------


class Ending(StubCase):
    def test_a_refusal_is_resumed_once(self):
        """AC-6"""
        self.agy(
            {"denied_actions": [{"action": "command"}], "step_tokens": [50]},
            {"structured_output": {"ok": 1}, "step_tokens": [70]},
        )
        result = self.engine().run(self.request())
        self.assertEqual(result.data, {"ok": 1})
        self.assertEqual(result.tokens, 120)
        first, second = self.sessions()
        self.assertNotIn("--conversation", first["argv"])
        self.assertIn("--conversation", second["argv"])
        message = json.loads(second["stdin"])["message"]["content"]
        self.assertIn("command", message)
        self.assertIn(agy.RESUMED, self.raw())

    def test_a_second_refusal_stops(self):
        """AC-6"""
        refused = {"denied_actions": [{"action": "write_file"}], "step_tokens": [40]}
        self.agy(refused, refused)
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request())
        self.assertIn("permission refusal (write_file)", cm.exception.message)
        self.assertEqual(cm.exception.tokens, 80)
        self.assertEqual(len(self.sessions()), 2)
        self.assertEqual(self.homes_left(), [])

    def test_the_token_budget_stops_the_session(self):
        """AC-7"""
        self.agy({"structured_output": {}, "step_tokens": [400, 400, 400, 400], "sleep_each": 1})
        started = time.monotonic()
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request(budget_tokens=1000))
        self.assertLess(time.monotonic() - started, 3.5)  # not the stub's 4 s
        self.assertIn("ran out of its token budget (1,000 tokens)", cm.exception.message)
        self.assertEqual(cm.exception.tokens, 1200)
        self.assertEqual(self.homes_left(), [])

    def test_agy_ends_it_at_its_timeout(self):
        """AC-8"""
        self.agy(
            {
                "status": "ERROR",
                "exit": 3,
                "finished_reason": "print_timeout",
                "error": "print timeout",
                "step_tokens": [900],
                "stderr": 'AGY_ERROR: {"status":"DEADLINE_EXCEEDED","reason":"print_timeout"}\n',
            }
        )
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request(timeout_s=1200))
        self.assertEqual(cm.exception.message, "reviewer session timed out after 20 minutes")
        self.assertEqual(cm.exception.tokens, 900)

    def test_revali_ends_it_at_its_timeout(self):
        """AC-8"""
        self.agy({"structured_output": {}, "step_tokens": [50], "sleep": 30})
        with mock.patch.object(agy, "KILL_MARGIN_S", 0):
            with self.assertRaises(Stop) as cm:
                self.engine().run(self.request(timeout_s=2))
        self.assertEqual(cm.exception.message, "reviewer session timed out after 0 minutes")
        self.assertEqual(cm.exception.tokens, 50)
        self.assertEqual(self.homes_left(), [])

    def test_a_cancel(self):
        """AC-8"""
        self.agy({"structured_output": {}, "step_tokens": [60], "sleep": 30})
        cancel = threading.Event()
        threading.Timer(1.5, cancel.set).start()
        with self.assertRaises(SessionCancelled) as cm:
            self.engine().run(self.request(cancel=cancel))
        self.assertEqual(cm.exception.tokens, 60)
        self.assertEqual(self.homes_left(), [])

    def test_another_error_quotes_agy(self):
        """AC-8"""
        line = 'AGY_ERROR: {"status":"RESOURCE_EXHAUSTED","reason":"quota"}'
        self.agy({"status": "ERROR", "exit": 1, "step_tokens": [5], "stderr": line + "\n"})
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request())
        self.assertIn("reviewer session failed (exit 1): " + line, cm.exception.message)
        self.assertIn(os.path.join(self.tmp, "review.raw.json"), cm.exception.message)
        self.assertEqual(cm.exception.tokens, 5)
        self.assertEqual(self.homes_left(), [])


# ---- AC-7: no token budget --------------------------------------------------------------


class NoBudget(StubCase):
    def test_no_token_budget_stops_every_entry(self):
        """AC-7"""
        self.user_config('[review]\nengine = "agy"\n')
        for argv in (["preflight"], ["run", "--dry-run"], ["run", "--foreground"]):
            with self.subTest(argv=argv):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_ERROR, out)
                self.assertIn("review.budget_tokens is 0, but the agy engine reports tokens", out)
        self.assertEqual(self.sessions(), [])


# ---- AC-1, AC-10: a whole run -----------------------------------------------------------


class WholeRun(StubCase):
    def test_a_run_reviewed_by_agy(self):
        self.user_config('[review]\nengine = "agy"\nbudget_tokens = %d\n' % BUDGET)
        self.agy(
            {
                "structured_output": approve_response(),
                "step_tokens": [1000, 2345],
                "model": "gemini-4-carbon-medium",
                "calls": [
                    {
                        "tool": "write_file",
                        "args": {"Path": "tests/test_review_mul.py"},
                        "content": TEST_REVIEW_MUL,
                    }
                ],
            }
        )
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        argv = self.sessions()[0]["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "gemini-4-carbon")  # AC-1
        self.assertEqual(argv[argv.index("--effort") + 1], "medium")  # AC-1
        log = self.logged(out)
        self.assertIn("via agy (effort medium, budget 500,000 tokens, timeout 20 min)", log)
        message = git(["log", "-1", "--format=%B", "--", "tests"], self.repo)  # AC-10
        self.assertIn("Revali-Engine: agy", message)
        self.assertIn("Revali-Model: gemini-4-carbon-medium", message)
        self.assertNotIn("Co-Authored-By", message)
        state = State.load(self.rdir())
        self.assertEqual(state.tokens, 3345)
        self.assertIn("r1 3,345 tokens", cost_per_round(state))  # read in tokens (#140)
        self.assertEqual(self.homes_left(), [])


# ---- AC-1: the bench records the level a session ran at ---------------------------------


class BenchTokens(AgyMixin, BenchCase):
    """AC-1: review_bench runs a case on agy at its resolved level"""

    def setUp(self):
        super().setUp()
        use_fake_agy(self)
        self.user_config('[review]\nengine = "agy"\nbudget_tokens = 4000\n')

    def test_a_token_case_is_counted_in_tokens(self):
        self.make_case("a-agy")
        self.agy({"structured_output": answer(finding()), "step_tokens": [1500, 1000]})
        code, out, cases, results = self.run_bench("--budget-tokens", "10000")
        self.assertEqual(code, 0, out)
        r = cases["a-agy"]
        self.assertEqual(r["outcome"], "caught-strict")
        self.assertEqual((r["tokens"], r["charged_tokens"], r["cost"]), (2500, 2500, 0.0))
        self.assertEqual(r["effort"], "medium")  # AC-1: resolved, never "auto"
        self.assertEqual(results["budget_tokens"], 10000)
        self.assertIn("; tokens 2,500;", out)


class PromptVersion(unittest.TestCase):
    """AC-9"""

    def test_bumped_and_the_policy_is_the_engines_own(self):
        self.assertEqual(PROMPT_VERSION, "25")
        with open(os.path.join(ROOT, "prompts", "review.md"), encoding="utf-8") as fh:
            self.assertNotIn("Tool policy for this session", fh.read())


if __name__ == "__main__":
    unittest.main()
