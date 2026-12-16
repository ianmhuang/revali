"""Acceptance tests for fix/gh-timeouts-warn: a `gh` that hangs until its timeout, or cannot be
started, while revali reports a result is a warning. The run or the merge keeps its exit code,
its stage and its record. The hang is put in at `procs.run`, below the retry, so a call that is
repeated shows up as a second attempt. Each test runs for a timeout and, where the criterion
names it, for a gh that cannot be started."""

import json
import os
import unittest
from unittest import mock

from revali import EXIT_ACTION, EXIT_OK, procs
from tests.fixtures.make_sample_repo import LOCAL_NEW_TEST, LOCAL_TEST, toml_str
from tests.helpers import RepoCase, approve_response, claude_entry, git, run_cli

RDIR = ".revali/feature__mul"
LOG = RDIR + "/logs/revali.log"
TEST_ID = "tests/test_review_mul.py::MulTests::test_product"
OTHER_ID = "tests/test_review_mul.py::MulTests::test_zero"
ISSUE_URL = "https://github.example/me/sample/issues/%d"
TIMED_OUT = procs.ProcTimeout("timed out after 120s: gh")
NOT_STARTED = procs.ExeNotFound("cannot execute gh: no such file")

WINDOWS = """
[validate.windows]
runner = "ssh"
host = "winbox"
test = %s
new_test = %s
""" % (
    toml_str(LOCAL_TEST),
    toml_str(LOCAL_NEW_TEST),
)


def diagnosis(test=TEST_ID):
    return {
        "summary": "mul adds instead of multiplying",
        "cause": "code",
        "introduced_by": "base",
        "failures": [{"test": test, "cause": "code", "introduced_by": "base", "note": "n"}],
        "recommendation": "return a * b",
    }


def has_words(cmd, words):
    """`words` appear next to each other in the command line."""
    cmd = [str(c) for c in cmd]
    n = len(words)
    return any(cmd[i : i + n] == list(words) for i in range(len(cmd) - n + 1))


class HangCase(RepoCase):
    exc = TIMED_OUT

    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"
        self.round_no = 0

    def broken(self, *words, flag="", before=None):
        """Every gh attempt whose command line has `words` in a row (and `flag`) raises
        `self.exc` after calling `before(cmd)`; everything else runs. The attempts are collected
        in `self.attempts`."""
        real = procs.run
        self.attempts = []

        def run(cmd, *args, **kwargs):
            if has_words(cmd, words) and (not flag or flag in cmd):
                self.attempts.append([str(c) for c in cmd])
                if before:
                    before(self.attempts[-1])
                raise self.exc
            return real(cmd, *args, **kwargs)

        return mock.patch.object(procs, "run", run)

    def state_json(self):
        return json.loads(self.read(RDIR + "/state.json"))

    def creates(self):
        return [c["argv"] for c in self.fake_calls("gh") if c["argv"][:2] == ["issue", "create"]]

    def touch(self, message):
        self.write("src/calc.py", self.read("src/calc.py") + "\n# round %d\n" % self.round_no)
        self.commit_all(message)

    def passing_run(self, message="more work"):
        self.round_no += 1
        if self.round_no > 1:
            self.touch(message)
        self.runner_scenario({"default": 0})
        self.claude(claude_entry(write_tests=self.round_no == 1))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("READY TO MERGE", out)
        self.assertEqual(self.state_json()["stage"], "ready_to_merge")
        return out

    def failing_run(self, test=TEST_ID):
        """The validation fails on a bug the base already had, which asks for an issue."""
        self.round_no += 1
        if self.round_no > 1:
            self.touch("another try")
        validation, base = "validate-r%d" % self.round_no, "base-r%d" % self.round_no
        self.runner_scenario(
            {"default": 0, "results": {validation: {"new_test": 1}, base: {"new_test": 1}}}
        )
        self.claude(
            claude_entry(write_tests=self.round_no == 1),
            claude_entry(diagnosis(test), write_tests=False),
        )
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)
        state = self.state_json()
        self.assertEqual(state["stage"], "needs_action")
        self.assertEqual(state["validations"][-1]["result"], "FAIL")
        self.assertEqual(state["pending_effect"], "")
        return out


