"""feature/line-width-reminder (M3.70.4): preflight lists the lines of prose a change left
longer than the text around them, and never stops for them."""

import unittest
from unittest import mock

from revali import gitops
from revali.linewidth import known, long_lines, width
from revali.preflight import LONG_LINES_MAX, preflight
from revali.procs import ProcTimeout
from tests.helpers import RepoCase, git

W70 = "word " * 13 + "words"  # 70 columns
LONG = "word " * 21 + "words"  # 110 columns
HEADER = "preflight: lines this change leaves longer than the text around them; rewrap them:"


def found(path, lines, changed=None):
    every = set(range(1, len(lines) + 1))
    return [x.line for x in long_lines(path, "\n".join(lines), changed or every)]


class Width(unittest.TestCase):
    def test_wide_characters_tabs_and_combining_marks(self):
        self.assertEqual(width("abc"), 3)
        self.assertEqual(width("中文a"), 5)
        self.assertEqual(width("\ta"), 9)
        self.assertEqual(width("e\u0301"), 1)


class Prose(unittest.TestCase):
    """AC-1, AC-2"""

    def test_a_long_line_in_a_markdown_paragraph(self):
        lines = [W70, LONG, W70, W70, "end."]
        got = long_lines("a.md", "\n".join(lines), {2})
        self.assertEqual([(x.line, x.width, x.around) for x in got], [(2, 110, 70)])

    def test_a_long_line_the_change_did_not_touch_is_not_listed(self):
        self.assertEqual(found("a.md", [W70, LONG] + [W70] * 5 + [LONG, W70], {8}), [8])

    def test_a_paragraph_of_some_length_is_measured_against_itself(self):
        w90 = "word " * 17 + "words"
        wide, narrow = [w90] * 12 + ["end.", ""], [W70] * 4 + [w90, W70, "end."]
        self.assertEqual(found("a.md", wide + narrow), [19])  # narrower than the file
        wide, narrow = [w90] * 7 + ["end."], [W70] * 30 + ["end.", ""]
        self.assertEqual(found("a.md", narrow + wide, set(range(33, 41))), [])  # wider

    def test_two_long_lines_in_a_short_paragraph_do_not_hide_each_other(self):
        """PR #170 r2 F7"""
        for size in range(3, 9):  # other lines, the second long one among them
            rows = [W70, LONG] + [W70] * (size - 2) + [LONG, W70, "end."]
            file = [W70] * 8 + ["end.", ""] + rows
            self.assertEqual(found("a.md", file), [12, 10 + size + 1], size)

    def test_crlf_text_gives_the_same_answer(self):
        self.assertEqual(
            [x.line for x in long_lines("a.md", "\r\n".join([W70, LONG, W70, W70]), {2})], [2]
        )

    def test_a_list_item_and_a_quote(self):
        self.assertEqual(found("a.md", ["- " + W70, "  " + LONG, "  " + W70, "  end"]), [2])
        self.assertEqual(found("a.md", ["> " + W70, "> " + LONG, "> " + W70, "> end"]), [2])

    def test_the_last_line_of_a_paragraph_can_be_the_long_one(self):
        self.assertEqual(found("a.md", [W70, W70, W70, LONG]), [4])

    def test_chinese_counts_two_columns_a_character(self):
        row = "中文" * 18  # 72 columns, 36 characters
        self.assertEqual(found("a.md", [row, "中文" * 25, row, row, "完"]), [2])

    def test_docstring_comments_and_kconfig_help(self):
        doc = ["def f():", '    """' + W70, "    " + LONG, "    " + W70, "    " + W70, '    """']
        self.assertEqual(found("a.py", doc), [3])
        for path, mark in (("a.py", "# "), ("a.toml", "# "), ("a.yml", "# "), ("a.c", "// ")):
            rows = [mark + W70, mark + LONG, mark + W70, mark + W70]
            self.assertEqual(found(path, rows), [2], path)
        block = ["/*", " * " + W70, " * " + LONG, " * " + W70, " * " + W70, " */"]
        self.assertEqual(found("a.js", block), [3])
        kconf = ["config A", "\tbool", "\thelp", "\t  " + W70, "\t  " + LONG, "\t  " + W70]
        kconf += ["\t  " + W70, "", "config " + "B" * 120]
        self.assertEqual(found("modules/Kconfig", kconf), [5])

    def test_a_hash_line_in_a_docstring_is_listed_once(self):
        rows = ['"""' + W70, "# " + W70, "# " + LONG, "# " + W70, "# " + W70, '"""']
        self.assertEqual(found("a.py", rows), [3])

    def test_a_file_that_is_mostly_new_does_not_hide_its_own_long_line(self):
        self.assertEqual(found("a.yml", ["# " + W70] * 4 + ["# " + LONG, "# end", "a: 1"]), [5])


