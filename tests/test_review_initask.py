"""Acceptance tests for feature/init-ask-author: `revali init` asks which author tools to set
up when it runs in a terminal without `--author`.

Everything goes through the command line (`run_cli(["init"])`) with standard input replaced
by a stream that says whether it is a terminal and holds what the person types.

AC-1 the question (the known tools in table order, the default) comes before any file, and
     its answer chooses the tools as the matching `--author` flags do
AC-2 an unknown name is reported with the known ones and the question is asked again
AC-3 end of input or Ctrl-C: exit 1, one line, nothing written
AC-4 no question with `--author`, or when standard input is not a terminal
AC-5 outside a git working tree: the error, no question
"""

import io
import os
import re
import shutil
import sys
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK, project_init
from tests.helpers import git, run_cli
from tests.test_init import InitCase

UNTOUCHED = [".git", "README.md"]  # the repository before init


class FakeTerminal(io.StringIO):
    """Standard input that is a terminal and holds the lines typed. Records, at each line
    init reads, what init had printed so far and the entries of the repository."""

    def __init__(self, typed, repo):
        super().__init__(typed)
        self.repo = repo
        self.shown = []
        self.entries = []

    def isatty(self):
        return True

    def readline(self, *args):
        self.shown.append(getattr(sys.stdout, "getvalue", str)())
        self.entries.append(sorted(os.listdir(self.repo)))
        return super().readline(*args)


class CtrlC(FakeTerminal):
    """A terminal where the person presses Ctrl-C at the question."""

    def readline(self, *args):
        super().readline(*args)
        raise KeyboardInterrupt


def without_repo_line(text):
    """What init printed, less its `repo: <path>` line (the path may hold any word)."""
    return "\n".join(line for line in text.splitlines() if not line.startswith("repo: "))


def next_text(out):
    return out[out.index("next:") :]


def reported(out):
    """The lines in which init reports a file it wrote, appended to or kept."""
    actions = ("wrote ", "kept ", "appended ")
    return [line for line in out.splitlines() if line.startswith(actions)]


class AskCase(InitCase):
    def ask(self, typed, argv=("init",), cls=FakeTerminal):
        stdin = cls(typed, self.repo)
        with mock.patch.object(sys, "stdin", stdin):
            code, out = run_cli(list(argv))
        return code, out, stdin

    def files(self):
        """Every file of the repository outside `.git`, by its path: its bytes."""
        found = {}
        for base, dirs, names in os.walk(self.repo):
            if ".git" in dirs:
                dirs.remove(".git")
            for name in names:
                path = os.path.join(base, name)
                with open(path, "rb") as fh:
                    found[os.path.relpath(path, self.repo).replace(os.sep, "/")] = fh.read()
        return found

    def wipe(self):
        """Back to the repository before init."""
        for name in os.listdir(self.repo):
            if name in UNTOUCHED:
                continue
            path = os.path.join(self.repo, name)
            if os.path.isdir(path):
                shutil.rmtree(path)
            else:
                os.remove(path)

    def assert_like_the_flags(self, typed, flags):
        code, asked, stdin = self.ask(typed)
        self.assertEqual(code, EXIT_OK, asked)
        self.assertEqual(len(stdin.shown), 1, "one question, one answer: %r" % asked)
        self.assertEqual(stdin.entries, [UNTOUCHED], "nothing written before the answer")
        files = self.files()
        self.wipe()
        code, flagged = run_cli(["init"] + flags)
        self.assertEqual(code, EXIT_OK, flagged)
        self.assertEqual(sorted(files), sorted(self.files()))
        self.assertEqual(files, self.files())
        self.assertEqual(next_text(asked), next_text(flagged))
        return files


