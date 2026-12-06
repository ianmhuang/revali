"""Reviewer's acceptance tests for `[review] user_context` and `[review] cache_ttl`
(AC-1, AC-2, AC-3): what the sessions' command line and environment carry for each value,
in which layer the keys may be set, which values are refused, and that the engine request
names both settings without a claude flag. Offline: fake claude, fake gh, the fixture
repository."""

import contextlib
import importlib.util
import io
import os

from revali import EXIT_ERROR, EXIT_OK, engines
from revali.config import load_project_config
from revali.engines.base import EngineRequest
from tests.helpers import ROOT, RepoCase, claude_entry, run_cli
from tests.test_validate import diagnosis

FLAG = "--setting-sources"
VARIABLE = "FORCE_PROMPT_CACHING_5M"


def sources(call):
    """The value after `--setting-sources` in a recorded claude call, None without the flag."""
    argv = call["argv"]
    return argv[argv.index(FLAG) + 1] if FLAG in argv else None


class KeysCase(RepoCase):
    def user_config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def project_review(self, lines):
        """Add lines to the fixture's [review] table and commit them."""
        toml = self.read("revali.toml")
        self.assertIn("[review]\n", toml)
        self.write("revali.toml", toml.replace("[review]\n", "[review]\n" + lines, 1))
        self.commit_all("review keys")

    def review_call(self):
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        calls = self.fake_calls("claude")
        self.assertEqual(len(calls), 1, out)
        return calls[0]


class UserContext(KeysCase):
    """AC-1"""

    def test_default_loads_project_and_local_settings_only(self):
        call = self.review_call()
        self.assertEqual(call["argv"].count(FLAG), 1)
        self.assertEqual(sources(call), "project,local")

    def test_project_file_can_keep_the_users_settings(self):
        self.project_review("user_context = true\n")
        self.assertNotIn(FLAG, self.review_call()["argv"])

    def test_project_file_wins_over_the_user_file(self):
        self.user_config("[review]\nuser_context = true\n")
        self.project_review("user_context = false\n")
        self.assertEqual(sources(self.review_call()), "project,local")

    def test_diagnosis_session_with_the_previous_behaviour(self):
        self.user_config('[review]\nuser_context = true\ncache_ttl = "default"\n')
        self.runner_scenario(
            {
                "default": 0,
                "results": {"validate-r1": {"new_test": 1}},
                "outputs": {"validate-r1": {"new_test": "AssertionError: 12 != 7"}},
            }
        )
        self.claude(claude_entry(), claude_entry(diagnosis(), write_tests=False))
        run_cli(["run", "--foreground"])
        calls = self.fake_calls("claude")
        self.assertEqual(len(calls), 2)  # the Reviewer, then the diagnosis session
        for call in calls:
            self.assertNotIn(FLAG, call["argv"])
            self.assertNotIn("cache_5m", call)

    def test_diagnosis_session_with_the_defaults(self):
        self.runner_scenario(
            {
                "default": 0,
                "results": {"validate-r1": {"new_test": 1}},
                "outputs": {"validate-r1": {"new_test": "AssertionError: 12 != 7"}},
            }
        )
        self.claude(claude_entry(), claude_entry(diagnosis(), write_tests=False))
        run_cli(["run", "--foreground"])
        calls = self.fake_calls("claude")
        self.assertEqual(len(calls), 2)
        for call in calls:
            self.assertEqual(sources(call), "project,local")
            self.assertEqual(call.get("cache_5m"), "1")


class DocAudit(KeysCase):
    """AC-1, AC-2: the auditor sessions of tools/doc_audit.py"""

    def audit_calls(self):
        spec = importlib.util.spec_from_file_location(
            "doc_audit_scopekeys", os.path.join(ROOT, "tools", "doc_audit.py")
        )
        audit = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(audit)
        self.claude(claude_entry({"summary": "ok", "findings": []}, write_tests=False))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = audit.main(["--budget-usd", "5", "--out", os.path.join(self.tmp, "audit")])
        self.assertEqual(code, 0, out.getvalue())
        calls = self.fake_calls("claude")
        self.assertTrue(calls, out.getvalue())
        return calls

    def test_the_auditor_takes_each_key_from_the_configuration(self):
        self.user_config('[review]\ncache_ttl = "default"\n')
        for call in self.audit_calls():
            self.assertEqual(sources(call), "project,local")
            self.assertNotIn("cache_5m", call)

    def test_the_auditor_with_the_users_context_still_asks_for_the_short_cache(self):
        self.user_config("[review]\nuser_context = true\n")
        for call in self.audit_calls():
            self.assertNotIn(FLAG, call["argv"])
            self.assertEqual(call.get("cache_5m"), "1")


