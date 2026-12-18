"""Reviewer acceptance tests for feature/selfcheck-move-out: the move before the session.

AC-1: before every Reviewer session of a run that is not a dry run, the author's
      `selfcheck.md` leaves the repository for a directory under the user directory
      (`REVALI_HOME`), whatever `[review] selfcheck` is set to; the session starts after the
      move; a move that fails stops the run with exit 1 before the session and names the
      file; before round 1 the file keeps its name and replaces an earlier moved one, before
      a later round it becomes `selfcheck-r<n>.md`; the run's log says where it went; a dry
      run moves nothing. The holding directory lies outside the repository: a user
      directory inside the checkout stops the run the same way.
AC-6: without a `selfcheck.md`, run, merge and clean behave as before and make no holding
      directory.

Black-box through the CLI on the fixture repository (fake gh, fake Reviewer, real git). The
fake Reviewer lists the files of its working tree as it starts (`record_tree`), which is what
a session could open. The fixture's branch changes 4 lines and its change.md has AC-1 and
AC-2, so with the defaults (`selfcheck = false`, a minimum of 300 lines) the file is not
checked, and a file with one line still reaches the Reviewer stage.
"""

import os

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK
from revali.state import State
from tests.helpers import approve_response, claude_entry, run_cli
from tests.test_review_selfcheckgate import BOTH, REQUIRED, SelfcheckRepo

NAME = "selfcheck.md"
TOKEN = "MOVED-TOKEN-40917"
ONLY_ONE = "- AC-1: src/calc.py mul; test_calc.test_mul\n"
FAILED = {"is_error": True, "exit": 1, "write_tests": False}  # a Reviewer session that fails
FINDING = {
    "id": "F1",
    "file": "src/calc.py",
    "line": 3,
    "severity": "high",
    "kind": "correctness",
    "text": "mul ignores negative numbers",
    "suggestion": "handle them",
}


class MovedRepo(SelfcheckRepo):
    """The fixture, with what these tests do to it and look at. No tests of its own."""

    def run_fg(self):
        return run_cli(["run", "--foreground"])

    def outside(self):
        """Every `selfcheck*.md` under the user directory but its archive: path -> text."""
        found = {}
        for top, dirs, names in os.walk(self.home):
            if top == self.home and "archive" in dirs:
                dirs.remove("archive")
            for name in names:
                if name.startswith("selfcheck") and name.endswith(".md"):
                    path = os.path.join(top, name)
                    with open(path, "r", encoding="utf-8", newline="") as fh:
                        found[path] = fh.read()
        return found

    def by_name(self):
        """`outside` by file name; what one branch directory had moved is in one directory."""
        found = self.outside()
        self.assertLessEqual(len({os.path.dirname(path) for path in found}), 1, found)
        return {os.path.basename(path): text for path, text in found.items()}

    def in_repository(self):
        """The files of the working tree, ignored ones included, named after the self-check."""
        found = []
        for top, dirs, names in os.walk(self.repo):
            if top == self.repo and ".git" in dirs:
                dirs.remove(".git")
            found += [os.path.join(top, name) for name in names if "selfcheck" in name.lower()]
        return found

    def seen_by(self, session):
        """What one fake Reviewer session could open that is named after the self-check."""
        tree = session["tree"]
        self.assertIn(".revali/feature__mul/change.md", tree)  # the listing reaches .revali
        return [path for path in tree if "selfcheck" in path.lower()]

    def log_text(self):
        with open(os.path.join(self.rdir(), "logs", "revali.log"), encoding="utf-8") as fh:
            return fh.read()

    def two_rounds(self):
        """Round 1 requests changes with the file BOTH written; the author fixes, writes the
        file again, and round 2 approves. Returns the second file's text."""
        later = "- AC-1: rewritten after round 1 %s\n" % TOKEN
        self.author_writes(BOTH)
        requested = approve_response(verdict="CHANGES_REQUESTED", findings=[dict(FINDING)])
        approved = approve_response(
            previous_findings=[{"id": "F1", "status": "resolved", "note": "fixed"}]
        )
        self.claude(
            claude_entry(requested, record_tree=True),
            claude_entry(approved, write_tests=False, record_tree=True),
        )
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertEqual(len(State.load(self.rdir()).rounds), 1)
        self.write("src/calc.py", self.read("src/calc.py") + "\n# handles negatives\n")
        self.commit_all("fix negatives")
        self.write(".revali/feature__mul/response-1.md", "- F1: fixed in the last commit\n")
        self.author_writes(later)
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(State.load(self.rdir()).rounds), 2)
        return later


