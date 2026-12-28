"""Acceptance tests for feature/codex-developer: `revali init --author codex`.

AC-1 `--author codex` writes what init writes for every tool and no entry file; beside
     `--author claude` the project also gets CLAUDE.md; the `next:` text names codex as set
     up; the question init asks in a terminal and the message for an unknown name list codex
AC-2 without codex's row in the table of author tools, init sets the other tools up as before

AC-1 goes through the command line (`run_cli(["init", ...])`); AC-2 is white-box as the
criterion asks, on the one table it names. On the base branch codex is an unknown author tool
and the table has no such row, so every test fails there.
"""

import io
import os
import re
import sys
import tempfile
import unittest
from typing import NamedTuple, Optional
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK, project_init
from tests.helpers import git, rmtree_force, run_cli

CODEX = re.compile(r"\bcodex\b")


class Terminal(io.StringIO):
    """Standard input that is a terminal and holds what the person types. Keeps, at each
    line init reads, what init had printed so far."""

    def __init__(self, typed):
        super().__init__(typed)
        self.shown = []

    def isatty(self):
        return True

    def readline(self, *args):
        self.shown.append(getattr(sys.stdout, "getvalue", str)())
        return super().readline(*args)


class Run(NamedTuple):
    code: int
    out: str  # what init printed, less its `repo: <path>` line (the path may hold any word)
    files: dict  # every file of the repository outside `.git`, by its path: its bytes
    stdin: Optional[Terminal]


def next_text(out):
    return out[out.index("next:") :]


def wrote(out):
    """The paths init reports as written."""
    lines = [line.split() for line in out.splitlines() if line.startswith("wrote ")]
    return sorted(words[1].replace("\\", "/") for words in lines)


def errors(out):
    return [line for line in out.splitlines() if line.startswith("ERROR")]


