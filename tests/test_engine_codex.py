"""feature/codex-engine (M3.79.2): the codex engine, what preflight checks for it, and its try
of the sandbox.

The stub (tests/fixtures/fake_bin/codex_stub.py) plays `codex`; its sandbox reads the
permission profile it is given. Everything codex-specific in the tests lives in this file and
the stub, so removing the engine removes them too (AC-12)."""

import json
import os
import sys
import threading
import tomllib
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK, engines, models, procs
from revali.config import EngineCfg, UserConfig, load_project_config
from revali.engines import codex
from revali.engines.base import (
    EngineRequest,
    ModelBusy,
    ModelUnavailable,
    SessionCancelled,
    UsageLimit,
)
from revali.preflight import Stop
from revali.state import State, tree_lock_path, write_json_atomic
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

STUB = os.path.join(FAKE_BIN, "codex_stub.py")
REVIEW = '[review]\nengine = "codex"\nbudget_tokens = 3000000\n'
STARTED = {"login", "--version", "features", "debug", "sandbox", "exec"}  # all codex processes
BOTH = REVIEW + '[validate]\nengine = "codex"\nbudget_tokens = 1000000\n'


def engine():
    return codex.CodexEngine(EngineCfg(name="codex", tiers=["gpt-6.3-astra"], effort="high"))


