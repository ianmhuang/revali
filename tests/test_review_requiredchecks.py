"""Review of feature/merge-required-checks (M3.66), AC-1 to AC-6: `[merge] required_checks`
names the CI checks `revali merge` must see passed before it merges.

Black-box through the CLI. The fake gh answers `pr checks` from the scenario file, one answer
per call (`checks_sequence`, the last one repeated), and logs every call, so a test reads the
exit code, the output, how often `gh pr checks` was asked and whether `gh pr merge` ran.
A wait is shown either with `checks_timeout_min = 0` (the first poll that is not green ends
the merge with exit 1) or with a sequence of answers under a one-minute timeout, so an
implementation that never sees green cannot loop for long. AC-6 reads the configuration with
`load_project_config`, as every command does; a name with a space at either end is refused
there too (the fix of round 1's F2)."""

import os
import re

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK
from revali.config import ConfigError, load_project_config
from revali.state import State
from tests.helpers import RepoCase, claude_entry, run_cli


def check(name, bucket):
    """One check as `gh pr checks --json name,state,bucket` lists it."""
    return {"name": name, "state": bucket.upper(), "bucket": bucket}


def with_merge_lines(text, lines):
    assert "[merge]" in text, text
    return text.replace("[merge]", "[merge]\n" + "\n".join(lines), 1)


class ChecksCase(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def ready(self, *merge_lines):
        """A branch at READY TO MERGE, with these lines added to `[merge]` of revali.toml."""
        if merge_lines:
            self.write("revali.toml", with_merge_lines(self.read("revali.toml"), merge_lines))
            self.commit_all("merge settings")
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)

    def gh(self, *head):
        return [c["argv"] for c in self.fake_calls("gh") if c["argv"][: len(head)] == list(head)]

    def merge(self, *answers):
        """`revali merge` against these answers of `gh pr checks`: (exit code, output, how
        often the checks were asked for)."""
        idx = self.scenario_path + ".checks_idx"
        if os.path.isfile(idx):
            os.remove(idx)
        self.scenario({"checks_sequence": list(answers)})
        before = len(self.gh("pr", "checks"))
        code, out = run_cli(["merge"])
        return code, out, len(self.gh("pr", "checks")) - before

    def assert_merged(self, result, asked):
        code, out, count = result
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(self.gh("pr", "merge")), 1, out)
        self.assertEqual(count, asked, out)
        # the merge came after the last look at the checks
        calls = [c["argv"][:2] for c in self.fake_calls("gh")]
        last_look = max(i for i, head in enumerate(calls) if head == ["pr", "checks"])
        self.assertGreater(calls.index(["pr", "merge"]), last_look)

    def assert_held(self, result, code):
        self.assertEqual(result[0], code, result[1])
        self.assertEqual(self.gh("pr", "merge"), [], result[1])
        self.assertEqual(State.load(self.rdir()).stage, "ready_to_merge")

    def assert_state_named(self, text, name, state):
        """`text` says `state` of the check `name`, in whatever punctuation."""
        pattern = re.escape(name) + r"[^,;\n]{0,24}" + re.escape(state)
        self.assertRegex(text, pattern)


class EmptyList(ChecksCase):
    """AC-1: the key is optional, [] by default, and [] keeps the old reading of the checks."""

    def test_default_is_an_empty_list(self):
        self.assertEqual(load_project_config(self.repo).merge.required_checks, [])

    def test_pending_failed_and_skipped_as_before(self):
        self.ready("required_checks = []", "checks_timeout_min = 0")
        # pending is waited for: with no time left the merge stops with exit 1
        result = self.merge([check("ci", "pending"), check("lint", "pass")])
        self.assert_held(result, EXIT_ERROR)
        self.assertIn("CI checks still pending after 0 minutes: ci", result[1])
        self.assertEqual(result[2], 1)
        # failed: the author must act
        result = self.merge([check("ci", "fail"), check("lint", "pass")])
        self.assert_held(result, EXIT_ACTION)
        self.assertIn("CI checks failed: ci", result[1])
        # skipped does not hold the merge
        result = self.merge([check("unit-tests", "skipping"), check("lint", "pass")])
        self.assert_merged(result, asked=1)

    def test_a_pr_without_checks_is_merged(self):
        self.ready("required_checks = []")
        self.assert_merged(self.merge([]), asked=1)


