"""Acceptance tests for feature/author-neutral: `revali init` writes the author's instructions
to AGENTS.md and one thin entry file per author tool.

AC-1 a fresh repository gets AGENTS.md (the flow) and CLAUDE.md (heading and two imports)
AC-2 `--author agy` writes GEMINI.md instead, both names write both, an unknown name exits 1
     naming the known tools and writes nothing
AC-3 an existing AGENTS.md or entry file gets the block appended in its own line ending
     unless it has the heading, and is then kept byte for byte; a CLAUDE.md with an
     `@AGENTS.md` line is kept with or without the heading, and `next:` names the line of
     the block it lacks
AC-4 a CLAUDE.md with the heading and no `@AGENTS.md` line is kept and reported as
     `kept CLAUDE.md (old block)`, with the replacement under `next:`
AC-5 the author tools are one table: without the agy row init works for claude, and a new
     row is all a new tool needs
AC-6 the AGENTS.md block and skill/SKILL.md name no author tool
AC-9 revali's own AGENTS.md and CLAUDE.md are what init keeps as the current layout
AC-11 the `next:` text names the author tools init set up, each with its entry file, and how
      to add another: `--author` and the known names

Everything but AC-5 goes through the command line. On the base branch init writes no
AGENTS.md and has no `--author`, so every test fails there.
"""

import io
import os
import re
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK, project_init
from tests.helpers import ROOT, run_cli
from tests.test_review_initsetup import HEADING, InitRepo, error_lines, reported

CLAUDE_LINES = [HEADING, "@AGENTS.md", "@CONVENTIONS.md"]
GEMINI_LINES = [HEADING, "@[checklist](CONVENTIONS.md)"]
# an author tool or a feature only one of them has
TOOL_WORDS = re.compile(r"\bclaude\b|\bagy\b|\bgemini\b|\bcodex\b|bash tool|plan mode", re.I)

# What `revali init` wrote into CLAUDE.md before this change: the whole workflow.
OLD_CLAUDE_BLOCK = """## Changes go through revali

Before implementing any change in this repository, write
`.revali/<branch>/change.md` from `<revali dir>/templates/change.md`
(branch `feature/x` maps to directory `feature__x`). Keep `status: draft`,
fill in the front matter (`title`, `kind`, `author_model`) and `Request`
(the user's words, verbatim), `Goal`, numbered `Acceptance criteria`,
`Out of scope`, and `Dependencies`, then show the
acceptance criteria to the user and wait for approval. Delete the
`status: draft` line only after the user approves; revali refuses drafts.
Then implement, write your own tests, run the existing suite, fill in
`What`, and commit. Never run revali on your own; the user types `/revali`
when they want the review. Details: `<revali dir>/skill/SKILL.md`.

<!-- The import below must name the file set as review.checklist in
     revali.toml (CONVENTIONS.md by default). -->
@CONVENTIONS.md
"""


def solid(text):
    """The non-empty lines, stripped."""
    return [line.strip() for line in text.splitlines() if line.strip()]


def repo_text(*parts):
    """A file of the revali checkout, with LF line endings whatever the checkout's are."""
    with open(os.path.join(ROOT, *parts), "rb") as fh:
        return fh.read().replace(b"\r\n", b"\n").decode("utf-8")


def next_steps(out):
    return out[out.index("next:") :]


def flat_steps(out):
    """The `next:` text with its whitespace folded, so a rewrap does not matter."""
    return " ".join(next_steps(out).split())


