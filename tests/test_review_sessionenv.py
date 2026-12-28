"""Review tests for feature/session-env: what an engine's processes get of revali's environment.

AC-1: a session, and each question preflight asks an engine's CLI, goes without the variables
whose names have a credential's part between underscores, in any case; the other names stay.
AC-2: the claude engine keeps what Claude Code logs in with; agy and codex keep none, and codex
gets neither `OPENAI_API_KEY` nor `CODEX_API_KEY`.
AC-3: a name in an engine's `keep_env` reaches that engine's session.
AC-4: the session run again on the API key gets it as `ANTHROPIC_API_KEY`, and no session gets
the variable `api_key_env` names under its own name.
AC-7: no registered engine has a rule of its own, and the project's own check
(tests/test_engine_shared.py) fails once a registered engine's processes get a planted token.

No process is started: `run` and `run_stream`, which each engine calls itself, are replaced in
the engine's module. What a process would have got is what `procs.child_env` makes of the `env`
it was started with, which is what `procs.run` hands the process.
"""

import os
import tempfile
import unittest
from unittest import mock

from revali import engines
from revali.config import EngineCfg, UserConfig, load_project_config
from revali.engines import agy, base, claude, codex
from revali.engines.base import EngineRequest
from revali.preflight import Stop
from revali.procs import ProcTimeout, Result, child_env
from tests.helpers import ROOT
from tests.test_usage_limit import limit_payload

# AC-1's parts, each in a name of its own, and its three examples; one name in lower case
OUT = (
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "NPM_TOKEN",
    "REVIEW_SIGNING_KEY",
    "REVIEW_APIKEY",
    "REVIEW_CLIENT_SECRET",
    "REVIEW_DB_PASSWORD",
    "REVIEW_DB_PASSWD",
    "REVIEW_CERT_PASSPHRASE",
    "REVIEW_A_CREDENTIAL",
    "REVIEW_B_CREDENTIALS",
    "REVIEW_GITHUB_PAT",
    "review_lower_token",
    "OPENAI_API_KEY",
    "CODEX_API_KEY",
)
STAY = ("MONKEY", "KEYBOARD_LAYOUT", "HTTPS_PROXY")  # AC-1's examples, with PATH
OWN = (  # AC-2: what Claude Code logs in with
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "GOOGLE_APPLICATION_CREDENTIALS",
)


def value(name):
    return "planted-" + name


class Started:
    """In place of `run` and `run_stream` in an engine's module: keeps the environment each
    process would have got, then ends as told. `ends` are taken in order and the last one
    stays: an exception to raise, or (exit code, standard output)."""

    def __init__(self, *ends):
        self.envs = []
        self.ends = list(ends)

    def _end(self, cmd, kw):
        self.envs.append(child_env(kw.get("env")))
        end = self.ends.pop(0) if len(self.ends) > 1 else self.ends[0]
        if isinstance(end, Exception):
            raise end
        code, stdout = end
        return Result(cmd=list(cmd), returncode=code, stdout=stdout, stderr="", duration=0.0)

    def run(self, cmd, **kw):
        return self._end(cmd, kw)

    def run_stream(self, cmd, on_line, **kw):
        return self._end(cmd, kw)