class Named(ChecksCase):
    """AC-2, AC-3 and the log line of AC-4: what a named check must show before the merge."""

    LINES = ('required_checks = ["unit-tests"]', "checks_timeout_min = 1")

    def waiting_lines(self, out):
        return [line for line in out.splitlines() if "waiting for CI" in line]

    def test_skipped_then_pending_then_passed(self):
        # AC-3: the draft's skipped run, then the new run pending, then passed
        self.ready(*self.LINES)
        result = self.merge(
            [check("changes", "pass"), check("unit-tests", "skipping")],
            [check("changes", "pass"), check("unit-tests", "pending")],
            [check("changes", "pass"), check("unit-tests", "pass")],
        )
        self.assert_merged(result, asked=3)
        lines = self.waiting_lines(result[1])
        self.assertEqual(len(lines), 2, result[1])
        self.assert_state_named(lines[0], "unit-tests", "skipped")
        self.assert_state_named(lines[1], "unit-tests", "pending")

    def test_not_reported_then_passed(self):
        # AC-2: no checks at all, then checks without the named one, then the named one
        self.ready(*self.LINES)
        result = self.merge(
            [],
            [check("lint", "pass")],
            [check("lint", "pass"), check("unit-tests", "pass")],
        )
        self.assert_merged(result, asked=3)
        lines = self.waiting_lines(result[1])
        self.assertEqual(len(lines), 2, result[1])
        for line in lines:
            self.assert_state_named(line, "unit-tests", "not reported")

    def test_another_pending_check_is_waited_for(self):
        # AC-2: the named check passed, but no other check may be pending
        self.ready(*self.LINES)
        result = self.merge(
            [check("unit-tests", "pass"), check("lint", "pending")],
            [check("unit-tests", "pass"), check("lint", "skipping")],
        )
        self.assert_merged(result, asked=2)
        lines = self.waiting_lines(result[1])
        self.assertEqual(len(lines), 1, result[1])
        self.assert_state_named(lines[0], "lint", "pending")

    def test_passed_at_the_first_look_merges_at_once(self):
        self.ready(*self.LINES)
        result = self.merge([check("unit-tests", "pass"), check("docs", "skipping")])
        self.assert_merged(result, asked=1)
        self.assertEqual(self.waiting_lines(result[1]), [])


class NamedTimeout(ChecksCase):
    """AC-4, and AC-2 for several names: no time left, so the first look decides."""

    NAMES = ("unit-tests", "lint-job", "docs-build", "deploy-preview")

    def test_timeout_names_each_check_and_its_state(self):
        self.ready(
            "required_checks = [%s]" % ", ".join('"%s"' % n for n in self.NAMES),
            "checks_timeout_min = 0",
        )
        with self.subTest("one of each state"):
            result = self.merge(
                [
                    check("unit-tests", "pass"),
                    check("lint-job", "pending"),
                    check("docs-build", "skipping"),
                    check("extra-check", "pending"),
                    check("old-check", "skipping"),
                ]
            )
            self.assert_held(result, EXIT_ERROR)
            self.assertEqual(result[2], 1)
            self.assert_state_named(result[1], "lint-job", "pending")
            self.assert_state_named(result[1], "docs-build", "skipped")
            self.assert_state_named(result[1], "deploy-preview", "not reported")
            self.assert_state_named(result[1], "extra-check", "pending")
        with self.subTest("the PR reports no checks at all"):
            result = self.merge([])
            self.assert_held(result, EXIT_ERROR)
            for name in self.NAMES:
                self.assert_state_named(result[1], name, "not reported")
        with self.subTest("all but one name passed"):
            answer = [check(n, "pass") for n in self.NAMES[:-1]]
            result = self.merge(answer + [check(self.NAMES[-1], "skipping")])
            self.assert_held(result, EXIT_ERROR)
            self.assert_state_named(result[1], "deploy-preview", "skipped")
        with self.subTest("names compare whole and with their case"):
            answer = [check(n, "pass") for n in self.NAMES[:-1]]
            result = self.merge(
                answer + [check("Deploy-Preview", "pass"), check("deploy-preview / eu", "pass")]
            )
            self.assert_held(result, EXIT_ERROR)
            self.assert_state_named(result[1], "deploy-preview", "not reported")
        # every name passed: green at the first look, whatever the timeout
        result = self.merge([check(n, "pass") for n in self.NAMES] + [check("x", "skipping")])
        self.assert_merged(result, asked=1)


