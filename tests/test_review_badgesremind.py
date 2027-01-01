"""Acceptance tests for the badge reminders (feature/badges-command): preflight with
`[badges] check`, `revali init` and the first `revali release`."""

import os
import unittest

from revali import EXIT_OK
from tests.helpers import RepoCase, git, run_cli

PYTHON = "badge/python-3.12"
RELEASE_IMAGE = "https://img.shields.io/github/v/release/me/sample"
README = "# sample\n\nSee [the guide](docs/guide.md).\n"


class Reminder(RepoCase):
    def project(self, badges="check = true\n", readme=README, page="README.md", **scenario):
        """What fits is a Python badge and a release badge; the branch touches neither."""
        self.write(page, readme)
        self.write("docs/guide.md", "# guide\n")
        self.write("docs/alone.md", "# nobody links here\n")
        self.write("pyproject.toml", '[project]\nname = "x"\nrequires-python = ">=3.12"\n')
        if badges:
            self.write("revali.toml", self.read("revali.toml") + "\n[badges]\n" + badges)
        self.scenario(dict({"visibility": "PUBLIC", "latest_release": "v1.0.0"}, **scenario))
        self.commit_all("the project")
        git(["push", "-q", "origin", "HEAD:main"], self.repo)
        self.change("src/more.py", "X = 1\n")

    def change(self, path, text):
        self.write(path, text)
        self.commit_all("change " + path)

    def preflight(self):
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("ok: Add mul to calc", out)
        return out

    def test_silent_by_default(self):  # AC-6
        self.project(badges="skip = []\n")
        out = self.preflight()
        self.assertNotIn(PYTHON, out)
        self.assertNotIn(RELEASE_IMAGE, out)

    def test_once_then_again_when_the_readme_or_a_linked_page_changes(self):  # AC-6, AC-7
        self.project()
        out = self.preflight()
        self.assertIn(PYTHON, out)
        self.assertIn(RELEASE_IMAGE, out)
        self.assertEqual(git(["status", "--porcelain"], self.repo), "")
        self.assertTrue(os.path.isfile(os.path.join(self.home, "badges", "me__sample.json")))
        self.change("docs/alone.md", "# nobody links here\n\nmore\n")
        self.assertNotIn(PYTHON, self.preflight())
        self.change("docs/guide.md", "# guide\n\nmore\n")
        self.assertIn(PYTHON, self.preflight())

    def test_again_when_a_page_linked_from_a_readme_markdown_changes(self):  # AC-7
        """GitHub shows README.markdown as well, and its pages may end the same way."""
        os.remove(os.path.join(self.repo, "README.md"))
        self.write("docs/more.markdown", "# more\n")
        self.project(page="README.markdown", readme="# sample\n\n[more](docs/more.markdown#a)\n")
        self.assertIn(PYTHON, self.preflight())
        self.change("docs/more.markdown", "# more\n\nand more\n")
        self.assertIn(PYTHON, self.preflight())

    def test_work_on_another_branch_does_not_bring_it_back(self):  # AC-7
        """One branch adds the badge; the next one starts without it and leaves the README
        alone, so what was printed before stays unsaid."""
        self.project()
        self.assertIn(PYTHON, self.preflight())
        badge = "![Python](https://img.shields.io/badge/python-3.12%2B-blue)\n"
        self.change("README.md", README + badge)
        self.preflight()
        git(["reset", "-q", "--hard", "HEAD~1"], self.repo)
        out = self.preflight()
        self.assertNotIn(PYTHON, out)
        self.assertNotIn(RELEASE_IMAGE, out)

    def test_github_out_of_reach_leaves_out_only_what_needs_it(self):  # AC-8
        self.project(badge_api_exit=1)
        out = self.preflight()
        self.assertIn(PYTHON, out)
        self.assertNotIn(RELEASE_IMAGE, out)

    def test_an_image_address_that_is_none_does_not_stop_preflight(self):  # AC-8
        """A README template's placeholder in brackets is no host urlsplit accepts."""
        self.project(
            badges='check = true\ntools = ["Codex"]\n',
            readme=README + "\n![build](https://[your-ci-host/badge.svg)\n",
        )
        self.preflight()

    def test_skip_holds_for_preflight(self):  # AC-5
        # Antigravity is in no `tools` here: it skips nothing and stops nothing
        self.project(badges='check = true\nskip = ["python", "Antigravity"]\n')
        out = self.preflight()
        self.assertNotIn(PYTHON, out)
        self.assertIn(RELEASE_IMAGE, out)


class InitAndRelease(RepoCase):
    with_branch = False

    def test_init_names_the_command(self):  # AC-9
        os.remove(os.path.join(self.repo, "revali.toml"))
        code, out = run_cli(["init", "--author", "claude"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("revali badges", out.split("next:")[1])

    def release(self, version, readme):
        self.write("README.md", readme)
        self.commit_all("release " + version)
        git(["push", "-q", "origin", "HEAD:main"], self.repo)
        code, out = run_cli(["release", version])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("RELEASED: v" + version, out)
        return out

    def test_only_the_first_release_prints_the_badge(self):  # AC-9
        self.write(".github/release.yml", "changelog:\n  categories: []\n")
        self.write("revali.toml", self.read("revali.toml") + "\n[badges]\ncheck = true\n")
        self.scenario({"visibility": "PUBLIC", "latest_release": None})
        self.assertIn("![release](%s)" % RELEASE_IMAGE, self.release("1.0.0", "# sample\n"))
        self.scenario({"latest_release": "v1.0.0"})
        self.assertNotIn(RELEASE_IMAGE, self.release("1.1.0", "# sample, again\n"))


if __name__ == "__main__":
    unittest.main()