class NotProse(unittest.TestCase):
    """AC-3"""

    def test_tables_code_blocks_headings_and_front_matter(self):
        wrapped = [W70, W70, W70, W70, W70, "end.", ""]
        for extra in (
            ["| a | b |", "|---|---|", "| " + LONG + " | b |", "| c | d |"],
            ["name | text", "---- | :---:", "a | " + LONG, "b | " + W70, "c | d"],
            ["> | a | b |", "> |---|---|", "> | " + LONG + " | b |", "> | " + W70 + " | d |"],
            ["> a | b", "> --- | ---", "> " + LONG + " | b", "> " + W70 + " | d"],
            ["```", W70, LONG, W70, "```"],
            ["~~~~", W70, "~~~", LONG, W70, "~~~~"],
            ["    " + W70, "    " + LONG, "    " + W70],
            [W70, "# " + LONG, W70],
            [LONG],  # a paragraph of one line
        ):
            self.assertEqual(found("a.md", wrapped + extra), [], extra)
        self.assertEqual(found("a.md", ["---", "a: " + W70, "b: " + LONG, "---"] + wrapped), [])

    def test_inline_code_of_three_backticks_opens_no_code_block(self):
        self.assertEqual(found("a.md", ["```x``` is " + W70, "", W70, LONG, W70, W70, W70]), [4])

    def test_one_long_word_cannot_be_wrapped(self):
        url = "see https://example.com/" + "x" * 90
        self.assertEqual(found("a.md", [W70, url, W70, W70, "end."]), [])

    def test_code_and_its_trailing_comments(self):
        rows = ["# " + W70] * 5 + ["x = 1  # " + LONG, 's = "%s"' % LONG]
        self.assertEqual(found("a.py", rows), [])
        self.assertEqual(found("a.toml", ["# " + W70] * 5 + ["# key = 1   # " + LONG]), [])
        self.assertEqual(
            found("a.js", ["/**"] + [" * " + W70] * 5 + [" * @param " + LONG, " */"]), []
        )

    def test_text_nobody_wraps(self):
        self.assertEqual(
            found("a.md", ["word " * 60, "word " * 90, "word " * 60, "word " * 60]), []
        )

    def test_a_short_paragraph_alone_tells_no_width(self):
        self.assertEqual(found("a.py", ["# Copyright 2026", "# " + W70]), [])

    def test_unknown_files_and_python_that_does_not_parse(self):
        self.assertFalse(known("a.txt"))
        self.assertTrue(known("Makefile") and known("sub/Kconfig.board") and known("A.MD"))
        self.assertEqual(found("a.txt", [W70, LONG, W70, W70]), [])
        self.assertEqual(found("a.py", ['x = """', W70, LONG, W70]), [])


class _ListLog:
    def __init__(self):
        self.lines = []

    def stage(self, stage, msg):
        self.lines.append("%s: %s" % (stage, msg))

    def detail(self, msg):
        pass


