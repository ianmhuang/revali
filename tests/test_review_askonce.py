"""Reviewer acceptance tests for perf/fewer-git-calls: how many git processes a `preflight` and a
`run` start, which answers may be used again, and that what can change during a run is still seen.

AC-1, AC-2: counts. AC-3, AC-4, AC-9: reuse. AC-5, AC-6, AC-7: a branch or base that moves.
AC-10: the messages of `preflight` about the base."""

import contextlib
import os
import subprocess
import unittest
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK, gitops, review
from tests.helpers import TEST_REVIEW_MUL, RepoCase, claude_entry, git, run_cli

ABOUT_TWO_COMMITS = ("diff", "log", "merge-base")


@contextlib.contextmanager
def git_started():
    """The argument lists of the git processes started inside the block."""
    started, real = [], subprocess.Popen.__init__

    def init(popen, args, *rest, **kw):
        if isinstance(args, (list, tuple)):
            name = os.path.basename(str(args[0])).lower()
            if name in ("git", "git.exe"):
                started.append(tuple(str(a) for a in args[1:]))
        return real(popen, args, *rest, **kw)

    with mock.patch.object(subprocess.Popen, "__init__", init):
        yield started


def questions(started):
    return [args for args in started if args[0] in ABOUT_TWO_COMMITS]


def shown(started):
    return "\n".join(" ".join(args) for args in started)


class HowOften(RepoCase):
    def test_a_preflight(self):
        # AC-1
        with git_started() as started:
            code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertLessEqual(len(started), 20, shown(started))
        asked = questions(started)
        self.assertEqual(len(asked), len(set(asked)), shown(asked))

    def test_a_run_whose_round_commits_a_test(self):
        # AC-2; AC-5: the suppression is only in the commit the run itself makes
        text = TEST_REVIEW_MUL.replace(
            "import unittest\n", "import os  # noqa: F401\nimport unittest\n", 1
        )
        self.claude(claude_entry(write_files={"tests/test_review_mul.py": text}))
        with git_started() as started:
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("added by the branch: 1 lint suppression", out)
        self.assertIn("noqa", git(["show", "HEAD:tests/test_review_mul.py"], self.repo))
        self.assertLessEqual(len(started), 42, shown(started))

    def test_another_process_asks_again(self):
        # AC-9: with the memory of this process emptied nothing is left to answer from
        counts = []
        for _ in range(2):
            gitops.between.cache_clear()
            with git_started() as started:
                code, out = run_cli(["preflight"])
            self.assertEqual(code, EXIT_OK, out)
            counts.append(len(questions(started)))
        self.assertGreater(counts[0], 0)
        self.assertEqual(counts[0], counts[1])
        self.assertIsNotNone(gitops.between.cache_info().maxsize)


class WhichAnswers(RepoCase):
    with_remote = False

    def test_full_ids_once_and_names_every_time(self):
        # AC-3
        base, head = (git(["rev-parse", r], self.repo).strip() for r in ("main", "HEAD"))
        with git_started() as started:
            first = gitops.name_status(base, head, self.repo)
            self.assertEqual(gitops.name_status(base, head, self.repo), first)
        self.assertEqual(len(started), 1, shown(started))

        named = gitops.name_status(base, "HEAD", self.repo)
        self.assertEqual(named, first)
        self.write("src/later.py", "x = 1\n")
        self.commit_all("later")
        added = ("A", ("src/later.py",))
        self.assertNotIn(added, named)
        self.assertIn(added, gitops.name_status(base, "HEAD", self.repo))
        self.assertIn(added, gitops.name_status("main", "HEAD", self.repo))
        self.assertEqual(gitops.name_status(base, head, self.repo), first)

        git(["branch", "-f", "main", "HEAD"], self.repo)
        self.assertEqual(gitops.name_status("main", "HEAD", self.repo), [])

    def test_a_failure_is_not_kept(self):
        # AC-4: the commit is out of reach for the first question and there for the second
        self.write("src/later.py", "x = 1\n")
        self.commit_all("later")
        base, head = (git(["rev-parse", r], self.repo).strip() for r in ("main", "HEAD"))
        stored = os.path.join(self.repo, ".git", "objects", head[:2], head[2:])
        os.rename(stored, stored + ".away")
        try:
            with self.assertRaises(gitops.GitError):
                gitops.name_status(base, head, self.repo)
        finally:
            os.rename(stored + ".away", stored)
        self.assertIn(("A", ("src/later.py",)), gitops.name_status(base, head, self.repo))


