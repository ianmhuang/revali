"""Reviewer acceptance tests for feature/ac-selfcheck: what preflight asks of the file.

AC-4: when the check applies and `.revali/<branch>/selfcheck.md` exists, whatever
      `selfcheck` is set to, every AC id of change.md must start a line: optional leading
      whitespace, an optional `-` or `*` bullet, the id, then `:`. Each missing id is
      listed and preflight stops with exit 2; ids change.md does not have are a note; an
      empty file stops like one with every id missing; a file that is not UTF-8 stops with
      exit 2 and says so.
AC-5: a line whose text after the colon starts with `not met`, in any case, does not stop;
      a note names those ids and asks for the reason in change.md.
AC-6: a passing check prints one line, `selfcheck: <n> AC, <m> not met`.

The fixture's change.md has AC-1 and AC-2. The project sets `selfcheck = true` and
`selfcheck_min_lines = 0` unless a test says otherwise, so the check applies.
"""

import re

from revali import EXIT_ACTION
from tests.test_review_selfcheckgate import BOTH, REQUIRED, SHOWN, SelfcheckRepo, summaries


def ids(text):
    return sorted(set(re.findall(r"AC-\d+", text)))


class FileCase(SelfcheckRepo):
    """The project with its two keys set, and the two outcomes. No tests of its own."""

    keys = REQUIRED

    def setUp(self):
        super().setUp()
        self.review_keys(*self.keys)

    def assert_passes(self, content, summary):
        self.author_writes(content)
        lines = self.passed()
        self.assertEqual(summaries(lines), [summary], lines)
        return lines

    def assert_missing(self, content, missing):
        """Exit 2, and the ids the message names are exactly `missing`."""
        self.author_writes(content)
        stop, lines = self.refused()
        self.assertEqual(stop.exit_code, EXIT_ACTION, stop.message)
        self.assertIn(SHOWN, stop.message.replace("\\", "/"))
        self.assertEqual(ids(stop.message), missing, stop.message)
        self.assertEqual(summaries(lines), [], lines)
        return stop


