"""M3.66: `[merge] required_checks` names the CI checks `revali merge` waits to see passed, and
a `gh pr checks` that failed is not a PR without checks."""

import os
import tomllib
import unittest
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK, merge
from revali.config import ConfigError, load_defaults, parse_project_config
from revali.procs import ProcTimeout
from revali.state import State
from tests.helpers import ROOT, RepoCase, claude_entry, run_cli

OFFLINE = {"exit": 1, "error": 'Post "https://api.github.com/graphql": dial tcp: no such host'}


def check(name, bucket):
    return {"name": name, "state": bucket.upper(), "bucket": bucket}


def flat(*rel):
    with open(os.path.join(ROOT, *rel), encoding="utf-8") as fh:
        return " ".join(fh.read().split())


class MergeCase(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"
        patcher = mock.patch.object(merge, "RETRY_WAIT_S", 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def ready(self, *merge_lines):
        if merge_lines:
            text = self.read("revali.toml").replace(
                "[merge]\n", "[merge]\n%s\n" % "\n".join(merge_lines)
            )
            self.write("revali.toml", text)
            self.commit_all("merge settings")
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)

    def calls(self, *argv):
        return [c for c in self.fake_calls("gh") if c["argv"][: len(argv)] == list(argv)]

    def merge_with(self, *answers):
        self.scenario({"checks_sequence": list(answers)})
        return run_cli(["merge"])

    def assert_merged(self, code, out, asked):
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(self.calls("pr", "checks")), asked, out)
        self.assertEqual(len(self.calls("pr", "merge")), 1)

    def assert_not_merged(self, result, code):
        self.assertEqual(result[0], code, result[1])
        self.assertEqual(self.calls("pr", "merge"), [])
        self.assertEqual(State.load(self.rdir()).stage, "ready_to_merge")


class NoNames(MergeCase):
    """AC-1: the default keeps the old reading of every state."""

    def test_default_is_empty(self):
        self.assertEqual(load_defaults()["merge"]["required_checks"], [])

    def test_skipped_is_green(self):
        self.ready()
        code, out = self.merge_with([check("test", "skipping"), check("lint", "pass")])
        self.assert_merged(code, out, asked=1)
        self.assertIn("CI checks green: test, lint", out)

    def test_no_checks_is_not_asked_twice(self):
        self.ready()
        code, out = self.merge_with([])
        self.assert_merged(code, out, asked=1)
        self.assertIn("no CI checks on the PR", out)

    def test_pending_lines_are_unchanged(self):
        self.ready("checks_timeout_min = 0")
        result = self.merge_with([check("ci", "pending"), check("lint", "pass")])
        self.assert_not_merged(result, EXIT_ERROR)
        self.assertIn("CI checks still pending after 0 minutes: ci", result[1])


class Named(MergeCase):
    """AC-2, AC-3, AC-5: what a named check must show before the merge."""

    NAMES = 'required_checks = ["test"]'

    def test_skipped_then_pending_then_passed(self):
        self.ready(self.NAMES)
        code, out = self.merge_with(
            [check("changes", "pass"), check("test", "skipping")],
            [check("changes", "pending"), check("test", "skipping")],
            [check("changes", "pass"), check("test", "pending")],
            [check("changes", "pass"), check("test", "pass")],
        )
        self.assert_merged(code, out, asked=4)
        self.assertIn("waiting for CI: test (skipped)", out)
        self.assertIn("waiting for CI: test (skipped), changes (pending)", out)
        self.assertIn("waiting for CI: test (pending)", out)

    def test_absent_then_passed(self):
        self.ready(self.NAMES)
        code, out = self.merge_with([], [check("lint", "pass")], [check("test", "pass")])
        self.assert_merged(code, out, asked=3)
        self.assertEqual(out.count("waiting for CI: test (not reported)"), 2, out)
        self.assertNotIn("no CI checks on the PR", out)

    def test_another_pending_check_is_waited_for(self):
        self.ready(self.NAMES)
        code, out = self.merge_with(
            [check("test", "pass"), check("lint", "pending")],
            [check("test", "pass"), check("lint", "skipping")],
        )
        self.assert_merged(code, out, asked=2)
        self.assertIn("waiting for CI: lint (pending)", out)

    def test_every_name_must_pass(self):
        self.ready('required_checks = ["test", "lint"]')
        code, out = self.merge_with(
            [check("test", "pass"), check("lint", "skipping")],
            [check("test", "pass"), check("lint", "pass")],
        )
        self.assert_merged(code, out, asked=2)

    def test_two_checks_of_one_name_must_both_pass(self):
        self.ready(self.NAMES)
        code, out = self.merge_with(
            [check("test", "pass"), check("test", "skipping")],
            [check("test", "pass"), check("test", "pass")],
        )
        self.assert_merged(code, out, asked=2)

    def test_names_compare_exactly(self):
        self.ready(self.NAMES, "checks_timeout_min = 0")
        result = self.merge_with([check("Test", "pass"), check("test / unit", "pass")])
        self.assert_not_merged(result, EXIT_ERROR)

    def test_a_failure_stops_at_once(self):
        self.ready(self.NAMES)
        for checks, name in (
            ([check("test", "fail")], "test"),
            ([check("test", "cancel")], "test"),
            ([check("test", "pass"), check("test", "fail")], "test"),
            ([check("lint", "fail")], "lint"),  # `test` not reported yet
            ([check("test", "skipping"), check("lint", "cancel")], "lint"),
        ):
            with self.subTest(checks=checks):
                before = len(self.calls("pr", "checks"))
                self.scenario({"checks": checks})
                result = run_cli(["merge"])
                self.assert_not_merged(result, EXIT_ACTION)
                self.assertIn("CI checks failed: %s" % name, result[1])
                self.assertEqual(len(self.calls("pr", "checks")), before + 1)


