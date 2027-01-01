"""docs/install-release (M3.24): docs/getting-started.md (docs/workflow.md before the page was
split) says how to install revali at a release tag
and move it (AC-1, AC-2), what the build looks like at a tag (AC-3); docs/releasing.md
step 5 moves the checkout other projects run from (AC-4); README points at it (AC-5).
Documents are read with their whitespace folded, so a rewrap does not matter but dropping
a statement does."""

import os
import re
import unittest

from tests.helpers import ROOT


def raw(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", newline="") as fh:
        return fh.read()


def flat(text):
    return " ".join(text.split())


def h2(text, title):
    m = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % re.escape(title), text, re.M | re.S)
    return m.group(1) if m else None


class Installing(unittest.TestCase):
    """AC-1, AC-2"""

    def setUp(self):
        self.text = raw("docs", "getting-started.md")
        section = h2(self.text, "Installing revali")
        self.assertIsNotNone(section, "no '## Installing revali' section")
        self.section = flat(section)
        self.raw_agy = h2(raw("docs", "author-tools.md"), "agy as the author")
        self.agy = flat(self.raw_agy)

    def test_it_comes_before_project_setup(self):
        self.assertLess(
            self.text.index("\n## Installing revali\n"), self.text.index("\n## Project setup\n")
        )
        # follow-up of round 1: the introduction of the workflow page points at it
        workflow = raw("docs", "workflow.md")
        intro = flat(workflow[: workflow.index("\n## Why separate sessions\n")])
        self.assertIn("To install revali first, see Installing revali below.", intro)

    def test_a_release_tag_not_main_and_why(self):
        self.assertIn("Clone the repository and check out the newest release tag", self.section)
        self.assertIn("git clone https://github.com/ianmhuang/revali <revali dir>", self.section)
        self.assertIn(
            # round 1 follow-up, AC-1 reworded by the user
            "not main: main changes with every merged PR, and `PROMPT_VERSION` with some of them",
            self.section,
        )
        self.assertIn("git -C <revali dir> checkout v<version>", self.section)
        self.assertIn("a detached HEAD at the tag", self.section)

    def blocks(self):
        """The fenced blocks of the sections, each with the sentence before it."""
        raw_sections = h2(self.text, "Installing revali") + self.raw_agy
        return re.findall(r"([^\n]*)\n\n```\n(.*?)```", raw_sections, re.S)

    def test_the_skill_link_on_each_platform(self):
        self.assertIn("as `~/.claude/skills/revali`", self.section)
        self.assertIn("a junction on Windows, a symbolic link elsewhere", self.section)
        by_shell = {before: body.splitlines() for before, body in self.blocks()}
        self.assertEqual(
            by_shell["In PowerShell:"],
            [
                'New-Item -ItemType Directory -Force "$HOME\\.claude\\skills"',
                'New-Item -ItemType Junction -Path "$HOME\\.claude\\skills\\revali" '
                '-Target "<revali dir>\\skill"',
            ],
        )
        # PR round 1 F1: cmd has no `#` comment, so a label on the line breaks mklink
        self.assertEqual(
            by_shell["In cmd:"],
            [
                'if not exist "%USERPROFILE%\\.claude\\skills" mkdir '
                '"%USERPROFILE%\\.claude\\skills"',
                'mklink /J "%USERPROFILE%\\.claude\\skills\\revali" "<revali dir>\\skill"',
            ],
        )
        self.assertEqual(
            by_shell["On Linux or macOS:"],
            ["mkdir -p ~/.claude/skills", 'ln -s "<revali dir>/skill" ~/.claude/skills/revali'],
        )

    def test_an_absolute_revali_dir_for_the_link(self):  # round 2 follow-up
        self.assertIn("Write `<revali dir>` as an absolute path here", self.section)

    def test_prose_is_wrapped(self):  # round 2 follow-up
        sections = h2(self.text, "Installing revali") + self.raw_agy
        prose = re.sub(r"```\n.*?```", "", sections, flags=re.S)
        long_lines = [line for line in prose.splitlines() if len(line) > 92]
        self.assertEqual(long_lines, [])

    def test_no_shell_label_inside_a_block(self):  # PR round 1 F1
        for _, body in self.blocks():
            self.assertNotIn("#", body)

    def test_the_parent_exists_and_the_link_does_not(self):  # PR round 1 F2
        self.assertIn(
            "creates `~/.claude/skills` if it is not there yet; `~/.claude/skills/revali` "
            "itself must not exist yet",
            self.section,
        )

    def test_agents_md_names_the_checkout(self):
        # M3.55.2: the placeholder moved from CLAUDE.md to AGENTS.md with the workflow block
        self.assertIn(
            "The project's `AGENTS.md` names that checkout as `<revali dir>`", self.section
        )

    def test_agy_skill_link(self):
        # M3.55.2 (round 1 F1): one labelled block per shell, as for Claude Code
        by_shell = {before: body.splitlines() for before, body in self.blocks()}
        self.assertEqual(
            # r1 F2: one lead-in, which says macOS is not tried
            by_shell["For agy, on Linux (macOS the same way, not yet tried on a Mac):"],
            [
                "mkdir -p ~/.gemini/config/skills",
                'ln -s "<revali dir>/skill" ~/.gemini/config/skills/revali',
            ],
        )
        self.assertIn("macOS the same way, not yet tried on a Mac", self.agy)
        self.assertIn("read_file(<revali dir>)", self.agy)

    def test_agy_on_windows_is_an_entry_in_skills_json(self):
        # feature/agy-ladder-docs AC-4: agy's skill scan does not follow a junction on Windows
        # (M3.28.4b), so no junction or mklink line for agy is left in the section
        by_shell = {before: body.splitlines() for before, body in self.blocks()}
        self.assertNotIn("For agy, in PowerShell:", by_shell)
        self.assertNotIn("For agy, in cmd:", by_shell)
        for _, body in self.blocks():
            if ".gemini" in body:
                self.assertNotIn("Junction", body)
                self.assertNotIn("mklink", body)
        self.assertEqual(
            by_shell[
                "For agy on Windows, a `~/.gemini/config/skills.json` that does not exist yet:"
            ],
            ['{"entries": [{"path": "<revali dir>"}]}'],
        )
        self.assertIn("On Windows agy's skill scan does not follow a junction", self.agy)
        # an existing file is added to, never replaced
        self.assertIn(
            'add `{"path": "<revali dir>"}` as one more item of its `entries` list and leave '
            "the rest of the file as it is; do not replace the file",
            self.agy,
        )
        self.assertIn("JSON writes each backslash in `<revali dir>` twice", self.agy)

    def test_agy_on_windows_runs_in_the_foreground(self):
        # fix/detached-run-killed AC-5 (moved here in round 1, F4): agy on Windows ends the
        # detached run when the command returns, so the section says to use --foreground
        self.assertIn("On Windows agy ends every process a command started", self.agy)
        self.assertIn("run `revali run --foreground` as a background command", self.agy)
        # docs/release-rules-agy-notes AC-4: tried since, once, and the run survived there
        self.assertNotIn("Not yet tried on Linux", self.agy)
        self.assertIn(
            "This was seen on Windows only: in the one run made on Linux (a headless agy "
            "session, 2026-12-15) the detached run outlived its command",
            self.agy,
        )

    def test_agy_sandbox_and_grants(self):
        # docs/release-rules-agy-notes AC-5
        self.assertIn("agy ran each command in its own sandbox first", self.agy)
        self.assertIn(
            "A command that needed a path outside the workspace (revali's own checkout) or the "
            "network failed there, and agy ran it again outside the sandbox",
            self.agy,
        )
        self.assertIn(
            "Allowing the commands that start with `... revali.py run` did not cover "
            "`... revali.py run --foreground`: expect agy to ask once for each form of a command",
            self.agy,
        )

    def test_python3(self):
        # docs/release-rules-agy-notes AC-3
        sentence = "On a system where Python 3 is only `python3`, type `python3` instead."
        self.assertIn(sentence, self.section)
        skill = flat(raw("skill", "SKILL.md"))
        self.assertIn(sentence, skill)
        self.assertLess(skill.index(sentence), skill.index("python <revali dir>/revali.py"))
        requirements = flat(h2(raw("README.md"), "Requirements"))
        self.assertIn(
            "where Python 3 is only `python3`, type `python3` for `python` in the commands below",
            requirements,
        )

    def test_updating(self):
        self.assertIn("git -C <revali dir> fetch --tags", self.section)
        self.assertIn("git -C <revali dir> checkout v<newer version>", self.section)

    def test_development_and_runs_in_progress(self):  # AC-2
        self.assertIn(
            "A checkout used to develop revali is not the one other projects run from",
            self.section,
        )
        self.assertIn(
            "A run in progress still reads files from its checkout after it starts (prompts, "
            "schemas, templates), so move a checkout only while no run from it is in progress",
            self.section,
        )