class NamedFailure(ChecksCase):
    """AC-5: a failed or cancelled check ends the merge at once; one name twice."""

    LINES = ('required_checks = ["unit-tests"]', "checks_timeout_min = 1")

    def test_failed_or_cancelled_stops_at_once_with_exit_2(self):
        self.ready(*self.LINES)
        for answer, failed in (
            ([check("unit-tests", "fail")], "unit-tests"),
            ([check("unit-tests", "cancel")], "unit-tests"),
            ([check("unit-tests", "pass"), check("lint", "fail")], "lint"),
            ([check("lint", "fail")], "lint"),  # the named check not reported yet
            ([check("unit-tests", "skipping"), check("lint", "cancel")], "lint"),
            ([check("unit-tests", "pending"), check("lint", "fail")], "lint"),
            ([check("unit-tests", "pass"), check("unit-tests", "fail")], "unit-tests"),
        ):
            with self.subTest(answer=answer):
                result = self.merge(answer)
                self.assert_held(result, EXIT_ACTION)
                self.assertEqual(result[2], 1, result[1])  # not waited for
                self.assertIn("CI checks failed: %s" % failed, result[1])

    def test_two_checks_of_one_name_must_both_pass(self):
        self.ready(*self.LINES)
        result = self.merge(
            [check("unit-tests", "pass"), check("unit-tests", "skipping")],
            [check("unit-tests", "pass"), check("unit-tests", "pending")],
            [check("unit-tests", "pass"), check("unit-tests", "pass")],
        )
        self.assert_merged(result, asked=3)


class ConfigErrors(RepoCase):
    """AC-6: what `required_checks` may hold, and that it needs the wait."""

    def setUp(self):
        super().setUp()
        self.original = self.read("revali.toml")

    def load(self, *merge_lines):
        self.write("revali.toml", with_merge_lines(self.original, merge_lines))
        return load_project_config(self.repo)

    def problems(self, *merge_lines):
        with self.assertRaises(ConfigError) as caught:
            self.load(*merge_lines)
        text = "; ".join(caught.exception.problems)
        self.assertIn("required_checks", text)
        self.assertNotIn("unknown key", text)  # the key exists: the value is what is wrong
        return text

    def test_a_list_of_names_is_accepted(self):
        cfg = self.load('required_checks = ["unit-tests", "lint / py (3.12)"]')
        self.assertEqual(cfg.merge.required_checks, ["unit-tests", "lint / py (3.12)"])
        self.assertTrue(cfg.merge.wait_for_checks)

    def test_no_names_without_the_wait_is_accepted(self):
        cfg = self.load("wait_for_checks = false", "required_checks = []")
        self.assertFalse(cfg.merge.wait_for_checks)
        self.assertEqual(cfg.merge.required_checks, [])
        self.assertFalse(self.load("wait_for_checks = false").merge.wait_for_checks)

    def test_not_a_list_of_non_empty_strings(self):
        for value in ('"unit-tests"', "7", "true", '[""]', "[3]", '["unit-tests", ""]', '[["a"]]'):
            with self.subTest(value=value):
                self.problems("required_checks = %s" % value)

    def test_a_name_with_a_space_at_either_end(self):
        # names compare whole, so a padded one could never match a check: refused when the
        # configuration is read (round 1, F2), not waited for until the timeout
        for value in ('[" unit-tests"]', '["unit-tests "]', '["lint", " unit-tests "]'):
            with self.subTest(value=value):
                self.problems("required_checks = %s" % value)

    def test_names_while_the_wait_is_off(self):
        text = self.problems("wait_for_checks = false", 'required_checks = ["unit-tests"]')
        self.assertIn("wait_for_checks", text)

    def test_the_wait_switched_off_in_the_user_layer(self):
        # ~/.revali/config.toml (REVALI_HOME here) is a layer under revali.toml
        path = os.path.join(self.home, "config.toml")
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("[merge]\nwait_for_checks = false\n")
        text = self.problems('required_checks = ["unit-tests"]')
        self.assertIn("wait_for_checks", text)