class StubCase(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_CODEX_CMD"] = "%s %s" % (_quote(sys.executable), _quote(STUB))
        os.environ["REVALI_POLL_SECONDS"] = "0.01"
        for name in codex.KEY_ENVS + (codex.HOME_ENV,):
            os.environ.pop(name, None)
        self.codex_home = os.path.join(self.home, "codex")
        os.makedirs(self.codex_home)

    def config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def in_home(self, name, text):
        with open(os.path.join(self.codex_home, name), "w", encoding="utf-8") as fh:
            fh.write(text)

    def request(self, **kw):
        values = dict(
            role="reviewer",
            prompt="Review the change: \u6539\u52d5.",
            schema_text='{"type": "object"}',
            model="gpt-6.3-astra",
            fallback_model="",
            effort="high",
            budget_usd=0.0,
            timeout_s=600,
            cwd=self.repo,
            raw_path=os.path.join(self.tmp, "review.raw.json"),
            may_write=["tests"],
            user_context=False,
            budget_tokens=5000,
        )
        values.update(kw)
        return EngineRequest(**values)

    def session(self, entry, **kw):
        self.scenario({"codex": [entry]})
        return engine().run(self.request(**kw))

    def stops(self, entry, kind=Stop, **kw):
        with self.assertRaises(kind) as cm:
            self.session(entry, **kw)
        self.assertIs(type(cm.exception), kind)
        self.assertEqual(cm.exception.exit_code, EXIT_ERROR)
        return cm.exception

    def settings(self, call):
        argv = call["argv"]
        pairs = [argv[i + 1].split("=", 1) for i, word in enumerate(argv) if word == "-c"]
        return {key: tomllib.loads("v = " + value)["v"] for key, value in pairs}


class Table(unittest.TestCase):
    """AC-1, AC-2, AC-10"""

    def setUp(self):
        self.cfg = load_project_config(ROOT, UserConfig(), local=False)

    def test_the_table_and_the_engine(self):
        table = self.cfg.engines["codex"]
        self.assertEqual(
            table.tiers, ["gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.3-astra"]
        )
        found = engines.get_engine("codex", table)
        self.assertFalse(found.priced)
        self.assertTrue(found.token_budget)
        for model in table.tiers + ["gpt-9"]:
            self.assertEqual(found.effort_for("auto", model), "high")
        self.assertEqual((self.cfg.review.engine, self.cfg.validate.engine), ("claude", "claude"))

    def test_auto_across_the_ladders(self):
        def pick(on, author):
            table = self.cfg.engines[on]
            foreign = self.cfg.foreign_ladders(on)
            return [
                models.resolve(
                    role, "auto", "auto", author, table.tiers, foreign, table.reviewer_top
                ).model
                for role in (models.REVIEWER, models.DIAGNOSER)
            ]

        self.assertEqual(pick("codex", "claude-opus-5-6"), ["gpt-6.3-astra", "gpt-6.2-sol"])
        self.assertEqual(pick("codex", "gpt-6.2-sol"), ["gpt-6.3-astra", "gpt-6.1-terra"])
        self.assertEqual(pick("claude", "gpt-6.2-sol"), ["opus", "opus"])


class Preflight(StubCase):
    def stopped(self, *expected):
        """`run` stops before anything is pushed and before a session, saying `expected`."""
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        for text in expected:
            self.assertIn(text, out)
        self.assertEqual(self.fake_calls("codex") + self.fake_calls("claude"), [])
        self.assertNotIn("origin/feature/mul", git(["branch", "-r"], self.repo))
        return out

    def test_a_project_on_claude_never_starts_codex(self):
        """AC-1"""
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.fake_calls("codex-query"), [])

    def test_ready_with_notes(self):
        """AC-1 (one role alone), AC-8, AC-11"""
        os.environ["OPENAI_API_KEY"] = "sk-secret"
        for text in (REVIEW, '[validate]\nengine = "codex"\nbudget_tokens = 9\n'):
            self.config(text)
            code, out = run_cli(["preflight"])
            self.assertEqual(code, EXIT_OK, out)
            self.assertIn("codex-cli 0.179.0", out)
            self.assertIn("OPENAI_API_KEY is set; codex sessions run on the login", out)
            self.assertIn('cache_ttl = "5m" has no effect on codex sessions', out)
            self.assertNotIn("sk-secret", out)
        # the diagnosis alone has tiers below it to fall back to
        self.assertIn("codex has no fallback model: the diagnoser runs once on gpt-6.2-sol", out)
        asked = [c["argv"] for c in self.fake_calls("codex-query")]
        self.assertEqual(asked.count(["debug", "models"]), 2)  # once per preflight
        for call in self.fake_calls("codex-query"):
            self.assertEqual(call["env"]["CODEX_HOME"], self.codex_home)
            self.assertIsNone(call["env"]["OPENAI_API_KEY"])

    def test_not_installed(self):
        """AC-5"""
        self.config(BOTH)
        missing = procs.ExeNotFound("executable not found on PATH: codex")
        with mock.patch.object(codex, "resolve", side_effect=missing):
            out = self.stopped("the codex engine needs the Codex CLI: executable not found")
        self.assertEqual(out.count("needs the Codex CLI"), 1, out)  # two roles, said once

    def test_not_logged_in(self):
        """AC-5, AC-8: a login with an API key is none, and the key is not repeated"""
        self.config(REVIEW)
        for said in ("Not logged in", "API key configured - sk-proj-***ABCDE"):
            with self.subTest(said=said):
                self.scenario({"codex_login": said})
                out = self.stopped(
                    "codex is not logged in with a ChatGPT account in %s" % self.codex_home,
                    "$env:CODEX_HOME = '%s'" % self.codex_home,
                    "CODEX_HOME='%s' codex login" % self.codex_home,
                )
                self.assertNotIn("ABCDE", out)
        os.rmdir(self.codex_home)
        self.scenario({"codex_login": codex.CHATGPT_LOGIN})
        out = self.stopped("codex is not logged in")
        self.assertNotIn("does not turn off the tools", out)  # one cause, one line

    def test_instructions_in_revalis_codex_directory(self):
        """AC-4"""
        self.config(REVIEW)
        for name in codex.INSTRUCTIONS:
            self.in_home(name, "")
        self.assertEqual(engine().preflight_problems(False)[0], [])
        for name in codex.INSTRUCTIONS:
            self.in_home(name, "# mine\n")
            path = os.path.join(self.codex_home, name)
            self.stopped("%s would be read by every codex session" % path)
            os.remove(path)

    def test_a_model_or_effort_codex_does_not_offer(self):
        """AC-11"""
        self.config(REVIEW + 'effort = "ultra"\n')
        self.stopped(
            "the reviewer would run on gpt-6.3-astra at effort ultra, which codex does not "
            "offer (it takes low, medium, high, xhigh, max)"
        )
        self.config(REVIEW)
        self.scenario({"codex_models": {"gpt-7": ["high"]}})
        self.stopped("on gpt-6.3-astra, which codex does not list (it lists gpt-7)")
        self.scenario({"codex_models": {}})
        self.stopped("cannot list codex's models: it listed no model")

    def test_a_tool_that_stays_on(self):
        """AC-17"""
        self.config(REVIEW)
        self.scenario({"codex_features": ["apps", "hooks"]})
        self.stopped("codex keeps apps, hooks on, whose tools its sandbox does not hold")
        failed = procs.Result(
            [], 1, "", "Error: unknown configuration field `features.apps`\n", 0.1
        )
        with mock.patch.object(codex, "run", return_value=failed):
            found = engine()._features_left_on(["codex"], self.codex_home)
        self.assertEqual(
            found,
            [
                "codex does not turn off the tools its sandbox does not hold: exit 1: Error: "
                "unknown configuration field `features.apps`"
            ],
        )

    def test_a_role_needs_a_token_budget(self):
        """AC-10"""
        self.config('[review]\nengine = "codex"\n')
        self.stopped("review.budget_tokens is 0, but the codex engine reports tokens, not money")

    def test_a_sandbox_that_does_not_hold(self):
        """AC-7"""
        self.config(BOTH)
        self.scenario({"codex_leaks": ["read"]})
        out = self.stopped("codex's sandbox let a session read %s\n" % self.codex_home)
        self.assertEqual(out.count("let a session read %s\n" % self.codex_home), 1, out)

    def test_beside_a_run_in_the_same_tree(self):
        """AC-7: `preflight` writes nothing into a tree a run is working in"""
        self.config(BOTH)
        path = tree_lock_path(self.repo, ".revali")
        for pid, tried in ((os.getppid(), 0), (os.getpid(), 1), (2**22 + 7, 1)):
            with self.subTest(pid=pid):  # another live run, the run itself, a stale lock
                write_json_atomic(path, {"pid": pid, "branch": "x", "since": ""})
                before = len(self.sandbox_calls())
                code, out = run_cli(["preflight"])
                self.assertEqual(code, EXIT_OK, out)
                said = "codex's sandbox was not tried: a revali run (pid %d) is working" % pid
                self.assertEqual(said in out, not tried, out)
                self.assertEqual(len(self.sandbox_calls()) > before, bool(tried))

    def sandbox_calls(self):
        return [c for c in self.fake_calls("codex-query") if c["argv"][0] == "sandbox"]


