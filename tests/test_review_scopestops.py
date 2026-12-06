"""Reviewer's acceptance tests for the two preflight stops of the session scope: a user
checklist that is not a file (AC-4) and user Claude Code settings a session would lose
(AC-8). Offline: fake claude, fake gh, the fixture repository; the settings file lives in a
private CLAUDE_CONFIG_DIR."""

import json
import os

from revali import EXIT_ERROR, EXIT_OK
from tests.helpers import RepoCase, claude_entry, git, run_cli

ENTRY_POINTS = (["preflight"], ["run", "--dry-run"], ["run", "--foreground"])
SECRET = "s3cret-value-not-to-print"


class StopsCase(RepoCase):
    def setUp(self):
        super().setUp()
        self.config_dir = os.path.join(self.tmp, "claude-settings")
        os.makedirs(self.config_dir)
        os.environ["CLAUDE_CONFIG_DIR"] = self.config_dir
        self.remote_before = git(["ls-remote", "--heads", "origin"], self.repo)

    def user_config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def settings(self, data, folder=None):
        folder = folder or self.config_dir
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "settings.json")
        if isinstance(data, bytes):
            with open(path, "wb") as fh:
                fh.write(data)
        else:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(data))
        return path

    def assert_nothing_started(self):
        self.assertEqual(self.fake_calls("claude"), [])
        self.assertEqual(git(["ls-remote", "--heads", "origin"], self.repo), self.remote_before)
        self.assertFalse(
            [c for c in self.fake_calls("gh") if c.get("argv", [])[:2] == ["pr", "create"]]
        )


class UserChecklist(StopsCase):
    """AC-4"""

    def test_a_relative_path_that_is_missing_stops_every_entry_point(self):
        self.user_config('checklist = "rules/my-review-rules.md"\n')
        self.claude(claude_entry())
        for argv in ENTRY_POINTS:
            code, out = run_cli(argv)
            self.assertEqual(code, EXIT_ERROR, (argv, out))
            self.assertIn("my-review-rules.md", out, argv)
            self.assertIn("checklist", out, argv)
            self.assertIn("config.toml", out, argv)
        self.assert_nothing_started()

    def test_the_same_path_passes_once_the_file_is_there(self):
        self.user_config('checklist = "rules/my-review-rules.md"\n')
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        os.makedirs(os.path.join(self.home, "rules"))
        path = os.path.join(self.home, "rules", "my-review-rules.md")
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("1. a rule\n")
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("my-review-rules.md", out)

    def test_the_check_does_not_depend_on_user_context(self):
        self.user_config('checklist = "gone.md"\n[review]\nuser_context = true\n')
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("gone.md", out)

    def test_no_checklist_key_and_an_empty_one_pass(self):
        for text in ("", 'checklist = ""\n', '[review]\neffort = "low"\n'):
            self.user_config(text)
            code, out = run_cli(["preflight"])
            self.assertEqual(code, EXIT_OK, (text, out))

    def test_status_wait_and_merge_do_not_look_at_it(self):
        commands = (["status"], ["wait", "--timeout", "1s"], ["merge"])
        before = [run_cli(argv)[0] for argv in commands]
        self.user_config('checklist = "gone-checklist.md"\n')
        for index, argv in enumerate(commands):
            code, out = run_cli(argv)
            self.assertEqual(code, before[index], (argv, out))
            self.assertNotIn("gone-checklist.md", out, argv)


