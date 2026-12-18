"""Reviewer acceptance tests for feature/selfcheck-move-out: the moved copy and its place.

AC-2: when the branch directory has no `selfcheck.md` but a moved one exists (a run that
      moved it and ended before round 1 was recorded, or `revali reset`), the self-check
      reads the moved one, with the same outcomes; a copy in the branch directory is read
      first.
AC-4: two checkouts of one repository with a branch directory of the same name have
      different holding directories.

Black-box through the CLI and `preflight` on the fixture repository. A run "restarted after
the move and before round 1 was recorded" is one whose Reviewer session failed: the file was
moved, the run ended with exit 1 and no round is in the state. The fixture's branch changes 4
lines, so with the defaults a file with one line is not checked and is moved all the same;
the project's keys are set afterwards, which makes the check apply to the next preflight.
"""

import os

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK
from revali.state import State
from tests.helpers import claude_entry, git, run_cli
from tests.test_review_selfcheckgate import BOTH, REQUIRED, summaries
from tests.test_review_selfcheckmoved import FAILED, NAME, ONLY_ONE, MovedRepo

PASSED = ["selfcheck: 2 AC, 0 not met"]


class Restarted(MovedRepo):
    def interrupted(self, text):
        """A run that moved the author's file and ended before round 1 was recorded."""
        self.author_writes(text)
        self.claude(claude_entry(**FAILED))
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertEqual(len(State.load(self.rdir()).rounds), 0)
        self.assertFalse(os.path.exists(self.the_file()))
        self.assertEqual(self.by_name(), {NAME: text})

    def test_a_complete_moved_copy_passes_and_the_run_goes_on(self):
        """AC-2: `selfcheck = true`, the file has both ACs and was moved by a run that then
        failed. `revali preflight` does not call the file missing: it prints `selfcheck: 2
        AC, 0 not met`. The next run does the same and finishes round 1."""
        self.review_keys(*REQUIRED)
        self.interrupted(BOTH)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(summaries(out.splitlines()), PASSED)
        self.assertNotIn("is missing", out)
        self.claude(claude_entry())
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(summaries(out.splitlines()), PASSED)
        self.assertEqual(len(State.load(self.rdir()).rounds), 1)
        self.assertEqual(self.by_name(), {NAME: BOTH})

    def test_an_incomplete_moved_copy_stops_like_one_in_the_branch_directory(self):
        """AC-2: the moved file has a line for AC-1 only. Once the check applies, preflight
        stops with exit 2 and names AC-2, as it does for such a file in the branch
        directory; it does not say the file is missing."""
        self.interrupted(ONLY_ONE)
        self.review_keys(*REQUIRED)
        stop, _lines = self.refused()
        self.assertEqual(stop.exit_code, EXIT_ACTION)
        self.assertIn("no line for AC-2", stop.message)
        self.assertNotIn("is missing", stop.message)

    def test_a_file_in_the_branch_directory_is_read_before_the_moved_one(self):
        """AC-2: the moved copy lacks AC-2 and the author writes a complete file into the
        branch directory: preflight passes on the new file."""
        self.interrupted(ONLY_ONE)
        self.review_keys(*REQUIRED)
        self.author_writes(BOTH)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(summaries(out.splitlines()), PASSED)

    def test_an_incomplete_file_in_the_branch_directory_is_not_saved_by_the_moved_one(self):
        """AC-2: the moved copy is complete and the file now in the branch directory lacks
        AC-2: the branch directory's file is the one checked, so preflight stops."""
        self.interrupted(BOTH)
        self.review_keys(*REQUIRED)
        self.author_writes(ONLY_ONE)
        stop, _lines = self.refused()
        self.assertEqual(stop.exit_code, EXIT_ACTION)
        self.assertIn("no line for AC-2", stop.message)

    def test_after_reset_the_moved_copy_is_the_one_checked(self):
        """AC-2: round 1 is recorded with the file moved, then `revali reset` forgets the
        round. The moved copy is still held, and the preflight before the new round 1 reads
        it: it has no line for AC-2, so preflight stops with exit 2 and says so."""
        self.author_writes(ONLY_ONE)
        self.claude(claude_entry())
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse(os.path.exists(self.the_file()))
        code, out = run_cli(["reset"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.by_name(), {NAME: ONLY_ONE})
        self.review_keys(*REQUIRED)
        stop, _lines = self.refused()
        self.assertEqual(stop.exit_code, EXIT_ACTION)
        self.assertIn("no line for AC-2", stop.message)
        self.assertNotIn("is missing", stop.message)


class TwoCheckouts(MovedRepo):
    def test_clean_in_a_worktree_leaves_the_main_trees_file(self):
        """AC-4: the main tree's run moved its file. A linked worktree of the same
        repository has a branch directory of the same name; `revali clean` there deletes
        that directory and what is held for it. The main tree's file is held under another
        directory, so it is still there afterwards, with its text."""
        self.author_writes(BOTH)
        self.claude(claude_entry())
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.by_name(), {NAME: BOTH})
        other = os.path.join(self.tmp, "worktree")
        git(["worktree", "add", "-q", "--detach", other], self.repo)
        branch_dir = os.path.join(other, ".revali", "feature__mul")
        os.makedirs(branch_dir)
        with open(os.path.join(branch_dir, "notes.txt"), "w", encoding="utf-8") as fh:
            fh.write("the worktree's own branch directory\n")
        os.chdir(other)
        try:
            code, out = run_cli(["clean", "feature/mul"])
        finally:
            os.chdir(self.repo)
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse(os.path.exists(branch_dir))
        self.assertTrue(os.path.isdir(self.rdir()))
        self.assertEqual(self.by_name(), {NAME: BOTH})
