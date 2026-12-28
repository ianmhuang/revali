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
import unittest
from unittest import mock

from revali import EXIT_OK, PROMPT_VERSION, engines
from revali.config import EngineCfg, UserConfig, load_project_config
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
        tiers=["gemini-helium", "gemini-4-carbon", "gemini-4-neon"],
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
    # the token file is the login unless a test says otherwise: a Windows host where agy is
    # logged in has the Credential Manager entry, which would win over it
    patcher = mock.patch.object(agy, "windows_login", lambda: False)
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
        cfg = load_project_config(ROOT, UserConfig(), local=False)  # not the machine's files
        table = cfg.engines["agy"]
        self.assertEqual(table.tiers, ["gemini-helium", "gemini-4-carbon", "gemini-4-neon"])
        self.assertEqual(table.retired_tiers, ["gemini-4-hydrogen"])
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
        self.assertEqual(reviewer.model, "gemini-4-neon")
        self.assertEqual(diagnoser.model, "gemini-4-carbon")


class EffortAuto(unittest.TestCase):
    """AC-1, the levels"""

    def test_the_defaults(self):
        cfg = load_project_config(ROOT, UserConfig(), local=False)  # not the machine's files
        self.assertEqual((cfg.review.effort, cfg.validate.effort), ("auto", "auto"))
        claude = engines.get_engine("claude", cfg.engines["claude"])
        self.assertEqual(claude.effort_for("auto", "opus"), "high")
        self.assertEqual(claude.effort_for("auto", "claude-fable-5"), "high")
        engine = engines.get_engine("agy", cfg.engines["agy"])
        self.assertEqual(engine.effort_for("auto", "gemini-4-carbon"), "medium")
        self.assertEqual(engine.effort_for("auto", "gemini-4-neon"), "high")
        self.assertEqual(engine.effort_for("auto", "gemini-helium"), "high")
        self.assertEqual(engine.effort_for("auto", "gemini-4-hydrogen"), "high")  # by name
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
        # feature/agy-windows-login AC-5: ^ and % pass on Windows now
        self.assertIn("`HEAD~1` works; `@`, `,` are refused", windows)
        self.assertIn("`^`", windows)
        self.assertIn("`%`", windows)
        with mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.POSIX_CHARS):
            posix = self.first_line()
        self.assertIn("`HEAD~1` works)", posix)
        self.assertNotIn("are refused", posix)
        # round 1 F1: the writing tools a Reviewer has, and every reading tool the hook allows
        self.assertIn("Write files with write_file or edit_file, only under `tests`.", line)
        self.assertIn("(%s)" % ", ".join(agy_hook.FILE_TOOLS), line)
        self.assertTrue(line.endswith("Any other tool is refused."), line)
        read_only = self.first_line(read_only=True, may_write=[], shell_allow=[])
        self.assertIn("No shell command may run in this session.", read_only)
        self.assertIn("No file may be written in this session.", read_only)
        self.assertNotIn("HEAD~1", read_only)
        self.assertNotIn("write_file", read_only)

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
        ):
            self.assertEqual(argv[argv.index(flag) + 1], value, flag)
        self.assertTrue(argv[argv.index("--json-schema") + 1].endswith(agy.SCHEMA_FILE))
        # the session's 600 s, rounded up
        self.assertEqual(argv[argv.index("--print-timeout") + 1], "600s")

    def test_no_credential_reaches_an_agy_process(self):
        """feature/session-env AC-1, AC-2, AC-3"""
        os.environ.update(GH_TOKEN="g", VAULT_TOKEN="v")
        for keep, given in (([], None), (["VAULT_TOKEN"], ["VAULT_TOKEN"])):
            self.agy({"structured_output": {}, "step_tokens": [10]})
            engine = self.engine()
            engine.cfg.keep_env = keep
            engine.preflight_problems(False)
            engine.session_problems("reviewer", "gemini-4-carbon", "medium", "", "")
            engine.run(self.request())
            calls = self.fake_calls("agy-query")[-2:] + self.sessions()[-1:]
            self.assertEqual([c["argv"][0] for c in calls[:2]], ["--version", "models"])
            self.assertEqual([c.get("planted") for c in calls], [given] * 3)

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
        """AC-3, round 1 F5: not even where agy echoes it, the file's text or a token from its
        JSON, on standard error or standard output"""
        access = "ya29.access-token-value-0123456789"
        cases = [(SECRET, SECRET), (json.dumps({"access_token": access, "expiry": 1}), access)]
        for content, echoed in cases:
            with open(os.path.join(self.user, *agy.TOKEN_PATH), "w", encoding="utf-8") as fh:
                fh.write(content)
            for entry in (
                {"status": "ERROR", "exit": 1, "stderr": "auth failed for %s\n" % echoed},
                {"exit": 1, "raw_stdout": "x %s\n" % echoed},
            ):
                with self.subTest(echoed=echoed, entry=sorted(entry)):
                    self.agy(entry)
                    with self.assertRaises(Stop) as cm:
                        self.engine().run(self.request())
                    self.assertNotIn(echoed, cm.exception.message)
                    self.assertNotIn(echoed, self.raw())
                    self.assertIn(agy.REDACTED, self.raw())

    def test_a_home_that_cannot_be_removed_is_reported(self):
        """AC-3, round 1 F3: the token copy goes first; what is left is named in the log"""
        self.agy({"structured_output": {}, "step_tokens": [10]})
        log = mock.Mock()
        with mock.patch.object(agy.shutil, "rmtree"):
            self.engine().run(self.request(), log)
        (home,) = self.homes_left()
        self.addCleanup(agy.remove_home, home)
        self.assertFalse(os.path.exists(os.path.join(home, *agy.TOKEN_PATH)))
        said = [c.args[1] for c in log.stage.call_args_list]
        self.assertIn(
            "reviewer session home %s could not be removed; delete it by hand" % home, said
        )
        # round 2 F3: also when filling the home fails
        log = mock.Mock()
        with (
            mock.patch.object(agy.shutil, "rmtree"),
            mock.patch.object(agy, "_write_json", side_effect=OSError("disk full")),
        ):
            with self.assertRaises(OSError):
                self.engine().run(self.request(), log)
        (home,) = [h for h in self.homes_left() if h != home]
        self.addCleanup(agy.remove_home, home)
        self.assertFalse(os.path.exists(os.path.join(home, *agy.TOKEN_PATH)))
        self.assertIn("could not be removed", log.stage.call_args.args[1])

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


