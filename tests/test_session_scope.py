"""M3.49.2: revali's sessions skip the user's own Claude Code settings and write the 5-minute
prompt cache; preflight stops on a missing user checklist and on user settings a session
would lose. Offline: fake claude, fake gh, the fixture repository."""

import contextlib
import importlib.util
import io
import json
import os
import unittest

from revali import EXIT_ERROR, EXIT_OK
from revali.config import ConfigError, parse_project_config
from revali.engines.base import Engine, EngineRequest
from revali.engines.claude import CACHE_5M_ENV, ClaudeEngine, settings_problems
from tests.helpers import ROOT, RepoCase, claude_entry, git, run_cli
from tests.test_review_engineseam import package_files
from tests.test_validate import diagnosis

SOURCES = "--setting-sources"


def sources_of(argv):
    return argv[argv.index(SOURCES) + 1] if SOURCES in argv else None


class ScopeCase(RepoCase):
    def user_config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def claude_settings(self, data, raw=None):
        folder = os.environ["CLAUDE_CONFIG_DIR"]
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "settings.json"), "w", encoding="utf-8") as fh:
            fh.write(raw if raw is not None else json.dumps(data))


class AC1SettingSources(ScopeCase):
    def test_default_skips_the_user_settings(self):
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(sources_of(self.fake_calls("claude")[0]["argv"]), "project,local")

    def test_user_context_true_leaves_the_flag_out(self):
        self.user_config("[review]\nuser_context = true\n")
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIsNone(sources_of(self.fake_calls("claude")[0]["argv"]))

    def test_the_diagnosis_session_follows_the_setting(self):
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
        self.assertEqual(sources_of(calls[1]["argv"]), "project,local")
        self.assertEqual(calls[1].get("cache_5m"), "1")


class AC1DocAudit(ScopeCase):
    def setUp(self):
        super().setUp()
        spec = importlib.util.spec_from_file_location(
            "doc_audit", os.path.join(ROOT, "tools", "doc_audit.py")
        )
        self.audit = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.audit)
        self.out = os.path.join(self.tmp, "audit-out")

    def run_audit(self):
        self.claude(claude_entry({"summary": "ok", "findings": []}, write_tests=False))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = self.audit.main(["--budget-usd", "5", "--out", self.out])
        return code, buf.getvalue()

    def test_auditor_sessions_follow_the_setting(self):
        code, out = self.run_audit()
        self.assertEqual(code, 0, out)
        calls = self.fake_calls("claude")
        self.assertTrue(calls, out)
        for call in calls:
            self.assertEqual(sources_of(call["argv"]), "project,local")
            self.assertEqual(call.get("cache_5m"), "1")

    def test_auditor_with_user_context_and_default_cache(self):
        self.user_config('[review]\nuser_context = true\ncache_ttl = "default"\n')
        code, out = self.run_audit()
        self.assertEqual(code, 0, out)
        for call in self.fake_calls("claude"):
            self.assertIsNone(sources_of(call["argv"]))
            self.assertIsNone(call.get("cache_5m"))


class AC2CacheTtl(ScopeCase):
    def test_default_asks_for_the_five_minute_cache(self):
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.fake_calls("claude")[0].get("cache_5m"), "1")

    def test_default_ttl_adds_nothing(self):
        self.user_config('[review]\ncache_ttl = "default"\n')
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIsNone(self.fake_calls("claude")[0].get("cache_5m"))

    def test_default_ttl_passes_the_users_own_variable_through(self):
        os.environ[CACHE_5M_ENV] = "1"
        self.user_config('[review]\ncache_ttl = "default"\n')
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.fake_calls("claude")[0].get("cache_5m"), "1")

    def test_bad_values_stop_every_entry_point(self):
        for text, key in (
            ('[review]\ncache_ttl = "1h"\n', "review.cache_ttl"),
            ('[review]\nuser_context = "no"\n', "review.user_context"),
        ):
            self.user_config(text)
            for argv in (["run", "--foreground"], ["preflight"], ["run", "--dry-run"]):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_ERROR, (argv, out))
                self.assertIn(key, out, argv)
        self.assertEqual(self.fake_calls("claude"), [])
        self.assertEqual(self.fake_calls("gh"), [])

    def test_parse_rejects_an_unknown_ttl(self):
        with self.assertRaises(ConfigError) as cm:
            parse_project_config(
                '[project]\nplatforms = ["linux"]\n[validate.linux]\nnew_test = "x"\n'
                '[review]\ncache_ttl = "10m"\n'
            )
        self.assertTrue(any("review.cache_ttl" in p for p in cm.exception.problems))