class Question(AskCase):
    """AC-1."""

    def test_it_names_the_known_tools_and_the_default_before_any_file(self):
        code, out, stdin = self.ask("\n")
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(stdin.shown), 1, out)
        question = without_repo_line(stdin.shown[0])
        self.assertTrue(question.strip(), "nothing printed before the answer was read: %r" % out)
        at = [
            re.search(r"\b%s\b" % re.escape(name), question) for name in project_init.AUTHOR_TOOLS
        ]
        self.assertTrue(all(at), "the question names every known tool: %r" % question)
        starts = [match.start() for match in at]
        self.assertEqual(starts, sorted(starts), question)
        self.assertRegex(question, r"\bclaude\b")
        # asked before anything is written or reported as written
        self.assertEqual(stdin.entries, [UNTOUCHED])
        self.assertEqual(reported(stdin.shown[0]), [], stdin.shown[0])
        self.assertIn("wrote revali.toml", reported(out[len(stdin.shown[0]) :]))

    def test_the_tools_come_in_table_order_not_sorted(self):
        rows = dict(project_init.AUTHOR_TOOLS)
        agy = rows["agy"]
        zed = type(agy)(*["ZED.md" if value == "GEMINI.md" else value for value in agy])
        table = {"agy": agy, "zed": zed, "claude": rows["claude"]}
        with mock.patch.dict(project_init.AUTHOR_TOOLS, table, clear=True):
            code, out, stdin = self.ask("zed\n")
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(stdin.shown), 1, out)
        question = without_repo_line(stdin.shown[0])
        starts = [re.search(r"\b%s\b" % name, question) for name in ("agy", "zed", "claude")]
        self.assertTrue(all(starts), question)
        starts = [match.start() for match in starts]
        self.assertEqual(starts, sorted(starts), question)
        # a row of the table is all the question needs to take a name
        self.assertTrue(self.exists("ZED.md"))
        self.assertFalse(self.exists("CLAUDE.md"))
        self.assertFalse(self.exists("GEMINI.md"))

    def test_enter_is_the_default(self):
        files = self.assert_like_the_flags("\n", ["--author", "claude"])
        self.assertIn("CLAUDE.md", files)
        self.assertNotIn("GEMINI.md", files)

    def test_blanks_alone_are_the_default(self):
        files = self.assert_like_the_flags("  \t \n", ["--author", "claude"])
        self.assertIn("CLAUDE.md", files)
        self.assertNotIn("GEMINI.md", files)

    def test_one_name(self):
        files = self.assert_like_the_flags("agy\n", ["--author", "agy"])
        self.assertIn("GEMINI.md", files)
        self.assertNotIn("CLAUDE.md", files)

    def test_names_separated_by_spaces(self):
        files = self.assert_like_the_flags(
            "agy claude\n", ["--author", "agy", "--author", "claude"]
        )
        self.assertIn("GEMINI.md", files)
        self.assertIn("CLAUDE.md", files)

    def test_names_separated_by_commas(self):
        files = self.assert_like_the_flags(
            "claude,agy\n", ["--author", "claude", "--author", "agy"]
        )
        self.assertIn("GEMINI.md", files)
        self.assertIn("CLAUDE.md", files)

    def test_a_repeated_name_counts_once(self):
        files = self.assert_like_the_flags(" agy, agy  agy,\n", ["--author", "agy"])
        self.assertIn("GEMINI.md", files)
        self.assertNotIn("CLAUDE.md", files)

    def test_a_name_is_taken_as_typed(self):
        # `--author Claude` is an unknown tool, so the answer `Claude` is one too
        code, flagged = run_cli(["init", "--author", "Claude"])
        self.assertEqual(code, EXIT_ERROR, flagged)
        code, out, stdin = self.ask("Claude\nagy\n")
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(stdin.shown), 2, out)
        self.assertIn("Claude", stdin.shown[1][len(stdin.shown[0]) :])
        self.assertTrue(self.exists("GEMINI.md"))
        self.assertFalse(self.exists("CLAUDE.md"))


class UnknownName(AskCase):
    """AC-2."""

    def test_it_is_named_with_the_known_ones_and_the_question_comes_again(self):
        code, out, stdin = self.ask("vim, agy emacs\nagy\n")
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(stdin.shown), 2, out)
        self.assertEqual(stdin.entries, [UNTOUCHED, UNTOUCHED], "nothing written meanwhile")
        # what came between the two reads, less the question when it is repeated word for word
        question = without_repo_line(stdin.shown[0])
        between = stdin.shown[1][len(stdin.shown[0]) :].replace(question, "")
        for name in ("vim", "emacs"):
            self.assertRegex(between, r"\b%s\b" % name)
        for name in project_init.AUTHOR_TOOLS:
            self.assertRegex(between, r"\b%s\b" % re.escape(name))
        # the valid answer is the one that counts: the first line's `agy` chose nothing
        self.assertTrue(self.exists("GEMINI.md"))
        self.assertFalse(self.exists("CLAUDE.md"))
        self.assertEqual(next_text(out), next_text(self.flagged(["--author", "agy"])))

    def flagged(self, flags):
        self.wipe()
        code, out = run_cli(["init"] + flags)
        self.assertEqual(code, EXIT_OK, out)
        return out

    def test_it_asks_as_often_as_it_takes(self):
        code, out, stdin = self.ask("vim\nemacs\nClaude\n\n")
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(stdin.shown), 4, out)
        self.assertEqual(stdin.entries, [UNTOUCHED] * 4)
        self.assertTrue(self.exists("CLAUDE.md"))
        self.assertFalse(self.exists("GEMINI.md"))


