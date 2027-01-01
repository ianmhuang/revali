"""release/0.7.2: the 0.7.2 changelog section (AC-2 to AC-4, AC-7), the audit's lows (AC-5)
and the docs/sandbox.md sentence #126's reviewer suggested (AC-6). The version itself is
pinned in the tests docs/releasing.md names. Documents are read with their whitespace
folded, so a rewrap does not matter but dropping a corrected statement does. Headings are
looked up, never taken by position, so a newer section does not break these tests."""

import hashlib
import os
import re
import unittest

from revali import PROMPT_VERSION
from tests.helpers import ROOT

NEW = "## 0.7.2 - 2026-12-01"
PREVIOUS = "## 0.7.1 - 2026-11-24"
# every PR merged between v0.7.1 and this change (`git log --oneline v0.7.1..main`)
RELEASE_PRS = [125, 126]
# sha256 of CHANGELOG.md from the 0.7.1 heading to the end, as v0.7.1 has it. A deliberate
# edit of a released section updates this hash.
RELEASED_SHA256 = "369162ea65699001a69ca09cecc9a56c983157333f3bafd0492d160eea33c013"
# sha256 of the preamble, CHANGELOG.md up to its first section whichever release that is,
# as v0.7.1 has it
PREAMBLE_SHA256 = "5bd589852800d0c0b8380e264e8c2ff86e7ec7eacd1d239100447f28ab786b0d"


