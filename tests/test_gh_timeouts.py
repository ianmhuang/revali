"""A gh that hangs or cannot be started while revali reports a result is a warning, like one
that fails: the run or the merge keeps its result (fix/gh-timeouts-warn, 1.0.0 audit)."""

import os
import unittest
from contextlib import contextmanager
from unittest import mock

from revali import EXIT_ACTION, EXIT_OK, gitops, pr
from revali.procs import ExeNotFound, ProcTimeout
from revali.state import State
from tests.helpers import ROOT, claude_entry, run_cli
from tests.test_every_platform import PlatformCase
from tests.test_every_platform import diagnosis as platform_diagnosis
from tests.test_issues import REVALI_LOG, IssueCase

HUNG = ProcTimeout("timed out after 120s: gh")
MISSING = ExeNotFound("executable not found on PATH: gh")


@contextmanager
def gh_raises(exc, *words):
    """Every gh call whose argv holds all of `words` raises `exc`; the others, and git's, run
    for real. Yields the list of the calls that raised."""
    raised = []

    def wrap(real):
        def fake(cmd, *args, **kwargs):
            if all(w in cmd for w in words):
                raised.append(list(cmd))
                raise exc
            return real(cmd, *args, **kwargs)

        return fake

    with (
        mock.patch.object(pr, "run_retry", side_effect=wrap(pr.run_retry)),
        mock.patch.object(gitops, "run_retry", side_effect=wrap(gitops.run_retry)),
    ):
        yield raised


class TimeoutCase(IssueCase):
    exc = HUNG  # what gh does; the `...WithoutGh` classes repeat the tests with MISSING

    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def state(self):
        return State.load(self.rdir())

    def ready_run(self):
        """A run whose review approves and whose validation passes."""
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("READY TO MERGE", out)
        self.assertEqual(self.state().stage, "ready_to_merge")
        self.assertEqual(self.state().pending_effect, "")
        return self.read(REVALI_LOG)

    def failed_validation(self):
        """A run whose validation fails on a bug the base already had."""
        out = self.fail_run()  # exit 2
        state = self.state()
        self.assertEqual(state.stage, "needs_action")
        self.assertEqual([v["result"] for v in state.validations], ["FAIL"])
        self.assertEqual(state.pending_effect, "")
        return out


class DuringARun(TimeoutCase):
    def test_the_pr_body(self):  # AC-1
        with gh_raises(self.exc, "pr", "edit", "--body-file") as raised:
            log = self.ready_run()
        self.assertTrue(raised)
        self.assertIn("warning: could not update the PR body: %s" % self.exc, log)

    def test_the_pr_body_after_a_failed_validation(self):  # AC-1
        with gh_raises(self.exc, "pr", "edit", "--body-file") as raised:
            self.failed_validation()
        self.assertTrue(raised)

    def test_the_ready_mark(self):  # AC-2
        with gh_raises(self.exc, "pr", "ready") as raised:
            log = self.ready_run()
        self.assertEqual(len(raised), 1)
        self.assertIn("warning: gh pr ready failed: %s" % self.exc, log)
        self.assertNotIn("marked ready", log)

    def test_both_comments(self):  # AC-3
        with gh_raises(self.exc, "pr", "comment") as raised:
            log = self.ready_run()
        self.assertEqual(len(raised), 2)
        for name in ("review-1", "validate-1"):
            self.assertIn("warning: could not post comment %s: %s" % (name, self.exc), log)

    def test_the_comment_after_a_failed_validation(self):  # AC-3
        with gh_raises(self.exc, "pr", "comment"):
            self.failed_validation()
        self.assertEqual(self.state().validations[0]["issue"], 41)


class DuringARunWithoutGh(DuringARun):
    exc = MISSING


class OpeningTheIssue(TimeoutCase):
    def test_the_listing(self):  # AC-4
        with gh_raises(self.exc, "issue", "list"):
            self.failed_validation()
        self.assertEqual(len(self.gh("issue", "create")), 1)
        self.assertEqual(self.state().validations[0]["issue"], 41)
        self.assertIn(
            "warning: could not list the open issues: gh issue list failed: %s" % self.exc,
            self.read(REVALI_LOG),
        )

    def test_the_label_list(self):  # AC-4
        with gh_raises(self.exc, "label", "list"):
            self.failed_validation()
        creates = self.gh("issue", "create")
        self.assertEqual(len(creates), 1)
        self.assertNotIn("--label", creates[0])
        self.assertIn(
            "warning: gh label list failed: %s; issue opened without a label" % self.exc,
            self.read(REVALI_LOG),
        )


class OpeningTheIssueWithoutGh(OpeningTheIssue):
    exc = MISSING


