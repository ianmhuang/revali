"""Acceptance tests for feature/line-width-reminder, AC-2 and AC-3: the kinds of prose the
long-line reminder of preflight covers (Markdown paragraphs and list items, Python
docstrings, whole-line comments, Kconfig help texts, with an East Asian wide character
counted as two columns) and what it leaves out (tables, code blocks, headings, a line that
is one long URL or path, lines of code, a paragraph of one line, the files of
`[review] exclude` and the reviewer's tests).

Every file is new on the branch, so each of its lines is one the change added. An entry is a
preflight line that starts with `<path>:<line>:` and carries two numbers after it, the
line's width and the width around it; no other line of preflight has that shape. A test of
what is left out carries one long line that must be listed, so it cannot pass by the check
not running.
"""

import re

from revali.preflight import preflight
from tests.helpers import RepoCase

W70 = "word " * 13 + "words"  # 70 columns
LONG = "word " * 21 + "words"  # 110 columns
PARA = [W70, W70, LONG, W70, W70, W70, "end."]  # a wrapped paragraph, its line 3 is long
WRAPPED = [W70] * 6 + ["end.", ""]  # a paragraph that shows the file's wrap, then a blank

WIDE = "\u5b57"  # one East Asian wide character
MIXED = "word " * 6 + WIDE * 40  # 70 characters like its neighbours, 110 columns
CJK_ROW = "\u4e2d\u6587" * 18  # 36 characters, 72 columns
CJK_LONG = "\u4e2d\u6587" * 25  # 50 characters, 100 columns
URL = "https://example.com/" + "docs/page/" * 9  # one word of 110 columns
PATH = "src/" + "long_directory_name/" * 5 + "module.py"  # one word of 113 columns

ENTRY = re.compile(r"^\s*(?P<path>\S+?):(?P<line>\d+):\D*(?P<width>\d+)\D+(?P<around>\d+)\D*$")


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


def marked(mark, lines):
    return [mark + line for line in lines]


class KindCase(RepoCase):
    def entries(self, files):
        """Commit the files and run preflight, which must pass: the (path, line, width,
        around) of the long lines it names, sorted."""
        for path, lines in files.items():
            self.write(path, "\n".join(lines) + "\n")
        self.commit_all("the change")
        log = ListLog()
        preflight(self.repo, log=log)
        msgs = [msg for stage, msg in log.lines if stage == "preflight"]
        self.assertEqual(len([msg for msg in msgs if msg.startswith("ok: ")]), 1, msgs)
        found = []
        for msg in msgs:
            m = ENTRY.match(msg)
            if m:
                numbers = [int(m.group(name)) for name in ("line", "width", "around")]
                found.append((m.group("path"), *numbers))
        return sorted(found)

    def places(self, files):
        return [(path, line) for path, line, _width, _around in self.entries(files)]


class Covered(KindCase):
    """AC-2"""

    def test_markdown_paragraphs_and_list_items(self):
        files = {
            "docs/para.md": ["# Notes", ""] + PARA,
            "docs/list.md": ["- " + W70] + marked("  ", PARA[1:]),
        }
        self.assertEqual(self.places(files), [("docs/list.md", 3), ("docs/para.md", 5)])

    def test_docstrings_whole_line_comments_and_kconfig_help(self):
        files = {
            "src/doc.py": ["def documented():", '    """' + W70]
            + marked("    ", PARA[1:])
            + ['    """', "    return 1"],
            "src/notes.py": marked("# ", PARA) + ["VALUE = 1"],
            "src/block.c": ["/*"] + marked(" * ", PARA) + [" */", "int value;"],
            "web/app.js": marked("// ", PARA) + ["var value = 1;"],
            "conf/settings.toml": marked("# ", PARA) + ['name = "sample"'],
            "ci/build.yml": marked("# ", PARA) + ["name: build"],
            "drivers/Kconfig": ["config SAMPLE", '    bool "Sample driver"', "    help"]
            + marked("      ", PARA)
            + ["", "config OTHER", '    bool "Other driver"'],
        }
        self.assertEqual(
            self.places(files),
            [
                ("ci/build.yml", 3),
                ("conf/settings.toml", 3),
                ("drivers/Kconfig", 6),
                ("src/block.c", 4),
                ("src/doc.py", 4),
                ("src/notes.py", 3),
                ("web/app.js", 3),
            ],
        )

    def test_an_east_asian_wide_character_counts_two_columns(self):
        files = {
            # as many characters as the lines around it, 40 columns more
            "docs/mixed.md": [W70, W70, MIXED, W70, W70, W70, "end."],
            "docs/cjk.md": [CJK_ROW, CJK_ROW, CJK_LONG, CJK_ROW, CJK_ROW, CJK_ROW, WIDE],
        }
        self.assertEqual(
            self.entries(files), [("docs/cjk.md", 3, 100, 72), ("docs/mixed.md", 3, 110, 70)]
        )


class LeftOut(KindCase):
    """AC-3"""

    def test_tables_code_blocks_headings_one_long_word_code_and_single_lines(self):
        files = {
            "docs/table.md": WRAPPED
            + ["| name | text |", "| ---- | ---- |", "| a | " + LONG + " |", "| b | short |"],
            # a table without outer pipes: its second row is what makes it one
            "docs/bare.md": WRAPPED + ["name | text", "---- | ----", "a | " + LONG, "b | short"],
            "docs/quoted.md": WRAPPED
            + ["> | name | text |", "> | ---- | ---- |", "> | a | " + LONG + " |", "> | b | c |"],
            "docs/quotedbare.md": WRAPPED
            + ["> name | text", "> ---- | ----", "> a | " + LONG, "> b | short"],
            "docs/fenced.md": WRAPPED + ["```text", W70, LONG, W70, "```"],
            "docs/indented.md": WRAPPED + marked("    ", [W70, LONG, W70]),
            "docs/heading.md": WRAPPED + ["## " + LONG, "", W70, W70, "end."],
            "docs/url.md": [W70] * 3 + [URL] + [W70] * 4 + ["end."],
            "docs/path.md": [W70] * 3 + [PATH] + [W70] * 4 + ["end."],
            "docs/single.md": WRAPPED + [LONG, "", "Another paragraph of one line: " + LONG],
            "src/code.py": marked("# ", WRAPPED[:-1])
            + ["", "VALUE = 1  # " + LONG, 'TEXT = "' + LONG + '"'],
            "docs/control.md": PARA,
        }
        self.assertEqual(self.places(files), [("docs/control.md", 3)])

    def test_excluded_files_and_the_reviewers_tests(self):
        toml = self.read("revali.toml")
        self.assertIn('exclude = ["*.lock"]', toml)
        self.write("revali.toml", toml.replace('["*.lock"]', '["*.lock", "gen/**"]'))
        files = {
            "gen/notes.md": PARA,
            # a file the branch adds under the reviewer's test pattern
            "tests/test_review_sample.py": marked("# ", PARA) + ["VALUE = 1"],
            "docs/control.md": PARA,
        }
        self.assertEqual(self.places(files), [("docs/control.md", 3)])
