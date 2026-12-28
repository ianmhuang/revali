"""Review tests for feature/session-env: the `keep_env` setting and what preflight says.

AC-3: `[engines.<name>] keep_env` is an empty list by default and belongs to the engine whose
table holds it; a value that is not a list of variable names stops preflight. What the setting
cannot do for the codex engine is in tests/test_review_codexenv.py.
AC-5: preflight names, once for the engine both roles use, the variables its sessions go
without, never a value, and says nothing of the kind when there is none.
AC-6: revali's own commands keep the whole environment: the fake `gh` is given the planted
token, and so is every command `procs` starts without an environment of an engine's.

Round 1, F1: a credential the machine itself has set does not reach a test built on `RepoCase`,
so what preflight notes there does not depend on the machine.

`revali preflight` runs in this process against the fake `gh`; no engine CLI is started.
"""

import os
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK
from revali.config import ConfigError, parse_project_config
from revali.procs import child_env
from tests.helpers import RepoCase, run_cli

PROJECT = '[project]\nplatforms = ["linux"]\n[validate.linux]\nnew_test = "true"\n'
# stands for a credential of the machine's own: set before the fixture is
MACHINES = "REVIEW_MACHINE_TOKEN"


class Setting(unittest.TestCase):
    """AC-3"""

    def kept(self, text):
        cfg = parse_project_config(PROJECT + text)
        return {name: table.keep_env for name, table in cfg.engines.items()}

    def test_empty_by_default_and_one_engines_alone(self):
        default = self.kept("")
        self.assertLessEqual({"claude", "agy", "codex"}, set(default))
        self.assertEqual(default, {name: [] for name in default})
        kept = self.kept('[engines.agy]\nkeep_env = ["VAULT_TOKEN", "_other1"]\n')
        self.assertEqual(kept.pop("agy"), ["VAULT_TOKEN", "_other1"])
        self.assertEqual(kept, {name: [] for name in kept})

    def test_what_is_not_a_list_of_names(self):
        for value in ('"VAULT_TOKEN"', '["two words"]', '["A=b"]', '[""]', "[7]", "true"):
            with self.subTest(value=value):
                with self.assertRaises(ConfigError) as caught:
                    self.kept("[engines.claude]\nkeep_env = %s\n" % value)
                text = "; ".join(caught.exception.problems)
                self.assertIn("keep_env", text)
                self.assertNotIn("unknown key", text)  # the key is known; its value is wrong


class Preflight(RepoCase):
    def setUp(self):
        machine = mock.patch.dict(os.environ, {MACHINES: "machine-value"})
        machine.start()
        self.addCleanup(machine.stop)  # after RepoCase has put its own environment back
        super().setUp()

    def config(self, text):
        path = os.path.join(self.home, "config.toml")
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)

    def test_a_value_that_lists_no_names_stops_preflight(self):
        """AC-3"""
        self.config('[engines.claude]\nkeep_env = ["two words"]\n')
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("keep_env", out)
        self.assertNotIn("unknown key", out)

    def test_preflight_names_what_the_sessions_go_without(self):
        """AC-5, AC-6; round 1 F1: the machine's own credential is not in the test's
        environment, so the first preflight has nothing to name"""
        self.assertNotIn(MACHINES, os.environ)
        os.environ.update(REVIEW_PLAIN="plain-value", ANTHROPIC_AUTH_TOKEN="kept-value")
        code, quiet = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, quiet)
        self.assertNotIn(MACHINES, quiet)
        asked = len(self.fake_calls("gh"))
        os.environ.update(GH_TOKEN="planted-gh-value", NPM_TOKEN="planted-npm-value")
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        naming = [ln for ln in out.splitlines() if "GH_TOKEN" in ln]
        self.assertEqual(len(naming), 1, out)  # claude runs both roles: said once
        self.assertIn("NPM_TOKEN", naming[0])
        self.assertIn("claude", naming[0])
        values = ("plain-value", "kept-value", "planted-gh-value", "planted-npm-value")
        for text in (quiet, out):
            # neither a name that stays or that claude keeps, nor any value
            for word in ("REVIEW_PLAIN", "ANTHROPIC_AUTH_TOKEN") + values:
                self.assertNotIn(word, text)
        # with nothing to take out there is no such line at all
        lead = naming[0][: naming[0].index("GH_TOKEN")]
        self.assertEqual([ln for ln in quiet.splitlines() if ln.startswith(lead)], [])
        # AC-6: gh was given the token, and a command of revali's own would get both
        later = self.fake_calls("gh")[asked:]
        self.assertTrue(later)
        self.assertEqual({tuple(call.get("planted", ())) for call in later}, {("GH_TOKEN",)})
        own = child_env()
        self.assertEqual(
            (own.get("GH_TOKEN"), own.get("NPM_TOKEN")), ("planted-gh-value", "planted-npm-value")
        )


if __name__ == "__main__":
    unittest.main()
