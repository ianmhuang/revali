"""Review of feature/merge-required-checks (M3.66), AC-7: a `gh pr checks` that fails for
another reason than a PR without checks is tried once more, and a second failure stops the
merge with exit 1 and gh's error, with nothing merged; it is no longer read as "no CI checks".

Black-box through the CLI. The fake gh answers `pr checks` from the scenario file, one answer
per call (`checks_sequence`, the last one repeated): a list is the PR's checks, [] is gh's own
"no checks reported" (exit 1), and a dict is a call that failed with that exit code and error.
Every call is logged, so a test reads how often the checks were asked for and whether
`gh pr merge` ran. The pause before the retry is set to 0 to keep the tests short; nothing
else is patched."""

import os
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK, merge
from revali.state import State
from tests.helpers import RepoCase, claude_entry, run_cli

# what gh prints without a network: exit 1, nothing on stdout
OFFLINE = {"exit": 1, "error": 'Post "https://api.github.com/graphql": dial tcp: no such host'}
BAD_GATEWAY = {"exit": 1, "error": "HTTP 502: Bad Gateway (https://api.github.com/graphql)"}
SILENT = {"exit": 1}  # failed without a word


def check(name, bucket):
    """One check as `gh pr checks --json name,state,bucket` lists it."""
    return {"name": name, "state": bucket.upper(), "bucket": bucket}


class ChecksCase(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"
        patcher = mock.patch.object(merge, "RETRY_WAIT_S", 0, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def ready(self, *merge_lines):
        """A branch at READY TO MERGE, with these lines added to `[merge]` of revali.toml."""
        if merge_lines:
            text = self.read("revali.toml")
            self.assertIn("[merge]", text)
            self.write(
                "revali.toml", text.replace("[merge]", "[merge]\n" + "\n".join(merge_lines), 1)
            )
            self.commit_all("merge settings")
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)

    def gh(self, *head):
        return [c["argv"] for c in self.fake_calls("gh") if c["argv"][: len(head)] == list(head)]

    def run_merge(self, *answers):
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

    def assert_held(self, result, code, asked):
        self.assertEqual(result[0], code, result[1])
        self.assertEqual(self.gh("pr", "merge"), [], result[1])
        self.assertEqual(State.load(self.rdir()).stage, "ready_to_merge")
        self.assertEqual(result[2], asked, result[1])


class WithoutRequiredChecks(ChecksCase):
    """AC-7 with the default configuration: no `required_checks` key at all."""

    def test_two_failures_stop_the_merge(self):
        self.ready()
        # the third answer is the one the old reading led to: were gh asked a third time, or
        # the failure taken for "no checks", the PR would be merged
        for failure, shown in (
            (OFFLINE, "no such host"),
            (BAD_GATEWAY, "HTTP 502: Bad Gateway"),
            (SILENT, ""),
        ):
            for third in ([], [check("ci", "pass")]):
                with self.subTest(failure=failure, third=third):
                    result = self.run_merge(failure, failure, third)
                    self.assert_held(result, EXIT_ERROR, asked=2)
                    self.assertIn(shown, result[1])
                    self.assertNotIn("Traceback", result[1])

    def test_one_failure_is_tried_once_more(self):
        self.ready()
        # the second answer is read like any other: a failed check still needs the author
        result = self.run_merge(OFFLINE, [check("ci", "fail")])
        self.assert_held(result, EXIT_ACTION, asked=2)
        self.assertIn("CI checks failed: ci", result[1])
        result = self.run_merge(OFFLINE, [check("ci", "pass")])
        self.assert_merged(result, asked=2)

    def test_one_failure_then_no_checks_is_merged(self):
        self.ready()
        self.assert_merged(self.run_merge(BAD_GATEWAY, []), asked=2)

    def test_no_checks_is_not_a_failure(self):
        # gh's "no checks reported" also exits 1: it is an answer, not asked for twice
        self.ready()
        self.assert_merged(self.run_merge([]), asked=1)


class WithRequiredChecks(ChecksCase):
    """AC-7 holds with names in `required_checks` too."""

    def test_two_failures_stop_and_one_is_retried(self):
        self.ready('required_checks = ["unit-tests"]', "checks_timeout_min = 1")
        result = self.run_merge(OFFLINE, OFFLINE, [check("unit-tests", "pass")])
        self.assert_held(result, EXIT_ERROR, asked=2)
        self.assertIn("no such host", result[1])
        result = self.run_merge(OFFLINE, [check("unit-tests", "pass")])
        self.assert_merged(result, asked=2)
