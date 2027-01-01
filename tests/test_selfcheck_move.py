"""feature/selfcheck-move-out (M3.61.3): the author's selfcheck.md leaves the repository
before every Reviewer session (AC-1), a restart reads the moved copy (AC-2), merge, archive
and clean take it along (AC-3), each checkout has its own holding directory (AC-4), the docs
say so (AC-5), and nothing changes without the file (AC-6).

The fixture's branch changes 4 lines; its change.md has AC-1 and AC-2.
"""

import contextlib
import errno
import os
import shutil
import unittest
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK, selfcheck
from revali.preflight import Stop, preflight
from revali.state import State
from tests.helpers import ROOT, RepoCase, approve_response, claude_entry, git, run_cli

SHOWN = ".revali/feature__mul/selfcheck.md"
BOTH = "- AC-1: src/calc.py mul; test_calc.test_mul\n- AC-2: src/calc.py mul; test_calc.test_zero\n"
TOKEN = "SELFCHECK-TOKEN-7741"
FINDING = {
    "id": "F1",
    "file": "src/calc.py",
    "line": 3,
    "severity": "high",
    "kind": "correctness",
    "text": "mul ignores negative numbers",
    "suggestion": "handle them",
}


def read(path):
    with open(path, "r", encoding="utf-8", newline="") as fh:
        return fh.read()


@contextlib.contextmanager
def on_another_drive(code, unlink_fails=False, part_fails=False):
    """os.replace of the author's selfcheck.md fails with errno `code` (EXDEV: the user
    directory is on another drive); with `unlink_fails` deleting it fails too (held open);
    with `part_fails` putting the copy in place fails (the earlier moved copy held open).
    Every other path goes through the real calls."""
    real_replace, real_unlink = os.replace, os.unlink

    def replace(src, dest, *a, **kw):
        if os.path.basename(src) == selfcheck.FILENAME:
            raise OSError(code, "cross-device" if code == errno.EXDEV else "refused")
        if part_fails and src.endswith(".part"):
            raise OSError(errno.EACCES, "target in use")
        return real_replace(src, dest, *a, **kw)

    def unlink(path, *a, **kw):
        if unlink_fails and os.path.basename(path) == selfcheck.FILENAME:
            raise OSError(errno.EACCES, "in use")
        return real_unlink(path, *a, **kw)

    with mock.patch("os.replace", side_effect=replace):
        with mock.patch("os.unlink", side_effect=unlink):
            yield


class _ListLog:
    def __init__(self):
        self.lines = []

    def stage(self, stage, msg):
        self.lines.append("%s: %s" % (stage, msg))

    def detail(self, msg):
        pass