class SuiteEnvironment(unittest.TestCase):
    def test_the_suite_never_inherits_the_cache_variable(self):
        # tests/__init__.py clears it, so the fake claude's record has the same keys in
        # every test whatever the shell exports (review round 1, F2)
        self.assertNotIn(CACHE_5M_ENV, os.environ)


class AC3EngineNeutral(unittest.TestCase):
    def test_request_carries_neutral_fields(self):
        names = set(EngineRequest.__dataclass_fields__)
        self.assertIn("user_context", names)
        self.assertIn("cache_ttl", names)
        # defaults keep a caller that does not pass them on the behaviour before M3.49.2
        req = EngineRequest(
            role="reviewer",
            prompt="p",
            schema_text="{}",
            model="m",
            fallback_model="",
            effort="high",
            budget_usd=1.0,
            timeout_s=1,
            cwd=".",
            raw_path="raw.json",
        )
        self.assertTrue(req.user_context)
        self.assertEqual(req.cache_ttl, "default")

    def test_flag_and_variable_only_in_the_claude_engine(self):
        for rel, text in package_files().items():
            if rel == "engines/claude.py":
                continue
            self.assertNotIn(SOURCES, text, rel)
            self.assertNotIn(CACHE_5M_ENV, text, rel)
        for name in ("review_bench.py", "doc_audit.py"):
            with open(os.path.join(ROOT, "tools", name), encoding="utf-8") as fh:
                text = fh.read()
            self.assertNotIn(SOURCES, text, name)
            self.assertNotIn(CACHE_5M_ENV, text, name)

    def test_base_engine_has_no_settings_check(self):
        from revali.config import EngineCfg

        eng = Engine(EngineCfg(name="x", tiers=["a"]))
        self.assertEqual(eng.preflight_problems(user_context=False), ([], []))


