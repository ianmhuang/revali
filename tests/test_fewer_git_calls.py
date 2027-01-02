"""revali asks git each question about a branch once: how often git is started, when an answer may
be used again, and that everything that can change is still asked for."""

import contextlib
import os
import re
import subprocess
import unittest
from unittest import mock

from revali import gitops, preflight
from tests.helpers import (
    TEST_REVIEW_MUL,
    RepoCase,
    claude_entry,
    git,
    run_cli,
)

SKIPPING = TEST_REVIEW_MUL.replace(
    "    def test_zero", '    @unittest.skip("x")\n    def test_zero'
)


@contextlib.contextmanager
def git_starts():
    """The git commands this process starts."""
    started, real = [], subprocess.Popen.__init__

    def start(popen, args, *a, **kw):
        if os.path.basename(str(args[0])).lower() in ("git", "git.exe"):
            started.append([str(x) for x in args[1:]])
        real(popen, args, *a, **kw)

    with mock.patch.object(subprocess.Popen, "__init__", start):
        yield started


class Counted(RepoCase):
    def test_one_preflight(self):
        # AC-1
        with git_starts() as started:
            code, out = run_cli(["preflight"])
        self.assertEqual(code, 0, out)
        self.assertLessEqual(len(started), 20, "\n".join(map(" ".join, started)))

    def test_one_run_with_a_round_that_commits_a_test(self):
        # AC-2, AC-5: the line on skips reads the branch after the round's commit
        self.claude(claude_entry(write_files={"tests/test_review_mul.py": SKIPPING}))
        with git_starts() as started:
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, 0, out)
        self.assertIn("added by the branch: 1 skip", out)
        self.assertLessEqual(len(started), 42, "\n".join(map(" ".join, started)))


class Again(RepoCase):
    """When an answer is used again."""

    with_remote = False

    def setUp(self):
        super().setUp()
        self.base, self.head = (gitops.rev_parse(r, self.repo) for r in ("main", "HEAD"))

    def questions(self, base, head):
        return {
            "name_status": lambda: gitops.name_status(base, head, self.repo),
            "diff_text": lambda: gitops.diff_text(base, head, self.repo),
            "merge_base": lambda: gitops.merge_base(base, head, self.repo),
            "trailer_commits": lambda: gitops.trailer_commits(base, head, "X", self.repo),
            "diff_numstat": lambda: gitops.diff_numstat(base, head, self.repo),
            "last_add_commit": lambda: gitops.last_add_commit(base, head, "new.txt", self.repo),
            "diff_paths": lambda: gitops.diff_paths(base, head, self.repo),
            "added_matching": lambda: gitops.added_matching(base, head, self.repo, ["*"]),
        }

    def test_every_question_revali_asks_by_id_is_checked_here(self):
        # AC-8: one that goes round `_about` shows its ids in an error (review round 1, F1)
        asked = set()
        for folder, _, files in os.walk(os.path.dirname(gitops.__file__)):
            for name in files:
                if name.endswith(".py"):
                    with open(os.path.join(folder, name), encoding="utf-8") as fh:
                        asked |= set(re.findall(r"gitops\.(\w+)\(\s*\*ctx\.compared", fh.read()))
        self.assertGreater(len(asked), 5)
        self.assertEqual(asked - set(self.questions("", "")), set())

    def test_two_full_ids_are_asked_about_once(self):
        # AC-3
        for name, ask in self.questions(self.base, self.head).items():
            gitops.between.cache_clear()  # some of them are about the same answer of git
            with self.subTest(name=name), git_starts() as started:
                self.assertEqual(ask(), ask())
                self.assertEqual(len(started), 1)

    def test_a_name_or_a_short_id_is_asked_about_each_time(self):
        # AC-3
        for base, head in (
            ("main", self.head),
            (self.base, "HEAD"),
            (self.base[:12], self.head),
            (self.base, self.head[:12]),
        ):
            for name, ask in self.questions(base, head).items():
                with self.subTest(name=name, base=base, head=head), git_starts() as started:
                    self.assertEqual(ask(), ask())
                    self.assertEqual(len(started), 2)

    def test_the_names_and_the_ids_give_the_same_answer(self):
        # AC-3
        named = self.questions("main", "HEAD")
        for name, ask in self.questions(self.base, self.head).items():
            with self.subTest(name=name):
                self.assertEqual(ask(), named[name]())
        self.assertEqual(gitops.merge_base(self.base, self.head, self.repo), self.base)

    def test_a_caller_that_changes_its_list_does_not_change_the_answer(self):
        # AC-3
        first = gitops.name_status(self.base, self.head, self.repo)
        kept = list(first)
        first.clear()
        self.assertEqual(gitops.name_status(self.base, self.head, self.repo), kept)

    def test_a_failure_is_asked_about_again(self):
        # AC-4: the commit arrives after the first question, as a fetch would bring it
        other = os.path.join(self.tmp, "other")
        git(["clone", "-q", self.repo, other], self.tmp)
        git(["config", "user.name", "t"], other)
        git(["config", "user.email", "t@example.invalid"], other)
        with open(os.path.join(other, "new.txt"), "w", encoding="utf-8") as fh:
            fh.write("new\n")
        git(["add", "-A"], other)
        git(["commit", "-q", "-m", "new"], other)
        new = git(["rev-parse", "HEAD"], other).strip()
        for ask in self.questions(self.base, new).values():
            self.assertRaises(gitops.GitError, ask)
        git(["fetch", "-q", other, "HEAD"], self.repo)
        for name, ask in self.questions(self.base, new).items():
            with self.subTest(name=name):
                ask()
        self.assertIn(("A", ("new.txt",)), gitops.name_status(self.base, new, self.repo))

    def test_the_answers_kept_are_limited(self):
        # AC-9
        limit = gitops.between.cache_info().maxsize
        self.assertIsNotNone(limit)
        self.assertLessEqual(limit, 32)

    def test_an_error_names_the_base_and_not_its_id(self):
        # AC-8
        gone = "0" * 39 + "1"
        base, head = gitops.Commit(gone, "origin/main"), gitops.Commit(self.head, "HEAD")
        for name, ask in self.questions(base, head).items():
            with self.subTest(name=name):
                with self.assertRaises(gitops.GitError) as caught:
                    ask()
                self.assertIn("origin/main", str(caught.exception))
                self.assertNotIn(gone, str(caught.exception))
                self.assertNotIn(self.head, str(caught.exception))


