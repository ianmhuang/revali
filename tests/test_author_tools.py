"""Author tools: AGENTS.md for every tool, one thin entry file per tool (M3.55.2).

AC-2 `--author`, AC-3 AGENTS.md and entry files appended or kept, AC-4 the block of an
earlier init, AC-5 one table, AC-6 no author tool named in the shared text.
"""

import os
import re
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK, project_init
from tests.helpers import ROOT, run_cli
from tests.test_init import HEADING, InitCase, snippet_block

# The block `revali init` wrote into CLAUDE.md up to 0.9.0 (templates/CLAUDE-snippet.md then)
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


class AuthorFlag(InitCase):
    """AC-1, AC-2."""

    def test_the_default_is_claude(self):
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        claude = self.read("CLAUDE.md")
        self.assertEqual(
            [ln for ln in claude.splitlines() if ln.strip()],
            [HEADING, "@AGENTS.md", "@CONVENTIONS.md"],
        )
        agents = self.read("AGENTS.md")
        self.assertTrue(agents.startswith(HEADING), agents)
        self.assertIn("Before any change in this repository, read `CONVENTIONS.md`", agents)
        self.assertFalse(self.exists("GEMINI.md"))

    def test_agy_alone(self):
        code, out = run_cli(["init", "--author", "agy"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.read("GEMINI.md"), snippet_block("GEMINI-snippet.md"))
        self.assertEqual(
            [ln for ln in self.read("GEMINI.md").splitlines() if ln.strip()],
            [HEADING, "@[checklist](CONVENTIONS.md)"],
        )
        self.assertEqual(self.read("AGENTS.md"), snippet_block("AGENTS-snippet.md"))
        self.assertFalse(self.exists("CLAUDE.md"))
        self.assertIn("wrote GEMINI.md", out.splitlines())
        self.assertNotIn("CLAUDE.md", out)

    def test_both_tools_and_a_repeated_name(self):
        code, out = run_cli(["init", "--author", "agy", "--author", "claude", "--author", "agy"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(self.exists("CLAUDE.md"))
        self.assertTrue(self.exists("GEMINI.md"))
        files = [ln.split()[1] for ln in out.splitlines() if ln.startswith("wrote ")]
        # each once, in the table's order
        self.assertEqual(files.count("GEMINI.md"), 1, out)
        self.assertLess(files.index("AGENTS.md"), files.index("CLAUDE.md"))
        self.assertLess(files.index("CLAUDE.md"), files.index("GEMINI.md"))

    def test_an_unknown_tool_writes_nothing(self):
        code, out = run_cli(["init", "--author", "claude", "--author", "vim"])
        self.assertEqual(code, EXIT_ERROR, out)
        errors = [ln for ln in out.splitlines() if ln.startswith("ERROR")]
        self.assertEqual(len(errors), 1, out)
        self.assertIn("vim", errors[0])
        for name in project_init.AUTHOR_TOOLS:
            self.assertIn(name, errors[0])
        for rel in ("revali.toml", "CONVENTIONS.md", ".github", "AGENTS.md", "CLAUDE.md"):
            self.assertFalse(self.exists(rel), rel)
        self.assertFalse(self.exists(".gitignore"))
        self.assertNotIn("next:", out)


class NoEntryFile(InitCase):
    """feature/codex-developer AC-1, AC-2: a tool that reads AGENTS.md itself."""

    FILES = [".github/release.yml", ".gitignore", "AGENTS.md", "CONVENTIONS.md", "revali.toml"]

    def wrote(self, out):
        return sorted(ln.split()[1] for ln in out.splitlines() if ln.startswith("wrote "))

    def test_codex_alone_gets_no_entry_file(self):
        code, out = run_cli(["init", "--author", "codex"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.wrote(out), self.FILES)
        self.assertEqual(self.read("AGENTS.md"), snippet_block("AGENTS-snippet.md"))
        for rel in ("CLAUDE.md", "GEMINI.md", "CODEX.md", ".codex", ".agents"):
            self.assertFalse(self.exists(rel), rel)
        steps = " ".join(out[out.index("next:") :].split())
        self.assertIn("author tools set up: codex (AGENTS.md);", steps)

    def test_codex_beside_claude(self):
        code, out = run_cli(["init", "--author", "codex", "--author", "claude"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.wrote(out), sorted(self.FILES + ["CLAUDE.md"]))
        self.assertEqual(self.read("CLAUDE.md"), snippet_block())
        steps = " ".join(out[out.index("next:") :].split())
        self.assertIn("author tools set up: claude (CLAUDE.md), codex (AGENTS.md);", steps)

    def test_an_existing_agents_md_is_kept_or_appended_as_for_every_tool(self):
        self.write("AGENTS.md", "# proj\n")
        _, out = run_cli(["init", "--author", "codex"])
        self.assertIn("appended AGENTS.md", out.splitlines())
        before = self.read("AGENTS.md")
        _, out = run_cli(["init", "--author", "codex"])
        self.assertIn("kept AGENTS.md", out.splitlines())
        self.assertEqual(self.read("AGENTS.md"), before)

    def test_without_the_codex_row_the_other_tools_work(self):
        rows = {n: t for n, t in project_init.AUTHOR_TOOLS.items() if n != "codex"}
        with mock.patch.object(project_init, "AUTHOR_TOOLS", rows):
            code, out = run_cli(["init", "--author", "codex"])
            self.assertEqual(code, EXIT_ERROR, out)
            self.assertIn("unknown author tool codex", out)
            code, out = run_cli(["init", "--author", "claude", "--author", "agy"])
            self.assertEqual(code, EXIT_OK, out)
            self.assertTrue(self.exists("CLAUDE.md"))
            self.assertTrue(self.exists("GEMINI.md"))
            self.assertNotIn("codex", out)


class ExistingAgentsAndEntryFiles(InitCase):
    """AC-3."""

    def test_agents_md_without_the_heading_gets_the_block(self):
        self.write("AGENTS.md", "# proj\n\nUse tabs.")  # no final newline
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(
            self.read("AGENTS.md"), "# proj\n\nUse tabs.\n\n" + snippet_block("AGENTS-snippet.md")
        )
        self.assertIn("appended AGENTS.md", out.splitlines())

    def test_a_crlf_agents_md_gets_a_crlf_block(self):
        with open(os.path.join(self.repo, "AGENTS.md"), "wb") as fh:
            fh.write(b"# proj\r\n")
        run_cli(["init"])
        with open(os.path.join(self.repo, "AGENTS.md"), "rb") as fh:
            data = fh.read()
        expected = "# proj\r\n\r\n" + snippet_block("AGENTS-snippet.md").replace("\n", "\r\n")
        self.assertEqual(data, expected.encode("utf-8"))

    def test_agents_md_with_the_heading_is_kept_byte_for_byte(self):
        data = ("# proj\r\n\r\n%s\r\n\r\nOur own wording.\r\n" % HEADING).encode("utf-8")
        with open(os.path.join(self.repo, "AGENTS.md"), "wb") as fh:
            fh.write(data)
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        with open(os.path.join(self.repo, "AGENTS.md"), "rb") as fh:
            self.assertEqual(fh.read(), data)
        self.assertIn("kept AGENTS.md", out.splitlines())

    def test_gemini_md_appended_or_kept(self):
        self.write("GEMINI.md", "# proj\n")
        run_cli(["init", "--author", "agy"])
        self.assertEqual(self.read("GEMINI.md"), "# proj\n\n" + snippet_block("GEMINI-snippet.md"))
        before = self.read("GEMINI.md")
        _, out = run_cli(["init", "--author", "agy"])
        self.assertEqual(self.read("GEMINI.md"), before)
        self.assertIn("kept GEMINI.md", out.splitlines())


class OldBlock(InitCase):
    """AC-4."""

    def test_the_block_of_an_earlier_init_is_kept_and_named(self):
        for text in ("# proj\n\n" + OLD_CLAUDE_BLOCK, OLD_CLAUDE_BLOCK.replace("\n", "\r\n")):
            with self.subTest(crlf="\r\n" in text):
                with open(os.path.join(self.repo, "CLAUDE.md"), "wb") as fh:
                    fh.write(text.encode("utf-8"))
                code, out = run_cli(["init"])
                self.assertEqual(code, EXIT_OK, out)
                with open(os.path.join(self.repo, "CLAUDE.md"), "rb") as fh:
                    self.assertEqual(fh.read(), text.encode("utf-8"))
                self.assertIn("kept CLAUDE.md (old block)", out.splitlines())
                steps = out[out.index("next:") :]
                self.assertIn("CLAUDE.md has revali's heading but not the line `@AGENTS.md`", steps)
                # the replacement, line for line, indented under the note
                for line in snippet_block().splitlines():
                    if line.strip():
                        self.assertIn("      " + line, steps.splitlines())

    def test_only_the_chosen_tools_are_looked_at(self):
        self.write("CLAUDE.md", OLD_CLAUDE_BLOCK)
        code, out = run_cli(["init", "--author", "agy"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.read("CLAUDE.md"), OLD_CLAUDE_BLOCK)
        self.assertNotIn("CLAUDE.md", out)

    def test_a_current_block_gets_no_note(self):
        self.write("CLAUDE.md", "# proj\n\n" + snippet_block())
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("kept CLAUDE.md", out.splitlines())
        self.assertNotIn("has revali's heading but not the line", out)


class FollowUps(InitCase):
    """Round 1 F5 and follow-ups: the import alone counts, templates are read once."""

    def test_a_claude_md_that_imports_agents_md_without_the_heading_is_kept(self):
        text = "# proj\n\nOur rules.\n\n@AGENTS.md\n"
        self.write("CLAUDE.md", text)
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.read("CLAUDE.md"), text)  # not a second @AGENTS.md
        self.assertIn("kept CLAUDE.md", out.splitlines())
        self.assertNotIn("old block", out)

    def test_the_next_text_names_the_lines_a_kept_import_lacks(self):
        # round 2 F9, AC-3 as amended: the file stays as it is, the note names the line
        text = "# proj\n\nOur rules.\n\n@AGENTS.md\n"
        self.write("CLAUDE.md", text)
        code, out = run_cli(["init"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.read("CLAUDE.md"), text)
        steps = out[out.index("next:") :]
        self.assertIn("CLAUDE.md already reads AGENTS.md, so init kept it as it is", steps)
        self.assertIn("      @CONVENTIONS.md", steps.splitlines())
        self.assertNotIn("      @AGENTS.md", steps.splitlines())

    def test_no_note_when_the_kept_file_has_every_line(self):
        for text in (
            "# proj\n\n@CONVENTIONS.md\n@AGENTS.md\n",
            "# proj\n\n%s\n\n@AGENTS.md\n\n@CONVENTIONS.md\n" % HEADING,
        ):
            with self.subTest(text=text):
                self.write("CLAUDE.md", text)
                code, out = run_cli(["init"])
                self.assertEqual(code, EXIT_OK, out)
                self.assertEqual(self.read("CLAUDE.md"), text)
                self.assertNotIn("so init kept it as it is", out)

    def test_no_note_for_an_appended_or_written_file(self):
        self.write("CLAUDE.md", "# proj\n")
        _, out = run_cli(["init"])
        self.assertIn("appended CLAUDE.md", out.splitlines())
        self.assertNotIn("so init kept it as it is", out)

    def test_own_wording_under_the_heading_gets_a_true_note(self):
        self.write("CLAUDE.md", "# proj\n\n%s\n\nOur own wording.\n" % HEADING)
        _, out = run_cli(["init"])
        steps = out[out.index("next:") :]
        self.assertIn("(the block of an earlier init, or\n    your own wording)", steps)

    def test_templates_are_read_once(self):
        self.write("CLAUDE.md", OLD_CLAUDE_BLOCK)
        real = project_init._read_template
        with mock.patch.object(project_init, "_read_template", side_effect=real) as read:
            code, out = run_cli(["init", "--author", "claude", "--author", "agy"])
        self.assertEqual(code, EXIT_OK, out)
        names = [c.args[0] for c in read.call_args_list]
        self.assertEqual(sorted(names), sorted(set(names)), names)  # none read twice
        self.assertIn("kept CLAUDE.md (old block)", out.splitlines())


class ToolsInNextSteps(InitCase):
    """AC-11."""

    def steps(self, argv):
        code, out = run_cli(argv)
        self.assertEqual(code, EXIT_OK, out)
        return " ".join(out[out.index("next:") :].split())

    def test_the_default(self):
        steps = self.steps(["init"])
        self.assertIn("author tools set up: claude (CLAUDE.md);", steps)
        known = ", ".join(project_init.AUTHOR_TOOLS)
        self.assertIn("run init again with --author <tool> (known: %s)" % known, steps)

    def test_chosen_tools(self):
        self.assertIn(
            "author tools set up: agy (GEMINI.md);", self.steps(["init", "--author", "agy"])
        )
        both = self.steps(["init", "--author", "agy", "--author", "claude"])
        self.assertIn("author tools set up: claude (CLAUDE.md), agy (GEMINI.md);", both)


class OneTable(InitCase):
    """AC-5."""

    def test_without_the_agy_row(self):
        claude_only = {"claude": project_init.AUTHOR_TOOLS["claude"]}
        with mock.patch.object(project_init, "AUTHOR_TOOLS", claude_only):
            code, out = run_cli(["init"])
            self.assertEqual(code, EXIT_OK, out)
            self.assertTrue(self.exists("CLAUDE.md"))
            code, out = run_cli(["init", "--author", "agy"])
            self.assertEqual(code, EXIT_ERROR, out)
            self.assertIn("known: claude", out)

    def test_every_row_has_its_template(self):
        for name, tool in project_init.AUTHOR_TOOLS.items():
            with self.subTest(tool=name):
                if tool.entry is None:  # it reads AGENTS.md itself: nothing to write
                    self.assertEqual((tool.template, tool.current), (None, None))
                    continue
                self.assertTrue(snippet_block(tool.template).startswith(HEADING))
                if tool.current:
                    self.assertIn(tool.current, snippet_block(tool.template).splitlines())

    def test_no_other_module_names_an_entry_file(self):
        entries = [t.entry for t in project_init.AUTHOR_TOOLS.values() if t.entry]
        names = ["AGENTS.md", "-snippet.md"] + entries
        package = os.path.join(ROOT, "revali")
        for dirpath, _, files in os.walk(package):
            for fname in files:
                path = os.path.join(dirpath, fname)
                if not fname.endswith(".py") or path == project_init.__file__:
                    continue
                with open(path, "r", encoding="utf-8") as fh:
                    text = fh.read()
                for name in names:
                    if name == "GEMINI.md" and fname == "agy.py":
                        # the engine's isolated home: the user's own ~/.gemini/GEMINI.md, not
                        # a project's entry file
                        text = text.replace('(".gemini", "GEMINI.md")', "")
                        text = text.replace("the user's GEMINI.md", "")
                    if name == "AGENTS.md" and fname == "codex.py":
                        # what must not be in revali's own Codex home, not a project's file
                        text = text.replace('("AGENTS.override.md", "AGENTS.md")', "")
                    with self.subTest(file=path, name=name):
                        self.assertNotIn(name, text)


class NeutralText(unittest.TestCase):
    """AC-6."""

    TOOL_WORDS = re.compile(
        r"Claude Code|Bash tool|plan mode|\bClaude\b|\bagy\b|Gemini|Codex", re.I
    )

    def test_shared_text_names_no_author_tool(self):
        texts = {
            "AGENTS-snippet.md": snippet_block("AGENTS-snippet.md"),
            "SKILL.md": template_path_text("skill", "SKILL.md"),
        }
        for name, text in texts.items():
            with self.subTest(file=name):
                self.assertEqual(self.TOOL_WORDS.findall(text), [], name)

    def test_skill_front_matter(self):
        text = template_path_text("skill", "SKILL.md")
        self.assertTrue(text.startswith("---\n"))
        front = text.split("---\n")[1]
        self.assertIn("name: revali\n", front)
        description = [ln for ln in front.splitlines() if ln.startswith("description:")]
        self.assertEqual(len(description), 1, front)
        self.assertIn("/revali", description[0])
        self.assertIn("in other words", description[0])

    def test_low_findings_without_a_hint(self):
        # feature/codex-developer AC-9: a session told to fix what the review finds reported
        # the branch ready with two low findings open
        text = template_path_text("skill", "SKILL.md")
        start = text.index('- `0`: report "ready to merge"')
        ready = " ".join(text[start : text.index("\nDo not edit files under", start)].split())
        self.assertIn(
            "With low findings and no `hint:` line, name each one to the user; when the user has "
            "authorized fixing what the review finds, fix them in the same PR and run again "
            "before you report the branch ready.",
            ready,
        )

    def test_agents_block_names_the_trigger(self):
        flat = " ".join(snippet_block("AGENTS-snippet.md").split())
        self.assertIn("types `/revali`, or says so in other words", flat)
        self.assertIn("authorizes a named item up to the merge", flat)

    def test_agents_block_is_short_and_keeps_the_three_rules(self):
        # M3.69.2: the flow itself is only in skill/SKILL.md
        block = snippet_block("AGENTS-snippet.md")
        self.assertLessEqual(len(block.strip().splitlines()), 15)
        flat = " ".join(block.split())
        self.assertIn("read `CONVENTIONS.md`", flat)
        self.assertIn("`<revali dir>/skill/SKILL.md`", flat)
        self.assertIn("from `<revali dir>/templates/change.md` before any code", flat)
        self.assertIn("Write no code until the user has approved the acceptance criteria", flat)
        self.assertIn("Never run revali on your own", flat)
        self.assertIn("never merge", flat)

    def test_this_repository_uses_the_same_block(self):
        text = template_path_text("AGENTS.md")
        own = text[text.index("## Changes go through revali") : text.index("### Self-check")]
        own = re.sub(r"\[([^\]]+)\]\(\1\)", r"`\1`", own)
        block = snippet_block("AGENTS-snippet.md").replace("<revali dir>/", "")
        self.assertEqual(own.split(), block.split())


class OneAuthorization(unittest.TestCase):
    """M3.69.2: the authorization up to the merge is written once, in the skill."""

    def setUp(self):
        self.text = template_path_text("skill", "SKILL.md")
        start = self.text.index("\n## One authorization up to the merge\n")
        self.section = self.text[start : self.text.index("\n## Ending the day", start)]
        self.flat = " ".join(self.section.split())

    def test_nine_stops_and_four_merge_conditions(self):
        self.assertEqual(
            re.findall(r"^(\d+)\. ", self.section, re.M), [str(n) for n in range(1, 10)]
        )
        merge = self.section[self.section.index("Merge without asking only") :]
        merge = merge[: merge.index("\nFix low findings")]
        self.assertEqual(len(re.findall(r"^- ", merge, re.M)), 4)

    def test_how_it_is_given_and_what_it_leaves_out(self):
        self.assertIn("in words that name the item and the actions", self.flat)
        self.assertIn("authorizes nothing more", self.flat)
        self.assertIn("It does not cover tags or releases", self.flat)

    def test_a_question_comes_with_a_recommendation(self):
        self.assertIn("Every question to the user", self.flat)
        self.assertIn("comes with what you recommend and why", self.flat)

    def test_the_rules_it_overrides_name_the_exception(self):
        flat = " ".join(self.text.split())
        self.assertIn("The user can also authorize a named item in advance", flat)
        self.assertIn("Do not merge, unless the user has authorized this item", flat)
        description = [ln for ln in self.text.splitlines() if ln.startswith("description:")][0]
        self.assertIn("has authorized a named item up to the merge", description)

    def test_the_real_exception_stands_next_to_the_rule(self):
        flat = " ".join(self.text.split())
        self.assertIn("one test can check, except one marked `(real)`", flat)


class SessionsKnowTheirRole(unittest.TestCase):
    """AC-7, AC-10."""

    def test_doc_roots_default_has_agents_md(self):
        import tomllib

        with open(os.path.join(ROOT, "defaults.toml"), "rb") as fh:
            roots = tomllib.load(fh)["review"]["doc_roots"]
        self.assertIn("AGENTS.md", roots)
        self.assertIn("CLAUDE.md", roots)

    def test_prompts_say_the_instruction_files_are_the_authors(self):
        for name in ("review.md", "diagnose.md"):
            with self.subTest(prompt=name):
                flat = " ".join(template_path_text("prompts", name).split())
                self.assertIn(
                    "instruction files for its author sessions (such as `AGENTS.md`)", flat
                )
                self.assertIn("describe the author's workflow", flat)
                self.assertIn("act only in the role this prompt gives you", flat)
        flat = " ".join(template_path_text("prompts", "review.md").split())
        self.assertIn("apply the checklist in this prompt", flat)


def template_path_text(*parts):
    with open(os.path.join(ROOT, *parts), "r", encoding="utf-8", newline="") as fh:
        return fh.read().replace("\r\n", "\n")


if __name__ == "__main__":
    unittest.main()
