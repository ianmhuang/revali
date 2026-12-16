"""fix/fix-due-on-stop (M3.13): a CHANGES_REQUESTED round owes its fix from the moment its
verdict is saved, and the state's head is the reviewer's test commit, whatever stops the run
before its exit-2 summary."""

import types
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK, gitops
from revali.preflight import Stop
from revali.state import State
from tests.helpers import RepoCase, approve_response, claude_entry, git, run_cli
from tests.test_fix_cycle_owed import APPROVED, CR, OwedCase


def head(repo):
    return git(["rev-parse", "HEAD"], repo).strip()


def failing_second_push():
    """The PR stage's push goes through; the push of the reviewer's test commit fails."""
    real = gitops.push_branch
    calls = []

    def push(*args, **kwargs):
        calls.append(args)
        if len(calls) == 2:
            return types.SimpleNamespace(ok=False, text="remote rejected")
        return real(*args, **kwargs)

    return mock.patch.object(gitops, "push_branch", push)


class StoppedAfterTheVerdict(OwedCase):
    def stopped_round(self, patch, expected):
        """Round 1 asks for changes and the run stops after the verdict with `patch` on."""
        self.claude(claude_entry(CR), claude_entry(APPROVED, write_tests=False))
        with patch:
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn(expected, out)
        state = State.load(self.rdir())
        self.assertEqual(state.last_verdict, "CHANGES_REQUESTED")
        test_commit = state.rounds[-1]["test_commit"]
        self.assertTrue(test_commit)
        self.assertEqual(head(self.repo), test_commit)
        return state, test_commit

    def assert_owed_then_counted_once(self, test_commit):
        """AC-1, AC-2, AC-3"""
        calls = self.reviewer_calls()
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertIn("nothing changed since the last review", out)
        self.assertIn("round 1 requested changes", out)
        self.assertIn("review-1.md", out)
        self.assertEqual(self.reviewer_calls(), calls)
        self.assert_one_fix_cycle()  # fix on top of the test commit: one cycle, round 2 approves
        state = State.load(self.rdir())
        self.assertEqual(len(state.rounds), 2)
        self.assertEqual(state.test_commits.count(test_commit), 1)
        git(["fetch", "-q", "origin"], self.repo)
        remote = git(["rev-parse", "origin/feature/mul"], self.repo).strip()
        git(["merge-base", "--is-ancestor", test_commit, remote], self.repo)  # raises if not

    def test_the_push_of_the_test_commit_fails(self):
        state, commit = self.stopped_round(
            failing_second_push(), "git push of the test commit failed"
        )
        self.assertTrue(state.fix_due)
        self.assertEqual(state.head_sha, commit)
        self.assert_owed_then_counted_once(commit)

    def test_the_tree_moved_before_the_push(self):
        moved = Stop(
            EXIT_ERROR, "the working tree moved under the run; the test commit was not pushed"
        )
        state, commit = self.stopped_round(
            mock.patch("revali.pipeline.check_tree_unmoved", side_effect=moved),
            "the test commit was not pushed",
        )
        self.assertTrue(state.fix_due)
        self.assertEqual(state.head_sha, commit)
        self.assert_owed_then_counted_once(commit)

    def test_an_unexpected_stop_after_the_push(self):
        # a gh that fails or hangs there is a warning (tests/test_gh_timeouts.py); this is any
        # other stop between the push of the test commit and the end of the round
        full = Stop(EXIT_ERROR, "the comment's file cannot be written")
        state, commit = self.stopped_round(
            mock.patch("revali.pr.post_comment", side_effect=full),
            "the comment's file cannot be written",
        )
        self.assertTrue(state.fix_due)
        self.assert_owed_then_counted_once(commit)


class Unchanged(OwedCase):
    """AC-4"""

    def test_an_exit_two_round_is_counted_once(self):
        self.changes_requested(claude_entry(APPROVED, write_tests=False))
        self.assert_nothing_changed()
        self.assert_one_fix_cycle()

    def test_an_approved_round_stopped_at_its_push_resumes_at_validation(self):
        self.claude(claude_entry(approve_response()))
        with failing_second_push():
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        state = State.load(self.rdir())
        self.assertFalse(state.fix_due)
        calls_before = self.reviewer_calls()
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("continuing there without a new review", out)
        self.assertEqual(self.reviewer_calls(), calls_before)
        self.assertEqual(State.load(self.rdir()).fixes, 0)


class ArchiveAfterAStoppedPush(RepoCase):
    """AC-5 (PR #86 F2): the recorded head vouches for the local branch only when the PR could
    have shown it."""

    def setUp(self):
        super().setUp()
        git(["push", "-q", "-u", "origin", "feature/mul"], self.repo)  # what the pr stage does
        self.scenario({"pr_create": {"number": 7, "url": "https://x/pull/7", "state": "MERGED"}})

    def recorded(self, head, test_commits):
        State(
            repo="me/sample",
            branch="feature/mul",
            base="main",
            stage="needs_action",
            pr_number=7,
            head_sha=head,
            test_commits=test_commits,
        ).save(self.rdir())

    def make_test_commit(self):
        self.write("tests/test_extra.py", "def test_x():\n    pass\n")
        self.commit_all("test: review tests (round 1)")
        return head(self.repo)

    def archive(self):
        git(["checkout", "-q", "main"], self.repo)
        code, out = run_cli(["archive", "--branch", "feature/mul"])
        self.assertEqual(code, EXIT_OK, out)
        return out

    def branch(self):
        return gitops.rev_parse("refs/heads/feature/mul", self.repo)

    def test_an_unpushed_test_commit_keeps_the_branch(self):
        commit = self.make_test_commit()
        self.recorded(commit, [commit])
        out = self.archive()
        self.assertIn(
            "local branch feature/mul kept: its tip %s is the reviewer's test commit, which "
            "origin/feature/mul does not hold" % commit[:10],
            out,
        )
        self.assertEqual(self.branch(), commit)

    def test_a_later_commit_on_an_unpushed_test_commit_keeps_the_branch(self):
        commit = self.make_test_commit()
        self.recorded(commit, [commit])
        self.write("later.txt", "not pushed\n")
        self.commit_all("after the last run")
        tip = head(self.repo)
        out = self.archive()
        self.assertIn("local branch feature/mul kept: its tip %s is not in" % tip[:10], out)
        self.assertEqual(self.branch(), tip)

    def test_a_pushed_test_commit_lets_the_branch_go(self):
        commit = self.make_test_commit()
        git(["push", "-q", "origin", "feature/mul"], self.repo)
        self.recorded(commit, [commit])
        out = self.archive()
        self.assertIn("local branch feature/mul removed", out)
        self.assertFalse(self.branch())

    def test_without_the_remote_branch_a_test_commit_lets_the_branch_go(self):
        """Round 2 F3: the remote branch deleted with the merge and pruned is the usual end."""
        commit = self.make_test_commit()
        git(["push", "-q", "origin", "feature/mul"], self.repo)
        git(["update-ref", "-d", "refs/remotes/origin/feature/mul"], self.repo)  # pruned
        self.recorded(commit, [commit])
        out = self.archive()
        self.assertIn("local branch feature/mul removed", out)
        self.assertFalse(self.branch())

    def test_an_author_head_still_vouches_without_the_remote_branch(self):
        tip = head(self.repo)
        git(["update-ref", "-d", "refs/remotes/origin/feature/mul"], self.repo)
        self.recorded(tip, [])
        out = self.archive()
        self.assertIn("local branch feature/mul removed", out)