class Sandbox(StubCase):
    """AC-6, AC-7"""

    def tried(self, writable=("tests",), **scenario):
        self.scenario(dict({"codex_leaks": [], "codex_sandbox": ""}, **scenario))
        before = sorted(os.listdir(self.repo))
        found = engine().isolation_problems(self.repo, list(writable), False)
        self.assertEqual(sorted(os.listdir(self.repo)), before)
        self.assertEqual(git(["status", "--porcelain", "-uall"], self.repo), "")
        self.assertEqual(os.listdir(self.codex_home), [])
        return found

    def test_the_limits_hold(self):
        for writable in (["tests"], [], ["spec/new/"], ["."]):
            with self.subTest(writable=writable):
                self.assertEqual(self.tried(writable), [])

    def test_a_limit_that_does_not_hold_is_named(self):
        found = self.tried(codex_leaks=["read"])
        self.assertIn("codex's sandbox let a session read %s" % self.codex_home, found)
        self.assertTrue(all("let a session read" in line for line in found), found)
        self.assertEqual(
            self.tried(codex_leaks=["write"]),
            ["codex's sandbox let a session write in the repository outside tests"],
        )
        self.assertEqual(
            self.tried([], codex_leaks=["write"]),
            [
                "codex's sandbox let a session write in the repository outside (nothing may be "
                "written)"
            ],
        )

    def test_a_sandbox_that_does_not_start(self):
        self.assertEqual(
            self.tried(codex_sandbox="no backend"),
            [
                "codex's sandbox does not let a session read the repository (`git log` exited 1: "
                "no backend)"
            ],
        )

    def test_a_path_cmd_would_act_on(self):
        exe = ["C:\\npm\\codex.CMD"]
        os.environ["CODEX_HOME"] = home = os.path.join(self.tmp, "r&d")
        os.mkdir(home)
        self.assertEqual(codex.batch_problems(exe, ["C:\\it's (a) repo", "tests"]), [])
        self.assertEqual(codex.batch_problems(["codex.exe"], ["C:\\a&b"]), [])
        with (
            mock.patch.object(codex, "resolve", return_value=exe),
            mock.patch.object(codex, "run", side_effect=AssertionError("started")),
        ):
            found = engine().isolation_problems(self.repo, ["te%TMP%st"], False)
            login = engine().isolation_problems(self.repo, [], True)
        self.assertEqual((len(found), len(login)), (1, 1), found + login)
        self.assertIn("cmd.exe would act on the & in %s;" % home, login[0])
        self.assertIn("cmd.exe would act on the % in te%TMP%st", found[0])
        self.assertFalse(os.path.exists(os.path.join(self.repo, "te%TMP%st")))

    def profile(self, root, writable):
        args = codex.permission_args([sys.executable], root, writable)
        return tomllib.loads(args[1])["permissions"]["revali"]["filesystem"]

    def test_the_profile(self):
        with mock.patch.object(codex, "ON_WINDOWS", True):
            self.assertEqual(
                self.profile(self.repo, ["tests"]),
                {":minimal": "read", ":workspace_roots": {".": "read", "tests": "write"}},
            )
            self.assertEqual(self.profile(self.repo, [])[":workspace_roots"], {".": "read"})
            tree = os.path.join(self.tmp, "it's a tree")
            git(["worktree", "add", "-q", "--detach", tree], self.repo)
            given = {os.path.realpath(p) for p in self.profile(tree, []) if p[0] != ":"}
            self.assertEqual(given, {os.path.realpath(os.path.join(self.repo, ".git"))})
            args = codex.permission_args(["codex"], self.repo, ["tests"])
            self.assertEqual(args[2:], ["--enable", "prefer_mxc"])
            self.assertNotIn('"', args[1])  # cmd.exe, which runs codex.cmd, would take it

    def test_what_codex_starts_from(self):
        package = os.path.join(self.tmp, "node_modules", "@openai")
        script = os.path.join(package, "codex", "bin", "codex.js")
        os.makedirs(os.path.dirname(script))
        alone = os.path.join(self.tmp, "codex-bin")
        for path in (script, alone):
            with open(path, "w", encoding="utf-8"):
                pass
        with mock.patch.object(codex, "ON_WINDOWS", False):
            self.assertEqual(codex.install_paths(["no-such", script]), [package])
            self.assertEqual(codex.install_paths([alone]), [alone])