class NamedTimeout(MergeCase):
    """AC-4"""

    def test_message_names_each_check_and_its_state(self):
        self.ready('required_checks = ["a", "b", "c", "d"]', "checks_timeout_min = 0")
        result = self.merge_with(
            [
                check("a", "pass"),
                check("b", "pending"),
                check("c", "skipping"),
                check("other", "pending"),
                check("done", "skipping"),
            ]
        )
        self.assert_not_merged(result, EXIT_ERROR)
        self.assertIn(
            "after 0 minutes: b (pending), c (skipped), d (not reported), other (pending)",
            result[1],
        )
        self.assertIn("gh pr checks 7 --json name", result[1])  # where to look a name up

    def test_no_checks_at_all(self):
        self.ready('required_checks = ["test"]', "checks_timeout_min = 0")
        result = self.merge_with([])
        self.assert_not_merged(result, EXIT_ERROR)
        self.assertIn("test (not reported)", result[1])


class ChecksCallFails(MergeCase):
    """AC-7, without required_checks."""

    def test_offline_twice_stops(self):
        self.ready()
        result = self.merge_with(OFFLINE, OFFLINE, [])
        self.assert_not_merged(result, EXIT_ERROR)
        self.assertIn("gh pr checks failed", result[1])
        self.assertIn("no such host", result[1])
        self.assertEqual(len(self.calls("pr", "checks")), 2)

    def test_one_failure_is_retried(self):
        self.ready()
        code, out = self.merge_with(OFFLINE, [check("ci", "pass")])
        self.assert_merged(code, out, asked=2)

    def test_each_poll_gets_its_retry(self):
        self.ready()
        pending = [check("ci", "pending")]
        code, out = self.merge_with(OFFLINE, pending, OFFLINE, [check("ci", "pass")])
        self.assert_merged(code, out, asked=4)

    def test_output_that_is_not_a_list_of_checks(self):
        self.ready()
        for text in ("", "<html>", '{"message": "Bad gateway"}', "[1]"):
            with self.subTest(text=text):
                self.scenario({"checks": {"stdout": text}})
                result = run_cli(["merge"])
                self.assert_not_merged(result, EXIT_ERROR)
                self.assertIn("gh pr checks failed", result[1])

    def test_a_call_that_times_out(self):
        self.ready()
        real = merge.run

        def run(cmd, **kw):
            if "checks" in cmd:
                raise ProcTimeout("timed out after 120s: gh")
            return real(cmd, **kw)

        with mock.patch.object(merge, "run", side_effect=run):
            result = run_cli(["merge"])
        self.assert_not_merged(result, EXIT_ERROR)
        self.assertIn("gh pr checks failed", result[1])
        self.assertIn("timed out after 120s", result[1])


class Config(unittest.TestCase):
    """AC-6"""

    def parse(self, lines, **kw):
        with open(os.path.join(ROOT, "templates", "revali.toml"), encoding="utf-8") as fh:
            data = fh.read()
        head, tail = data.split("[merge]\n", 1)
        rest = tail[tail.index("[pr]") :]
        return parse_project_config(head + "[merge]\n" + lines + "\n" + rest, **kw)

    def problems(self, lines, **kw):
        with self.assertRaises(ConfigError) as caught:
            self.parse(lines, **kw)
        return "; ".join(caught.exception.problems)

    def test_names(self):
        cfg = self.parse('required_checks = ["test", "lint / py"]')
        self.assertEqual(cfg.merge.required_checks, ["test", "lint / py"])

    def test_not_a_list_of_names(self):
        self.assertIn("merge.required_checks must be a list", self.problems("required_checks = 1"))
        self.assertIn("merge.required_checks", self.problems('required_checks = "test"'))
        for value in (
            '[""]',
            '["  "]',
            "[1]",
            '["test", ""]',
            '[["test"]]',
            '[" test"]',
            '["test "]',
        ):
            with self.subTest(value=value):
                text = self.problems("required_checks = %s" % value)
                self.assertIn("merge.required_checks must list", text)

    def test_names_without_the_wait(self):
        text = self.problems('wait_for_checks = false\nrequired_checks = ["test"]')
        self.assertIn("merge.required_checks", text)
        self.assertIn("wait_for_checks = true", text)
        self.assertFalse(self.parse("wait_for_checks = false").merge.wait_for_checks)

    def test_the_two_keys_in_two_layers(self):
        user = {"merge": {"wait_for_checks": False}}
        text = self.problems('required_checks = ["test"]', user_sections=user)
        self.assertIn("wait_for_checks = true", text)


class Documents(unittest.TestCase):
    """AC-8"""

    def test_configuration(self):
        text = flat("docs", "configuration", "pull-requests.md")
        self.assertIn("`[merge] required_checks`", text)
        self.assertIn("as `gh pr checks <n> --json name` prints them", text)
        self.assertIn("also skips on a ready PR", text)
        self.assertIn("`ready_for_review`", text)
        self.assertIn("always() && !github.event.pull_request.draft", text)

    def test_side_effects(self):
        text = flat("docs", "side-effects", "merge.md")
        self.assertIn("`[merge] required_checks`", text)
        self.assertIn("tried once more", text)

    def test_template(self):
        with open(os.path.join(ROOT, "templates", "revali.toml"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertEqual(tomllib.loads(text)["merge"]["required_checks"], [])
        self.assertIn("gh pr checks <n> --json name", text)
        self.assertIn("ready PR", text)


if __name__ == "__main__":
    unittest.main()