# ---- AC-7, AC-8: how a session ends -----------------------------------------------------


class Ending(StubCase):
    def test_a_resumed_turn_gets_what_is_left_of_the_timeout(self):
        """AC-8, round 1 F2: the timeout is the session's, not each turn's. The engine's clock
        is the test's (round 2 F1), so a slow runner cannot change the outcome: it reads the
        deadline, the first turn's time, what is left after it, the resumed turn's time."""

        def clock(*readings):
            return mock.patch.object(
                agy, "time", mock.Mock(monotonic=mock.Mock(side_effect=readings))
            )

        refused = {"denied_actions": [{"action": "command"}], "step_tokens": [30]}
        self.agy(refused, {"structured_output": {}, "step_tokens": [10]})
        with clock(100, 100, 102.5, 102.5):
            self.engine().run(self.request(timeout_s=5))
        first, second = (c["argv"] for c in self.sessions())
        self.assertEqual(first[first.index("--print-timeout") + 1], "5s")
        self.assertEqual(second[second.index("--print-timeout") + 1], "3s")  # 2.5 rounded up
        # less than a second left: the session stops as timed out instead of resuming
        self.agy(refused)
        with clock(100, 100, 104.5), self.assertRaises(Stop) as cm:
            self.engine().run(self.request(timeout_s=5))
        self.assertEqual(cm.exception.message, "reviewer session timed out after 0 minutes")
        self.assertEqual(cm.exception.tokens, 30)
        self.assertEqual(len(self.sessions()), 3)
        self.assertEqual(self.homes_left(), [])

    def test_the_token_budget_stops_the_session(self):
        """AC-7: stopped at the third step, so the fourth's tokens never count"""
        self.agy({"structured_output": {}, "step_tokens": [400, 400, 400, 400], "sleep_each": 1})
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request(budget_tokens=1000))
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
        real = agy._Turn.line

        def line(turn, text):  # cancel once the step has been counted, not after a delay
            stop = real(turn, text)
            if turn.tokens:
                cancel.set()
            return stop

        with mock.patch.object(agy._Turn, "line", line):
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
        # round 1 F7: an AGY_ERROR line stops the session even beside a successful answer
        self.agy({"structured_output": {"ok": 1}, "step_tokens": [5], "stderr": line + "\n"})
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request())
        self.assertIn("reviewer session failed (exit 0): " + line, cm.exception.message)


# ---- AC-1, AC-10: a whole run -----------------------------------------------------------


class WholeRun(StubCase):
    def test_a_run_reviewed_by_agy(self):
        self.user_config('[review]\nengine = "agy"\nbudget_tokens = %d\n' % BUDGET)
        self.agy(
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
            }
        )
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        argv = self.sessions()[0]["argv"]
        self.assertEqual(argv[argv.index("--model") + 1], "gemini-4-neon")  # AC-1
        self.assertEqual(argv[argv.index("--effort") + 1], "high")  # AC-1
        log = self.logged(out)
        self.assertIn("via agy (effort high, budget 500,000 tokens, timeout 20 min)", log)
        message = git(["log", "-1", "--format=%B", "--", "tests"], self.repo)  # AC-10
        self.assertIn("Revali-Engine: agy", message)
        self.assertIn("Revali-Model: gemini-4-neon-high", message)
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
        self.assertEqual(r["effort"], "high")  # AC-1: resolved, never "auto"
        self.assertEqual(results["budget_tokens"], 10000)
        self.assertIn("; tokens 2,500;", out)


class PromptVersion(unittest.TestCase):
    """AC-9"""

    def test_bumped_and_the_policy_is_the_engines_own(self):
        self.assertGreaterEqual(int(PROMPT_VERSION), 25)
        with open(os.path.join(ROOT, "prompts", "review.md"), encoding="utf-8") as fh:
            self.assertNotIn("Tool policy for this session", fh.read())


if __name__ == "__main__":
    unittest.main()