class CacheTtl(KeysCase):
    """AC-2"""

    def test_default_sets_the_variable_to_one(self):
        self.assertEqual(self.review_call().get("cache_5m"), "1")

    def test_five_minutes_replaces_a_value_the_environment_has(self):
        os.environ[VARIABLE] = "0"
        self.assertEqual(self.review_call().get("cache_5m"), "1")

    def test_default_ttl_in_the_project_file_adds_nothing(self):
        self.project_review('cache_ttl = "default"\n')
        self.assertNotIn("cache_5m", self.review_call())

    def test_default_ttl_leaves_the_environments_value_alone(self):
        os.environ[VARIABLE] = "0"
        self.user_config('[review]\ncache_ttl = "default"\n')
        self.assertEqual(self.review_call().get("cache_5m"), "0")

    def test_other_values_in_the_project_file_stop_every_entry_point(self):
        original = self.read("revali.toml")
        for line, key in (
            ('cache_ttl = "1h"\n', "review.cache_ttl"),
            ('cache_ttl = ""\n', "review.cache_ttl"),
            ('cache_ttl = "5M"\n', "review.cache_ttl"),
            ("cache_ttl = 5\n", "review.cache_ttl"),
            ("user_context = 1\n", "review.user_context"),
            ('user_context = "true"\n', "review.user_context"),
        ):
            self.write("revali.toml", original.replace("[review]\n", "[review]\n" + line, 1))
            self.commit_all("a value revali does not take")
            for argv in (["preflight"], ["run", "--dry-run"], ["run", "--foreground"]):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_ERROR, (line, argv, out))
                self.assertIn(key, out, (line, argv))
        self.assertEqual(self.fake_calls("claude"), [])
        self.assertFalse(
            [c for c in self.fake_calls("gh") if c.get("argv", [])[:2] == ["pr", "create"]]
        )

    def test_the_two_accepted_values_pass(self):
        for value in ("5m", "default"):
            self.user_config('[review]\ncache_ttl = "%s"\nuser_context = false\n' % value)
            code, out = run_cli(["preflight"])
            self.assertEqual(code, EXIT_OK, (value, out))


class EngineSeam(KeysCase):
    """AC-3"""

    def request(self, **scope):
        return EngineRequest(
            role="reviewer",
            prompt="p",
            schema_text="{}",
            model="claude-fable-5",
            fallback_model="",
            effort="high",
            budget_usd=1.0,
            timeout_s=120,
            cwd=self.repo,
            raw_path=os.path.join(self.tmp, "raw.json"),
            **scope,
        )

    def session(self, **scope):
        engine = engines.for_role(load_project_config(self.repo), "review")
        self.claude(claude_entry(write_tests=False))
        engine.run(self.request(**scope))
        return self.fake_calls("claude")[-1]

    def test_the_claude_engine_turns_the_request_into_flag_and_variable(self):
        call = self.session(user_context=False, cache_ttl="5m")
        self.assertEqual(sources(call), "project,local")
        self.assertEqual(call.get("cache_5m"), "1")

    def test_each_setting_works_alone(self):
        call = self.session(user_context=False, cache_ttl="default")
        self.assertEqual(sources(call), "project,local")
        self.assertNotIn("cache_5m", call)
        call = self.session(user_context=True, cache_ttl="5m")
        self.assertNotIn(FLAG, call["argv"])
        self.assertEqual(call.get("cache_5m"), "1")

    def test_a_request_with_the_users_context_and_the_engines_cache_adds_neither(self):
        call = self.session(user_context=True, cache_ttl="default")
        self.assertNotIn(FLAG, call["argv"])
        self.assertNotIn("cache_5m", call)

    def test_only_the_claude_engine_names_the_flag_and_the_variable(self):
        engine_file = os.path.join(ROOT, "revali", "engines", "claude.py")
        named = []
        for folder in ("revali", "tools"):
            for base, _dirs, files in os.walk(os.path.join(ROOT, folder)):
                for name in files:
                    path = os.path.join(base, name)
                    if not name.endswith(".py") or os.path.samefile(path, engine_file):
                        continue
                    with open(path, encoding="utf-8") as fh:
                        text = fh.read()
                    if FLAG in text or VARIABLE in text:
                        named.append(os.path.relpath(path, ROOT))
        self.assertEqual(named, [])
        with open(engine_file, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn(FLAG, text)
        self.assertIn(VARIABLE, text)
