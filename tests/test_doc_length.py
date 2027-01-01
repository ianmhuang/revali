"""feature/doc-length (M3.92): preflight names the text a change makes too long to read, with the
form to use in its place, and never stops for it; the skill has the writing rules."""

import os
import re
import unittest
from unittest import mock

from revali import PROMPT_VERSION, doclength, gitops
from revali.config import load_defaults, parse_project_config
from revali.doclength import LIMITS, blocks, grown, size
from revali.preflight import DOC_LENGTH_MAX, preflight
from tests.helpers import ROOT, RepoCase, git

HEADER = "preflight: documents: what this change adds over the length limits; give it another form:"
NOTE = "preflight:   (words; a Chinese, Japanese or Korean character counts as 0.6)"


def words(n, word="word"):
    return " ".join([word] * n)


def kinds(text):
    return [(b.kind, b.size) for b in blocks(text)]


def named(new, old=""):
    return [(x.line, x.kind, x.size) for x in grown(new, old)]


class Size(unittest.TestCase):
    """AC-6"""

    def test_words_and_wide_characters(self):
        for text, n in (
            ("one two three", 3),
            ("中文字元十個剛好十個", 6),
            ("用 revali 跑", 2),  # 1 + 1.2
            ("用`revali`跑", 2),
            ("這是**重點**。", 2),  # marks are no words
            ("ひらがなとカタカナ", 5),
            ("한국어 문서", 3),
            ("a - b → c | `x`", 4),
            ("", 0),
        ):
            with self.subTest(text=text):
                self.assertEqual(size(text), n)
        self.assertLessEqual(size("字" * 133), LIMITS["paragraph"])
        self.assertGreater(size("字" * 135), LIMITS["paragraph"])

    def test_addresses_and_tags_are_not_counted(self):
        self.assertEqual(size("see [the page](中文路徑/很長.md) now"), 4)
        self.assertEqual(size("[a b](x_(y).md 'a title here') c"), 3)
        self.assertEqual(size('![a picture of it](x.png) <img src="a b" alt="c d"> z'), 1)
        self.assertEqual(size("run `a <branch> b` in <revali dir>"), 7)


