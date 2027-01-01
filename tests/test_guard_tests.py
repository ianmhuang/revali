"""`[validate] guard_tests` (M3.49.6): the listed suite files are added to new_test's `{files}`
in every validation, after the reviewer's files and once each, also when validation reuses
the baseline (AC-1); nothing changes without them (AC-2); preflight refuses entries outside
the repository, entries HEAD does not hold, and a platform whose new_test has no `{files}`
(AC-3); the base rerun and the smoke run do not add them (AC-4); the log and tests.md name
them (AC-5); the toml files and docs list the key (AC-6)."""

import json
import os
import re
import tomllib
import unittest
from types import SimpleNamespace

from revali import EXIT_ERROR, EXIT_OK
from revali.validate import guard_files
from tests.helpers import RepoCase, claude_entry, git, run_cli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGS = ".revali/feature__mul/logs"
GUARD = "tests/test_guard.py"
GUARD_TEXT = """import unittest


class Guard(unittest.TestCase):
    def test_every_test_file_is_registered(self):
        pass
"""
NOTE = "guard tests run with the new tests ([validate] guard_tests): "


class GuardCase(RepoCase):
    def setUp(self):
        super().setUp()
        self.write(GUARD, GUARD_TEXT)
        self.commit_all("add the guard")
        self.claude(claude_entry())

    def configure(self, guards=None, new_test="run-new {files}", **validate):
        """Set the platform's new_test and the [validate] keys given (replacing what an
        earlier call set), and commit."""
        toml = self.read("revali.toml")
        toml, n = re.subn(
            r"^new_test = .*$", "new_test = %s" % json.dumps(new_test), toml, flags=re.M
        )
        self.assertEqual(n, 1, toml)
        lines = dict(validate)
        if guards is not None:
            lines["guard_tests"] = guards
        for key in lines:
            toml = re.sub(r"(?m)^%s = .*\n" % re.escape(key), "", toml)
        extra = "".join("%s = %s\n" % (k, json.dumps(v)) for k, v in lines.items())
        toml = toml.replace("[validate]\n", "[validate]\n" + extra, 1)
        self.write("revali.toml", toml)
        self.commit_all("configure validation")

    def step_cmd(self, label, step):
        first = self.read("%s/%s-%s.log" % (LOGS, label, step)).splitlines()[0]
        self.assertTrue(first.startswith("$ "), first)
        return first[2:]


class GuardsRunWithTheNewTests(GuardCase):
    def test_added_after_the_reviewer_files_when_the_baseline_is_reused(self):
        self.configure([GUARD])
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        # AC-1: validation reused the baseline (no `test` step) and still ran the guard
        self.assertFalse(self.exists(LOGS + "/validate-r1-test.log"))
        self.assertEqual(
            self.step_cmd("validate-r1", "new_test"), "run-new tests/test_review_mul.py " + GUARD
        )
        # AC-4: the smoke run is unchanged
        self.assertEqual(
            self.step_cmd("smoke-r1-1", "new_test"), "run-new tests/test_review_mul.py"
        )
        # AC-5
        self.assertIn(NOTE + GUARD, self.read(LOGS + "/revali.log"))
        self.assertIn(NOTE + GUARD, self.read(".revali/feature__mul/tests.md"))

    def test_added_when_the_suite_runs_too(self):
        self.configure([GUARD], reuse_baseline=False)
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(self.exists(LOGS + "/validate-r1-test.log"))
        self.assertEqual(
            self.step_cmd("validate-r1", "new_test"), "run-new tests/test_review_mul.py " + GUARD
        )

    def test_a_guard_that_is_a_reviewer_file_is_named_once(self):
        # a reviewer test file is not in HEAD before its round, so preflight would refuse it
        # as a guard; a reviewer may still edit a guard, which then is one of its files
        ctx = SimpleNamespace(
            cfg=SimpleNamespace(validate=SimpleNamespace(guard_tests=[GUARD, "tests/b.py"]))
        )
        self.assertEqual(guard_files(ctx, ["tests/test_review_mul.py", GUARD]), ["tests/b.py"])
        self.assertEqual(guard_files(ctx, []), [])  # no reviewer file: new_test is skipped

    def test_entries_are_normalised_and_deduplicated(self):
        self.configure(["./tests\\test_guard.py", GUARD])
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(
            self.step_cmd("validate-r1", "new_test"), "run-new tests/test_review_mul.py " + GUARD
        )

    def test_without_guards_the_commands_are_unchanged(self):  # AC-2
        self.configure([])
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(
            self.step_cmd("validate-r1", "new_test"), "run-new tests/test_review_mul.py"
        )
        self.assertNotIn(NOTE, self.read(LOGS + "/revali.log"))