class MoveCase(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def configure(self, required=True, min_lines=0):
        """`[review] selfcheck` and `selfcheck_min_lines` in the project file, committed."""
        toml = self.read("revali.toml")
        keys = "selfcheck = %s\nselfcheck_min_lines = %d\n" % (
            "true" if required else "false",
            min_lines,
        )
        self.assertIn("max_diff_lines = 800\n", toml)
        self.write(
            "revali.toml", toml.replace("max_diff_lines = 800\n", "max_diff_lines = 800\n" + keys)
        )
        self.commit_all("selfcheck keys")

    def write_selfcheck(self, text):
        return self.write(SHOWN, text)

    def held(self, name=selfcheck.FILENAME):
        return os.path.join(selfcheck.held_dir(self.rdir()), name)

    def move_out(self, round_no):
        return selfcheck.move_out(self.rdir(), round_no, self.repo)

    def held_root(self):
        return os.path.join(self.home, selfcheck.HELD_DIR)

    def stop(self, **kwargs):
        with self.assertRaises(Stop) as cm:
            preflight(self.repo, **kwargs)
        return cm.exception

    def passes(self, **kwargs):
        log = _ListLog()
        ctx = preflight(self.repo, log=log, **kwargs)
        return ctx, log.lines

    def run_fg(self):
        return run_cli(["run", "--foreground"])


class TheReviewerNeverSeesIt(MoveCase):
    def test_not_in_the_tree_while_the_reviewer_runs(self):
        # AC-1: required; the file is gone from the repository before the session starts
        self.configure()
        self.write_selfcheck(BOTH + "- AC-3: %s\n" % TOKEN)
        self.claude(claude_entry(record_tree=True))
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        sessions = self.fake_calls("claude")
        self.assertEqual(len(sessions), 1)
        tree = sessions[0]["tree"]
        self.assertIn(".revali/feature__mul/change.md", tree)  # the listing does reach .revali
        self.assertFalse([p for p in tree if "selfcheck" in p], tree)
        self.assertIn(TOKEN, read(self.held()))
        self.assertFalse(self.exists(SHOWN))
        held = os.path.normcase(os.path.abspath(self.held()))
        self.assertFalse(held.startswith(os.path.normcase(os.path.abspath(self.repo)) + os.sep))

    def test_moved_whatever_selfcheck_is_set_to(self):
        # AC-1: the defaults (selfcheck = false); the log says where it went
        self.write_selfcheck(BOTH)
        self.claude(claude_entry(record_tree=True))
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse([p for p in self.fake_calls("claude")[0]["tree"] if "selfcheck" in p])
        self.assertEqual(read(self.held()), BOTH)
        log = read(os.path.join(self.rdir(), "logs", "revali.log"))
        self.assertIn("moved out of the repository for the review: %s" % self.held(), log)

    def test_a_dry_run_moves_nothing(self):
        # AC-1
        self.write_selfcheck(BOTH)
        code, out = run_cli(["run", "--dry-run"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(self.exists(SHOWN))
        self.assertFalse(os.path.exists(self.held_root()))

    def test_a_failed_move_stops_before_the_session(self):
        # AC-1: exit 1, the file named, no Reviewer session
        self.write_selfcheck(BOTH)
        self.claude(claude_entry())
        with mock.patch("revali.selfcheck._move", side_effect=OSError("held open")):
            code, out = self.run_fg()
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("could not move", out)
        self.assertIn("selfcheck.md", out)
        self.assertIn("held open", out)
        self.assertIn("the Reviewer was not started", out)
        self.assertEqual(self.fake_calls("claude"), [])
        self.assertTrue(self.exists(SHOWN))

    def test_a_copy_that_cannot_be_deleted_stops_too(self):
        # AC-1: across drives the move is a copy and a delete; a delete that fails leaves the
        # file in the repository, so the run stops before the session
        self.write_selfcheck(BOTH)
        self.claude(claude_entry())
        with on_another_drive(errno.EXDEV, unlink_fails=True):
            code, out = self.run_fg()
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("in use", out)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_a_copy_that_cannot_be_deleted_leaves_the_moved_copy_as_it_was(self):
        # AC-1 (PR #162 r1 F4): the checked copy is not overwritten by a move that failed,
        # and no partial copy is left behind
        self.write_selfcheck(BOTH)
        self.move_out(1)
        self.write_selfcheck("- AC-1: second\n")
        with on_another_drive(errno.EXDEV, unlink_fails=True):
            with self.assertRaises(OSError):
                self.move_out(1)
        self.assertEqual(read(self.held()), BOTH)
        self.assertEqual(os.listdir(selfcheck.held_dir(self.rdir())), [selfcheck.FILENAME])
        self.assertTrue(self.exists(SHOWN))

    def test_a_copy_that_fails_half_way_leaves_nothing_behind(self):
        # AC-1 (PR #162 r2 F6): a full disk on the other drive
        self.write_selfcheck(BOTH)
        self.move_out(1)
        self.write_selfcheck("- AC-1: second\n")

        def half_copy(src, dest, *a, **kw):
            with open(dest, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("- AC")
            raise OSError(errno.ENOSPC, "disk full")

        with on_another_drive(errno.EXDEV):
            with mock.patch("shutil.copyfile", side_effect=half_copy):
                with self.assertRaises(OSError):
                    self.move_out(1)
        self.assertEqual(read(self.held()), BOTH)
        self.assertEqual(os.listdir(selfcheck.held_dir(self.rdir())), [selfcheck.FILENAME])
        self.assertEqual(self.read(SHOWN), "- AC-1: second\n")

    def test_a_copy_that_cannot_be_put_in_place_goes_back(self):
        # AC-1 (PR #162 r2 F6): the source was already deleted; the author's file returns to
        # the branch directory, the moved copy stays as it was, no partial copy is left
        self.write_selfcheck(BOTH)
        self.move_out(1)
        self.write_selfcheck("- AC-1: second\n")
        with on_another_drive(errno.EXDEV, part_fails=True):
            with self.assertRaises(OSError) as caught:
                self.move_out(1)
        self.assertIn("target in use", str(caught.exception))
        self.assertEqual(read(self.held()), BOTH)
        self.assertEqual(os.listdir(selfcheck.held_dir(self.rdir())), [selfcheck.FILENAME])
        self.assertEqual(self.read(SHOWN), "- AC-1: second\n")

    def test_a_copy_that_cannot_go_back_either_is_named(self):
        # AC-1 (PR #162 r2 F6): the error says where the author's file is
        self.write_selfcheck(BOTH)
        self.move_out(1)
        self.write_selfcheck("- AC-1: second\n")
        real_copy = shutil.copyfile

        def copy(src, dest, *a, **kw):
            if src.endswith(".part"):
                raise OSError(errno.ENOSPC, "disk full")
            return real_copy(src, dest, *a, **kw)

        with on_another_drive(errno.EXDEV, part_fails=True):
            with mock.patch("shutil.copyfile", side_effect=copy):
                with self.assertRaises(OSError) as caught:
                    self.move_out(1)
        part = self.held() + ".part"
        self.assertIn("the file is at %s" % part, str(caught.exception))
        self.assertEqual(read(part), "- AC-1: second\n")
        self.assertEqual(read(self.held()), BOTH)

    def test_only_another_drive_falls_back_to_a_copy(self):
        # AC-1 (PR #162 r1 F4): a rename refused for another reason (a file held open) is not
        # retried as a copy; the moved copy stays as it was
        self.write_selfcheck(BOTH)
        self.move_out(1)
        self.write_selfcheck("- AC-1: second\n")
        with on_another_drive(errno.EACCES):
            with self.assertRaises(OSError):
                self.move_out(1)
        self.assertEqual(read(self.held()), BOTH)
        self.assertTrue(self.exists(SHOWN))

    def test_a_move_across_drives_copies_and_deletes(self):
        # AC-1: os.replace refused (another drive): the file still leaves the repository
        self.write_selfcheck(BOTH)
        with on_another_drive(errno.EXDEV):
            where = self.move_out(1)
        self.assertEqual(where, self.held())
        self.assertEqual(read(self.held()), BOTH)
        self.assertEqual(os.listdir(selfcheck.held_dir(self.rdir())), [selfcheck.FILENAME])
        self.assertFalse(self.exists(SHOWN))

    def test_a_user_directory_inside_the_repository_stops(self):
        # AC-1 (PR #162 r1 F3): the holding directory must lie outside the repository
        self.write_selfcheck(BOTH)
        self.claude(claude_entry())
        os.environ["REVALI_HOME"] = os.path.join(self.repo, ".revali", "home")
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("inside the repository", out)
        self.assertIn("REVALI_HOME", out)
        self.assertEqual(self.fake_calls("claude"), [])
        self.assertEqual(self.read(SHOWN), BOTH)

    def test_round_1_replaces_an_earlier_moved_copy(self):
        # AC-1
        self.write_selfcheck("- AC-1: first\n")
        self.move_out(1)
        self.write_selfcheck(BOTH)
        self.move_out(1)
        self.assertEqual(read(self.held()), BOTH)
        self.assertEqual(os.listdir(selfcheck.held_dir(self.rdir())), [selfcheck.FILENAME])

    def test_a_file_before_a_later_round_is_kept_apart(self):
        # AC-1: round 1 moves selfcheck.md; a new one before round 2 becomes selfcheck-r2.md
        self.configure()
        self.write_selfcheck(BOTH)
        self.claude(
            claude_entry(approve_response(verdict="CHANGES_REQUESTED", findings=[dict(FINDING)])),
            claude_entry(
                approve_response(
                    previous_findings=[{"id": "F1", "status": "resolved", "note": "done"}]
                ),
                write_tests=False,
                record_tree=True,
            ),
        )
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertFalse(self.exists(SHOWN))
        self.write("src/calc.py", self.read("src/calc.py") + "\n# negatives handled\n")
        self.commit_all("fix")
        self.write_selfcheck("- AC-1: rewritten after round 1\n")
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse([p for p in self.fake_calls("claude")[-1]["tree"] if "selfcheck" in p])
        self.assertEqual(read(self.held()), BOTH)
        self.assertEqual(read(self.held("selfcheck-r2.md")), "- AC-1: rewritten after round 1\n")


class ARestartReadsTheMovedCopy(MoveCase):
    def move(self, text):
        self.write_selfcheck(text)
        self.assertEqual(self.move_out(1), self.held())
        self.assertFalse(self.exists(SHOWN))

    def test_the_moved_copy_is_read(self):
        # AC-2
        self.configure()
        self.move(BOTH)
        _, lines = self.passes()
        self.assertIn("preflight: selfcheck: 2 AC, 0 not met", lines)

    def test_the_moved_copy_is_checked(self):
        # AC-2: same outcomes as a copy in the branch directory
        self.configure()
        self.move("- AC-1: only one\n- AC-2: not met: later\n")
        _, lines = self.passes()
        self.assertIn("preflight: selfcheck: 2 AC, 1 not met", lines)
        self.move("- AC-1: only one\n")
        message = self.stop().message
        self.assertIn("no line for AC-2;", message)
        self.assertIn(self.held(), message)  # the author is told which copy was read

    def test_the_branch_directory_copy_comes_first(self):
        # AC-2
        self.configure()
        self.move("- AC-1: only one\n")
        self.write_selfcheck(BOTH)
        _, lines = self.passes()
        self.assertIn("preflight: selfcheck: 2 AC, 0 not met", lines)

    def test_after_reset_the_moved_copy_is_read(self):
        # AC-2: round 1 recorded, then `revali reset` forgets it; preflight checks again
        self.configure()
        self.write_selfcheck("- AC-1: only one\n- AC-2: x\n")
        self.claude(claude_entry())
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        code, out = run_cli(["reset"])
        self.assertEqual(code, EXIT_OK, out)
        self.write(self.held(), "- AC-1: only one\n")  # the moved copy is the one checked
        self.assertIn("no line for AC-2;", self.stop().message)


class MergeArchiveClean(MoveCase):
    def ready(self):
        self.write_selfcheck(BOTH)
        self.claude(claude_entry())
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(os.path.isfile(self.held()))

    def dest(self):
        return os.path.join(self.home, "archive", "me__sample", "7-feature__mul")

    def assert_nothing_held(self):
        self.assertFalse(os.path.exists(selfcheck.held_dir(self.rdir())))

    def test_merge_archives_it_next_to_change_md(self):
        # AC-3
        self.ready()
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(read(os.path.join(self.dest(), "selfcheck.md")), BOTH)
        self.assertTrue(os.path.isfile(os.path.join(self.dest(), "change.md")))
        self.assert_nothing_held()

    def test_later_round_copies_go_along(self):
        # AC-3: every moved file, not only selfcheck.md
        self.ready()
        with open(self.held("selfcheck-r2.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("- AC-1: later\n")
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(read(os.path.join(self.dest(), "selfcheck-r2.md")), "- AC-1: later\n")
        self.assert_nothing_held()

    def test_a_file_of_the_same_name_keeps_both(self):
        # AC-3
        self.ready()
        self.write_selfcheck("- AC-1: written after the review\n")
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(
            read(os.path.join(self.dest(), "selfcheck.md")), "- AC-1: written after the review\n"
        )
        self.assertEqual(read(os.path.join(self.dest(), "selfcheck-checked.md")), BOTH)
        self.assert_nothing_held()

    def test_an_empty_archive_dir_deletes_it(self):
        # AC-3
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write('[paths]\narchive_dir = ""\n')
        self.ready()
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse(os.path.exists(self.rdir()))
        self.assertFalse(os.path.isdir(os.path.join(self.home, "archive")))
        self.assert_nothing_held()

    def test_archive_takes_it_along(self):
        # AC-3: a PR merged outside revali
        self.ready()
        self.scenario(
            {
                "pr_create": {
                    "number": 7,
                    "url": "https://github.example/me/sample/pull/7",
                    "state": "MERGED",
                }
            }
        )
        self.assertEqual(State.load(self.rdir()).pr_number, 7)
        git(["checkout", "-q", "main"], self.repo)
        code, out = run_cli(["archive", "--branch", "feature/mul"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(read(os.path.join(self.dest(), "selfcheck.md")), BOTH)
        self.assert_nothing_held()

    def test_clean_deletes_it(self):
        # AC-3
        self.ready()
        code, out = run_cli(["clean", "feature/mul"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse(os.path.exists(self.rdir()))
        self.assert_nothing_held()

    def test_a_file_that_cannot_be_put_back_is_deleted_and_named(self):
        # AC-3 (PR #162 r1 F2): nothing is left for a later change on this branch to read as
        # its own self-check, and the merge output says what happened
        self.ready()
        with mock.patch("revali.selfcheck._move", side_effect=OSError("disk full")):
            code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("could not put back into", out)
        self.assertIn("disk full", out)
        self.assertIn("deleted from", out)
        self.assert_nothing_held()

    def test_a_holding_directory_that_cannot_be_deleted_is_named(self):
        # AC-3 (PR #162 r1 F2): clean says what is left to delete by hand
        self.ready()
        held = selfcheck.held_dir(self.rdir())
        real_rmtree = shutil.rmtree

        def rmtree(path, *a, **kw):
            if os.path.normcase(os.path.abspath(path)) == os.path.normcase(held):
                raise OSError(errno.EACCES, "in use")
            return real_rmtree(path, *a, **kw)

        with mock.patch("shutil.rmtree", side_effect=rmtree):
            code, out = run_cli(["clean", "feature/mul"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse(os.path.exists(self.rdir()))
        self.assertIn("WARNING: could not delete %s" % held, out)
        self.assertIn("delete it by hand", out)


class OneHoldingDirectoryPerCheckout(unittest.TestCase):
    def test_same_branch_in_two_checkouts(self):
        # AC-4: a main tree and a worktree, both on feature/mul
        with mock.patch.dict(os.environ, {"REVALI_HOME": os.path.join("h", "home")}):
            a = selfcheck.held_dir(os.path.join("w", "revali", ".revali", "feature__mul"))
            b = selfcheck.held_dir(os.path.join("w", "revali-dev", ".revali", "feature__mul"))
            again = selfcheck.held_dir(os.path.join("w", "revali", ".revali", "feature__mul"))
        self.assertNotEqual(a, b)
        self.assertEqual(a, again)
        self.assertEqual(os.path.dirname(os.path.dirname(a)), os.path.join("h", "home"))


class NothingChangesWithoutTheFile(MoveCase):
    def test_run_and_merge_make_no_holding_directory(self):
        # AC-6
        self.claude(claude_entry())
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("moved out of the repository", out)
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse(os.path.exists(self.held_root()))

    def test_clean_makes_no_holding_directory(self):
        # AC-6
        self.write(".revali/feature__mul/notes.txt", "x\n")
        code, out = run_cli(["clean", "feature/mul"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse(os.path.exists(self.held_root()))


class Docs(unittest.TestCase):
    def test_the_docs_describe_the_move(self):
        # AC-5
        files = read(os.path.join(ROOT, "docs", "files", "branch.md"))
        self.assertIn("held/", files)
        self.assertIn("selfcheck-checked.md", files)
        self.assertIn("selfcheck-r<n>.md", files)
        configuration = read(os.path.join(ROOT, "docs", "configuration", "review.md"))
        self.assertNotIn("The file is not in the\nReviewer prompt.", configuration)
        self.assertIn("out of the repository", configuration)
        side = read(os.path.join(ROOT, "docs", "side-effects", "run.md"))
        self.assertIn("selfcheck.md", side)
        self.assertIn("held/", side)
        # M3.69.2: the AGENTS.md block points to the skill and no longer repeats it
        self.assertIn("out of the repository", read(os.path.join(ROOT, "skill", "SKILL.md")))

    def test_the_readme_stays_short(self):
        # AC-5
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            self.assertLessEqual(len(fh.read().splitlines()), 200)


if __name__ == "__main__":
    unittest.main()
