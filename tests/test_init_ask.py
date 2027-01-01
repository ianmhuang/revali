"""`revali init` asks for the author tools when run in a terminal without --author (M3.55.4).

AC-1 the question and its answers, AC-2 an unknown name asks again, AC-3 end of input and
Ctrl-C write nothing, AC-4 no question with --author or without a terminal, AC-5 outside a
git working tree, AC-6 the suite's standard input, AC-7 the docs.
"""

import io
import os
import sys
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK, cli, project_init
from tests.helpers import ROOT, run_cli
from tests.test_init import InitCase

KNOWN = ", ".join(project_init.AUTHOR_TOOLS)


class Terminal(io.StringIO):
    """Standard input that is a terminal, holding the lines typed."""

    def __init__(self, typed=""):
        super().__init__(typed)
        self.reads = 0

    def isatty(self):
        return True

    def readline(self, *args):
        self.reads += 1
        return super().readline(*args)


class Interrupted(Terminal):
    def readline(self, *args):
        self.reads += 1
        raise KeyboardInterrupt


class Closed(io.StringIO):
    def isatty(self):
        raise ValueError("I/O operation on closed file")


class AskCase(InitCase):
    def init_with(self, stdin, argv=("init",)):
        with mock.patch.object(sys, "stdin", stdin):
            return run_cli(list(argv))

    def written(self):
        names = ("revali.toml", "CONVENTIONS.md", "AGENTS.md", "CLAUDE.md", "GEMINI.md")
        return [name for name in names if self.exists(name)]


class TheQuestion(AskCase):
    """AC-1."""

    def test_enter_chooses_claude(self):
        stdin = Terminal("\n")
        code, out = self.init_with(stdin)
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(stdin.reads, 1)
        self.assertIn(KNOWN, out)
        self.assertIn("Enter: claude", out)
        self.assertTrue(self.exists("CLAUDE.md"))
        self.assertFalse(self.exists("GEMINI.md"))

    def test_the_question_comes_before_any_file(self):
        out = io.StringIO()
        repo = self.repo

        class Watching(Terminal):
            def readline(self, *args):
                out.write("files at the question: %s\n" % sorted(os.listdir(repo)))
                return super().readline(*args)

        code, text = self.init_with(Watching("\n"))
        self.assertEqual(code, EXIT_OK, text)
        self.assertEqual(
            out.getvalue(), "files at the question: %s\n" % sorted([".git", "README.md"])
        )
        question = text.index("author tools")
        self.assertLess(question, text.index("wrote revali.toml"), text)

    def test_one_name(self):
        code, out = self.init_with(Terminal("agy\n"))
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(self.exists("GEMINI.md"))
        self.assertFalse(self.exists("CLAUDE.md"))

    def test_several_names_with_spaces_commas_and_a_repeat(self):
        code, out = self.init_with(Terminal(" agy, claude  agy,\n"))
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(self.exists("GEMINI.md"))
        self.assertTrue(self.exists("CLAUDE.md"))

    def test_same_files_and_next_text_as_the_flags(self):
        code, asked = self.init_with(Terminal("agy claude\n"))
        self.assertEqual(code, EXIT_OK, asked)
        files = {name: self.read(name) for name in self.written()}
        for name in files:
            os.remove(os.path.join(self.repo, name))
        os.remove(os.path.join(self.repo, ".gitignore"))
        code, flagged = run_cli(["init", "--author", "claude", "--author", "agy"])
        self.assertEqual(code, EXIT_OK, flagged)
        self.assertEqual({name: self.read(name) for name in self.written()}, files)
        self.assertEqual(asked[asked.index("next:") :], flagged[flagged.index("next:") :])

    def test_names_are_case_sensitive_like_the_flag(self):
        code, out = self.init_with(Terminal("Claude\n\n"))
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("unknown author tool Claude", out)


class UnknownNames(AskCase):
    """AC-2."""

    def test_asks_again_and_writes_nothing_meanwhile(self):
        repo = self.repo
        seen = []

        class Watching(Terminal):
            def readline(self, *args):
                seen.append(sorted(os.listdir(repo)))
                return super().readline(*args)

        stdin = Watching("vim, agy emacs\nagy\n")
        code, out = self.init_with(stdin)
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(stdin.reads, 2)
        self.assertEqual(seen, [[".git", "README.md"]] * 2)
        self.assertIn("unknown author tool emacs, vim (known: %s)" % KNOWN, out)
        self.assertEqual(out.count("author tools for this project"), 2, out)
        self.assertTrue(self.exists("GEMINI.md"))
        self.assertFalse(self.exists("CLAUDE.md"))