class InitRuns(unittest.TestCase):
    """One empty git repository for the class, emptied again before each run of init; a
    private REVALI_HOME and no ignore rule from the machine."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali init author "))
        cls.addClassCleanup(rmtree_force, cls.tmp)
        cls.repo = os.path.join(cls.tmp, "proj")
        home = os.path.join(cls.tmp, "home")
        os.makedirs(cls.repo)
        os.makedirs(home)
        git(["init", "-q", "-b", "main"], cls.repo)
        # a repository of its own carries its own identity (a runner has no global one)
        git(["config", "user.name", "Reviewer"], cls.repo)
        git(["config", "user.email", "reviewer@example.invalid"], cls.repo)
        # the machine's global excludes may hold the state directory
        git(["config", "core.excludesFile", os.path.join(cls.tmp, "no-excludes")], cls.repo)
        env = mock.patch.dict(os.environ, {"REVALI_HOME": home})
        env.start()
        cls.addClassCleanup(env.stop)

    @classmethod
    def files(cls):
        found = {}
        for base, dirs, names in os.walk(cls.repo):
            if ".git" in dirs:
                dirs.remove(".git")
            for name in names:
                path = os.path.join(base, name)
                with open(path, "rb") as fh:
                    found[os.path.relpath(path, cls.repo).replace(os.sep, "/")] = fh.read()
        return found

    @classmethod
    def init(cls, *authors, typed=None):
        """Run `revali init` in the emptied repository, with one `--author` for each name, or
        with `typed` as what a person answers in a terminal."""
        for name in os.listdir(cls.repo):
            path = os.path.join(cls.repo, name)
            if name == ".git":
                continue
            if os.path.isdir(path):
                rmtree_force(path)
            else:
                os.remove(path)
        argv = ["init"]
        for name in authors:
            argv += ["--author", name]
        stdin = None if typed is None else Terminal(typed)
        cwd = os.getcwd()
        os.chdir(cls.repo)
        try:
            if stdin is None:
                code, out = run_cli(argv)
            else:
                with mock.patch.object(sys, "stdin", stdin):
                    code, out = run_cli(argv)
        finally:
            os.chdir(cwd)
        out = "\n".join(line for line in out.splitlines() if not line.startswith("repo: "))
        return Run(code, out, cls.files(), stdin)


class CodexAsAnAuthorTool(InitRuns):
    """AC-1."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.claude = cls.init("claude")
        cls.agy = cls.init("agy")
        cls.codex = cls.init("codex")
        cls.both = cls.init("claude", "codex")

    def test_codex_alone_gets_what_every_tool_gets_and_no_entry_file(self):
        for run in (self.claude, self.agy, self.codex):
            self.assertEqual(run.code, EXIT_OK, run.out)
        # what init always writes: what it wrote for claude and for agy alike
        theirs = self.agy.files
        always = {p: data for p, data in self.claude.files.items() if theirs.get(p) == data}
        self.assertIn("AGENTS.md", always)
        self.assertIn("revali.toml", always)
        self.assertLess(len(always), len(self.claude.files), "claude has an entry file")
        self.assertLess(len(always), len(self.agy.files), "agy has an entry file")
        self.assertEqual(sorted(self.codex.files), sorted(always))
        self.assertEqual(self.codex.files, always)
        self.assertEqual(wrote(self.codex.out), sorted(always))
        for action in ("appended ", "kept "):
            lines = [ln for ln in self.codex.out.splitlines() if ln.startswith(action)]
            self.assertEqual(lines, [], "an empty repository: every file is new")

    def test_codex_beside_claude_also_gets_claude_md(self):
        self.assertEqual(self.both.code, EXIT_OK, self.both.out)
        self.assertIn("CLAUDE.md", self.both.files)
        self.assertEqual(sorted(self.both.files), sorted(self.claude.files))
        self.assertEqual(self.both.files, self.claude.files)
        self.assertEqual(wrote(self.both.out), sorted(self.claude.files))

    def test_the_next_text_names_codex_as_set_up(self):
        # every run names codex among the tools `--author` takes; a run that set it up names
        # it once more
        runs = {"claude": self.claude, "codex": self.codex, "both": self.both}
        named = {name: len(CODEX.findall(next_text(run.out))) for name, run in runs.items()}
        self.assertGreaterEqual(named["claude"], 1, self.claude.out)
        self.assertGreater(named["codex"], named["claude"], next_text(self.codex.out))
        self.assertGreater(named["both"], named["claude"], next_text(self.both.out))
        # and the tool it did not set up no longer as one that is
        claude = re.compile(r"\bclaude\b")
        self.assertLess(
            len(claude.findall(next_text(self.codex.out))),
            len(claude.findall(next_text(self.claude.out))),
            next_text(self.codex.out),
        )
        self.assertNotEqual(next_text(self.codex.out), next_text(self.claude.out))

    def test_the_question_lists_codex_and_takes_it_as_the_flag_does(self):
        asked = self.init(typed="codex\n")
        self.assertEqual(asked.code, EXIT_OK, asked.out)
        self.assertEqual(len(asked.stdin.shown), 1, "one question, one answer: %r" % asked.out)
        question = "\n".join(
            line for line in asked.stdin.shown[0].splitlines() if not line.startswith("repo: ")
        )
        self.assertRegex(question, CODEX)
        self.assertNotIn("wrote ", question)
        self.assertEqual(asked.files, self.codex.files)
        self.assertEqual(next_text(asked.out), next_text(self.codex.out))

    def test_the_message_for_an_unknown_name_lists_codex(self):
        run = self.init("codex", "vim")
        self.assertEqual(run.code, EXIT_ERROR, run.out)
        self.assertEqual(len(errors(run.out)), 1, run.out)
        message = errors(run.out)[0]
        self.assertRegex(message, r"\bvim\b")
        # vim is the unknown one; codex stands among the known, after it
        self.assertRegex(message[message.index("vim") :], CODEX)
        self.assertNotRegex(message[: message.index("vim")], CODEX)
        self.assertEqual(run.files, {}, "nothing is written")
        self.assertNotIn("next:", run.out)


class WithoutTheCodexRow(InitRuns):
    """AC-2."""

    def test_init_sets_the_other_tools_up_as_before(self):
        self.assertIn("codex", project_init.AUTHOR_TOOLS)
        with_row = self.init("claude", "agy")
        self.assertEqual(with_row.code, EXIT_OK, with_row.out)
        with mock.patch.dict(project_init.AUTHOR_TOOLS):
            del project_init.AUTHOR_TOOLS["codex"]
            others = self.init("claude", "agy")
            self.assertEqual(others.code, EXIT_OK, others.out)
            self.assertEqual(others.files, with_row.files)
            self.assertIn("CLAUDE.md", others.files)
            self.assertIn("GEMINI.md", others.files)
            self.assertNotRegex(others.out, CODEX)
            # the default, chosen at the question, which no longer offers codex
            asked = self.init(typed="\n")
            self.assertEqual(asked.code, EXIT_OK, asked.out)
            self.assertEqual(len(asked.stdin.shown), 1, asked.out)
            self.assertIn("CLAUDE.md", asked.files)
            self.assertNotIn("GEMINI.md", asked.files)
            self.assertNotRegex(asked.out, CODEX)
            # codex itself is an unknown tool then, as any other name
            gone = self.init("codex")
            self.assertEqual(gone.code, EXIT_ERROR, gone.out)
            self.assertEqual(len(errors(gone.out)), 1, gone.out)
            for name in project_init.AUTHOR_TOOLS:
                self.assertRegex(errors(gone.out)[0], r"\b%s\b" % re.escape(name))
            self.assertEqual(gone.files, {}, "nothing is written")
        self.assertIn("codex", project_init.AUTHOR_TOOLS)


if __name__ == "__main__":
    unittest.main()