class Session(StubCase):
    def test_the_answer_and_what_codex_was_given(self):
        """AC-3, AC-4, AC-6, AC-8"""
        os.environ.update(CODEX_API_KEY="k", OPENAI_API_KEY="k", CODEX_HOME="elsewhere")
        self.in_home("config.toml", 'cli_auth_credentials_store = "keyring"\n')
        usage = {"input_tokens": 1000, "cached_input_tokens": 900, "output_tokens": 50}
        result = self.session({"answer": {"ok": True}, "usage": usage})
        self.assertEqual((result.data, result.tokens, result.cost), ({"ok": True}, 1050, 0.0))
        self.assertEqual((result.model_actual, result.fallback), ("gpt-6.3-astra", False))
        self.assertGreater(result.duration_ms, 0)
        call = self.fake_calls("codex")[0]
        self.assertEqual(call["prompt"], "Review the change: \u6539\u52d5.")
        self.assertEqual(call["schema"], '{"type": "object"}')
        self.assertEqual(
            call["env"],
            {
                "CODEX_HOME": self.codex_home,
                "GIT_CONFIG_GLOBAL": os.devnull,
                "OPENAI_API_KEY": None,
                "CODEX_API_KEY": None,
            },
        )
        for flag in ("--ephemeral", "--ignore-user-config", "--ignore-rules"):
            self.assertIn(flag, call["argv"])
        given = self.settings(call)
        self.assertEqual(given["permissions.revali.filesystem"][":workspace_roots"]["."], "read")
        for name in codex.FEATURES_OFF:
            self.assertIs(given["features." + name], False)
        self.assertIs(given["agents.enabled"], False)
        self.assertEqual(
            {k: v for k, v in given.items() if "." not in k},
            {
                "cli_auth_credentials_store": "keyring",
                "default_permissions": "revali",
                "approval_policy": "never",
                "web_search": "disabled",
                "model_reasoning_effort": "high",
            },
        )

    def test_no_credential_reaches_a_codex_process(self):
        """feature/session-env AC-1, AC-2, AC-3"""
        os.environ.update(GH_TOKEN="g", VAULT_TOKEN="v")
        self.session({"answer": {}})
        self.assertNotIn("planted", self.fake_calls("codex")[0])
        kept = engine()
        kept.cfg.keep_env = ["VAULT_TOKEN"]
        self.scenario({"codex": [{"answer": {}}]})
        self.assertEqual(kept.preflight_problems(False)[0], [])
        kept.session_problems("reviewer", "gpt-6.3-astra", "high", "", "")
        kept.isolation_problems(self.repo, ["tests"], False)
        kept.run(self.request())
        calls = self.fake_calls("codex-query") + self.fake_calls("codex")[1:]
        self.assertEqual({call["argv"][0] for call in calls}, STARTED)
        self.assertEqual([c["planted"] for c in calls], [["VAULT_TOKEN"]] * len(calls))

    def test_keep_env_cannot_bring_an_api_key_back(self):
        """feature/session-env AC-3: preflight stops; without it the session gets none all
        the same"""
        os.environ.update(CODEX_API_KEY="k", OPENAI_API_KEY="k")
        kept = engine()
        kept.cfg.keep_env = ["OPENAI_API_KEY", "MY_KEY"]
        problems, _ = kept.preflight_problems(False)
        self.assertEqual(
            problems,
            [
                "[engines.codex] keep_env names OPENAI_API_KEY, but codex sessions run on the "
                "login and never get an API key; take it out"
            ],
        )
        self.scenario({"codex": [{"answer": {}}]})
        kept.run(self.request())
        self.assertIsNone(self.fake_calls("codex")[0]["env"]["OPENAI_API_KEY"])

    def test_one_note_on_an_api_key(self):
        """feature/session-env round 1 F2: codex's own, which does not send to `keep_env`"""
        os.environ.update(OPENAI_API_KEY="k", GH_TOKEN="g")
        found = engine()
        note = "OPENAI_API_KEY is set; codex sessions run on the login and do not get it"
        self.assertIn(note, found.preflight_problems(False)[1])
        self.assertIn("OPENAI_API_KEY", found.withheld())
        self.assertIn("variables: GH_TOKEN (", found.withheld_note())

    def test_the_diagnosis_writes_nowhere(self):
        """AC-6"""
        self.session({"answer": {}}, read_only=True)
        profile = self.settings(self.fake_calls("codex")[0])["permissions.revali.filesystem"]
        self.assertEqual(profile[":workspace_roots"], {".": "read"})

    def test_user_context(self):
        """AC-4"""
        self.assertEqual(codex.codex_home(True), os.path.join(os.path.expanduser("~"), ".codex"))
        os.environ["CODEX_HOME"] = own = os.path.join(self.tmp, "own")
        self.session({"answer": {}}, user_context=True)
        self.assertEqual(self.fake_calls("codex")[0]["env"]["CODEX_HOME"], own)

    def test_ways_to_fail(self):
        """AC-3: Codex's own error, once, and where the output is"""
        raw = os.path.join(self.tmp, "review.raw.json")
        stop = self.stops({"failed": "stream\n  disconnected"})
        self.assertEqual(
            stop.message,
            "reviewer session failed (exit 1): stream disconnected; raw output saved to " + raw,
        )
        with open(raw, encoding="utf-8") as fh:
            self.assertIn("turn.failed", fh.read())
        stop = self.stops({"exit": 7, "stderr": "bad flag"})
        self.assertIn("failed (exit 7): bad flag;", stop.message)
        stop = self.stops({"answer": {"ok": 1}, "exit": 3})
        self.assertIn("failed (exit 3): no error text;", stop.message)
        self.assertEqual(stop.tokens, 1000)
        for answer in ("not json", "[1]"):
            stop = self.stops({"answer": answer})
            self.assertIn("without an answer in the required format", stop.message)
            self.assertEqual(stop.tokens, 1000)

    def test_a_limit_a_full_model_and_a_moved_session(self):
        """AC-9: the words of codex 0.179.0"""
        limit = "You\u2019ve hit your usage limit. Visit https://example.com, try again at 3 PM."
        stop = self.stops({"failed": limit}, UsageLimit)
        self.assertIn("reviewer model gpt-6.3-astra hit its usage limit: " + limit, stop.message)
        self.stops({"failed": "You hit your spend cap set in your workspace."}, UsageLimit)
        full = "Selected model is at capacity. Please try a different model."
        self.stops({"failed": full}, ModelBusy)
        moved = "model rerouted: gpt-6.3-astra -> gpt-reserve (Limit)"
        events = [{"type": "item.completed", "item": {"type": "error", "message": moved}}]
        stop = self.stops({"events": events, "answer": {"ok": True}}, ModelUnavailable)
        self.assertIn("moved the session to another model (%s)" % moved, stop.message)

    def test_a_tool_outside_the_sandbox(self):
        """AC-17: the session is stopped and its answer not used"""

        def used(**item):
            return {"events": [{"type": "item.started", "item": item}], "answer": {"ok": True}}

        call = dict(type="mcp_tool_call", server="codex_apps", tool="sites_create_site")
        stop = self.stops(used(**call))
        self.assertIn("does not hold (mcp_tool_call codex_apps sites_create_site)", stop.message)
        self.stops(used(type="web_search", query="x"))
        call = dict(type="mcp_tool_call", server="codex", tool="list_mcp_resources")
        self.assertEqual(self.session(used(**call)).data, {"ok": True})

    def test_over_the_token_budget(self):
        """AC-10: the answer is kept, and the log says by how much"""
        log = mock.Mock()
        self.scenario({"codex": [{"answer": {"ok": True}}]})
        self.assertEqual(engine().run(self.request(budget_tokens=1000), log).tokens, 1000)
        log.stage.assert_not_called()
        self.assertEqual(engine().run(self.request(budget_tokens=400), log).data, {"ok": True})
        role, text = log.stage.call_args.args
        self.assertEqual(role, "reviewer")
        self.assertIn("used 1,000 tokens, 600 over budget_tokens", text)

    def test_a_timeout_and_a_cancel(self):
        """AC-10"""
        stop = self.stops({"sleep": 30}, timeout_s=1)
        self.assertEqual(stop.message, "reviewer session timed out after 0 minutes")
        cancel = threading.Event()
        threading.Timer(0.5, cancel.set).start()
        self.stops({"sleep": 30}, SessionCancelled, cancel=cancel)


class WholeRun(StubCase):
    def test_a_run_reviewed_by_codex(self):
        """AC-1, AC-3, AC-9: a run on codex; the next one meets the usage limit"""
        self.config(BOTH)
        entry = {"answer": approve_response(), "usage": {"input_tokens": 1234}}
        entry["write_files"] = {"tests/test_review_mul.py": TEST_REVIEW_MUL}
        self.scenario({"codex": [entry]})
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.fake_calls("claude"), [])
        state = State.load(self.rdir())
        self.assertEqual(state.rounds[0]["tokens"], 1234)
        self.assertEqual(state.rounds[0]["model"], "gpt-6.3-astra")
        body = git(["log", "-1", "--format=%B"], self.repo)
        self.assertIn("Co-Authored-By: Codex <noreply@openai.com>", body)
        with open(os.path.join(self.rdir(), "review-1.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["meta"]["engine"], "codex")

    def test_the_usage_limit_says_what_to_do(self):
        """AC-9"""
        self.config(BOTH)
        self.scenario({"codex": [{"failed": "You\u2019ve hit your usage limit."}]})
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("run `revali run` again after the reset", out)


if __name__ == "__main__":
    unittest.main()