class Moving(RepoCase):
    def test_the_base_moves_during_a_run(self):
        # AC-7, AC-8: origin/main comes to hold the branch's own change after preflight; compared
        # with that, nothing would be left to review
        push, base = gitops.push_branch, gitops.rev_parse("main", self.repo)

        def then_move(*args, **kw):
            res = push(*args, **kw)
            git(["update-ref", "refs/remotes/origin/main", "HEAD"], self.repo)
            return res

        self.claude(claude_entry(write_files={"tests/test_review_mul.py": SKIPPING}))
        with mock.patch.object(gitops, "push_branch", then_move):
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, 0, out)
        (call,) = self.fake_calls("claude")
        self.assertIn("+def mul(", call["prompt"])
        self.assertIn("src/calc.py", call["prompt"])
        self.assertNotIn(base, call["prompt"])
        self.assertIn("added by the branch: 1 skip", out)

    def expected(self, **kw):
        ctx = preflight.Context(cwd=self.repo, repo_root=self.repo, branch="feature/mul")
        ctx.head_sha = gitops.rev_parse("HEAD", self.repo)
        for name, value in kw.items():
            setattr(ctx, name, value)
        return ctx

    def test_a_commit_and_another_branch_are_seen(self):
        # AC-6
        ctx = self.expected()
        self.assertEqual(preflight.tree_moved(ctx), "")
        self.write("src/more.py", "x = 1\n")
        self.commit_all()
        now = gitops.rev_parse("HEAD", self.repo)
        was = "expected branch feature/mul at %s, found " % ctx.head_sha[:10]
        self.assertEqual(preflight.tree_moved(ctx), was + "feature/mul at " + now[:10])
        git(["checkout", "-q", "main"], self.repo)
        main = gitops.rev_parse("HEAD", self.repo)
        self.assertEqual(preflight.tree_moved(ctx), was + "main at " + main[:10])
        git(["checkout", "-q", "--detach"], self.repo)
        self.assertEqual(preflight.tree_moved(ctx), was + "HEAD at " + main[:10])

    def test_a_branch_with_no_commit_yet_gives_the_error_it_gave(self):
        # AC-6, AC-10
        ctx = self.expected()
        git(["checkout", "-q", "--orphan", "empty"], self.repo)
        with self.assertRaises(gitops.GitError) as caught:
            preflight.tree_moved(ctx)
        self.assertIn("git rev-parse --abbrev-ref HEAD failed: ", str(caught.exception))
        self.assertEqual(gitops.committed_under(self.repo, "src"), [])


class Base(RepoCase):
    """AC-10"""

    with_remote = False

    def check(self, base):
        ctx = preflight.Context(cwd=self.repo, repo_root=self.repo, base=base)
        with self.assertRaises(preflight.Stop) as caught:
            preflight.check_base(ctx)
        return caught.exception.exit_code, caught.exception.message

    def test_the_messages_are_the_same(self):
        none = "no commits on this branch beyond %s; nothing to review"
        behind = "branch is behind %s; rebase onto it and run again (the review restarts)"
        self.assertEqual(self.check("gone"), (1, "base branch 'gone' does not exist"))
        self.assertEqual(self.check("feature/mul"), (1, none % "feature/mul"))
        # the id of an annotated tag is not the id of its commit
        git(["tag", "-a", "-m", "here", "here"], self.repo)
        self.assertEqual(self.check("here"), (1, none % "here"))
        git(["checkout", "-q", "main"], self.repo)
        self.assertEqual(self.check("feature/mul"), (2, behind % "feature/mul"))
        self.write("src/more.py", "x = 1\n")
        self.commit_all()
        self.assertEqual(self.check("feature/mul"), (2, behind % "feature/mul"))
        git(["checkout", "-q", "--orphan", "empty"], self.repo)
        self.assertEqual(self.check("main"), (2, behind % "main"))

    def test_no_commit_in_the_repository(self):
        empty = os.path.join(self.tmp, "empty")
        git(["init", "-q", "-b", "main", empty], self.tmp)
        os.chdir(empty)
        with self.assertRaises(gitops.GitError) as caught:
            run_cli(["preflight"])
        self.assertIn("git rev-parse --abbrev-ref HEAD failed: ", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