class CreatingTheIssue(TimeoutCase):
    def test_the_create_is_not_repeated_and_may_have_worked(self):  # AC-5
        with gh_raises(HUNG, "issue", "create") as raised:
            self.failed_validation()
        self.assertEqual(len(raised), 1)
        self.assertEqual(self.state().issues, [])
        self.assertEqual(self.state().validations[0]["issue"], 0)
        self.assertIn(
            "warning: could not open the issue: the issue may have been opened all the same: "
            "gh issue create failed: timed out after 120s",
            self.read(REVALI_LOG),
        )

    def test_a_create_that_never_started_opened_nothing(self):  # AC-5
        with gh_raises(MISSING, "issue", "create"):
            self.failed_validation()
        log = self.read(REVALI_LOG)
        self.assertIn("warning: could not open the issue: gh issue create failed", log)
        self.assertNotIn("may have been opened", log)

    def test_a_create_that_failed_says_nothing_of_the_kind(self):  # AC-5
        self.scenario({"issue_exit": 1})
        self.failed_validation()
        self.assertNotIn("may have been opened", self.read(REVALI_LOG))


class TwoPlatforms(PlatformCase):
    """PR #153 round 1 F1: both platforms fail on the same bug of the base."""

    def both_fail(self):
        self.platforms()
        labels = ("validate-r1-linux", "validate-r1-windows", "base-r1-linux", "base-r1-windows")
        self.runner_scenario({"default": 0, "results": {n: {"new_test": 1} for n in labels}})
        self.claude(
            claude_entry(),
            claude_entry(platform_diagnosis("base"), write_tests=False),
            claude_entry(platform_diagnosis("base"), write_tests=False),
        )
        code, out = self.go()
        self.assertEqual(code, EXIT_ACTION, out)
        return [p["issue"] for p in self.state().validations[0]["platforms"]], out

    def test_a_create_that_timed_out_is_not_tried_for_the_second(self):
        with gh_raises(HUNG, "issue", "create") as raised:
            issues, out = self.both_fail()
        self.assertEqual(len(raised), 1)
        self.assertEqual(issues, [0, 0])
        self.assertIn("warning: no issue opened for the pre-existing failure on windows", out)

    def test_nor_when_the_listing_hangs_too(self):
        with gh_raises(HUNG, "issue") as raised:
            issues, _ = self.both_fail()
        self.assertEqual(len([c for c in raised if "create" in c]), 1)
        self.assertEqual(issues, [0, 0])

    def test_the_second_reuses_the_issue_the_listing_shows(self):
        opened = {"number": 41, "url": "https://x/issues/41"}
        real = gitops.gh_open_issues
        with gh_raises(HUNG, "issue", "create") as raised:

            def listing(*args, **kwargs):
                if not raised:
                    return real(*args, **kwargs)
                argv = raised[0]
                return [{**opened, "title": argv[argv.index("--title") + 1]}]

            with mock.patch.object(gitops, "gh_open_issues", side_effect=listing):
                issues, _ = self.both_fail()
        self.assertEqual(len(raised), 1)
        self.assertEqual(issues, [0, 41])

    def test_a_create_that_never_started_is_tried_for_the_second(self):
        with gh_raises(MISSING, "issue", "create") as raised:
            self.both_fail()
        self.assertEqual(len(raised), 2)


class AfterTheMerge(TimeoutCase):
    def test_the_issue_comment(self):  # AC-6
        self.fail_run()
        self.write("src/calc.py", self.read("src/calc.py") + "\n# fixed\n")
        self.commit_all("Fixes #41")
        self.runner_scenario({"default": 0})
        self.claude(claude_entry(write_tests=False))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        with gh_raises(self.exc, "issue", "comment") as raised:
            code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(raised), 1)
        self.assertIn("warning: could not comment on issue #41: %s" % self.exc, out)
        self.assertIn("MERGED: PR #7", out)
        self.assertIn("archived to", out)
        self.assertFalse(os.path.isdir(self.rdir()))


class AfterTheMergeWithoutGh(AfterTheMerge):
    exc = MISSING


class Docs(unittest.TestCase):
    def flat(self, name):
        with open(os.path.join(ROOT, "docs", name), "r", encoding="utf-8") as fh:
            return " ".join(fh.read().split())

    def test_the_promises(self):  # AC-7
        side = self.flat("side-effects/comments-issues.md") + self.flat("side-effects/run.md")
        for phrase in (
            "A failure of either, a `gh` that times out or cannot be started included, is a "
            "warning in the log and the run goes on",
            "A comment that cannot be posted, a `gh` that times out or cannot be started "
            "included, is a warning in the log",
            "A `gh` call here that fails, times out or cannot be started is a warning in the log",
            "A `gh issue create` that timed out may have opened the issue all the same",
            "another platform of the same validation with the same failures reuses that issue "
            "when the listing shows it and opens none when it does not",
            "A comment that fails, times out or cannot be started is a warning, and the rest of "
            "the merge goes on",
        ):
            self.assertIn(phrase, side)
        for page in ("", "/running", "/results", "/fix-cycles"):
            text = self.flat("workflow%s.md" % page)
            self.assertNotIn("the PR comment cannot be posted", text, page)


if __name__ == "__main__":
    unittest.main()