class TheBaseRerunLeavesThemOut(GuardCase):
    def test_base_rerun_names_only_the_reviewer_files(self):  # AC-4
        self.configure([GUARD])
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        run_cli(["run", "--foreground"])
        self.assertEqual(
            self.step_cmd("validate-r1", "new_test"), "run-new tests/test_review_mul.py " + GUARD
        )
        self.assertEqual(self.step_cmd("base-r1", "new_test"), "run-new tests/test_review_mul.py")


class PreflightRefuses(GuardCase):
    def assert_refused(self, needle):
        for args in (["preflight"], ["run", "--dry-run"], ["run", "--foreground"]):
            with self.subTest(args=args):
                code, out = run_cli(args)
                self.assertEqual(code, EXIT_ERROR, out)
                self.assertIn(needle, out)
        # stopped before anything was pushed or a PR opened
        self.assertEqual(git(["ls-remote", "--heads", "origin", "feature/mul"], self.repo), "")
        self.assertEqual(
            [c for c in self.fake_calls("gh") if c["argv"][:2] == ["pr", "create"]], []
        )

    def test_a_path_outside_the_repository(self):
        for entry in ("../outside.py", "/abs/test.py", "C:/abs/test.py", " tests/x.py", ""):
            with self.subTest(entry=entry):
                self.configure([entry])
                self.assert_refused("validate.guard_tests must list files inside the repository")

    def test_an_entry_that_is_not_a_string(self):
        self.configure([3])
        self.assert_refused("validate.guard_tests must list files inside the repository")

    def test_a_file_head_does_not_hold(self):
        self.configure(["tests/test_missing.py"])
        self.assert_refused("validate.guard_tests: tests/test_missing.py is not a file in HEAD")

    def test_a_directory_is_not_a_file(self):
        self.configure(["tests"])
        self.assert_refused("validate.guard_tests: tests is not a file in HEAD")

    def test_a_new_test_without_files(self):
        self.configure([GUARD], new_test="run-new tests")
        self.assert_refused(
            "validate.guard_tests is set but validate.linux.new_test has no {files}"
        )

    def test_reset_still_runs(self):
        self.configure(["tests/test_missing.py"])
        code, out = run_cli(["reset"])
        self.assertEqual(code, EXIT_OK, out)


class Documented(unittest.TestCase):  # AC-6
    def test_toml_files_list_the_key(self):
        for name in ("defaults.toml", os.path.join("templates", "revali.toml")):
            with self.subTest(file=name):
                with open(os.path.join(ROOT, name), "rb") as fh:
                    self.assertEqual(tomllib.load(fh)["validate"]["guard_tests"], [])

    def test_docs_describe_it(self):
        def flat(*parts):
            with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
                return " ".join(fh.read().split())

        conf = flat("docs", "configuration", "validation.md")
        for needle in (
            "`[validate] guard_tests` (default `[]`)",
            "whether it runs `test` or reuses the baseline",
            "The base rerun and the review stage's smoke run do not add them",
            "names no file in HEAD",
        ):
            self.assertIn(needle, conf)
        self.assertIn(
            "guard_tests`, are added to validation's `{files}`",
            flat("docs", "sandbox", "session.md"),
        )


if __name__ == "__main__":
    unittest.main()
