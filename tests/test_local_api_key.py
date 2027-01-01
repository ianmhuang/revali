"""feature/project-sections (M3.74): the API key fallback is switched on per project, in
`revali.toml` inside the repository's common git directory, and nowhere else."""

import os
import re
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK, config, engines, gitops
from revali.config import ConfigError, load_defaults, load_project_config, load_user_config
from tests import test_bench_tool, test_doc_audit
from tests.helpers import ROOT, claude_entry, git, run_cli
from tests.test_api_key_fallback import DIGEST, KEY, NAME, Case, limit

LINE = "API key fallback: "
ON = LINE + "on, from %s (.git/revali.toml)" % NAME
NOT_NAMED = LINE + "off (no [engines.claude] api_key_env in .git/revali.toml)"
NOT_SET = LINE + "off, %s is not set (.git/revali.toml)" % NAME


class LocalCase(Case):
    def local(self, text, repo=None):
        path = os.path.join(repo or self.repo, ".git", "revali.toml")
        with open(path, "wb") as fh:
            fh.write(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def user(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def key_name(self, repo=None):
        cfg = load_project_config(repo or self.repo, load_user_config())
        return engines.for_role(cfg, "review").cfg.api_key_env

    def refused(self, *words):
        """preflight and run both stop with exit 1 and say `words`; no session starts."""
        for argv in (["preflight"], ["run", "--foreground"]):
            code, out = run_cli(argv)
            self.assertEqual(code, EXIT_ERROR, out)
            self.assertNotIn("Traceback", out)
            for word in words:
                self.assertIn(word, out)
        self.assertEqual(self.fake_calls("claude"), [])
        return out


class Switch(LocalCase):
    """AC-1, AC-4"""

    def test_on(self):
        self.local('[engines.claude]\napi_key_env = "%s"\n' % NAME)
        os.environ[NAME] = KEY
        self.claude(limit(), claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.keys(), ["", DIGEST])

    def test_off_without_the_file_the_key_or_a_name(self):
        os.environ[NAME] = KEY
        for text in (
            None,
            "",
            "[engines]\n",
            "[engines.claude]\n",
            '[engines.claude]\napi_key_env = ""\n',
        ):
            with self.subTest(text=text):
                if text is not None:
                    self.local(text)
                self.assertEqual(self.key_name(), "")
        self.claude(limit(), claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("hit its usage limit", out)
        self.assertEqual(self.keys(), [""])

    def test_a_bom_is_ignored(self):
        self.local(b'\xef\xbb\xbf[engines.claude]\napi_key_env = "%s"\n' % NAME.encode())
        self.assertEqual(self.key_name(), NAME)

    def test_the_working_tree_stays_clean_and_the_file_as_written(self):
        path = self.local('[engines.claude]\r\napi_key_env = "%s"\r\n' % NAME)
        with open(path, "rb") as fh:
            before = fh.read()
        self.assertEqual(gitops.dirty_paths(self.repo, (".revali/",)), [])
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), before)


class OldPlaces(LocalCase):
    """AC-2"""

    def test_the_user_file_and_the_project_file_are_refused(self):
        for engine, value in (("claude", NAME), ("claude", ""), ("agy", NAME)):
            text = '\n[engines.%s]\napi_key_env = "%s"\n' % (engine, value)
            with self.subTest(file="user", engine=engine, value=value):
                self.user(text)
                self.refused("user config: engines.%s.api_key_env" % engine, ".git/revali.toml")
        self.user("")
        path = os.path.join(self.repo, "revali.toml")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write('\n[engines.claude]\napi_key_env = "%s"\n' % NAME)
        self.refused("revali.toml: engines.claude.api_key_env", "in the project's .git/revali.toml")

    def test_refused_also_when_the_project_switched_it_on(self):
        self.local('[engines.claude]\napi_key_env = "%s"\n' % NAME)
        self.user('[engines.claude]\napi_key_env = "%s"\n' % NAME)
        self.refused("user config: engines.claude.api_key_env")

    def test_a_defaults_file_edited_to_name_one_is_refused(self):
        path = os.path.join(self.tmp, "defaults.toml")
        with open(os.path.join(ROOT, "defaults.toml"), encoding="utf-8") as fh:
            text = fh.read().replace('api_key_env = "" ', 'api_key_env = "%s" ' % NAME, 1)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        with self.assertRaises(ConfigError) as caught:
            load_defaults(path)
        self.assertIn("defaults.toml: engines.claude.api_key_env", str(caught.exception))

    def test_the_other_engine_keys_still_layer(self):
        self.user('[engines.claude]\neffort = "max"\n')
        cfg = load_project_config(self.repo, load_user_config())
        self.assertEqual(cfg.engines["claude"].effort, "max")


class Scope(LocalCase):
    """AC-3"""

    def test_every_worktree_reads_the_file_and_a_clone_does_not(self):
        self.local('[engines.claude]\napi_key_env = "%s"\n' % NAME)
        tree = os.path.join(self.tmp, "tree")
        git(["worktree", "add", "-q", "--detach", tree, "HEAD"], self.repo)
        self.assertEqual(self.key_name(tree), NAME)
        clone = os.path.join(self.tmp, "clone")
        git(["clone", "-q", self.repo, clone], self.tmp)
        self.assertEqual(self.key_name(clone), "")

    def test_no_remote_is_needed(self):
        git(["remote", "remove", "origin"], self.repo)
        self.local('[engines.claude]\napi_key_env = "%s"\n' % NAME)
        self.assertEqual(self.key_name(), NAME)


class BadFile(LocalCase):
    """AC-5"""

    def test_each_is_refused_and_names_the_file(self):
        cases = {
            "not UTF-8": b'[engines.claude]\napi_key_env = "\xff"\n',
            "not valid TOML": "[engines.claude\n",
            "must be a string": "[engines.claude]\napi_key_env = 5\n",
            "'api_key_evn'": '[engines.claude]\napi_key_evn = "%s"\n' % NAME,
            "'effort'": '[engines.claude]\neffort = "max"\n',
            "'engines.agy'": '[engines.agy]\napi_key_env = "%s"\n' % NAME,
            "'engines.cluade'": '[engines.cluade]\napi_key_env = "%s"\n' % NAME,
            "'review'": '[review]\nmodel = "opus"\n',
            "'api_key_env'": 'api_key_env = "%s"\n' % NAME,
            "engines must be a table": "engines = 5\n",
            "engines.claude must be a table": "[engines]\nclaude = 5\n",
        }
        for word, text in cases.items():
            with self.subTest(word=word):
                path = self.local(text)
                self.refused(word, path.replace("/", os.sep))

    def test_status_and_wait_still_find_the_state_directory(self):
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.local("[engines.claude\n")
        for argv in (["status"], ["wait", "--timeout", "1s"]):
            code, out = run_cli(argv)
            self.assertEqual(code, EXIT_OK, out)
            self.assertIn("ready", out.lower())

    def test_reported_with_the_other_files_problems(self):
        self.local("[review]\n")
        with open(os.path.join(self.repo, "revali.toml"), "a", encoding="utf-8") as fh:
            fh.write("\n[nonsense]\n")
        self.refused("unknown section [nonsense]", "'review'")


class PastedKey(LocalCase):
    """AC-6"""

    def holding(self, *but):
        found = []
        for folder, _, names in os.walk(self.tmp):
            for name in names:
                path = os.path.join(folder, name)
                with open(path, "rb") as fh:
                    if KEY.encode() in fh.read():
                        found.append(os.path.normcase(path))
        return sorted(set(found) - {os.path.normcase(p) for p in but})

    def test_in_any_file_quoted_or_not(self):
        project = os.path.join(self.repo, "revali.toml")
        with open(project, encoding="utf-8") as fh:
            original = fh.read()
        user = os.path.join(self.home, "config.toml")
        local = os.path.join(self.repo, ".git", "revali.toml")
        for value in ('"%s"' % KEY, KEY):
            text = "\n[engines.claude]\napi_key_env = %s\n" % value
            for path, before in ((user, ""), (project, original), (local, "")):
                with self.subTest(path=path, value=value):
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(before + text)
                    out = self.refused("revali.toml" if path != user else "config")
                    self.assertNotIn(KEY, out)
                    self.assertNotIn(KEY, run_cli(["status"])[1])
                    self.assertEqual(self.holding(path), [])
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(before)


class TheLine(LocalCase):
    """AC-7"""

    def line(self, argv):
        code, out = run_cli(argv)
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn(KEY, out)
        found = [ln.split("preflight: ", 1)[1] for ln in out.splitlines() if LINE in ln]
        self.assertLessEqual(len(found), 1, out)
        return found[0] if found else ""

    def test_each_state_in_each_command(self):
        named = '[engines.claude]\napi_key_env = "%s"\n' % NAME
        for text, value, want in (
            ("", KEY, NOT_NAMED),
            (named, KEY, ON),
            (named, None, NOT_SET),
            (named, "", NOT_SET),
        ):
            self.local(text)
            os.environ.pop(NAME, None)
            if value is not None:
                os.environ[NAME] = value
            for argv in (["preflight"], ["run", "--dry-run"]):
                with self.subTest(want=want, argv=argv):
                    self.assertEqual(self.line(argv), want)

    def test_a_run_writes_it_to_its_log(self):
        self.local('[engines.claude]\napi_key_env = "%s"\n' % NAME)
        os.environ[NAME] = KEY
        self.claude(claude_entry())
        self.assertEqual(self.line(["run", "--foreground"]), ON)
        with open(os.path.join(self.rdir(), "logs", "revali.log"), encoding="utf-8") as fh:
            self.assertIn(ON, fh.read())

    def test_only_an_engine_that_can_use_a_key_has_one(self):
        cfg = load_project_config(self.repo, load_user_config())
        self.assertEqual(engines.get_engine("agy", cfg.engines["agy"]).api_key_status(), "")
        self.assertIn("off", engines.get_engine("claude", cfg.engines["claude"]).api_key_status())


class Audit(test_doc_audit.AuditCase):
    """AC-8: the audit follows the repository it audits."""

    def test_a_broken_local_file_stops_it(self):
        path = os.path.join(self.repo, ".git", "revali.toml")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("[review]\n")
        code, out = self.run_audit("--dry-run")
        self.assertEqual(code, 1, out)
        self.assertIn("api_key_env", out)


class Bench(test_bench_tool.BenchCase):
    """AC-8: the cases run in clones, so the bench takes the revali checkout's own file."""

    def setUp(self):
        super().setUp()
        Case.setUp_key_state(self)
        os.environ[NAME] = KEY
        self.file = os.path.join(self.tmp, "checkout.toml")
        original = config.local_config_path
        patch = mock.patch.object(
            config,
            "local_config_path",
            lambda root: (
                self.file if os.path.normcase(root) == os.path.normcase(ROOT) else original(root)
            ),
        )
        patch.start()
        self.addCleanup(patch.stop)

    def switch(self, text):
        with open(self.file, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_the_checkouts_switch_reaches_the_case(self):
        self.make_case("a-one")
        self.switch('[engines.claude]\napi_key_env = "%s"\n' % NAME)
        self.claude(limit(cost=0.1), claude_entry(write_tests=False))
        code, out, _, _ = self.run_bench()
        self.assertEqual(code, 0, out)
        self.assertEqual(Case.keys(self), ["", DIGEST])

    def test_off_without_it(self):
        self.make_case("a-one")
        self.claude(limit(cost=0.1), claude_entry(write_tests=False))
        code, out, cases, _ = self.run_bench()
        self.assertEqual(cases["a-one"]["outcome"], "not-run", out)
        self.assertEqual(Case.keys(self), [""])

    def test_a_broken_one_stops_the_bench_before_a_session(self):
        self.make_case("a-one")
        self.switch("[review]\n")
        code, out, cases, _ = self.run_bench()
        self.assertEqual(code, 1, out)
        self.assertEqual(cases["a-one"]["outcome"], "not-run", out)
        self.assertEqual(self.fake_calls("claude"), [])


class Docs(unittest.TestCase):
    """AC-9"""

    def text(self, *parts):
        with open(os.path.join(ROOT, *parts), encoding="utf-8", newline="") as fh:
            return fh.read()

    def test_every_document_that_names_the_key_names_the_file(self):
        for parts in (
            ("docs", "overview.md"),
            ("docs", "configuration.md"),
            ("docs", "configuration", "api-key.md"),
            ("docs", "workflow", "results.md"),
            ("docs", "files.md"),
            ("docs", "releasing", "audit.md"),
            ("bench", "README.md"),
            ("defaults.toml",),
            ("skill", "SKILL.md"),
        ):
            with self.subTest(parts=parts):
                text = self.text(*parts)
                self.assertIn("api_key_env", text)
                self.assertIn(".git/revali.toml", text)

    def test_the_readme_rows_and_length(self):
        text = self.text("docs", "overview.md")
        rows = [ln for ln in text.splitlines() if "api_key_env" in ln]
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertIn(".git/revali.toml", row)
        self.assertLessEqual(len(self.text("README.md").splitlines()), 200)

    def test_the_user_template_does_not_offer_it(self):
        self.assertNotIn("api_key_env", self.text("templates", "user-config.toml"))

    def test_the_examples_in_the_configuration_page_load(self):
        blocks = re.findall(
            r"```toml\n(.*?)```", self.text("docs", "configuration", "api-key.md"), re.S
        )
        names = []
        for block in blocks:
            if "api_key_env" in block:
                with mock.patch.object(
                    config, "read_toml", lambda _p, b=block: config.tomllib.loads(b)
                ):
                    names.append(config.read_local_config("x"))
        self.assertEqual(names, ["REVALI_ANTHROPIC_API_KEY", ""])