class Reporting(HangCase):
    def test_pr_body_of_a_passing_run(self):  # AC-1
        with self.broken("pr", "edit", flag="--body-file"):
            self.passing_run()
        self.assertTrue(self.attempts)
        self.assertIn("warning: could not update the PR body: %s" % self.exc, self.read(LOG))

    def test_pr_body_after_changes_requested(self):  # AC-1
        finding = {
            "id": "F1",
            "file": "src/calc.py",
            "line": 1,
            "severity": "high",
            "kind": "correctness",
            "text": "wrong result",
            "suggestion": "fix it",
        }
        data = approve_response(verdict="CHANGES_REQUESTED", findings=[finding])
        self.claude(claude_entry(data))
        with self.broken("pr", "edit", flag="--body-file"):
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertTrue(self.attempts)
        self.assertIn("changes requested", out)
        state = self.state_json()
        self.assertEqual(state["stage"], "needs_action")
        self.assertEqual(state["last_verdict"], "CHANGES_REQUESTED")
        self.assertIn("warning: could not update the PR body: %s" % self.exc, self.read(LOG))

    def test_ready_mark(self):  # AC-2
        with self.broken("pr", "ready"):
            self.passing_run()
        self.assertEqual(len(self.attempts), 1)
        log = self.read(LOG)
        self.assertIn("warning: gh pr ready failed: %s" % self.exc, log)
        self.assertNotIn("marked ready", log)

    def test_review_and_validation_comments(self):  # AC-3
        pending = []

        def note(_cmd):
            pending.append(self.state_json()["pending_effect"])

        with self.broken("pr", "comment", before=note):
            self.passing_run()
        self.assertEqual(pending, ["comment:review-1", "comment:validate-1"])
        self.assertEqual(self.state_json()["pending_effect"], "")
        log = self.read(LOG)
        for name in ("review-1", "validate-1"):
            self.assertIn("warning: could not post comment %s: %s" % (name, self.exc), log)

    def test_issue_listing(self):  # AC-4
        with self.broken("issue", "list"):
            self.failing_run()
        self.assertTrue(self.attempts)
        self.assertEqual(len(self.creates()), 1)
        self.assertEqual(self.state_json()["validations"][0]["issue"], 41)
        self.assertIn("warning: could not list the open issues: ", self.read(LOG))

    def test_label_listing(self):  # AC-4
        with self.broken("label", "list"):
            self.failing_run()
        self.assertTrue(self.attempts)
        creates = self.creates()
        self.assertEqual(len(creates), 1)
        self.assertNotIn("--label", creates[0])
        self.assertEqual(self.state_json()["validations"][0]["issue"], 41)
        self.assertIn("warning: gh label list failed: ", self.read(LOG))

    def test_issue_comments_after_the_merge(self):  # AC-6
        self.failing_run()
        self.scenario({"issue_create": {"number": 42, "url": ISSUE_URL % 42}})
        self.failing_run(OTHER_ID)
        self.passing_run("repair both\n\nFixes #41\nFixes #42\n")
        with self.broken("issue", "comment", "41"):
            code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(self.attempts), 1)
        self.assertIn("warning: could not comment on issue #41: ", out)
        # what follows the failed comment still happens: the other issue, the local follow-up
        # (the base checked out, the branch deleted) and the archive
        self.assertIn("commented on issue #42", out)
        self.assertEqual(git(["rev-parse", "--abbrev-ref", "HEAD"], self.repo).strip(), "main")
        self.assertEqual(git(["branch", "--list", "feature/mul"], self.repo).strip(), "")
        self.assertIn("MERGED: PR #7", out)
        self.assertIn("archived to", out)
        self.assertFalse(self.exists(RDIR))


class ReportingWithoutGh(Reporting):
    exc = NOT_STARTED


class HungCreate(HangCase):
    def test_the_result_is_recorded_and_the_warning_says_it_may_exist(self):  # AC-5
        pending = []

        def note(_cmd):
            pending.append(self.state_json()["pending_effect"])

        with self.broken("issue", "create", before=note):
            self.failing_run()
        self.assertEqual(pending, ["issue"])  # one attempt: a hung create is not repeated
        state = self.state_json()
        self.assertEqual(state["issues"], [])
        self.assertEqual(state["validations"][0]["issue"], 0)
        self.assertRegex(self.read(LOG), r"warning: .*issue may have been opened")


class HungCreateOnTwoPlatforms(HangCase):
    """Both platforms fail on the same bug of the base, and the first create hangs (AC-5)."""

    def setUp(self):
        super().setUp()
        toml = self.read("revali.toml").replace(
            'platforms = ["linux"]', 'platforms = ["linux", "windows"]'
        )
        self.write("revali.toml", toml + WINDOWS)
        self.commit_all("two platforms")

    def issues_of_the_run(self):
        """Run until the validation fails; the issue number recorded for each platform."""
        labels = ("validate-r1-linux", "validate-r1-windows", "base-r1-linux", "base-r1-windows")
        self.runner_scenario({"default": 0, "results": {name: {"new_test": 1} for name in labels}})
        self.claude(
            claude_entry(),
            claude_entry(diagnosis(), write_tests=False),
            claude_entry(diagnosis(), write_tests=False),
        )
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)
        state = self.state_json()
        self.assertEqual(state["stage"], "needs_action")
        self.assertEqual(state["pending_effect"], "")
        record = state["validations"][0]
        self.assertEqual(record["result"], "FAIL")
        self.assertEqual([p["result"] for p in record["platforms"]], ["FAIL", "FAIL"])
        return [p["issue"] for p in record["platforms"]]

    def create_attempts(self):
        return [cmd for cmd in self.attempts if has_words(cmd, ("issue", "create"))]

    def test_no_second_create_when_the_listing_does_not_show_the_issue(self):  # AC-5
        with self.broken("issue", "create"):
            issues = self.issues_of_the_run()
        self.assertEqual(len(self.create_attempts()), 1)
        self.assertEqual(issues, [0, 0])
        self.assertEqual(self.state_json()["issues"], [])

    def test_no_second_create_when_the_listing_hangs_too(self):  # AC-5
        with self.broken("issue"):
            issues = self.issues_of_the_run()
        self.assertEqual(len(self.create_attempts()), 1)
        self.assertEqual(issues, [0, 0])
        self.assertEqual(self.state_json()["issues"], [])

    def test_the_second_reuses_the_issue_the_hung_create_opened(self):  # AC-5
        def opened(cmd):
            """GitHub got the request: the issue is listed from now on."""
            title = cmd[cmd.index("--title") + 1]
            self._scenario["issues"] = [{"number": 41, "title": title, "url": ISSUE_URL % 41}]
            # not self.scenario(): that would start the claude answers over
            with open(self.scenario_path, "w", encoding="utf-8") as fh:
                json.dump(self._scenario, fh)

        with self.broken("issue", "create", before=opened):
            issues = self.issues_of_the_run()
        self.assertEqual(len(self.create_attempts()), 1)
        self.assertEqual(issues, [0, 41])


if __name__ == "__main__":
    unittest.main()