class Reminder(RepoCase):
    """AC-1, AC-3, AC-4"""

    def passes(self):
        self.commit_all("the change")
        log = _ListLog()
        preflight(self.repo, log=log)
        self.assertTrue(log.lines[-1].startswith("preflight: ok: "), log.lines[-1])
        return log.lines

    def entries(self, lines):
        if HEADER not in lines:
            return []
        rest = lines[lines.index(HEADER) + 1 :]
        return [x[len("preflight:   ") :] for x in rest if x.startswith("preflight:   ")]

    def on_main(self, path, lines):
        git(["checkout", "-q", "main"], self.repo)
        self.write(path, "\n".join(lines) + "\n")
        self.commit_all("text on the base")
        git(["push", "-q", "origin", "main"], self.repo)
        git(["checkout", "-q", "-B", "feature/mul", "main"], self.repo)

    def test_the_line_is_named_and_the_old_long_line_is_not(self):
        self.on_main("notes.md", [W70, LONG] + [W70] * 7 + ["end."])
        text = [W70, LONG, W70, W70, LONG] + [W70] * 4 + ["end."]
        self.write("notes.md", "\n".join(text) + "\n")
        self.assertEqual(
            self.entries(self.passes()), ["notes.md:5: 110 columns, the text around it 70"]
        )

    def test_removing_the_next_line_does_not_make_a_long_line_changed(self):
        self.on_main("notes.md", [W70, LONG, W70, W70, W70, W70, W70, "end."])
        self.write("notes.md", "\n".join([W70, LONG, W70, W70, W70, W70, "end."]) + "\n")
        git(["add", "-A"], self.repo)
        self.assertEqual(self.entries(self.passes()), [])
        self.write("notes.md", "\n".join([W70, LONG, W70, "end."]) + "\n")
        self.assertEqual(self.entries(self.passes()), [])

    def test_at_most_ten_then_a_count(self):
        rows = []
        for _ in range(LONG_LINES_MAX + 3):
            rows += [W70, W70, LONG, W70, W70, W70, W70, ""]
        self.write("notes.md", "\n".join(rows) + "\n")
        got = self.entries(self.passes())
        self.assertEqual(len(got), LONG_LINES_MAX + 1)
        self.assertEqual(got[-1], "and 3 more")

    def test_excluded_files_and_reviewer_tests_are_left_out(self):
        text = "\n".join([W70, LONG, W70, W70]) + "\n"
        self.write("gen/notes.md", text)
        self.write("tests/test_review_x.py", "".join("# %s\n" % x for x in text.splitlines()))
        toml = self.read("revali.toml")
        self.assertIn('exclude = ["*.lock"]', toml)
        self.write("revali.toml", toml.replace('["*.lock"]', '["*.lock", "gen/**"]'))
        self.assertEqual(self.entries(self.passes()), [])

    def test_nothing_is_printed_without_a_long_line(self):
        self.write("notes.md", "\n".join([W70] * 6) + "\n")
        self.assertFalse([x for x in self.passes() if "long" in x])

    def test_a_failure_is_one_line_and_preflight_passes(self):
        self.write("notes.md", "\n".join([W70, LONG, W70, W70]) + "\n")
        self.commit_all("the change")
        for exc, said in (
            (gitops.GitError("git diff failed\nsecond line"), "git diff failed"),
            (ProcTimeout("git diff timed out after 60s"), "git diff timed out after 60s"),
        ):
            log = _ListLog()
            with mock.patch.object(gitops, "changed_line_ranges", side_effect=exc):
                preflight(self.repo, log=log)
            self.assertEqual(
                [x for x in log.lines if "long" in x],
                ["preflight: long lines: not checked this time: " + said],
            )
            self.assertTrue(log.lines[-1].startswith("preflight: ok: "), log.lines[-1])

    def test_a_file_that_cannot_be_read_is_named_and_the_others_are_checked(self):
        text = "\n".join([W70, LONG, W70, W70]) + "\n"
        self.write("a.md", text)
        self.write("b.md", text)
        real = open

        def fails(path, *args, **kwargs):
            if str(path).endswith("a.md"):
                raise PermissionError(13, "Permission denied", path)
            return real(path, *args, **kwargs)

        with mock.patch("builtins.open", fails):
            lines = self.passes()
        said = "preflight: long lines: a file was not checked: Permission denied: a.md"
        self.assertEqual([x for x in lines if "long lines" in x], [said])
        self.assertEqual(self.entries(lines), ["b.md:2: 110 columns, the text around it 70"])


if __name__ == "__main__":
    unittest.main()