class SomethingMoves(RepoCase):
    def test_the_base_goes_back_during_the_run(self):
        # AC-7: compared with the older base, the prompt would show the base's own file as added
        git(["checkout", "-q", "main"], self.repo)
        self.write("src/base_only.py", "ONLY_ON_THE_BASE = 1\n")
        self.commit_all("on the base")
        git(["push", "-q", "origin", "main"], self.repo)
        git(["checkout", "-q", "feature/mul"], self.repo)
        git(["merge", "-q", "--no-edit", "main"], self.repo)
        base = git(["rev-parse", "main"], self.repo).strip()
        push = gitops.push_branch

        def push_then_move(*args, **kw):
            res = push(*args, **kw)
            git(["update-ref", "refs/remotes/origin/main", "main~1"], self.repo)
            return res

        self.claude(claude_entry())
        with mock.patch.object(gitops, "push_branch", push_then_move):
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        prompt = self.fake_calls("claude")[0]["prompt"]
        self.assertIn("+def mul(", prompt)
        self.assertNotIn("ONLY_ON_THE_BASE", prompt)
        self.assertNotIn(base, prompt)

    def test_head_is_detached_while_the_reviewer_works(self):
        # AC-6: the commit stays the same, only the branch is no longer checked out
        head = git(["rev-parse", "HEAD"], self.repo).strip()
        spawn = review.spawn_reviewer

        def spawn_then_detach(*args, **kw):
            answer = spawn(*args, **kw)
            git(["checkout", "-q", "--detach"], self.repo)
            return answer

        self.claude(claude_entry())
        with mock.patch.object(review, "spawn_reviewer", spawn_then_detach):
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn(
            "the working tree moved under the run: expected branch feature/mul at %s, found HEAD "
            "at %s; nothing was committed or pushed" % (head[:10], head[:10]),
            out,
        )
        self.assertEqual(git(["rev-parse", "feature/mul"], self.repo).strip(), head)


class AboutTheBase(RepoCase):
    """AC-10"""

    def says(self, code, message, *args):
        got, out = run_cli(["preflight", *args])
        self.assertEqual(got, code, out)
        self.assertIn(message, out)

    def test_no_such_base(self):
        self.says(EXIT_ERROR, "ERROR: base branch 'gone' does not exist", "--base", "gone")

    def test_nothing_beyond_the_base(self):
        git(["push", "-q", "origin", "HEAD:main"], self.repo)
        self.says(
            EXIT_ERROR,
            "ERROR: no commits on this branch beyond origin/main; nothing to review",
        )

    def test_behind_the_base(self):
        git(["checkout", "-q", "main"], self.repo)
        self.write("src/newer.py", "x = 1\n")
        self.commit_all("newer")
        git(["push", "-q", "origin", "main"], self.repo)
        git(["checkout", "-q", "feature/mul"], self.repo)
        self.says(
            EXIT_ACTION,
            "ACTION NEEDED: branch is behind origin/main; rebase onto it and run again "
            "(the review restarts)",
        )

    def test_a_repository_without_a_commit(self):
        empty = os.path.join(self.tmp, "empty")
        git(["init", "-q", empty], self.tmp)
        git(["config", "user.name", "t"], empty)
        git(["config", "user.email", "t@example.invalid"], empty)
        os.chdir(empty)
        with self.assertRaises(gitops.GitError) as caught:
            run_cli(["preflight"])
        self.assertIn("git rev-parse --abbrev-ref HEAD failed: ", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
