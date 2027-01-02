"""Reviewer acceptance tests for perf/fewer-git-calls, AC-8: a message about a git command that
failed names the base as before (`origin/main`), not by its commit id, whichever command it was."""

import os
import stat
import unittest

from revali import EXIT_ERROR, gitops, preflight
from tests.helpers import RepoCase, git, run_cli


class TheBaseKeepsItsName(RepoCase):
    def test_a_run_that_cannot_count_the_changed_lines(self):
        # the base's version of a changed file is missing from the repository (a damaged or
        # partial clone): git lists the changed files but cannot count their lines
        git(["checkout", "-q", "main"], self.repo)
        self.write("src/old.py", "x = 1\n")
        self.commit_all("on the base")
        git(["push", "-q", "origin", "main"], self.repo)
        git(["checkout", "-q", "feature/mul"], self.repo)
        git(["merge", "-q", "--no-edit", "main"], self.repo)
        self.write("src/old.py", "x = 2\n")
        self.commit_all("change it")
        base, blob = (git(["rev-parse", r], self.repo).strip() for r in ("main", "main:src/old.py"))
        stored = os.path.join(self.repo, ".git", "objects", blob[:2], blob[2:])
        os.chmod(stored, stat.S_IREAD | stat.S_IWRITE)
        os.remove(stored)

        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        said = [line for line in out.splitlines() if "the run stopped with GitError" in line]
        self.assertEqual(len(said), 1, out)
        self.assertIn("origin/main", said[0])
        self.assertNotIn(base, said[0])

    def test_every_question_about_the_change(self):
        gone = "0" * 39 + "1"
        ctx = preflight.Context(cwd=self.repo, repo_root=self.repo, base_ref="origin/main")
        ctx.base_sha = gone
        ctx.head_sha = git(["rev-parse", "HEAD"], self.repo).strip()
        base, head = ctx.compared
        for name, ask in {
            "name_status": lambda: gitops.name_status(base, head, self.repo),
            "diff_text": lambda: gitops.diff_text(base, head, self.repo),
            "trailer_commits": lambda: gitops.trailer_commits(base, head, "X", self.repo),
            "diff_numstat": lambda: gitops.diff_numstat(base, head, self.repo),
            "last_add_commit": lambda: gitops.last_add_commit(base, head, "src/calc.py", self.repo),
        }.items():
            with self.subTest(name=name):
                with self.assertRaises(gitops.GitError) as caught:
                    ask()
                self.assertIn("origin/main", str(caught.exception))
                self.assertNotIn(gone, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
