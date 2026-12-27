"""Acceptance tests for feature/one-authorization: the AGENTS.md block is short and sends the
session to the skill, which alone holds the author's flow.

AC-4 the block of templates/AGENTS-snippet.md is at most 15 lines, names the checklist and
     `<revali dir>/skill/SKILL.md` as what to read first, and keeps the rules on change.md,
     on the acceptance criteria and on running revali or merging
AC-7 revali's own AGENTS.md holds that block, with its two other sections after it
AC-8 `revali init` writes the short block into an empty repository, and keeps an AGENTS.md
     that already has the heading byte for byte

On the base branch the block is the whole flow, 25 lines, so every test fails there. The
wording of skill/SKILL.md (AC-1 to AC-3, AC-5, AC-6) is documentation and is not pinned here.
"""

import os
import re
import tempfile
import unittest
from unittest import mock

from revali import EXIT_OK
from tests.helpers import ROOT, git, rmtree_force, run_cli

HEADING = "## Changes go through revali"
MAX_LINES = 15
SKILL = "`<revali dir>/skill/SKILL.md`"

# What `revali init` wrote into AGENTS.md up to 1.2.0: the whole flow.
OLD_BLOCK = """## Changes go through revali

Read `CONVENTIONS.md` before any task in this repository: it holds the project's rules.

Before implementing any change in this repository, write
`.revali/<branch>/change.md` from `<revali dir>/templates/change.md`
(branch `feature/x` maps to directory `feature__x`). Keep `status: draft`,
fill in the front matter (`title`, `kind`, `author_model`) and `Request`
(the user's words, verbatim), `Goal`, numbered `Acceptance criteria`,
`Out of scope`, and `Dependencies`, then show the
acceptance criteria to the user and wait for approval. Delete the
`status: draft` line only after the user approves; revali refuses drafts.
Then implement, write your own tests, run the existing suite, fill in
`What`, and commit. When `revali.toml` sets `[review] selfcheck = true`, write
`.revali/<branch>/selfcheck.md` before the first review of a change that is not
`kind: docs` and has at least `[review] selfcheck_min_lines` changed lines (300 by
default): one line per AC, `- AC-n: <code location>; <test name>` or
`- AC-n: not met: <reason>`. revali moves it out of the repository when the
review starts, so the Reviewer does not find it in the working tree.
Then run `python <revali dir>/revali.py preflight` (it reviews, commits and pushes
nothing), update any document it lists that your change has made stale and
rewrap the long lines it names.
Never run revali on your own otherwise; the user asks for the
review (types `/revali`, or says so in other words). Details:
`<revali dir>/skill/SKILL.md`.
"""


def repo_text(*parts):
    """A file of the revali checkout, with LF line endings whatever the checkout's are."""
    with open(os.path.join(ROOT, *parts), "rb") as fh:
        return fh.read().replace(b"\r\n", b"\n").decode("utf-8")


def template_block():
    """What init puts into AGENTS.md: the template below its first HTML comment."""
    text = repo_text("templates", "AGENTS-snippet.md")
    return text[text.index("-->") + 3 :].lstrip("\n")


def lines_of(block):
    return block.strip("\n").splitlines()


def flat(text):
    """The text with its whitespace folded, so a rewrap does not matter."""
    return " ".join(text.split())


class TheBlock(unittest.TestCase):
    """AC-4"""

    @classmethod
    def setUpClass(cls):
        cls.block = template_block()

    def test_it_is_at_most_15_lines(self):
        lines = lines_of(self.block)
        self.assertEqual(lines[0], HEADING)
        self.assertLessEqual(len(lines), MAX_LINES, self.block)

    def test_its_first_paragraph_names_the_checklist_and_the_skill_to_read(self):
        paragraphs = [flat(part) for part in self.block.split("\n\n") if part.strip()]
        self.assertEqual(paragraphs[0], HEADING)
        first = paragraphs[1]
        self.assertIn("`CONVENTIONS.md`", first)
        self.assertIn(SKILL, first)
        self.assertIn("read", first.lower())

    def test_it_keeps_the_three_rules(self):
        text = flat(self.block)
        # change.md before any code, from revali's template
        self.assertIn("`.revali/<branch>/change.md`", text)
        self.assertIn("`<revali dir>/templates/change.md`", text)
        low = text.lower()
        # no code before the approval; no run and no merge unless asked for or authorized
        for word in ("acceptance criteria", "approve", "run revali", "merge", "authorize"):
            self.assertIn(word, low)