def raw(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", newline="") as fh:
        return fh.read()


def flat(*parts):
    return " ".join(raw(*parts).split())


def section_072():
    text = raw("CHANGELOG.md")
    return text.split("\n%s\n" % NEW, 1)[1].split("\n## ", 1)[0]


def part(name):
    """The lines of the 0.7.2 section from the line that starts with `name` to the next
    blank line, folded."""
    body = section_072()
    start = body.index("\n" + name)
    return " ".join(body[start:].split("\n\n", 1)[0].split())


class Changelog(unittest.TestCase):
    """AC-2 to AC-4, AC-7"""

    def test_the_new_section_is_directly_above_0_7_1(self):
        headings = [line for line in raw("CHANGELOG.md").split("\n") if line.startswith("## ")]
        self.assertEqual(headings.count(NEW), 1)
        self.assertEqual(headings[headings.index(NEW) + 1], PREVIOUS)

    def test_the_preamble_and_released_sections_are_unchanged(self):
        text = raw("CHANGELOG.md")
        released = text[text.index(PREVIOUS) :]
        self.assertEqual(hashlib.sha256(released.encode("utf-8")).hexdigest(), RELEASED_SHA256)
        preamble = text[: text.index("\n## ") + 1]
        self.assertEqual(hashlib.sha256(preamble.encode("utf-8")).hexdigest(), PREAMBLE_SHA256)

    def test_every_pr_of_the_release_and_no_other(self):
        named = {int(n) for n in re.findall(r"#(\d+)\b", section_072())}
        self.assertEqual(sorted(set(RELEASE_PRS) - named), [], "PRs left out")
        self.assertEqual(sorted(named - set(RELEASE_PRS)), [], "PRs not of this release")

    def test_opens_with_one_lead_sentence(self):
        lead = " ".join(section_072().strip().split("\n\n", 1)[0].split())
        self.assertEqual(len(re.findall(r"\.(\s|$)", lead)), 1, lead)
        for word in ("`local` runner", "in the order the step wrote it", "too large"):
            self.assertIn(word, lead)

    def test_upgrading(self):
        text = part("Upgrading from 0.7.1")
        for needle in (
            "PROMPT_VERSION goes from 20 to 21 (#126)",
            "`local` runner",
            "standard error goes into its standard output in the order written",
            '"(last $log_lines lines)"',
            "closes the 0.7.1 known issue",
            "#125",
            "`[review] max_diff_lines`",
            "`reviewer test`",
            "`[review] exclude`",
            "What is counted is unchanged",
            "`revali.toml` keys",
            "`defaults.toml` values",
            "exit codes",
            "`state.json`",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_the_prompt_version_upgrading_names_is_the_code_s(self):
        # "21" when 0.7.2 was released; a later bump (22, fix/manifest-rename-list) keeps the
        # released section's number true for its own release
        self.assertGreaterEqual(int(PROMPT_VERSION), 21)

    def test_the_heading_upgrading_quotes_is_still_there(self):
        self.assertIn(
            "## Output of the failed step (last $log_lines lines)", raw("prompts", "diagnose.md")
        )

    def test_known_issues(self):
        text = part("Known issues")
        # the 0.7.1 known issue is closed, not carried forward
        self.assertNotIn("standard output followed by standard error", text)
        # review round 1 F3: AC-7's pointer to the inexact released sentences
        for needle in ("0.7.0", "0.6.0", "the 0.7.1 section names"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        self.assertIn("released sections are not rewritten", text)

    def test_known_issue_is_the_manifest_list(self):
        text = part("Known issues")
        for needle in ('"Dependency manifests in the diff above"', "prompts/review.md", "renames"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        self.assertIn("Dependency manifests in the diff above", raw("prompts", "review.md"))


class AuditLows(unittest.TestCase):
    """AC-5"""

    def command_line(self, start):
        lines = [ln for ln in raw("docs", "commands.md").split("\n") if ln.startswith(start)]
        self.assertEqual(len(lines), 1, lines)
        return lines[0]

    def test_readme_reset(self):
        line = self.command_line("python <revali dir>/revali.py reset ")
        self.assertIn("keep its review files", line)
        self.assertIn("removes the reviewer's uncommitted test files", line)

    def test_readme_archive(self):
        line = self.command_line("python <revali dir>/revali.py archive ")
        self.assertIn("delete the merged local branch", line)

    def test_readme_verbose(self):
        line = self.command_line("python <revali dir>/revali.py --verbose ")
        self.assertIn("for a detached run, to logs/run.log", line)

    def test_conventions_margins(self):
        text = flat("CONVENTIONS.md")
        self.assertIn("the runner's session margins, the cancel margins of `procs.run`", text)
        self.assertNotIn("the runner's cancel margins", text)

    def test_side_effects_summary_comments(self):
        text = flat("docs", "side-effects", "comments-issues.md")
        for needle in (
            "the number of questions",
            "finding ids with severity, kind and location",
            "the previous findings' ids and status",
            "counts of scope notes",
            "the base rerun's result",
            "whether the base introduced it",
            "the number of failures examined",
            # review round 1 F1: the validation summary's other lines
            "the note that the existing suite was not rerun",
            "a skipped validation's reason",
            "(marked when timed out)",
            "or that the diagnosis is unavailable",
            "the issue line for a bug the base already had",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_cli_verbose_help(self):
        # review round 1 follow-up: the help text says what README's line says
        from revali.cli import build_parser

        shown = " ".join(build_parser().format_help().split())
        self.assertIn("for a detached run, to logs/run.log", shown)

    def test_files_wsl_retries(self):
        text = flat("docs", "files", "branch.md")
        self.assertIn("one line per retry of a wsl call", text)
        self.assertNotIn("one line per wsl call the run retried", text)

    def test_skill_waits_for_the_run(self):
        text = flat("skill", "SKILL.md")
        self.assertIn("either wait for the run to finish", text)
        self.assertNotIn("wait for the stage to finish", text)

    def test_the_skill_names_the_front_matter(self):
        # M3.69.2: the workflow is only in the skill, which the AGENTS.md blocks point to
        text = flat("skill", "SKILL.md")
        phase1 = text[text.index("## Phase 1") : text.index("## Phase 2")]
        for key in ("title", "kind", "author_model"):
            self.assertIn("- `%s`:" % key, phase1)
        for parts in (("templates", "AGENTS-snippet.md"), ("AGENTS.md",)):
            with self.subTest(file=parts):
                self.assertIn("skill/SKILL.md", flat(*parts))

    def test_template_rerun_on_base_comment(self):
        lines = raw("templates", "revali.toml").split("\n")
        (i,) = [n for n, ln in enumerate(lines) if ln.startswith("rerun_on_base = true")]
        comment = " ".join(" ".join(lines[i : i + 2]).replace("#", " ").split())
        self.assertIn(
            "when the reviewer's tests fail in validation, run the same files once more on the "
            "base tip",
            comment,
        )
        self.assertNotIn("failing tests", comment)


class SandboxOrder(unittest.TestCase):
    """AC-6"""

    def test_buffering_note(self):
        text = flat("docs", "sandbox.md")
        self.assertIn("The order is that of the writes reaching the pipe", text)
        self.assertIn("shows that stream's lines when its buffer is written", text)


class ReleaseLabel(unittest.TestCase):
    """review round 1 F2: a release change keeps `skip-changelog` with the audit's fixes"""

    def test_releasing_says_so(self):
        self.assertIn(
            "carries `release: skip-changelog` in its change.md, also when it fixes the "
            "audit's findings in the documents",
            flat("docs", "releasing", "release.md"),
        )


if __name__ == "__main__":
    unittest.main()