class FreshRepository(InitRepo):
    """AC-1, AC-2, AC-6."""

    def test_the_default_writes_agents_md_and_the_claude_entry_file(self):
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(solid(self.read("CLAUDE.md")), CLAUDE_LINES)
        agents = self.read("AGENTS.md")
        self.assertIn(HEADING, agents.splitlines())
        # the flow, and the checklist the author reads first
        self.assertIn("CONVENTIONS.md", agents)
        self.assertIn("change.md", agents)
        self.assertIn("/revali", agents)
        # the paste instruction above the block is not part of it
        self.assertNotIn("Paste the block", agents)
        self.assertFalse(self.exists("GEMINI.md"))
        seen = reported(out)
        self.assertEqual(seen.get("AGENTS.md"), "wrote", out)
        self.assertEqual(seen.get("CLAUDE.md"), "wrote", out)
        self.assertNotIn("old block", out)
        for rel in ("AGENTS.md", "CLAUDE.md"):
            self.assertNotIn(b"\r", self.raw(rel), rel)

    def test_author_agy_writes_gemini_md_and_no_claude_md(self):
        code, out = run_cli(["init", "--author", "agy"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(solid(self.read("GEMINI.md")), GEMINI_LINES)
        self.assertNotIn(b"\r", self.raw("GEMINI.md"))
        self.assertIn(HEADING, self.read("AGENTS.md").splitlines())
        self.assertFalse(self.exists("CLAUDE.md"))
        seen = reported(out)
        self.assertEqual(seen.get("AGENTS.md"), "wrote", out)
        self.assertEqual(seen.get("GEMINI.md"), "wrote", out)
        self.assertNotIn("CLAUDE.md", seen, out)

    def test_both_authors_write_both_entry_files(self):
        code, out = run_cli(["init", "--author", "claude", "--author", "agy"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(solid(self.read("CLAUDE.md")), CLAUDE_LINES)
        self.assertEqual(solid(self.read("GEMINI.md")), GEMINI_LINES)
        seen = reported(out)
        for rel in ("AGENTS.md", "CLAUDE.md", "GEMINI.md"):
            self.assertEqual(seen.get(rel), "wrote", out)

    def test_the_agents_md_is_the_same_for_every_author_tool(self):
        code, out = run_cli(["init", "--author", "agy"])
        self.assertEqual(code, EXIT_OK, out)
        for_agy = self.raw("AGENTS.md")
        os.remove(self.path("AGENTS.md"))
        code, out = run_cli(["init", "--author", "claude"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.raw("AGENTS.md"), for_agy)

    def test_an_unknown_author_exits_1_names_the_known_ones_and_writes_nothing(self):
        before = sorted(os.listdir(self.repo))
        for argv in (["--author", "vim"], ["--author", "claude", "--author", "vim"]):
            with self.subTest(argv=argv):
                code, out = run_cli(["init"] + argv)
                self.assertEqual(code, EXIT_ERROR, out)
                errors = error_lines(out)
                self.assertEqual(len(errors), 1, out)
                self.assertIn("vim", errors[0])
                self.assertIn("claude", errors[0])
                self.assertIn("agy", errors[0])
                self.assertEqual(sorted(os.listdir(self.repo)), before)
                self.assertEqual(reported(out), {}, out)
                self.assertNotIn("next:", out)

    def test_the_agents_md_block_names_no_author_tool(self):
        # AC-6: the text every author tool reads
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(TOOL_WORDS.findall(self.read("AGENTS.md")), [])


class ExistingFiles(InitRepo):
    """AC-3: appended in the file's own line ending, or kept byte for byte."""

    def appended(self, rel, argv, original):
        """Run init on a `rel` holding `original`; the text init put after it."""
        with open(self.path(rel), "wb") as fh:
            fh.write(original)
        code, out = run_cli(["init"] + argv)
        self.assertEqual(code, EXIT_OK, out)
        data = self.raw(rel)
        self.assertTrue(data.startswith(original), data)
        self.assertEqual(reported(out).get(rel), "appended", out)
        self.last_out = out
        return data[len(original) :]

    def test_an_lf_agents_md_without_the_heading_gets_the_block(self):
        added = self.appended("AGENTS.md", [], b"# proj\n\nUse tabs.\n")
        self.assertNotIn(b"\r", added)
        text = added.decode("utf-8")
        # one blank line, then the block from its heading on
        self.assertTrue(text.startswith("\n" + HEADING + "\n"), text)
        self.assertIn("change.md", text)
        self.assertEqual(self.read("AGENTS.md").count(HEADING), 1)

    def test_an_agents_md_without_a_final_newline(self):
        added = self.appended("AGENTS.md", [], b"# proj\n\nUse tabs.")
        self.assertTrue(added.decode("utf-8").startswith("\n\n" + HEADING + "\n"), added)

    def test_a_crlf_agents_md_gets_the_block_in_crlf(self):
        added = self.appended("AGENTS.md", [], b"# proj\r\n\r\nUse tabs.\r\n")
        self.assertNotIn(b"\n", added.replace(b"\r\n", b""), "a bare LF in a CRLF file")
        self.assertNotIn(b"\r", added.replace(b"\r\n", b""), "a bare CR")
        self.assertIn(HEADING, added.decode("utf-8").splitlines())
        # the same block as in an LF file
        lf = added.replace(b"\r\n", b"\n")
        os.remove(self.path("AGENTS.md"))
        self.assertEqual(lf, self.appended("AGENTS.md", [], b"# proj\n\nUse tabs.\n"))

    def test_an_agents_md_with_the_heading_is_kept_byte_for_byte(self):
        for data in (
            ("# proj\n\n%s\n\nOur own wording of it.\n" % HEADING).encode("utf-8"),
            ("# proj\r\n\r\n%s\r\n\r\nOur own wording of it.\r\n" % HEADING).encode("utf-8"),
        ):
            with self.subTest(crlf=b"\r\n" in data):
                with open(self.path("AGENTS.md"), "wb") as fh:
                    fh.write(data)
                code, out = run_cli(["init"])
                self.assertEqual(code, EXIT_OK, out)
                self.assertEqual(self.raw("AGENTS.md"), data)
                self.assertEqual(reported(out).get("AGENTS.md"), "kept", out)

    def test_a_claude_md_without_the_heading_gets_the_entry_block(self):
        added = self.appended("CLAUDE.md", [], b"# proj\n\nOur rules.\n")
        self.assertNotIn(b"\r", added)
        self.assertEqual(solid(added.decode("utf-8")), CLAUDE_LINES)
        self.assertEqual(reported(self.last_out).get("AGENTS.md"), "wrote")

    def test_a_gemini_md_without_the_heading_gets_the_entry_block(self):
        for original in (b"# proj\n\nOur rules.\n", b"# proj\r\n\r\nOur rules.\r\n"):
            with self.subTest(crlf=b"\r\n" in original):
                if self.exists("GEMINI.md"):
                    os.remove(self.path("GEMINI.md"))
                added = self.appended("GEMINI.md", ["--author", "agy"], original)
                if b"\r\n" in original:
                    self.assertNotIn(b"\n", added.replace(b"\r\n", b""), "a bare LF")
                else:
                    self.assertNotIn(b"\r", added)
                self.assertEqual(solid(added.decode("utf-8")), GEMINI_LINES)

    def test_a_gemini_md_with_the_heading_is_kept_byte_for_byte(self):
        data = ("# proj\r\n\r\n%s\r\n\r\nOur own include.\r\n" % HEADING).encode("utf-8")
        with open(self.path("GEMINI.md"), "wb") as fh:
            fh.write(data)
        code, out = run_cli(["init", "--author", "agy"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.raw("GEMINI.md"), data)
        self.assertEqual(reported(out).get("GEMINI.md"), "kept", out)
        self.assertNotIn("old block", out)

    def test_a_second_run_keeps_every_file(self):
        argv = ["init", "--author", "claude", "--author", "agy"]
        code, out = run_cli(argv)
        self.assertEqual(code, EXIT_OK, out)
        before = {rel: self.raw(rel) for rel in ("AGENTS.md", "CLAUDE.md", "GEMINI.md")}
        code, out = run_cli(argv)
        self.assertEqual(code, EXIT_OK, out)
        seen = reported(out)
        for rel, data in before.items():
            self.assertEqual(self.raw(rel), data, rel)
            self.assertEqual(seen.get(rel), "kept", out)
        self.assertNotIn("old block", out)


class ClaudeMdThatImportsAgentsMd(InitRepo):
    """AC-3 as amended after round 2: a CLAUDE.md with an `@AGENTS.md` line is kept byte for
    byte with or without the heading, and the `next:` text names the line of the block it
    lacks (`@CONVENTIONS.md`) and says init does not add it."""

    def kept(self, data):
        """Run init on a CLAUDE.md holding `data`, which must stay as it is; the output."""
        if self.exists("AGENTS.md"):
            os.remove(self.path("AGENTS.md"))
        with open(self.path("CLAUDE.md"), "wb") as fh:
            fh.write(data)
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.raw("CLAUDE.md"), data)
        self.assertIn("kept CLAUDE.md", out.splitlines())
        self.assertNotIn("old block", out)
        self.assertEqual(reported(out).get("AGENTS.md"), "wrote", out)
        return out

    def named(self, out):
        """The lines under `next:`, stripped."""
        return [line.strip() for line in next_steps(out).splitlines()]

    def test_without_the_heading_it_is_kept_byte_for_byte(self):
        for data in (
            b"# proj\n\nOur rules.\n\n@AGENTS.md\n",
            b"# proj\r\n\r\nOur rules.\r\n\r\n@AGENTS.md\r\n",
            b"@AGENTS.md",  # no final newline
        ):
            with self.subTest(data=data):
                self.kept(data)

    def test_the_next_text_names_the_line_it_lacks_and_that_init_does_not_add_it(self):
        for data in (
            b"# proj\n\nOur rules.\n\n@AGENTS.md\n",
            ("# proj\n\n%s\n\n@AGENTS.md\n" % HEADING).encode("utf-8"),
        ):
            with self.subTest(heading=HEADING.encode("utf-8") in data):
                out = self.kept(data)
                self.assertIn("@CONVENTIONS.md", self.named(out))
                steps = flat_steps(out)
                self.assertIn("CLAUDE.md", steps)
                self.assertIn("not add", steps)
                # the line it has is not asked for
                self.assertNotIn("@AGENTS.md", self.named(out))

    def test_nothing_is_named_when_it_has_both_imports(self):
        for data in (
            b"# proj\n\n@CONVENTIONS.md\n@AGENTS.md\n",
            b"# proj\r\n\r\n@AGENTS.md\r\n\r\n@CONVENTIONS.md\r\n",
            ("# proj\n\n%s\n\n@AGENTS.md\n\n@CONVENTIONS.md\n" % HEADING).encode("utf-8"),
        ):
            with self.subTest(data=data):
                out = self.kept(data)
                self.assertNotIn("@CONVENTIONS.md", self.named(out))

    def test_a_claude_md_without_the_import_still_gets_the_whole_block(self):
        # the exception is the import line, not the checklist's: this file gets both
        original = b"# proj\n\n@CONVENTIONS.md\n"
        with open(self.path("CLAUDE.md"), "wb") as fh:
            fh.write(original)
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        data = self.raw("CLAUDE.md")
        self.assertTrue(data.startswith(original), data)
        self.assertEqual(solid(data[len(original) :].decode("utf-8")), CLAUDE_LINES)
        self.assertEqual(reported(out).get("CLAUDE.md"), "appended", out)
        self.assertNotIn("@CONVENTIONS.md", self.named(out))

    def test_the_exception_is_claude_mds_alone(self):
        # a GEMINI.md without the heading gets its block whatever else it holds
        original = b"# proj\n\n@AGENTS.md\n"
        with open(self.path("GEMINI.md"), "wb") as fh:
            fh.write(original)
        code, out = run_cli(["init", "--author", "agy"])
        self.assertEqual(code, EXIT_OK, out)
        data = self.raw("GEMINI.md")
        self.assertTrue(data.startswith(original), data)
        self.assertEqual(solid(data[len(original) :].decode("utf-8")), GEMINI_LINES)
        self.assertEqual(reported(out).get("GEMINI.md"), "appended", out)


class OldBlock(InitRepo):
    """AC-4: the block an earlier init wrote into CLAUDE.md."""

    def test_it_is_kept_reported_and_the_replacement_is_given(self):
        for text in ("# proj\n\n" + OLD_CLAUDE_BLOCK, OLD_CLAUDE_BLOCK.replace("\n", "\r\n")):
            with self.subTest(crlf="\r\n" in text):
                if self.exists("AGENTS.md"):
                    os.remove(self.path("AGENTS.md"))
                data = text.encode("utf-8")
                with open(self.path("CLAUDE.md"), "wb") as fh:
                    fh.write(data)
                code, out = run_cli(["init"])
                self.assertEqual(code, EXIT_OK, out)
                self.assertEqual(self.raw("CLAUDE.md"), data)
                self.assertIn("kept CLAUDE.md (old block)", out.splitlines())
                self.assertEqual(reported(out).get("AGENTS.md"), "wrote", out)
                steps = next_steps(out)
                self.assertIn("CLAUDE.md", steps)
                # the lines to replace the block with, in order
                given = [line.strip() for line in steps.splitlines()]
                places = [given.index(line) for line in CLAUDE_LINES]
                self.assertEqual(places, sorted(places), steps)

    def test_a_claude_md_with_the_heading_and_the_import_gets_no_note(self):
        for text in (
            "# proj\n\n%s\n\n@AGENTS.md\n\n@CONVENTIONS.md\n" % HEADING,
            "# proj\n\n%s\n\nOur own wording.\n\n@AGENTS.md\n" % HEADING,
        ):
            with self.subTest(text=text):
                if self.exists("AGENTS.md"):
                    os.remove(self.path("AGENTS.md"))
                self.write("CLAUDE.md", text)
                code, out = run_cli(["init"])
                self.assertEqual(code, EXIT_OK, out)
                self.assertEqual(self.raw("CLAUDE.md"), text.encode("utf-8"))
                self.assertIn("kept CLAUDE.md", out.splitlines())
                self.assertEqual(reported(out).get("AGENTS.md"), "wrote", out)
                self.assertNotIn("old block", out)
                self.assertNotIn("@AGENTS.md", next_steps(out))

    def test_the_note_is_gone_once_the_block_is_replaced(self):
        self.write("CLAUDE.md", "# proj\n\n" + OLD_CLAUDE_BLOCK)
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("kept CLAUDE.md (old block)", out.splitlines())
        # what the `next:` text asks for
        self.write("CLAUDE.md", "# proj\n\n" + "\n\n".join(CLAUDE_LINES) + "\n")
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("kept CLAUDE.md", out.splitlines())
        self.assertNotIn("old block", out)


class OneTable(InitRepo):
    """AC-5, white-box as the criterion asks: the table in revali/project_init.py."""

    def test_without_the_agy_row_init_works_for_claude_and_the_docs_tests_pass(self):
        with mock.patch.dict(project_init.AUTHOR_TOOLS):
            del project_init.AUTHOR_TOOLS["agy"]
            code, out = run_cli(["init"])
            self.assertEqual(code, EXIT_OK, out)
            self.assertEqual(solid(self.read("CLAUDE.md")), CLAUDE_LINES)
            self.assertEqual(reported(out).get("AGENTS.md"), "wrote", out)
            code, out = run_cli(["init", "--author", "agy"])
            self.assertEqual(code, EXIT_ERROR, out)
            errors = error_lines(out)
            self.assertEqual(len(errors), 1, out)
            self.assertIn("claude", errors[0])
            self.assertFalse(self.exists("GEMINI.md"))
            suite = unittest.defaultTestLoader.loadTestsFromName("tests.test_doc_links")
            stream = io.StringIO()
            result = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
            self.assertTrue(result.wasSuccessful(), stream.getvalue())

    def test_a_new_row_is_all_a_new_tool_needs(self):
        row = project_init.AUTHOR_TOOLS["agy"]
        other = type(row)(*["OTHER.md" if value == "GEMINI.md" else value for value in row])
        with mock.patch.dict(project_init.AUTHOR_TOOLS, {"other": other}):
            code, out = run_cli(["init", "--author", "other"])
            self.assertEqual(code, EXIT_OK, out)
            self.assertEqual(solid(self.read("OTHER.md")), GEMINI_LINES)
            self.assertEqual(reported(out).get("OTHER.md"), "wrote", out)
            self.assertFalse(self.exists("CLAUDE.md"))
            self.assertFalse(self.exists("GEMINI.md"))
            code, out = run_cli(["init", "--author", "vim"])
            self.assertEqual(code, EXIT_ERROR, out)
            self.assertIn("other", error_lines(out)[0])

    def test_a_new_row_is_named_in_the_next_steps(self):
        # AC-11 through AC-5's table: the tool set up with its entry file, and the known names
        row = project_init.AUTHOR_TOOLS["agy"]
        other = type(row)(*["OTHER.md" if value == "GEMINI.md" else value for value in row])
        with mock.patch.dict(project_init.AUTHOR_TOOLS, {"other": other}):
            code, out = run_cli(["init", "--author", "other"])
            self.assertEqual(code, EXIT_OK, out)
            steps = flat_steps(out)
            self.assertRegex(steps, r"\bother\b")
            self.assertIn("OTHER.md", steps)
            os.remove(self.path("OTHER.md"))
            # set up for another tool, `other` is still one of the names `--author` takes
            code, out = run_cli(["init"])
            self.assertEqual(code, EXIT_OK, out)
            self.assertRegex(flat_steps(out), r"\bother\b")


class ToolsInNextSteps(InitRepo):
    """AC-11: the tools set up, each with its entry file, and how to add another."""

    def steps(self, argv):
        code, out = run_cli(["init"] + argv)
        self.assertEqual(code, EXIT_OK, out)
        return flat_steps(out)

    def test_the_default_names_claude_its_entry_file_and_the_flag(self):
        steps = self.steps([])
        self.assertRegex(steps, r"\bclaude\b")
        self.assertIn("CLAUDE.md", steps)
        self.assertIn("--author", steps)
        # the known names: the other tool the flag takes
        self.assertRegex(steps, r"\bagy\b")

    def test_author_agy_names_agy_and_its_entry_file(self):
        steps = self.steps(["--author", "agy"])
        self.assertRegex(steps, r"\bagy\b")
        self.assertIn("GEMINI.md", steps)
        self.assertIn("--author", steps)
        self.assertRegex(steps, r"\bclaude\b")

    def test_both_authors_are_named_with_their_entry_files(self):
        steps = self.steps(["--author", "agy", "--author", "claude"])
        for word in ("claude", "agy"):
            self.assertRegex(steps, r"\b%s\b" % word)
        for rel in ("CLAUDE.md", "GEMINI.md"):
            self.assertIn(rel, steps)
        self.assertIn("--author", steps)

    def test_an_old_block_keeps_both_the_tools_and_the_replacement(self):
        self.write("CLAUDE.md", "# proj\n\n" + OLD_CLAUDE_BLOCK)
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("kept CLAUDE.md (old block)", out.splitlines())
        steps = flat_steps(out)
        self.assertRegex(steps, r"\bclaude\b")
        self.assertIn("--author", steps)
        self.assertRegex(steps, r"\bagy\b")
        self.assertIn("@AGENTS.md", [line.strip() for line in next_steps(out).splitlines()])

    def test_adding_a_tool_later_writes_only_its_entry_file(self):
        # what the hint tells the user to do: run init again with --author <tool>
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        before = {rel: self.raw(rel) for rel in ("AGENTS.md", "CLAUDE.md", "revali.toml")}
        code, out = run_cli(["init", "--author", "agy"])
        self.assertEqual(code, EXIT_OK, out)
        seen = reported(out)
        self.assertEqual(seen.get("GEMINI.md"), "wrote", out)
        self.assertEqual(solid(self.read("GEMINI.md")), GEMINI_LINES)
        self.assertEqual(seen.get("AGENTS.md"), "kept", out)
        for rel, data in before.items():
            self.assertEqual(self.raw(rel), data, rel)
        self.assertIn("GEMINI.md", flat_steps(out))


class OwnRepository(InitRepo):
    """AC-9: revali's own instruction files have the layout init writes."""

    def test_init_keeps_revalis_own_files_as_current(self):
        for rel in ("AGENTS.md", "CLAUDE.md"):
            self.write(rel, repo_text(rel))
        before = {rel: self.raw(rel) for rel in ("AGENTS.md", "CLAUDE.md")}
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        for rel, data in before.items():
            self.assertEqual(self.raw(rel), data, rel)
            self.assertIn("kept %s" % rel, out.splitlines())
        self.assertNotIn("old block", out)

    def test_claude_md_is_the_shell_and_agents_md_holds_the_flow(self):
        shell = [line for line in solid(repo_text("CLAUDE.md")) if not line.startswith("# ")]
        self.assertEqual(shell, CLAUDE_LINES)
        agents = repo_text("AGENTS.md")
        self.assertIn(HEADING, agents.splitlines())
        self.assertIn("CONVENTIONS.md", agents)
        self.assertIn("change.md", agents)
        self.assertIn("skill/SKILL.md", agents)


class Skill(unittest.TestCase):
    """AC-6: the skill is the same file for every author tool."""

    def setUp(self):
        self.text = repo_text("skill", "SKILL.md")

    def test_it_names_no_author_tool(self):
        self.assertEqual(TOOL_WORDS.findall(self.text), [])

    def test_the_front_matter_keeps_name_and_description(self):
        self.assertTrue(self.text.startswith("---\n"), self.text[:40])
        front = self.text.split("---\n")[1].splitlines()
        self.assertIn("name: revali", front)
        description = [line for line in front if line.startswith("description:")]
        self.assertEqual(len(description), 1, front)
        # the trigger: the command, or the same request in other words
        self.assertIn("/revali", description[0])
        self.assertIn("other words", description[0])


if __name__ == "__main__":
    unittest.main()