class UserSettings(StopsCase):
    """AC-8"""

    def test_each_listed_key_stops_and_is_named_without_its_value(self):
        top = (
            "apiKeyHelper",
            "awsAuthRefresh",
            "awsCredentialExport",
            "gcpAuthRefresh",
            "forceLoginGatewayUrl",
            "modelOverrides",
        )
        env = (
            "ANTHROPIC_AUTH_TOKEN",
            "ANTHROPIC_MODEL",
            "CLAUDE_CODE_USE_VERTEX",
            "CLAUDE_CODE_OAUTH_TOKEN",
            "CLAUDE_CODE_CLIENT_KEY",
            "AWS_BEARER_TOKEN_BEDROCK",
        )
        cases = [({key: SECRET}, key) for key in top]
        cases += [({"env": {name: SECRET}}, name) for name in env]
        for data, name in cases:
            self.settings(data)
            code, out = run_cli(["preflight"])
            self.assertEqual(code, EXIT_ERROR, (name, out))
            self.assertIn(name, out)
            self.assertIn("settings.json", out, name)
            self.assertIn("user_context = true", out, name)
            self.assertNotIn(SECRET, out, name)

    def test_it_stops_run_and_dry_run_before_anything_is_pushed(self):
        self.settings({"theme": "dark", "env": {"ANTHROPIC_BASE_URL": SECRET, "EDITOR": "vim"}})
        self.claude(claude_entry())
        for argv in ENTRY_POINTS:
            code, out = run_cli(argv)
            self.assertEqual(code, EXIT_ERROR, (argv, out))
            self.assertIn("ANTHROPIC_BASE_URL", out, argv)
            self.assertNotIn("EDITOR", out, argv)
            self.assertNotIn(SECRET, out, argv)
        self.assert_nothing_started()

    def test_every_key_found_is_named(self):
        self.settings({"apiKeyHelper": "x", "env": {"CLAUDE_CODE_USE_BEDROCK": "1"}})
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("apiKeyHelper", out)
        self.assertIn("CLAUDE_CODE_USE_BEDROCK", out)

    def test_settings_outside_the_list_pass(self):
        self.settings(
            {
                "model": "opus",
                "theme": "dark",
                "permissions": {"allow": ["Read"], "apiKeyHelper": "nested, not top-level"},
                "hooks": {"modelOverrides": "nested, not top-level"},
                "env": {
                    "MY_ANTHROPIC_API_KEY": "x",
                    "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "1",
                    "EDITOR": "vim",
                },
            }
        )
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)

    def test_a_missing_file_passes(self):
        self.assertFalse(os.path.exists(os.path.join(self.config_dir, "settings.json")))
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("settings.json", out)

    def test_a_file_that_cannot_be_parsed_passes_and_one_line_says_so(self):
        # cut short, not UTF-8, and JSON that is not an object (so it has no keys to check)
        for data in (b'{"apiKeyHelper": ', b'\xff\xfe{"apiKeyHelper": "x"}', b'["apiKeyHelper"]'):
            self.settings(data)
            code, out = run_cli(["preflight"])
            self.assertEqual(code, EXIT_OK, (data, out))
            lines = [line for line in out.splitlines() if "settings.json" in line]
            self.assertEqual(len(lines), 1, (data, out))
            self.assertIn("not checked", lines[0])

    def test_a_file_a_windows_editor_saved_with_a_bom_is_still_checked(self):
        data = json.dumps({"apiKeyHelper": SECRET}).encode("utf-8")
        self.settings(b"\xef\xbb\xbf" + data)
        self.claude(claude_entry())
        for argv in ENTRY_POINTS:
            code, out = run_cli(argv)
            self.assertEqual(code, EXIT_ERROR, (argv, out))
            self.assertIn("apiKeyHelper", out, argv)
            self.assertNotIn("not checked", out, argv)
            self.assertNotIn(SECRET, out, argv)
        self.assert_nothing_started()

    def test_user_context_true_does_not_run_the_check(self):
        self.settings({"apiKeyHelper": "x", "env": {"ANTHROPIC_API_KEY": SECRET}})
        self.user_config("[review]\nuser_context = true\n")
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("apiKeyHelper", out)
        self.assertNotIn("settings.json", out)

    def test_without_claude_config_dir_the_file_under_the_home_directory_is_read(self):
        home = os.path.join(self.tmp, "user-home")
        self.settings({"forceLoginGatewayUrl": SECRET}, folder=os.path.join(home, ".claude"))
        os.environ.pop("CLAUDE_CONFIG_DIR")
        os.environ["HOME"] = home
        os.environ["USERPROFILE"] = home
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("forceLoginGatewayUrl", out)
        self.assertIn("settings.json", out)
        self.assertNotIn(SECRET, out)
