"""Reviewer acceptance tests for feature/selfcheck-move-out: merge, archive and clean.

AC-3: `revali merge` and `revali archive` put the moved files back into the branch directory
      before it is archived, so the archive holds `selfcheck.md` next to `change.md`; when
      the branch directory has a file of that name again, the moved one is archived as
      `selfcheck-checked.md`; with an empty `[paths] archive_dir` they are deleted with the
      branch directory; `revali clean` deletes them with the branch directory. After any of
      the three nothing of the branch is left held under the user directory.

Black-box through the CLI on the fixture repository (fake gh, fake Reviewer, real git). The
fixture's PR is number 7 of me/sample, so the branch directory is archived as
`<user directory>/archive/me__sample/7-feature__mul/`.
"""

import os

from revali import EXIT_OK
from tests.helpers import claude_entry, git, run_cli
from tests.test_review_selfcheckgate import BOTH, REQUIRED
from tests.test_review_selfcheckmoved import NAME, MovedRepo


class Archived(MovedRepo):
    def reviewed(self):
        """Round 1 approved and validated; the author's file was moved before it."""
        self.author_writes(BOTH)
        self.claude(claude_entry())
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse(os.path.exists(self.the_file()))
        self.assertEqual(self.by_name(), {NAME: BOTH})

    def dest(self, *parts):
        return os.path.join(self.home, "archive", "me__sample", "7-feature__mul", *parts)

    def archived_text(self, name):
        with open(self.dest(name), "r", encoding="utf-8", newline="") as fh:
            return fh.read()

    def assert_nothing_held(self):
        """No self-check file under the user directory outside the archive, and no file at
        all where the holding directories are."""
        self.assertEqual(self.outside(), {})
        left = []
        for top, _dirs, names in os.walk(os.path.join(self.home, "held")):
            left += [os.path.join(top, name) for name in names]
        self.assertEqual(left, [])

    def test_merge_archives_it_next_to_change_md(self):
        """AC-3: after `revali merge` the archived branch directory holds `selfcheck.md`
        with the author's text beside `change.md`."""
        self.reviewed()
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse(os.path.exists(self.rdir()))
        self.assertTrue(os.path.isfile(self.dest("change.md")), out)
        self.assertEqual(self.archived_text(NAME), BOTH)
        self.assert_nothing_held()

    def test_a_later_rounds_file_is_archived_too(self):
        """AC-3: two rounds, a file moved before each. The archive holds the checked
        `selfcheck.md` and `selfcheck-r2.md`, each with its own text."""
        self.review_keys(*REQUIRED)
        later = self.two_rounds()
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.archived_text(NAME), BOTH)
        self.assertEqual(self.archived_text("selfcheck-r2.md"), later)
        self.assert_nothing_held()

    def test_a_file_of_the_same_name_keeps_both(self):
        """AC-3: the author wrote `selfcheck.md` again after the review. The archive keeps
        that file under its name and the moved one as `selfcheck-checked.md`."""
        self.reviewed()
        again = "- AC-1: written after the review\n"
        self.author_writes(again)
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.archived_text(NAME), again)
        self.assertEqual(self.archived_text("selfcheck-checked.md"), BOTH)
        self.assert_nothing_held()

    def test_a_file_that_cannot_be_put_back_is_not_left_held(self):
        """AC-3: nothing of the branch is left held after `merge`, also when the moved file
        cannot be put back: the branch directory has directories (not empty) under both
        names the file could take, `selfcheck.md` and `selfcheck-checked.md`. The merge
        still ends with exit 0 and archives the branch directory, its output names the file,
        and no later change on this branch directory finds a held self-check."""
        self.reviewed()
        for name in (NAME, "selfcheck-checked.md"):
            os.makedirs(os.path.join(self.rdir(), name))
            path = os.path.join(self.rdir(), name, "keep.txt")
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("a directory where the file would go\n")
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn(NAME, out)
        self.assertFalse(os.path.exists(self.rdir()))
        self.assertTrue(os.path.isfile(self.dest("change.md")), out)
        self.assertTrue(os.path.isdir(self.dest(NAME)), out)
        self.assert_nothing_held()

    def test_an_empty_archive_dir_deletes_it(self):
        """AC-3: `[paths] archive_dir = ""` in the user's config: merge deletes the branch
        directory, archives nothing and leaves nothing held."""
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write('[paths]\narchive_dir = ""\n')
        self.reviewed()
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse(os.path.exists(self.rdir()))
        self.assertFalse(os.path.isdir(os.path.join(self.home, "archive")))
        self.assert_nothing_held()

    def test_archive_takes_it_along(self):
        """AC-3: the PR was merged outside revali; `revali archive --branch feature/mul`
        archives the branch directory with `selfcheck.md` in it."""
        self.reviewed()
        self.scenario(
            {
                "pr_create": {
                    "number": 7,
                    "url": "https://github.example/me/sample/pull/7",
                    "state": "MERGED",
                }
            }
        )
        git(["checkout", "-q", "main"], self.repo)
        code, out = run_cli(["archive", "--branch", "feature/mul"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(os.path.isfile(self.dest("change.md")), out)
        self.assertEqual(self.archived_text(NAME), BOTH)
        self.assert_nothing_held()

    def test_clean_deletes_it(self):
        """AC-3: `revali clean feature/mul` deletes the branch directory and the moved
        file; nothing is archived."""
        self.reviewed()
        code, out = run_cli(["clean", "feature/mul"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse(os.path.exists(self.rdir()))
        self.assertFalse(os.path.isdir(os.path.join(self.home, "archive")))
        self.assert_nothing_held()