class TheFile(FileCase):
    def test_a_line_for_every_ac_passes(self):
        """AC-4, AC-6: both ids have a line in the documented form, so preflight passes and
        prints the one summary line for 2 AC, none not met."""
        self.assert_passes(BOTH, "selfcheck: 2 AC, 0 not met")

    def test_the_bullet_and_the_indent_are_optional(self):
        """AC-4: a `*` bullet after blanks, and no bullet at all, start a line as `-` does;
        text around the AC lines is not read."""
        text = "# Self-check\n\n   * AC-1: src/calc.py mul\n\nAC-2: src/calc.py mul; test_zero\n"
        self.assert_passes(text, "selfcheck: 2 AC, 0 not met")
        self.assert_passes("\t- AC-1: a\n    AC-2: b\n", "selfcheck: 2 AC, 0 not met")

    def test_a_file_with_crlf_line_endings_is_read(self):
        """AC-4: the same two lines as an editor on Windows saves them."""
        self.assert_passes(BOTH.replace("\n", "\r\n"), "selfcheck: 2 AC, 0 not met")

    def test_each_missing_id_is_listed(self):
        """AC-4: with a line for AC-2 only, the stop names AC-1 and no other id; with a
        line for neither, it names both."""
        self.assert_missing("- AC-2: src/calc.py mul; test_zero\n", ["AC-1"])
        self.assert_missing("Checked everything, all fine.\n", ["AC-1", "AC-2"])

    def test_an_empty_file_stops_like_one_with_every_id_missing(self):
        """AC-4"""
        self.assert_missing("", ["AC-1", "AC-2"])

    def test_the_id_must_start_the_line(self):
        """AC-4: an id after other words, or after a numbered marker, starts no line."""
        self.assert_missing("- AC-1: src/calc.py\nSee AC-2: it is done\n", ["AC-2"])
        self.assert_missing("- AC-1: src/calc.py\n- done, AC-2: src/calc.py\n", ["AC-2"])
        self.assert_missing("- AC-1: src/calc.py\n1. AC-2: src/calc.py\n", ["AC-2"])

    def test_the_id_must_be_followed_by_a_colon(self):
        """AC-4: `- AC-2 src/calc.py` has no colon after the id, and `AC-20:` and `AC-21:`
        are other ids, so AC-2 has no line."""
        self.assert_missing("- AC-1: src/calc.py\n- AC-2 src/calc.py mul\n", ["AC-2"])
        self.assert_missing("- AC-1: a\n- AC-20: b\n- AC-21: c\n", ["AC-2"])

    def test_ids_change_md_does_not_have_are_a_note(self):
        """AC-4: AC-9 is not in change.md: preflight passes, counts the two that are, and
        one printed line names AC-9."""
        lines = self.assert_passes(BOTH + "- AC-9: left over\n", "selfcheck: 2 AC, 0 not met")
        named = [line for line in lines if "AC-9" in line]
        self.assertEqual(len(named), 1, lines)

    def test_a_file_that_is_not_utf8_stops_and_says_so(self):
        """AC-4: both ids have a line, but a byte of the file is not UTF-8: exit 2, and the
        message names the file and UTF-8."""
        self.author_writes(b"- AC-1: caf\xe9\n- AC-2: src/calc.py\n")
        stop, lines = self.refused()
        self.assertEqual(stop.exit_code, EXIT_ACTION, stop.message)
        self.assertIn(SHOWN, stop.message.replace("\\", "/"))
        self.assertIn("UTF-8", stop.message)
        self.assertEqual(summaries(lines), [], lines)

    def test_a_not_met_line_passes_with_a_note(self):
        """AC-5, AC-6: AC-2 is marked not met: preflight passes, the summary counts it, and
        one note names AC-2 (not AC-1) and change.md."""
        text = "- AC-1: src/calc.py mul; test_mul\n- AC-2: not met: zero comes with the next PR\n"
        lines = self.assert_passes(text, "selfcheck: 2 AC, 1 not met")
        notes = [line for line in lines if "change.md" in line and "AC-2" in line]
        self.assertEqual(len(notes), 1, lines)
        self.assertNotIn("AC-1", notes[0])
        self.assertIn("not met", notes[0])

    def test_not_met_in_any_case_and_for_every_ac(self):
        """AC-5: `NOT MET` and `Not met` count as `not met` does; with both ACs marked the
        run still passes and the note names both."""
        text = "- AC-1: NOT MET: no time\n* AC-2: Not met, see the next change\n"
        lines = self.assert_passes(text, "selfcheck: 2 AC, 2 not met")
        notes = [line for line in lines if "change.md" in line and "not met" in line]
        notes = [line for line in notes if not summaries([line])]
        self.assertEqual(len(notes), 1, lines)
        self.assertEqual(ids(notes[0]), ["AC-1", "AC-2"])

    def test_not_met_must_start_the_text(self):
        """AC-5: `not met` later in the line is part of a location or a test name, not the
        mark: nothing is counted as not met and no note asks for a reason."""
        text = "- AC-1: src/calc.py; test_zero_is_not met by accident\n- AC-2: src/calc.py\n"
        lines = self.assert_passes(text, "selfcheck: 2 AC, 0 not met")
        asked = [ln for ln in lines if "not met" in ln and not summaries([ln])]
        self.assertEqual(asked, [], lines)


class NotRequired(FileCase):
    """AC-4: `selfcheck = false` does not ask for the file, but checks one that is there."""

    keys = ("selfcheck = false", "selfcheck_min_lines = 0")

    def test_no_file_then_an_incomplete_one_then_a_complete_one(self):
        """AC-2, AC-4: with the key off and no file, preflight passes and prints nothing
        about the self-check; a file without a line for AC-2 stops with exit 2 and names
        AC-2; with both lines it passes and prints the summary."""
        lines = self.passed()
        self.assertEqual([line for line in lines if "selfcheck" in line], [], lines)
        self.assert_missing("- AC-1: src/calc.py mul; test_mul\n", ["AC-2"])
        self.assert_passes(BOTH, "selfcheck: 2 AC, 0 not met")
