"""Acceptance tests for feature/line-width-reminder, AC-1 and AC-4: a preflight that passes
names the lines of prose the change added or edited that are clearly longer than the lines
around them (file, line number, width, the width around it), leaves alone a long line the
change did not touch, lists at most 10 and then how many more there are, keeps its exit
code, and prints one line and goes on when a file cannot be read or git fails.

An entry is a preflight line that starts with `<path>:<line>:` and carries two numbers after
it, the line's width and the width around it; no other line of preflight has that shape.
"""

import builtins
import os
import re
from unittest import mock

from revali import EXIT_OK, gitops
from revali.preflight import preflight
from revali.procs import ProcTimeout
from tests.helpers import RepoCase, git, run_cli

W70 = "word " * 13 + "words"  # 70 columns
LONG = "word " * 21 + "words"  # 110 columns
GONE = "gone " * 13 + "gones"  # 70 columns, a line of its own kind
PARA = [W70, W70, LONG, W70, W70, W70, "end."]  # a wrapped paragraph, its line 3 is long

ENTRY = re.compile(r"^\s*(?P<path>\S+?):(?P<line>\d+):\D*(?P<width>\d+)\D+(?P<around>\d+)\D*$")
CLI_LINE = re.compile(r"(?m)^\[\d\d:\d\d:\d\d\] preflight: (.*)$")


class ListLog:
    """What preflight is given as its log: the stage lines, in order."""

    def __init__(self):
        self.lines = []

    def stage(self, stage, msg):
        self.lines.append((stage, msg))

    def detail(self, msg):
        pass

    def wsl_retry(self, msg):
        pass


def text(lines):
    return "\n".join(lines) + "\n"


def entries(msgs):
    """(path, line, width, around) of the lines that name a long line, in order."""
    found = []
    for msg in msgs:
        m = ENTRY.match(msg)
        if m:
            found.append(
                (
                    m.group("path"),
                    int(m.group("line")),
                    int(m.group("width")),
                    int(m.group("around")),
                )
            )
    return found


def ok_lines(msgs):
    return [msg for msg in msgs if msg.startswith("ok: ")]


class LongLineCase(RepoCase):
    def on_base(self, files):
        """The files on main (pushed); feature/mul restarts from it."""
        git(["checkout", "-q", "main"], self.repo)
        for path, lines in files.items():
            self.write(path, text(lines))
        self.commit_all("text on the base")
        git(["push", "-q", "origin", "main"], self.repo)
        git(["checkout", "-q", "-B", "feature/mul", "main"], self.repo)

    def change(self, files):
        for path, lines in files.items():
            self.write(path, text(lines))
        self.commit_all("the change")

    def said(self):
        """What a preflight of the committed branch says; it must pass."""
        log = ListLog()
        preflight(self.repo, log=log)
        msgs = [msg for stage, msg in log.lines if stage == "preflight"]
        self.assertEqual(len(ok_lines(msgs)), 1, msgs)
        return msgs


class Listed(LongLineCase):
    """AC-1"""

    def test_an_edited_line_is_named_with_its_widths_and_an_old_long_line_is_not(self):
        first = [W70, LONG, W70, W70, "end."]  # line 2 is long on the base already
        second = [W70] * 6 + ["end."]  # lines 7 to 13
        tail = [W70] * 6 + ["end."]
        self.on_base({"notes.md": first + [""] + second, "tail.md": tail})
        edited = list(second)
        edited[2] = LONG  # line 9 of the file
        # in tail.md the paragraph's last line grows: a sentence added at its end
        self.change({"notes.md": first + [""] + edited, "tail.md": tail[:-1] + [LONG]})
        msgs = self.said()
        self.assertEqual(
            sorted(entries(msgs)), [("notes.md", 9, 110, 70), ("tail.md", 7, 110, 70)], msgs
        )

    def test_a_line_removed_below_an_old_long_line_does_not_list_it(self):
        self.on_base({"old.md": [W70, LONG, GONE, W70, W70, W70, W70, "end."]})
        # the only change to old.md removes the line below its long line; control.md is new
        self.change({"old.md": [W70, LONG, W70, W70, W70, W70, "end."], "control.md": PARA})
        msgs = self.said()
        self.assertEqual(entries(msgs), [("control.md", 3, 110, 70)], msgs)

    def test_a_line_is_measured_against_its_own_paragraph_in_a_file_that_wraps_wider(self):
        w90 = "word " * 17 + "words"  # 90 columns
        wide = [w90] * 12 + ["end.", ""]  # lines 1 to 14: most of the file wraps at 90
        narrow = [W70] * 5 + [w90, W70, "end."]  # lines 15 to 22: this one wraps at 70
        self.change({"docs/narrow.md": wide + narrow})
        msgs = self.said()
        # line 20 is 20 columns past the lines around it, and no wider than the rest of the file
        self.assertEqual(entries(msgs), [("docs/narrow.md", 20, 90, 70)], msgs)

    def test_a_second_long_line_in_the_paragraph_does_not_hide_the_edited_one(self):
        # old.md: line 2 is long on the base already, and the change makes line 5 long too
        old = [W70, LONG, W70, W70, W70, W70, "end."]
        self.on_base({"old.md": old})
        edited = list(old)
        edited[4] = LONG
        # new.md: two sentences spliced into one new paragraph, lines 2 and 5 of seven
        self.change({"old.md": edited, "new.md": [W70, LONG, W70, W70, LONG, W70, "end."]})
        msgs = self.said()
        # each is 40 columns past the lines of 70 around it; the paragraph's other long line
        # is not the width around it
        self.assertEqual(
            sorted(entries(msgs)),
            [("new.md", 2, 110, 70), ("new.md", 5, 110, 70), ("old.md", 5, 110, 70)],
            msgs,
        )

    def test_revali_preflight_prints_the_entry_and_exits_as_before(self):
        self.change({"docs/control.md": PARA})
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(entries(CLI_LINE.findall(out)), [("docs/control.md", 3, 110, 70)], out)