class NoAnswer(AskCase):
    """AC-3."""

    def check_nothing_written(self, code, out):
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertEqual(sorted(os.listdir(self.repo)), [".git", "README.md"])
        errors = [line for line in out.splitlines() if line.startswith("ERROR: ")]
        self.assertEqual(len(errors), 1, out)
        self.assertIn("nothing written", errors[0])

    def test_end_of_input(self):
        self.check_nothing_written(*self.init_with(Terminal("")))

    def test_end_of_input_after_an_unknown_name(self):
        self.check_nothing_written(*self.init_with(Terminal("vim\n")))

    def test_ctrl_c(self):
        self.check_nothing_written(*self.init_with(Interrupted()))


class NoQuestion(AskCase):
    """AC-4."""

    def test_the_flag_in_a_terminal(self):
        stdin = Terminal("claude\n")
        code, out = self.init_with(stdin, ("init", "--author", "agy"))
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(stdin.reads, 0)
        self.assertNotIn("author tools for this project", out)
        self.assertTrue(self.exists("GEMINI.md"))
        self.assertFalse(self.exists("CLAUDE.md"))

    def test_not_a_terminal(self):
        for stdin in (io.StringIO("agy\n"), Closed(), None):
            with self.subTest(stdin=type(stdin).__name__):
                for name in self.written() + [".gitignore"] * self.exists(".gitignore"):
                    os.remove(os.path.join(self.repo, name))
                code, out = self.init_with(stdin)
                self.assertEqual(code, EXIT_OK, out)
                self.assertNotIn("author tools for this project", out)
                self.assertTrue(self.exists("CLAUDE.md"))
                self.assertFalse(self.exists("GEMINI.md"))


class OutsideARepository(AskCase):
    """AC-5."""

    def test_no_question(self):
        # a directory of its own, with git stopped at the temporary directory, so a system
        # temporary directory inside some checkout cannot make it a working tree
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        os.chdir(plain)
        stdin = Terminal("agy\n")
        with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": self.tmp}):
            code, out = self.init_with(stdin)
        self.assertEqual(os.listdir(plain), [])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertEqual(stdin.reads, 0)
        self.assertIn("not inside a git working tree", out)
        self.assertNotIn("author tools for this project", out)


class SuiteInput(unittest.TestCase):
    """AC-6: importing the tests package replaces standard input, so a suite started from a
    terminal never waits on the question."""

    def test_standard_input_is_not_a_terminal(self):
        self.assertIsInstance(sys.stdin, io.StringIO)
        self.assertFalse(sys.stdin.isatty())
        self.assertEqual(sys.stdin.read(), "")


def _read(rel):
    with open(os.path.join(ROOT, *rel.split("/")), "r", encoding="utf-8", newline="") as fh:
        return " ".join(fh.read().split())


class Docs(unittest.TestCase):
    """AC-7."""

    def test_workflow_says_init_asks_and_agents_ask_the_user(self):
        text = _read("docs/getting-started.md")
        setup = text[text.index("## Project setup") :]
        self.assertIn("asks which author tools", setup)
        self.assertIn("ask the user which author tools", setup)

    def test_skill_tells_an_agent_to_ask(self):
        self.assertIn("ask the user which author tools", _read("skill/SKILL.md"))

    def test_readme_usage_line(self):
        usage = _read("docs/commands.md")
        line = usage[usage.index("revali.py init") :][:400]
        self.assertIn("asks in a terminal", line)

    def test_help(self):
        parser = cli.build_parser()
        sub = next(a for a in parser._actions if a.dest == "command")
        text = " ".join(sub.choices["init"].format_help().split())
        self.assertIn("asks in a terminal", text)
        # review-1 F1: the help names every known tool, which the skill sends agents to
        self.assertIn("one of %s" % KNOWN, text)


if __name__ == "__main__":
    unittest.main()
