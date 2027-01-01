"""feature/codex-developer AC-3, AC-4: what the documents say of Codex as the Developer."""

import re
import unittest

from tests.test_install_docs import flat, h2, raw


class Workflow(unittest.TestCase):
    """AC-3; the text moved to docs/author-tools.md with docs/getting-started"""

    def setUp(self):
        self.raw = h2(raw("docs", "author-tools.md"), "Codex as the author")
        self.section = flat(self.raw)

    def test_the_skill_link(self):
        blocks = dict(re.findall(r"([^\n]*)\n\n```\n(.*?)```", self.raw, re.S))
        self.assertEqual(
            blocks["through such a junction in a repository's `.agents/skills`):"].splitlines(),
            [
                'New-Item -ItemType Directory -Force "$HOME\\.agents\\skills"',
                'New-Item -ItemType Junction -Path "$HOME\\.agents\\skills\\revali" '
                '-Target "<revali dir>\\skill"',
            ],
        )
        self.assertEqual(
            blocks["For Codex, on Linux or macOS (not yet tried on either):"].splitlines(),
            ["mkdir -p ~/.agents/skills", 'ln -s "<revali dir>/skill" ~/.agents/skills/revali'],
        )
        self.assertIn("For Codex, in PowerShell (not yet tried in the home directory", self.section)
        self.assertIn("`$revali` starts it, as a request in words does", self.section)

    def test_what_needs_the_users_approval_and_why(self):
        self.assertIn("not to its `.git` directory, and has no network", self.section)
        self.assertIn(
            "The skill's `git` commands that write (a new branch, a commit) need the first, and "
            "`revali preflight`, `run` and `merge` need both",
            self.section,
        )
        self.assertIn("run them outside the sandbox, for which it asks you", self.section)

    def test_the_foreground_run(self):
        self.assertIn(
            'Where Codex does end the detached run (`wait` says it "ended before it recorded '
            'anything"), use `revali run --foreground`.',
            self.section,
        )

    def test_what_was_not_tried(self):
        self.assertIn("Not tried: Linux and macOS, other models", self.section)
        self.assertIn("Codex asked for approval five times, for four things", self.section)

    def test_the_checklist_is_not_loaded_by_itself(self):
        workflow = flat(h2(raw("docs", "workflow", "change.md"), "What the author session reads"))
        self.assertIn("it does not load the checklist by itself", workflow)

    def test_setup_names_the_tool(self):
        setup = flat(h2(raw("docs", "getting-started.md"), "Project setup"))
        self.assertIn("or `codex` (none, since `AGENTS.md`", setup)
        effects = flat(raw("docs", "side-effects", "setup-release.md"))
        self.assertIn("none with `--author codex`", effects)


if __name__ == "__main__":
    unittest.main()
