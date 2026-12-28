"""feature/session-env (M3.79.3.1): the engines' processes go without the credentials of
revali's environment, by name; revali's own commands keep them.

The rule itself, the claude engine, the configuration and what preflight says. The agy and codex
engines are in their own test files, and tests/test_engine_shared.py checks that every process
of every engine gets the environment the rule leaves."""

import json
import os
import sys
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK
from revali.config import ConfigError, EngineCfg, parse_project_config
from revali.engines.base import Engine
from revali.engines.claude import API_KEY_VAR, ClaudeEngine
from revali.procs import child_env
from tests.helpers import RepoCase, _quote, claude_entry, git, run_cli
from tests.test_api_key_fallback import KEY, NAME, Case, limit

PROJECT = '[project]\nplatforms = ["linux"]\n[validate.linux]\nnew_test = "true"\n'


class Tool(Engine):
    name = "tool"


def engine(cls=Tool, **cfg):
    return cls(EngineCfg(name="tool", tiers=["a"], **cfg))


class Rule(unittest.TestCase):
    def withheld(self, env, **kw):
        with mock.patch.dict(os.environ, env, clear=True):
            return engine(**kw).withheld()

    def test_the_names(self):
        """AC-1"""
        out = ["GH_TOKEN", "GITHUB_TOKEN", "NPM_TOKEN", "TOKEN", "MY_APIKEY", "SSH_KEY_FILE"]
        out += ["DB_PASSWORD", "DB_PASSWD", "CLIENT_SECRET", "CERT_PASSPHRASE", "GITHUB_PAT"]
        out += ["A_CREDENTIAL", "B_CREDENTIALS", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"]
        stay = ["MONKEY", "KEYBOARD_LAYOUT", "PATH", "HTTPS_PROXY", "TOKENIZERS_PARALLELISM"]
        stay += ["GIT_ASKPASS", "GNOME_KEYRING_CONTROL", "PATTERN", "SECRETARY"]
        self.assertEqual(self.withheld(dict.fromkeys(out + stay, "x")), sorted(out))
        self.assertEqual(self.withheld({}), [])

    @unittest.skipIf(os.name == "nt", "Windows has one case for a variable's name")
    def test_a_name_in_any_case(self):
        """AC-1; and `keep_env` is as exact as the system is"""
        env = {"gh_token": "x", "Gh_Token": "x"}
        self.assertEqual(self.withheld(env), ["Gh_Token", "gh_token"])
        self.assertEqual(self.withheld(env, keep_env=["gh_token"]), ["Gh_Token"])

    @unittest.skipUnless(os.name == "nt", "a name in any case is the same on Windows only")
    def test_keep_env_in_another_case_on_windows(self):
        """AC-3"""
        self.assertEqual(self.withheld({"VAULT_TOKEN": "x"}, keep_env=["vault_token"]), [])

    def test_git_settings_go_together(self):
        """AC-1: git stops when GIT_CONFIG_COUNT names a pair that is not there"""
        env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "a.b", "GIT_CONFIG_VALUE_0": "c"}
        others = {"GIT_CONFIG_GLOBAL": "f", "GIT_CONFIG_NOSYSTEM": "1"}
        self.assertEqual(self.withheld({**env, **others}), sorted(env))
        self.assertEqual(self.withheld(env, keep_env=["GIT_CONFIG_KEY_0"]), [])

    def test_what_claude_logs_in_with(self):
        """AC-2"""
        own = ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"]
        own += ["AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "GOOGLE_APPLICATION_CREDENTIALS"]
        others = ["GH_TOKEN", "GOOGLE_API_KEY", "MY_ANTHROPIC_API_KEY"]
        env = dict.fromkeys(own + others, "x")
        self.assertEqual(self.withheld(env, cls=ClaudeEngine), sorted(others))
        self.assertEqual(self.withheld(env), sorted(own + others))

    def test_the_api_keys_variable(self):
        """AC-4: whatever it is called, and even in keep_env, unless it is claude's own"""
        for name in ("SPARE", "SPARE_KEY"):
            kw = dict(cls=ClaudeEngine, api_key_env=name, keep_env=[name])
            self.assertEqual(self.withheld({name: "x"}, **kw), [name])
        kw = dict(cls=ClaudeEngine, api_key_env=API_KEY_VAR)
        self.assertEqual(self.withheld({API_KEY_VAR: "x"}, **kw), [])

    def test_the_note(self):
        """AC-5: the names; the API key's variable is on the `API key fallback:` line"""
        with mock.patch.dict(os.environ, dict.fromkeys(["B_KEY", "A_TOKEN"], "x"), clear=True):
            self.assertEqual(
                engine().withheld_note(),
                "tool sessions do not get these environment variables: A_TOKEN, B_KEY "
                "([engines.tool] keep_env)",
            )
            note = engine(api_key_env="B_KEY").withheld_note()
            self.assertIn(": A_TOKEN (", note)
            self.assertEqual(engine(api_key_env="B_KEY", keep_env=["A_TOKEN"]).withheld_note(), "")

    def test_the_environment(self):
        """AC-3, AC-6: a process gets the rest and what the engine adds; revali's own stays"""
        with mock.patch.dict(os.environ, {"A_TOKEN": "a", "B_TOKEN": "b", "C": "c"}, clear=True):
            env = child_env(engine(keep_env=["B_TOKEN"]).process_env({"D_TOKEN": "d", "C": None}))
            self.assertEqual(
                {k: v for k, v in env.items() if k[0] != "P"}, dict(B_TOKEN="b", D_TOKEN="d")
            )
            self.assertEqual(dict(os.environ), {"A_TOKEN": "a", "B_TOKEN": "b", "C": "c"})


class Setting(unittest.TestCase):
    """AC-3"""

    def parse(self, line):
        return parse_project_config("%s[engines.claude]\n%s\n" % (PROJECT, line))

    def test_one_engine_alone(self):
        cfg = self.parse('keep_env = ["VAULT_TOKEN"]')
        kept = {name: table.keep_env for name, table in cfg.engines.items()}
        self.assertEqual(kept.pop("claude"), ["VAULT_TOKEN"])
        self.assertEqual(set(map(tuple, kept.values())), {()})

    def test_what_is_not_a_list_of_names(self):
        for value in ('"VAULT_TOKEN"', '["ghp-secret value"]', '["A=b"]', '[""]', "[1]", "true"):
            with self.subTest(value=value), self.assertRaises(ConfigError) as cm:
                self.parse("keep_env = " + value)
            text = "; ".join(cm.exception.problems)
            self.assertIn("engines.claude.keep_env", text)
            self.assertNotIn("ghp-secret", text)  # it may be the credential itself


class Run(RepoCase):
    def config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def notes(self, out):
        return [line for line in out.splitlines() if "do not get these environment" in line]

    def test_preflight_names_what_it_takes_out(self):
        """AC-5: once for an engine both roles use; never a value"""
        with mock.patch.object(Engine, "withheld", return_value=[]):
            code, out = run_cli(["preflight"])
        self.assertEqual((code, self.notes(out)), (EXIT_OK, []), out)
        os.environ.update(GH_TOKEN="planted-value", VAULT_TOKEN="planted-value")
        self.config('[engines.claude]\nkeep_env = ["VAULT_TOKEN"]\n')
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        (line,) = self.notes(out)
        self.assertIn("claude sessions do not get these environment variables: ", line)
        self.assertIn("GH_TOKEN", line)
        self.assertNotIn("VAULT_TOKEN", line)
        self.assertNotIn("planted-value", out)

    def test_a_wrong_setting_stops_preflight(self):
        """AC-3"""
        self.config('[engines.claude]\nkeep_env = ["a b"]\n')
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("engines.claude.keep_env must list names", out)

    def test_a_run(self):
        """AC-1, AC-6: the session goes without the token; gh and the lint line have it"""
        os.environ["GH_TOKEN"] = "g"
        seen = os.path.join(self.tmp, "lint-env.txt")
        script = os.path.join(self.tmp, "lint.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write("import os\nopen(%r, 'w').write(os.environ.get('GH_TOKEN', ''))\n" % seen)
        line = "lint = " + json.dumps("%s %s" % (_quote(sys.executable), _quote(script)))
        self.write("revali.toml", self.read("revali.toml").replace('lint = ""', line))
        git(["commit", "-aqm", "lint"], self.repo)
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual([c.get("planted") for c in self.fake_calls("claude")], [None])
        gh = self.fake_calls("gh")
        self.assertTrue(gh)
        self.assertEqual({tuple(c["planted"]) for c in gh}, {("GH_TOKEN",)})
        with open(seen, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "g")


class Fallback(Case):
    def test_the_key_goes_in_as_claudes_own_only(self):
        """AC-4; NAME's digest is what the stub logs of ANTHROPIC_API_KEY"""
        self.name_the_key("VAULT_TOKEN")
        os.environ["VAULT_TOKEN"] = KEY
        self.assertNotEqual(NAME, "VAULT_TOKEN")
        self.claude(limit(), claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        first, second = self.fake_calls("claude")
        self.assertNotIn("api_key_sha256", first)
        self.assertIn("api_key_sha256", second)
        self.assertEqual([c.get("planted") for c in (first, second)], [None, None])


if __name__ == "__main__":
    unittest.main()