class NoAnswer(AskCase):
    """AC-3."""

    def assert_stopped(self, code, out, stdin, reads=1):
        self.assertEqual(code, 1, out)
        self.assertEqual(len(stdin.shown), reads, out)
        self.assertNotIn("Traceback", out)
        message = [line for line in out[len(stdin.shown[-1]) :].splitlines() if line.strip()]
        self.assertEqual(len(message), 1, "one line after the question: %r" % out)
        self.assertEqual(reported(out), [], out)

    def test_end_of_input(self):
        code, out, stdin = self.ask("")
        self.assert_stopped(code, out, stdin)
        self.assertEqual(sorted(os.listdir(self.repo)), UNTOUCHED)

    def test_end_of_input_after_an_unknown_name(self):
        code, out, stdin = self.ask("vim\n")
        self.assert_stopped(code, out, stdin, reads=2)
        self.assertEqual(sorted(os.listdir(self.repo)), UNTOUCHED)

    def test_ctrl_c(self):
        code, out, stdin = self.ask("agy\n", cls=CtrlC)
        self.assert_stopped(code, out, stdin)
        self.assertEqual(sorted(os.listdir(self.repo)), UNTOUCHED)

    def test_an_existing_gitignore_is_not_touched(self):
        self.write(".gitignore", "build/\n")
        git(["add", "-A"], self.repo)
        git(["commit", "-q", "-m", "Ignore build"], self.repo)
        for cls in (FakeTerminal, CtrlC):
            with self.subTest(cls.__name__):
                code, out, stdin = self.ask("", cls=cls)
                self.assert_stopped(code, out, stdin)
                self.assertEqual(self.read(".gitignore"), "build/\n")
                self.assertEqual(sorted(os.listdir(self.repo)), [".git", ".gitignore", "README.md"])
                self.assertEqual(git(["status", "--porcelain"], self.repo).strip(), "")


class NoQuestion(AskCase):
    """AC-4."""

    def test_the_flag_in_a_terminal(self):
        code, plain = run_cli(["init", "--author", "agy"])
        self.assertEqual(code, EXIT_OK, plain)
        files = self.files()
        self.wipe()
        code, out, stdin = self.ask("claude\n", ("init", "--author", "agy"))
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(stdin.shown, [], "nothing is read")
        self.assertEqual(stdin.tell(), 0)
        self.assertEqual(out, plain)
        self.assertEqual(self.files(), files)
        self.assertIn("GEMINI.md", files)
        self.assertNotIn("CLAUDE.md", files)

    def test_standard_input_that_is_not_a_terminal(self):
        code, plain = run_cli(["init", "--author", "claude"])
        self.assertEqual(code, EXIT_OK, plain)
        files = self.files()
        self.assertIn("CLAUDE.md", files)
        self.assertNotIn("GEMINI.md", files)
        closed = io.StringIO("agy\n")
        closed.close()
        piped = io.StringIO("agy\n")
        for name, stdin in (("a pipe or a file", piped), ("closed", closed), ("none", None)):
            with self.subTest(name):
                self.wipe()
                with mock.patch.object(sys, "stdin", stdin):
                    code, out = run_cli(["init"])
                self.assertEqual(code, EXIT_OK, out)
                # the default, in the words and files of a run that names it
                self.assertEqual(out, plain)
                self.assertEqual(self.files(), files)
        self.assertEqual(piped.tell(), 0, "the answer waiting in the pipe is not read")

    def test_a_file_and_the_null_device_opened_as_standard_input(self):
        # streams with a descriptor of their own; the null device is a character device,
        # which Windows reports as a terminal though nobody can type on it
        code, plain = run_cli(["init", "--author", "claude"])
        self.assertEqual(code, EXIT_OK, plain)
        files = self.files()
        answer = os.path.join(self.tmp, "answer.txt")
        with open(answer, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("agy\n")
        for name, path in (("a file", answer), ("the null device", os.devnull)):
            with self.subTest(name):
                self.wipe()
                with open(path, "r", encoding="utf-8") as stdin:
                    with mock.patch.object(sys, "stdin", stdin):
                        code, out = run_cli(["init"])
                    if path == answer:
                        self.assertEqual(stdin.tell(), 0, "the answer in the file is not read")
                self.assertEqual(code, EXIT_OK, out)
                self.assertEqual(out, plain)
                self.assertEqual(self.files(), files)


class OutsideARepository(AskCase):
    """AC-5."""

    def test_the_error_and_no_question(self):
        plain_dir = os.path.join(self.tmp, "plain")
        os.makedirs(plain_dir)
        os.chdir(plain_dir)
        # a repository above the temporary directory must not be found
        with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": self.tmp}):
            code, plain = run_cli(["init", "--author", "claude"])
            self.assertEqual(code, EXIT_ERROR, plain)
            stdin = FakeTerminal("agy\n", plain_dir)
            with mock.patch.object(sys, "stdin", stdin):
                code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertEqual(stdin.shown, [], "nothing is read")
        self.assertEqual(stdin.tell(), 0)
        # the same error as with the flag, and nothing else
        self.assertEqual(out, plain)
        self.assertIn("git", out)
        self.assertEqual(os.listdir(plain_dir), [])
        self.assertEqual(sorted(os.listdir(self.repo)), UNTOUCHED)