class Blocks(unittest.TestCase):
    """AC-3, AC-6: what counts as text"""

    def test_what_is_no_text(self):
        for text in (
            "---\ntitle: a b c\n---\n",
            "```\na b\n```\n",
            "~~~~\na b\n```\nc\n~~~~\n",
            "````md\n```\na\n```\nb\n````\n",
            "<!-- a b\n\nc d\n-->\n",
            "<script setup>\nimport x\n\nconst a = 1\n</script>\n",
            '<div class="a b">\n</div>\n',
            "[1]: https://example.com/a 'b c'\n",
            "# a heading here\n",
            "***\n",
            "\ufeff---\na: b c\n---\n",
            "+++\ntitle = 'a b'\n+++\n",
            "    code after nothing\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(kinds(text), [])

    def test_a_paragraph_of_an_item_indented_with_a_tab(self):  # round 1 F2
        self.assertEqual(kinds("- a\n\n\tb c\n"), [("item", 1), ("paragraph", 2)])
        self.assertEqual(kinds("a\n\n\tcode here\n"), [("paragraph", 1)])

    def test_a_table_without_outer_pipes(self):
        self.assertEqual(
            kinds("a b | c\n---|---\nd | e f g\n"),
            [("cell", 2), ("cell", 1), ("cell", 1), ("cell", 3)],
        )
        self.assertEqual(kinds("a | b is no table\n"), [("paragraph", 5)])

    def test_a_quotation_is_read_like_the_rest(self):
        text = "> a b\n>\n> c\n>\n> - d e f\n>\n> | g | h i |\n> |---|---|\n"
        want = [("paragraph", 2), ("paragraph", 1), ("item", 3), ("cell", 1), ("cell", 2)]
        self.assertEqual(kinds(text), want)

    def test_windows_line_endings(self):
        text = "---\na: b\n---\n\none\ntwo\n\n- three\n"
        self.assertEqual(kinds(text.replace("\n", "\r\n")), kinds(text))
        self.assertEqual(kinds(text), [("paragraph", 2), ("item", 1)])

    def test_an_unclosed_fence_and_front_matter_without_an_end(self):
        self.assertEqual(kinds("a\n\n```\nb\n"), [("paragraph", 1)])
        self.assertEqual(kinds("---\n\na b\n"), [("paragraph", 2)])


class Grown(unittest.TestCase):
    """AC-3, AC-4, AC-5: the text that is new or longer"""

    def test_each_kind_at_its_limit_and_one_over(self):
        for kind, text, line in (
            ("paragraph", "# t\n\n%s\n", 3),
            ("item", "# t\n\n- a\n- %s\n", 4),
            ("cell", "| a | b |\n|---|---|\n| x | %s |\n", 3),
        ):
            with self.subTest(kind=kind):
                limit = LIMITS[kind]
                self.assertEqual(named(text % words(limit)), [])
                self.assertEqual(named(text % words(limit + 1)), [(line, kind, limit + 1)])

    def test_old_text_is_left_alone_and_a_sentence_added_to_it_is_not(self):
        old = "# t\n\n%s typo.\n\nshort\n" % words(100)
        self.assertEqual(named(old, old), [])
        self.assertEqual(named(old.replace("typo", "fixed"), old), [])
        self.assertEqual(named("# new\n\n" + old, old), [])
        self.assertEqual(
            named(old.replace("typo.", "typo. One more."), old), [(3, "paragraph", 103)]
        )
        self.assertEqual(named(old.replace("word word", "word", 1), old), [])

    def test_only_what_grew_is_named_and_not_the_rest_of_its_file(self):
        first, second = words(100, "alpha"), words(90, "beta")
        old = "%s typo\n\n%s\n" % (first, second)
        new = "%s fixed\n\n%s and more\n\n%s\n" % (first, second, words(85, "gamma"))
        self.assertEqual(named(new, old), [(3, "paragraph", 92), (5, "paragraph", 85)])

    def test_a_file_that_gets_shorter_as_a_whole_is_not_named(self):
        old = "%s\n\n%s\n" % (words(200, "alpha"), words(90, "beta"))
        new = "%s\n\n%s and more\n" % (words(100, "alpha"), words(90, "beta"))
        self.assertEqual(named(new, old), [])

    def test_a_long_paragraph_cut_in_two_is_not_new(self):
        old = "%s %s\n" % (words(90, "alpha"), words(90, "beta"))
        new = "%s\n\n%s\n\n%s\n" % (words(90, "alpha"), words(90, "beta"), words(200, "gamma"))
        self.assertEqual(named(new, old), [(5, "paragraph", 200)])

    def test_new_text_in_the_words_of_an_old_paragraph_is_new(self):  # round 1 F1
        old = [words(3, "w%d" % n) for n in range(100)]  # 300 words
        fixed = ["fixed"] + old[1:]
        for added in (old[:34], old[40:60] + ["new%d" % n for n in range(40)]):
            for texts in ([fixed, added], [added, fixed]):
                new = "\n\n".join(" ".join(x) for x in texts) + "\n"
                line = 1 + 2 * texts.index(added)
                size_ = len(" ".join(added).split())
                self.assertEqual(named(new, " ".join(old) + "\n"), [(line, "paragraph", size_)])
        chinese = "".join(chr(0x4E00 + n) for n in range(400))
        new = "改%s\n\n%s\n" % (chinese[1:], chinese[100:250])
        self.assertEqual(named(new, chinese + "\n"), [(3, "paragraph", 90)])

    def test_a_file_written_anew_is_not_searched_pair_by_pair(self):  # round 2 F1
        def page(name):
            common = words(30, "the")
            return [words(60, "%s%d" % (name, n)) + " " + common for n in range(12)]

        old, new = page("old"), page("new")
        with mock.patch.object(doclength, "max", create=True, side_effect=max) as searched:
            sizes = doclength._origins(blocks("\n\n".join(new)), blocks("\n\n".join(old)))
            self.assertEqual(sizes, [0] * 12)
            pairs = [c for c in searched.call_args_list if "key" in c.kwargs]
            self.assertEqual(len(pairs), 0)
            found = doclength._origins(blocks("\n\n".join(old[:3] + new)), blocks("\n\n".join(old)))
            self.assertEqual(found, [90] * 3 + [0] * 12)
            pairs = [c for c in searched.call_args_list if "key" in c.kwargs]
            self.assertEqual(len(pairs), 3)  # one search for each text that has an origin

    def test_a_second_copy_of_a_long_paragraph_is_new(self):
        old = words(100) + "\n"
        self.assertEqual(named(old + "\n" + old, old), [(3, "paragraph", 100)])

    def test_chinese_text(self):
        old = "字" * 140 + "。\n"
        self.assertEqual(named(old), [(1, "paragraph", 84)])
        self.assertEqual(named(old.replace("字", "改", 1), old), [])
        self.assertEqual(named(old.replace("。", "，再加一句話。"), old), [(1, "paragraph", 87)])


class _ListLog:
    def __init__(self):
        self.lines = []

    def stage(self, stage, msg):
        self.lines.append("%s: %s" % (stage, msg))

    def detail(self, msg):
        pass


class Reminder(RepoCase):
    def checked(self):
        log = _ListLog()
        preflight(self.repo, log=log)
        self.assertTrue(log.lines[-1].startswith("preflight: ok: "), log.lines[-1])
        return log.lines

    def passes(self):
        self.commit_all("the change")
        return self.checked()

    def entries(self, lines):
        if HEADER not in lines:
            return []
        out = []
        for x in lines[lines.index(HEADER) + 1 :]:
            if not x.startswith("preflight:   "):
                break
            out.append(x[len("preflight:   ") :])
        return out

    def on_main(self, path, text):
        git(["checkout", "-q", "main"], self.repo)
        self.write(path, text)
        self.commit_all("text on the base")
        git(["push", "-q", "origin", "main"], self.repo)
        git(["checkout", "-q", "-B", "feature/mul", "main"], self.repo)

    def test_the_lines(self):  # AC-3, AC-6
        text = "# t\n\n%s\n\n- %s\n\n| a |\n|---|\n| %s |\n" % (words(81), words(61), words(41))
        self.write("docs/new.md", text)
        self.write("code.py", '"""%s"""\n' % words(200))
        lines = self.passes()
        got = self.entries(lines)
        self.assertEqual(len(got), 3)
        for line, start in zip(
            got,
            (
                "docs/new.md:3: a paragraph of 81 words, 1 over the limit of 80: ",
                "docs/new.md:5: a list item of 61 words, 1 over the limit of 60: ",
                "docs/new.md:9: a table cell of 41 words, 1 over the limit of 40: ",
            ),
            strict=True,
        ):
            self.assertTrue(line.startswith(start), line)
            self.assertRegex(line, "list|table|section")
        self.assertNotIn(NOTE, lines)
        self.write("docs/new.md", "字" * 200 + "\n")
        self.assertIn(NOTE, self.passes())

    def test_old_text_renamed_and_grown(self):  # AC-4
        text = "# t\n\n%s typo\n\n%s\n" % (words(100), words(30, "other"))
        self.on_main("docs/old.md", text)
        git(["mv", "docs/old.md", "docs/moved.md"], self.repo)
        self.write("docs/moved.md", text.replace("typo", "fixed"))
        self.assertEqual(self.entries(self.passes()), [])
        self.write("docs/moved.md", text.replace("typo", "fixed and longer"))
        got = self.entries(self.passes())
        self.assertEqual(len(got), 1)
        self.assertIn("docs/moved.md:3: a paragraph of 103 words", got[0])

    def test_a_page_over_its_limit_for_the_first_time(self):  # AC-5
        item = "- %s\n" % words(50)
        self.on_main("docs/big.md", item * 31)
        for name in ("docs/big.md", "docs/page.md", "README.md", "AGENTS.md", "sub/SKILL.md"):
            self.write(name, item * 32)
        self.write("docs/at.md", item * 30)
        got = self.entries(self.passes())
        self.assertEqual(len(got), 1, got)
        said = "docs/page.md:1: a page of 1,600 words, 100 over the limit of 1,500: split it"
        self.assertTrue(got[0].startswith(said), got)

    def test_at_most_ten_and_the_count_of_the_rest(self):  # AC-3
        self.write("a.md", "\n\n".join([words(81, "w%d" % n) for n in range(DOC_LENGTH_MAX + 3)]))
        got = self.entries(self.passes())
        self.assertEqual(len(got), DOC_LENGTH_MAX + 1)
        self.assertEqual(got[-1], "and 3 more")

    def test_switched_off_and_excluded(self):  # AC-7
        self.write("gen/a.md", words(100) + "\n")
        toml = self.read("revali.toml")
        self.write("revali.toml", toml.replace('["*.lock"]', '["*.lock", "gen/**"]'))
        self.assertEqual(self.entries(self.passes()), [])
        self.write("b.md", words(100) + "\n")
        self.assertEqual(len(self.entries(self.passes())), 1)
        self.write("revali.toml", toml + "\n[docs]\ncheck = false\n")
        self.assertEqual([x for x in self.passes() if "documents: " in x], [])

    def test_a_failure_is_one_line_and_preflight_passes(self):  # AC-3
        self.write("a.md", words(100) + "\n")
        self.commit_all("the change")
        with mock.patch.object(gitops, "name_status", side_effect=gitops.GitError("no\nsecond")):
            lines = self.checked()
        self.assertIn("preflight: documents: length not checked this time: no", lines)

    def test_a_file_that_cannot_be_read_is_skipped_and_the_others_are_checked(self):
        for name in ("a.md", "b.md"):
            self.write(name, words(100) + "\n")
        real = open

        def fails(path, *args, **kwargs):
            if str(path).endswith("a.md"):
                raise PermissionError(13, "Permission denied", path)
            return real(path, *args, **kwargs)

        with mock.patch("builtins.open", fails):
            lines = self.passes()
        self.assertEqual([x.split(":")[0] for x in self.entries(lines)], ["b.md"])
        self.assertEqual(len([x for x in lines if "Permission denied" in x]), 1)


class Settings(unittest.TestCase):
    """AC-7"""

    PROJECT = '[project]\nconfig_version = 1\n[validate.linux]\nnew_test = "pytest tests"\n'

    def check(self, project="", user=None):
        cfg = parse_project_config(
            self.PROJECT + project, defaults=load_defaults(), user_sections=user
        )
        return cfg.docs.check

    def test_both_layers(self):
        self.assertIs(self.check(), True)
        self.assertIs(self.check("[docs]\ncheck = false\n"), False)
        self.assertIs(self.check(user={"docs": {"check": False}}), False)
        self.assertIs(self.check("[docs]\ncheck = true\n", {"docs": {"check": False}}), True)


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", newline="") as fh:
        return fh.read()


def rows(text, header):
    return text.split(header, 1)[1].split("\n\n", 1)[0].splitlines()[1:]


class Rules(unittest.TestCase):
    def test_the_skill_leads_to_the_page(self):  # AC-1
        skill = " ".join(read("skill", "SKILL.md").split())
        self.assertRegex(skill, r"Before you write[^.]*`writing-documents\.md`")
        page = " ".join(read("skill", "writing-documents.md").split())
        self.assertRegex(page, r"project's own (?:rules|conventions) win")

    def test_the_forms_are_those_of_the_conventions(self):  # AC-1
        head = "| What you write | Form |\n"
        page, own = read("skill", "writing-documents.md"), read("CONVENTIONS.md")
        self.assertEqual(rows(page, head), rows(own, head))
        self.assertGreater(len(rows(page, head)), 6)

    def test_the_limits_are_those_of_the_program(self):  # AC-3, AC-5
        page = read("skill", "writing-documents.md")
        said = dict(re.findall(r"^\| ([^|]+?) \| ([\d,]+)[^|]*\|", page, re.M))
        names = {"paragraph": "paragraph", "item": "list item", "cell": "table cell"}
        for kind, name in names.items():
            self.assertEqual(said.get(name), str(LIMITS[kind]))
        self.assertEqual(said.get("page"), format(LIMITS["page"], ","))

    def test_only_three_kinds_of_diagram(self):  # AC-2
        page = read("skill", "writing-documents.md").lower()
        for name in ("flowchart", "sequence diagram", "state diagram"):
            self.assertIn(name, page)
        for name in (
            "mindmap",
            "architecture",
            "packet",
            "gantt",
            "timeline",
            "pie",
            "class diagram",
        ):
            self.assertNotRegex(page, r"\b%s\b" % name)
        self.assertIn("mermaid is not shown", " ".join(page.split()))

    def test_the_checklist_item(self):  # AC-8
        flat = " ".join(read("checklists", "default.md").split())
        item = re.search(r"10\. (.*)", flat).group(1)
        for part in ("table", "list", "diagram", "low", "never medium or high"):
            self.assertIn(part, item)
        self.assertGreaterEqual(int(PROMPT_VERSION), 32)

    def test_the_key_is_documented(self):  # AC-7
        self.assertRegex(
            read("docs", "configuration", "pull-requests.md"),
            r"`\[docs\] check` \(default `true`\)",
        )
        self.assertRegex(read("templates", "revali.toml"), r"(?m)^\[docs\]\ncheck = true")


if __name__ == "__main__":
    unittest.main()