class EnvCase(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = holder.name
        planted = {name: value(name) for name in OUT + STAY + OWN}
        planted["REVALI_HOME"] = os.path.join(self.tmp, "revali-home")
        self.patch(mock.patch.dict(os.environ, planted))

    def patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def request(self, **kw):
        return EngineRequest(
            role="reviewer",
            prompt="Review the change.\n",
            schema_text="{}",
            model="some-model",
            fallback_model="",
            effort="high",
            budget_usd=1.0,
            timeout_s=600,
            cwd=self.tmp,
            raw_path=os.path.join(self.tmp, "review.raw.json"),
            **kw,
        )

    def assertGone(self, env, names):
        """A name is compared in upper case: Windows has one case for a variable's name."""
        given = {name.upper() for name in env}
        self.assertEqual(sorted(n for n in names if n.upper() in given), [])

    def assertKept(self, env, names):
        self.assertEqual({n: env.get(n) for n in names}, {n: value(n) for n in names})
        self.assertIn("PATH", {name.upper() for name in env})


class ClaudeSession(EnvCase):
    def setUp(self):
        super().setUp()
        self.patch(mock.patch.dict(os.environ, {"REVALI_CLAUDE_CMD": "claude-not-started"}))
        claude.forget_api_key()
        self.addCleanup(base.take_api_key_spend)
        self.addCleanup(claude.forget_api_key)

    def session(self, started, **cfg):
        """The environments of the processes one session started; it ends in a stop."""
        table = EngineCfg(name="claude", tiers=["haiku", "sonnet", "opus"], **cfg)
        engine = engines.get_engine("claude", table)
        with mock.patch.object(claude, "run", started.run), self.assertRaises(Stop):
            engine.run(self.request())
        return started.envs

    def timed_out(self):
        return Started(ProcTimeout("timed out after 600s: claude"))

    def test_a_session_goes_without_the_credentials_but_its_own(self):
        """AC-1, AC-2"""
        (env,) = self.session(self.timed_out())
        self.assertGone(env, OUT)
        self.assertKept(env, STAY + OWN)

    def test_a_name_in_keep_env_reaches_the_session(self):
        """AC-3: that name, and no other credential with it"""
        (env,) = self.session(self.timed_out(), keep_env=["GITHUB_TOKEN"])
        self.assertKept(env, STAY + OWN + ("GITHUB_TOKEN",))
        self.assertGone(env, [name for name in OUT if name != "GITHUB_TOKEN"])

    def test_the_session_on_the_api_key(self):
        """AC-4: the usage limit, then the same session on the key. The key's variable has no
        credential's part in its name and is in `keep_env` once: neither brings it to a
        session under its own name."""
        for keep in ([], ["REVIEW_SPARE"]):
            with self.subTest(keep_env=keep):
                claude.forget_api_key()
                spare = {"REVIEW_SPARE": "the-spare-value"}
                with mock.patch.dict(os.environ, spare):
                    del os.environ["ANTHROPIC_API_KEY"]  # the session starts on the login
                    started = Started((1, limit_payload()), ProcTimeout("timed out: claude"))
                    envs = self.session(started, api_key_env="REVIEW_SPARE", keep_env=keep)
                self.assertEqual(len(envs), 2)
                first, second = envs
                self.assertGone(first, OUT + ("REVIEW_SPARE", "ANTHROPIC_API_KEY"))
                self.assertGone(second, OUT + ("REVIEW_SPARE",))
                self.assertEqual(second.get("ANTHROPIC_API_KEY"), "the-spare-value")


class AgyProcesses(EnvCase):
    def setUp(self):
        super().setUp()
        self.user = os.path.join(self.tmp, "user")
        token = os.path.join(self.user, *agy.TOKEN_PATH)
        os.makedirs(os.path.dirname(token))
        with open(token, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("a-token-of-this-test-0123456789")
        homes = os.path.join(self.tmp, "homes")
        os.makedirs(homes)
        # `agy models` is asked once for each executable: this test names its own
        self.patch(mock.patch.dict(os.environ, {"REVALI_AGY_CMD": "agy-not-started-sessionenv"}))
        self.patch(mock.patch.object(agy, "user_home", lambda: self.user))
        self.patch(mock.patch.object(agy, "windows_login", lambda: False))
        self.patch(mock.patch.object(tempfile, "tempdir", homes))
        self.engine = engines.get_engine("agy", EngineCfg(name="agy", tiers=["small", "large"]))

    def test_no_process_gets_a_credential(self):
        """AC-1, AC-2: `agy --version`, `agy models` and the session; agy keeps none"""
        asked = Started((0, "1.0.0\n"))
        with mock.patch.object(agy, "run", asked.run):
            self.engine.preflight_problems(False)
            self.engine.session_problems("reviewer", "large", "high", "", "default")
        self.assertEqual(len(asked.envs), 2)
        session = Started(ProcTimeout("timed out after 660s: agy"))
        with mock.patch.object(agy, "run_stream", session.run_stream), self.assertRaises(Stop):
            self.engine.run(self.request())
        self.assertEqual(len(session.envs), 1)
        for env in asked.envs + session.envs:
            self.assertGone(env, OUT + OWN)
            self.assertKept(env, STAY)


class CodexProcesses(EnvCase):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(os.environ["REVALI_HOME"], codex.HOME_DIR)
        os.makedirs(self.home)
        self.patch(mock.patch.dict(os.environ, {"REVALI_CODEX_CMD": "codex-not-started"}))
        # the session's arguments ask git where the repository is; no git is started here
        self.patch(mock.patch.object(codex.gitops, "common_dir", lambda cwd: ""))
        self.engine = engines.get_engine("codex", EngineCfg(name="codex", tiers=["some-model"]))

    def test_no_process_gets_a_credential(self):
        """AC-1, AC-2: the login, the version, the features, the models and the session;
        codex keeps none, its own API keys least of all, and still gets its home"""
        asked = Started((0, codex.CHATGPT_LOGIN + "\n"))
        with mock.patch.object(codex, "run", asked.run):
            self.engine.preflight_problems(False)
            self.engine.session_problems("reviewer", "some-model", "high", "", "default")
        self.assertGreaterEqual(len(asked.envs), 4)
        session = Started(ProcTimeout("timed out after 600s: codex"))
        with mock.patch.object(codex, "run_stream", session.run_stream), self.assertRaises(Stop):
            # revali's own Codex home, as preflight asked about, not the user's
            self.engine.run(self.request(user_context=False))
        self.assertEqual(len(session.envs), 1)
        for env in asked.envs + session.envs:
            self.assertGone(env, OUT + OWN)
            self.assertKept(env, STAY)
            self.assertEqual(env.get(codex.HOME_ENV), self.home)


class OnePlace(unittest.TestCase):
    """AC-7"""

    def projects_check(self):
        suite = unittest.defaultTestLoader.loadTestsFromName("tests.test_engine_shared")
        result = unittest.TestResult()
        suite.run(result)
        return result

    def test_no_registered_engine_has_a_rule_of_its_own(self):
        cfg = load_project_config(ROOT, UserConfig(), local=False)
        for name, cls in engines.ENGINES.items():
            with self.subTest(name):
                self.assertTrue(issubclass(cls, base.Engine))
                self.assertIs(cls.process_env, base.Engine.process_env)
                self.assertIs(cls.withheld, base.Engine.withheld)
                engine = engines.get_engine(name, cfg.engines[name])
                with mock.patch.dict(os.environ, {"GH_TOKEN": "planted", "MONKEY": "kept"}):
                    env = child_env(engine.process_env({"REVIEW_ADDED": "x"}))
                self.assertNotIn("GH_TOKEN", env)
                self.assertEqual((env["MONKEY"], env["REVIEW_ADDED"]), ("kept", "x"))

    def test_the_projects_check_fails_for_an_engine_that_lets_a_token_through(self):
        def whole(engine, extra=None):
            """What an engine without the rule would give: its own additions and no more."""
            return dict(extra or {})

        clean = self.projects_check()
        self.assertTrue(clean.wasSuccessful(), clean.failures + clean.errors)
        self.assertGreater(clean.testsRun, 0)
        for name, cls in engines.ENGINES.items():
            with self.subTest(name), mock.patch.object(cls, "process_env", whole):
                self.assertFalse(self.projects_check().wasSuccessful())


if __name__ == "__main__":
    unittest.main()