class BeforeTheSession(MovedRepo):
    def test_a_required_file_is_outside_the_repository_while_the_reviewer_runs(self):
        """AC-1: `selfcheck = true`. The file passes preflight, and the one Reviewer session
        finds no file named after it in its working tree. After the run the text is in one
        `selfcheck.md` under the user directory, on a path that is not in the repository."""
        self.review_keys(*REQUIRED)
        self.author_writes("- AC-1: %s; test_mul\n- AC-2: src/calc.py mul; test_zero\n" % TOKEN)
        self.claude(claude_entry(record_tree=True))
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        sessions = self.fake_calls("claude")
        self.assertEqual(len(sessions), 1)
        self.assertEqual(self.seen_by(sessions[0]), [])
        self.assertEqual(self.in_repository(), [])
        held = self.outside()
        self.assertEqual([os.path.basename(path) for path in held], [NAME], held)
        ((path, text),) = held.items()
        self.assertIn(TOKEN, text)
        repo = os.path.normcase(os.path.realpath(self.repo)) + os.sep
        self.assertFalse(os.path.normcase(os.path.realpath(path)).startswith(repo), path)

    def test_moved_with_the_defaults_and_the_log_says_where(self):
        """AC-1: the project sets neither key (`selfcheck` is false). The file is moved all
        the same, byte for byte, and the run's log names the path it went to."""
        self.author_writes(BOTH)
        self.claude(claude_entry(record_tree=True))
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.seen_by(self.fake_calls("claude")[0]), [])
        self.assertFalse(os.path.exists(self.the_file()))
        held = self.outside()
        self.assertEqual(list(held.values()), [BOTH], held)
        (path,) = held
        self.assertEqual(os.path.basename(path), NAME)
        self.assertIn(path, self.log_text())

    def test_a_dry_run_moves_nothing(self):
        """AC-1: after `run --dry-run` the file is where the author wrote it and nothing is
        under the user directory; the run that follows, not a dry run, moves it."""
        self.author_writes(BOTH)
        code, out = run_cli(["run", "--dry-run"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(os.path.isfile(self.the_file()))
        self.assertEqual(self.outside(), {})
        self.claude(claude_entry())
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse(os.path.exists(self.the_file()))
        self.assertEqual(self.by_name(), {NAME: BOTH})

    def test_a_move_that_fails_stops_with_exit_1_before_the_session(self):
        """AC-1: a file stands where the holding directories go (`<user directory>/held`, the
        place docs/files.md names), so nothing can be moved there. The run ends with exit 1,
        its message names the file, no Reviewer session was started and the file is still
        the author's."""
        self.author_writes(BOTH)
        with open(os.path.join(self.home, "held"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("a file where the holding directories go\n")
        self.claude(claude_entry())
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn(NAME, out)
        self.assertEqual(self.fake_calls("claude"), [])
        with open(self.the_file(), "r", encoding="utf-8", newline="") as fh:
            self.assertEqual(fh.read(), BOTH)

    def test_a_user_directory_inside_the_repository_stops_before_the_session(self):
        """AC-1: the holding directory lies outside the repository. With `REVALI_HOME` set
        to a directory inside the checkout there is no such place: the run ends with exit 1
        and names the file, no Reviewer session was started, and the only file named after
        the self-check in the working tree is the author's, unchanged."""
        self.author_writes(BOTH)
        self.claude(claude_entry())
        os.environ["REVALI_HOME"] = os.path.join(self.repo, ".revali", "home")
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn(NAME, out)
        self.assertEqual(self.fake_calls("claude"), [])
        found = [
            os.path.relpath(path, self.repo).replace(os.sep, "/") for path in self.in_repository()
        ]
        self.assertEqual(found, [".revali/feature__mul/" + NAME])
        with open(self.the_file(), "r", encoding="utf-8", newline="") as fh:
            self.assertEqual(fh.read(), BOTH)

    def test_before_round_1_again_the_new_file_replaces_the_moved_one(self):
        """AC-1: the first run moves the file and its Reviewer session fails, so no round is
        recorded. The author writes the file again; the next run is round 1 again and moves
        it under the same name: one `selfcheck.md` is held, with the new text."""
        self.author_writes(ONLY_ONE)
        self.claude(claude_entry(**FAILED), claude_entry(record_tree=True))
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertEqual(len(State.load(self.rdir()).rounds), 0)
        self.assertEqual(self.by_name(), {NAME: ONLY_ONE})
        self.author_writes(BOTH)
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.seen_by(self.fake_calls("claude")[-1]), [])
        self.assertEqual(self.by_name(), {NAME: BOTH})

    def test_a_file_written_before_a_later_round_is_kept_apart(self):
        """AC-1: round 1 moves `selfcheck.md`; the file the author writes before round 2 is
        moved as `selfcheck-r2.md`, next to the copy that was checked, which keeps its text.
        Neither session finds a file named after the self-check in its working tree."""
        self.review_keys(*REQUIRED)
        later = self.two_rounds()
        sessions = self.fake_calls("claude")
        self.assertEqual(len(sessions), 2)
        for session in sessions:
            self.assertEqual(self.seen_by(session), [])
        self.assertEqual(self.in_repository(), [])
        self.assertEqual(self.by_name(), {NAME: BOTH, "selfcheck-r2.md": later})


class WithoutTheFile(MovedRepo):
    def test_run_and_merge_make_no_holding_directory(self):
        """AC-6: no `selfcheck.md` written, the defaults: run and merge end with exit 0, say
        nothing about a self-check and leave no `held` directory under the user directory."""
        self.claude(claude_entry())
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("selfcheck", out.lower())
        self.assertFalse(os.path.exists(os.path.join(self.home, "held")))
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("selfcheck", out.lower())
        self.assertFalse(os.path.exists(os.path.join(self.home, "held")))
        self.assertEqual(self.outside(), {})

    def test_clean_makes_no_holding_directory(self):
        """AC-6: `revali clean` on a branch directory that never had the file removes it and
        leaves no `held` directory."""
        self.write(".revali/feature__mul/notes.txt", "x\n")
        code, out = run_cli(["clean", "feature/mul"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertFalse(os.path.exists(self.rdir()))
        self.assertFalse(os.path.exists(os.path.join(self.home, "held")))