class AC4UserChecklist(ScopeCase):
    def test_missing_file_stops_before_anything_is_pushed(self):
        missing = os.path.join(self.tmp, "no-such-checklist.md")
        self.user_config('checklist = "%s"\n' % missing.replace("\\", "/"))
        remote = git(["ls-remote", "--heads", "origin"], self.repo)
        for argv in (["run", "--foreground"], ["preflight"], ["run", "--dry-run"]):
            code, out = run_cli(argv)
            self.assertEqual(code, EXIT_ERROR, (argv, out))
            self.assertIn("no-such-checklist.md", out)
            self.assertIn("checklist", out)
            self.assertIn("config.toml", out)
        self.assertEqual(self.fake_calls("claude"), [])
        self.assertEqual(git(["ls-remote", "--heads", "origin"], self.repo), remote)
        self.assertFalse(
            [c for c in self.fake_calls("gh") if c.get("argv", [])[:2] == ["pr", "create"]]
        )

    def test_a_directory_is_not_a_checklist(self):
        folder = os.path.join(self.tmp, "a-folder")
        os.makedirs(folder)
        self.user_config('checklist = "%s"\n' % folder.replace("\\", "/"))
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("a-folder", out)

    def test_an_existing_or_empty_checklist_passes(self):
        path = os.path.join(self.tmp, "mine.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("1. a rule\n")
        for text in ('checklist = "%s"\n' % path.replace("\\", "/"), 'checklist = ""\n'):
            self.user_config(text)
            code, out = run_cli(["preflight"])
            self.assertEqual(code, EXIT_OK, out)

    def test_status_is_not_affected(self):
        gone = os.path.join(self.tmp, "gone.md").replace("\\", "/")
        code, before = run_cli(["status"])
        self.user_config('checklist = "%s"\n' % gone)
        code_after, after = run_cli(["status"])
        self.assertEqual(code_after, code)
        self.assertNotIn("gone.md", after)


class AC8UserSettings(ScopeCase):
    def test_a_missing_settings_file_passes(self):
        code, out = run_cli(["preflight"])
        self.assertNotEqual(code, EXIT_ERROR, out)

    def test_login_keys_stop_and_are_named_without_values(self):
        self.claude_settings(
            {
                "apiKeyHelper": "secret-helper-command",
                "theme": "dark",
                "env": {"ANTHROPIC_BASE_URL": "https://gateway.example", "EDITOR": "vim"},
            }
        )
        for argv in (["run", "--foreground"], ["preflight"], ["run", "--dry-run"]):
            code, out = run_cli(argv)
            self.assertEqual(code, EXIT_ERROR, (argv, out))
            self.assertIn("apiKeyHelper", out)
            self.assertIn("ANTHROPIC_BASE_URL", out)
            self.assertIn("settings.json", out)
            self.assertIn("user_context = true", out)
            self.assertNotIn("secret-helper-command", out)
            self.assertNotIn("gateway.example", out)
            self.assertNotIn("theme", out)
            self.assertNotIn("EDITOR", out)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_user_context_true_skips_the_check(self):
        self.claude_settings({"apiKeyHelper": "x"})
        self.user_config("[review]\nuser_context = true\n")
        code, out = run_cli(["preflight"])
        self.assertNotEqual(code, EXIT_ERROR, out)
        self.assertNotIn("apiKeyHelper", out)

    def test_an_unreadable_file_passes_with_a_note(self):
        self.claude_settings(None, raw="{ not json")
        code, out = run_cli(["preflight"])
        self.assertNotEqual(code, EXIT_ERROR, out)
        self.assertIn("not checked", out)

    def test_every_listed_key_and_pattern(self):
        keys = [
            "apiKeyHelper",
            "awsAuthRefresh",
            "awsCredentialExport",
            "gcpAuthRefresh",
            "forceLoginGatewayUrl",
            "modelOverrides",
        ]
        env = [
            "ANTHROPIC_API_KEY",
            "CLAUDE_CODE_USE_BEDROCK",
            "CLAUDE_CODE_OAUTH_TOKEN",
            "CLAUDE_CODE_CLIENT_CERT",
            "AWS_BEARER_TOKEN_BEDROCK",
        ]
        for key in keys:
            found, why = settings_problems({key: "v"})
            self.assertEqual(found, [key], key)
        for name in env:
            found, why = settings_problems({"env": {name: ""}})  # an empty value counts too
            self.assertEqual(found, ["env." + name], name)
        found, why = settings_problems(
            {"model": "opus", "env": {"PATH": "x", "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "1"}}
        )
        self.assertEqual(found, [])
        found, why = settings_problems({"env": "not a table"})
        self.assertEqual(found, [])

    def test_a_file_with_a_bom_is_checked(self):
        self.claude_settings(None, raw="\N{BYTE ORDER MARK}" + json.dumps({"apiKeyHelper": "x"}))
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("apiKeyHelper", out)
        self.assertNotIn("not checked", out)

    def test_the_engine_reads_claude_config_dir(self):
        self.claude_settings({"awsAuthRefresh": "x"})
        eng = ClaudeEngine(parse_project_config(self.read("revali.toml")).engine_for("review"))
        problems, notes = eng.preflight_problems(user_context=False)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(os.environ["CLAUDE_CONFIG_DIR"], problems[0])
        self.assertIn("awsAuthRefresh", problems[0])


if __name__ == "__main__":
    unittest.main()