class OwnRepository(unittest.TestCase):
    """AC-7"""

    def test_agents_md_holds_the_short_block_before_its_other_sections(self):
        lines = repo_text("AGENTS.md").splitlines()
        start = lines.index(HEADING)
        end = next(n for n in range(start + 1, len(lines)) if lines[n].startswith("#"))
        block = "\n".join(lines[start:end])
        self.assertLessEqual(len(lines_of(block)), MAX_LINES, block)
        # the template names files in code spans, this repository links to them
        own = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"`\1`", block)
        self.assertEqual(own.split(), template_block().replace("<revali dir>/", "").split())
        # the two sections the change leaves alone still follow the block
        after = [line for line in lines[end:] if line.startswith("#")]
        self.assertTrue(after[0].startswith("### Self-check trial"), after)
        self.assertIn("## Running the tests", after)


class Init(unittest.TestCase):
    """AC-8, through the command line. One repository for the class: init runs once in it
    while it is empty, and the second test writes the AGENTS.md each of its cases starts from."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali shortblock "))
        cls.addClassCleanup(rmtree_force, cls.tmp)  # runs last: cleanups are LIFO
        cls.repo = os.path.join(cls.tmp, "proj")
        os.makedirs(cls.repo)
        git(["init", "-q", "-b", "main"], cls.repo)
        # a repository a test inits itself carries its own identity (test_review_ciidentity)
        git(["config", "user.email", "reviewer@example.invalid"], cls.repo)
        git(["config", "user.name", "Reviewer"], cls.repo)
        home = os.path.join(cls.tmp, "home")
        os.makedirs(home)
        patcher = mock.patch.dict(os.environ, {"REVALI_HOME": home})
        patcher.start()
        cls.addClassCleanup(patcher.stop)
        cwd = os.getcwd()
        os.chdir(cls.repo)
        cls.addClassCleanup(os.chdir, cwd)
        cls.agents = os.path.join(cls.repo, "AGENTS.md")
        # --author, so init does not ask when the suite runs in a terminal
        cls.code, cls.out = run_cli(["init", "--author", "claude"])
        cls.fresh = cls.raw() if os.path.exists(cls.agents) else b""

    @classmethod
    def raw(cls):
        with open(cls.agents, "rb") as fh:
            return fh.read()

    def test_an_empty_repository_gets_the_short_block(self):
        self.assertEqual(self.code, EXIT_OK, self.out)
        self.assertIn("wrote AGENTS.md", self.out.splitlines())
        self.assertNotIn(b"\r", self.fresh)
        text = self.fresh.decode("utf-8")
        self.assertEqual(text, template_block())
        lines = lines_of(text)
        self.assertEqual(lines[0], HEADING)
        self.assertLessEqual(len(lines), MAX_LINES, text)
        self.assertIn(SKILL, flat(text))

    def test_an_agents_md_that_has_the_heading_is_kept_as_it_was(self):
        self.assertEqual(self.code, EXIT_OK, self.out)
        # the cases hold the block of an earlier init, which is not what init writes now
        self.assertNotEqual(OLD_BLOCK.split(), self.fresh.decode("utf-8").split())
        cases = {
            "the block of 1.2.0": OLD_BLOCK,
            "the same in CRLF, after the project's own text": (
                "# proj\n\nUse tabs.\n\n" + OLD_BLOCK
            ).replace("\n", "\r\n"),
            "the heading over other wording": "# proj\n\n%s\n\nAsk first.\n" % HEADING,
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                data = text.encode("utf-8")
                with open(self.agents, "wb") as fh:
                    fh.write(data)
                code, out = run_cli(["init", "--author", "claude"])
                self.assertEqual(code, EXIT_OK, out)
                self.assertEqual(self.raw(), data)
                self.assertIn("kept AGENTS.md", out.splitlines())


if __name__ == "__main__":
    unittest.main()