class BuildAtATag(unittest.TestCase):
    """AC-3"""

    def test_the_tag_alone(self):
        running = flat(h2(raw("docs", "workflow", "running.md"), "Which run a line is about"))
        # a pattern, not the literal example: a literal version here would pin VERSION
        self.assertRegex(
            running,
            r"a checkout at a release tag shows the tag alone, e\.g\. `(\d+\.\d+\.\d+) \(v\1\)`",
        )


class Releasing(unittest.TestCase):
    """AC-4"""

    def test_step_5_moves_the_checkout_last(self):
        text = raw("docs", "releasing", "release.md")
        steps = re.split(r"^\d+\. ", h2(text, "The steps"), flags=re.M)
        step5 = flat(steps[5])
        self.assertIn(
            # PR round 1 F4: the noun before "that checkout", not "it" before its noun
            "Last, once the release is published, move the checkout other projects run from "
            "to the new tag while no run from that checkout is in progress",
            step5,
        )
        self.assertGreater(step5.index("Last, once"), step5.index("gh release create"))
        self.assertIn("[docs/getting-started.md](../getting-started.md#updating)", step5)


class Readme(unittest.TestCase):
    """AC-5"""

    def test_documentation_entry_and_length(self):
        text = raw("README.md")
        entry = [
            line for line in text.split("\n") if line.startswith("- [docs/getting-started.md]")
        ]
        self.assertEqual(len(entry), 1)
        self.assertIn("installing revali at a release tag", entry[0])
        self.assertLessEqual(len(text.rstrip("\n").split("\n")), 200)

    def test_usage_names_the_checkout_as_revali_dir(self):  # follow-up of round 1
        text = raw("README.md")
        self.assertNotIn("<path-to>", text)
        self.assertIn("python <revali dir>/revali.py init", text)
        commands = raw("docs", "commands.md")
        self.assertNotIn("<path-to>", commands)
        self.assertIn("python <revali dir>/revali.py run ", commands)


if __name__ == "__main__":
    unittest.main()