class AtMostTen(LongLineCase):
    """AC-4: thirteen long lines"""

    def test_ten_entries_then_the_number_of_the_rest_and_the_exit_code_stays(self):
        rows = []
        for _ in range(13):
            rows += PARA + [""]  # eight lines each: the long ones are 3, 11, 19, ...
        self.change({"docs/many.md": rows})
        msgs = self.said()
        listed = entries(msgs)
        self.assertEqual(listed, [("docs/many.md", 3 + 8 * k, 110, 70) for k in range(10)], msgs)
        last = max(i for i, msg in enumerate(msgs) if ENTRY.match(msg))
        # the line after the tenth entry says how many are left: 3
        self.assertRegex(msgs[last + 1], r"\b3\b")
        self.assertFalse(ok_lines([msgs[last + 1]]), msgs)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(entries(CLI_LINE.findall(out))), 10, out)

    def test_ten_long_lines_are_all_listed(self):
        rows = []
        for _ in range(10):
            rows += PARA + [""]
        self.change({"docs/many.md": rows})
        msgs = self.said()
        self.assertEqual(
            entries(msgs), [("docs/many.md", 3 + 8 * k, 110, 70) for k in range(10)], msgs
        )


class NeverStops(LongLineCase):
    """AC-4: a file that cannot be read, a git failure"""

    def assert_one_line(self, plain, msgs):
        """The one line the failure adds to what preflight says without it."""
        extra = [msg for msg in msgs if msg not in plain]
        self.assertEqual(len(extra), 1, msgs)
        self.assertNotIn("\n", extra[0])
        self.assertEqual(entries(extra), [])
        return extra[0]

    def test_a_file_that_cannot_be_read_is_one_line_and_the_other_file_is_still_listed(self):
        real_open = builtins.open

        def guarded(file, *args, **kwargs):
            if isinstance(file, (str, bytes, os.PathLike)):
                name = os.path.basename(os.fsdecode(file))
                if name == "locked.md":
                    raise PermissionError(13, "Permission denied", os.fsdecode(file))
            return real_open(file, *args, **kwargs)

        # each file has one long line, so the usual run names both
        self.change({"docs/locked.md": PARA, "docs/open.md": PARA})
        plain = self.said()
        self.assertEqual(
            sorted(entries(plain)),
            [("docs/locked.md", 3, 110, 70), ("docs/open.md", 3, 110, 70)],
            plain,
        )
        with mock.patch.object(builtins, "open", guarded):
            msgs = self.said()
            code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        # it ends as it does without the failure
        self.assertEqual(ok_lines(msgs), ok_lines(plain))
        line = self.assert_one_line(plain, msgs)
        self.assertIn("locked.md", line)  # the line says which file
        self.assertEqual(entries(msgs), [("docs/open.md", 3, 110, 70)], msgs)

    def test_a_git_failure_or_a_timeout_is_one_line_and_preflight_passes(self):
        """White-box as far as AC-4 demands: the error is raised where the reminder asks git
        for the lines the change touched, the one git call it needs beyond what every
        preflight makes."""
        self.change({"docs/locked.md": PARA})
        plain = self.said()
        self.assertEqual(entries(plain), [("docs/locked.md", 3, 110, 70)], plain)
        for err in (
            gitops.GitError("git diff failed: fatal: bad object\nits second line"),
            ProcTimeout("git diff timed out after 60s"),
        ):
            with self.subTest(error=type(err).__name__):
                with mock.patch.object(gitops, "changed_line_ranges", side_effect=err):
                    msgs = self.said()
                    code, out = run_cli(["preflight"])
                self.assertEqual(code, EXIT_OK, out)
                self.assertEqual(ok_lines(msgs), ok_lines(plain))
                self.assert_one_line(plain, msgs)
                self.assertNotIn("its second line", "\n".join(msgs))
                self.assertEqual(entries(msgs), [], msgs)
