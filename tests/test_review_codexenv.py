"""Review tests for feature/session-env: the codex engine's part, in a file of its own, so that
the engine can be taken out together with its tests.

AC-1, AC-2: no process the codex engine starts (its questions about the login, the version, the
features and the models, and the session) gets a variable whose name says it holds a credential;
codex keeps none, `OPENAI_API_KEY` and `CODEX_API_KEY` least of all.
AC-3: `[engines.codex] keep_env` keeps another name for codex's processes, and cannot bring an
API key back: preflight stops and says that codex sessions run on the login.
AC-5 (round 1, F2): each API key variable that is set is named in one note, codex's own, and not
in the line that sends the reader to `keep_env`, which names the other variables taken out.

No Codex process is started: `run` and `run_stream` are replaced in the engine's module, as in
tests/test_review_sessionenv.py, whose fixture this file uses.
"""

import os
import re
import unittest
from unittest import mock

from revali import EXIT_ERROR, engines
from revali.config import EngineCfg
from revali.engines import codex
from revali.preflight import Stop
from revali.procs import ProcTimeout
from tests.helpers import RepoCase, run_cli
from tests.test_review_sessionenv import OUT, OWN, STAY, EnvCase, Started

KEYS = ("OPENAI_API_KEY", "CODEX_API_KEY")


def named(name, text):
    """Whether `text` has the variable `name`, and not only a longer name that holds it, which
    the machine may have set."""
    return bool(re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(name), text))


def logged_in():
    """Every question to Codex is answered with the words of a ChatGPT login."""
    return Started((0, codex.CHATGPT_LOGIN + "\n"))


class Processes(EnvCase):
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
        asked = logged_in()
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

    def test_an_api_key_is_named_once_and_not_beside_keep_env(self):
        """AC-5, round 1 F2: what preflight says of the engine is its notes, then its line on
        what its sessions go without"""
        with mock.patch.object(codex, "run", logged_in().run):
            _, notes = self.engine.preflight_problems(False)
        notes = notes + [self.engine.withheld_note()]
        for key in KEYS:
            naming = [note for note in notes if named(key, note)]
            self.assertEqual(len(naming), 1, notes)
            self.assertNotIn("keep_env", naming[0])
        (taken,) = [note for note in notes if "keep_env" in note]
        for name in ("GH_TOKEN", "NPM_TOKEN", "ANTHROPIC_API_KEY"):  # codex keeps none
            self.assertTrue(named(name, taken), taken)
        for name in STAY:
            self.assertFalse(named(name, taken), taken)
        self.assertNotIn("planted-", "\n".join(notes))  # names, never a value


class Preflight(RepoCase):
    def test_codex_cannot_keep_an_api_key(self):
        """AC-3: preflight stops on the setting, and the questions it asked Codex went without
        the keys all the same, with the other name the list holds"""
        path = os.path.join(self.home, "config.toml")
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(
                '[review]\nengine = "codex"\nbudget_tokens = 3000000\n'
                '[engines.codex]\nkeep_env = ["CODEX_API_KEY", "VAULT_TOKEN"]\n'
            )
        os.makedirs(os.path.join(self.home, codex.HOME_DIR))
        os.environ.update(
            REVALI_CODEX_CMD="codex-not-started",
            CODEX_API_KEY="planted-codex-value",
            OPENAI_API_KEY="planted-openai-value",
            VAULT_TOKEN="planted-vault-value",
        )
        asked = logged_in()
        with mock.patch.object(codex, "run", asked.run):
            code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        lines = [ln for ln in out.splitlines() if "CODEX_API_KEY" in ln and "keep_env" in ln]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("login", lines[0])
        self.assertNotIn("OPENAI_API_KEY", lines[0])  # the list does not name that one
        self.assertNotIn("planted-", out)
        self.assertTrue(asked.envs, out)
        for env in asked.envs:
            for key in KEYS:
                self.assertNotIn(key, env)
            self.assertEqual(env.get("VAULT_TOKEN"), "planted-vault-value")


if __name__ == "__main__":
    unittest.main()
