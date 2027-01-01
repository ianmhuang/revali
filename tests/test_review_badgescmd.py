"""Acceptance tests for `revali badges` (feature/badges-command): what it suggests, what it calls
wrong, what it recognises and what it leaves alone."""

import hashlib
import os
import unittest

from revali import EXIT_OK
from tests.helpers import RepoCase, git, run_cli

LICENSE = "Apache License\nVersion 2.0, January 2004\n"
SHA = hashlib.sha1(b"blob %d\0" % len(LICENSE) + LICENSE.encode()).hexdigest()
CI = "name: CI\non:\n  push:\n    branches: [main]\n  pull_request:\njobs: {}\n"
ON_TAG = "name: Publish tests\non:\n  push:\n    tags: ['v*']\njobs: {}\n"
ON_PR = "name: PR tests\non: pull_request\njobs: {}\n"
ACTIONS = "https://github.com/me/sample/actions/workflows/"
SHIELD = "https://img.shields.io/"
RELEASE_IMAGE = SHIELD + "github/v/release/me/sample"


class BadgesCase(RepoCase):
    with_remote = False
    with_branch = False

    def project(self, readme="# sample\n", badges="", **scenario):
        """A public Python project with an Apache license, CI on a push and a Release."""
        self.write("README.md", readme)
        self.write("LICENSE", LICENSE)
        self.write("pyproject.toml", '[project]\nname = "x"\nrequires-python = ">=3.12"\n')
        self.write(".github/workflows/ci.yml", CI)
        if badges:
            self.write("revali.toml", self.read("revali.toml") + "\n[badges]\n" + badges)
        facts = {
            "visibility": "PUBLIC",
            "license": {"path": "LICENSE", "sha": SHA, "license": {"spdx_id": "Apache-2.0"}},
            "latest_release": "v3.1.4",
        }
        facts.update(scenario)
        self.scenario(facts)

    def output(self):
        code, out = run_cli(["badges"])
        self.assertEqual(code, EXIT_OK, out)
        return out

    def pasted(self, out):
        return [line.strip() for line in out.splitlines() if "![" in line]


class Suggestions(BadgesCase):
    def test_one_line_per_badge_with_its_reason_and_no_file_changed(self):  # AC-1
        self.project(badges='tools = ["Codex"]\n')
        before = git(["status", "--porcelain", "-uall"], self.repo), self.read("README.md")
        out = self.output()
        lines = self.pasted(out)
        self.assertEqual(len(lines), 5, out)
        for part in (ACTIONS + "ci.yml/badge.svg", RELEASE_IMAGE, "Apache", "3.12", "Codex"):
            self.assertEqual(len([ln for ln in lines if part in ln]), 1, (part, out))
        reasons = "\n".join(ln for ln in out.splitlines() if "![" not in ln)
        for reason in ("LICENSE", "ci.yml", "v3.1.4", "requires-python"):
            self.assertIn(reason, reasons)
        after = git(["status", "--porcelain", "-uall"], self.repo), self.read("README.md")
        self.assertEqual(after, before)

    def test_only_what_the_project_has(self):  # AC-1
        self.project(license=None, latest_release=None)
        os.remove(os.path.join(self.repo, "pyproject.toml"))
        os.remove(os.path.join(self.repo, ".github", "workflows", "ci.yml"))
        self.write(".github/workflows/publish.yml", ON_TAG)  # runs on a tag, not on a push
        self.write(".github/workflows/pr.yml", ON_PR)
        self.assertEqual(self.pasted(self.output()), [])

    def test_once_pasted_there_is_one_line_left_to_say(self):  # AC-3, AC-4
        self.project(badges='tools = ["Codex"]\n')
        self.write("README.md", "# sample\n\n" + "\n".join(self.pasted(self.output())) + "\n")
        out = self.output().strip()
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertIn("nothing", out)

    def test_a_private_repository_gets_no_release_badge_and_the_reason(self):  # AC-10
        self.project(visibility="PRIVATE")
        out = self.output()
        self.assertNotIn(RELEASE_IMAGE, out)
        said = [ln for ln in out.splitlines() if "release" in ln and "private" in ln.lower()]
        self.assertEqual(len(said), 1, out)
        self.assertIn(ACTIONS + "ci.yml/badge.svg", out)

    def test_skip_silences_additions_and_corrections(self):  # AC-5
        self.project(
            readme="![Python](%sbadge/python-3.8-blue)\n![x](%sgone.yml/badge.svg)\n"
            % (SHIELD, ACTIONS),
            # Antigravity: a tool only another user's configuration names; it stops nothing
            badges='tools = ["Codex"]\n'
            'skip = ["python", "test", "codex", "license", "Antigravity"]\n',
        )
        out = self.output()
        self.assertEqual(len(self.pasted(out)), 1, out)
        self.assertIn(RELEASE_IMAGE, out)
        for word in ("3.8", "gone.yml", "Codex", "Apache"):
            self.assertNotIn(word, out)


class Recognised(BadgesCase):
    def test_badges_of_other_services_and_styles(self):  # AC-4
        self.project(
            readme="\n".join(
                (
                    '<img alt="Build Status" src="https://travis-ci.com/me/sample.svg">',
                    "![](https://img.shields.io/pypi/pyversions/sample?style=flat-square)",
                    "[![PyPI version][v]](https://pypi.org/project/sample)",
                    "![](https://badgen.net/github/license/me/sample)",
                    "",
                    "[v]: https://badge.fury.io/py/sample.svg",
                )
            )
        )
        out = self.output()
        self.assertEqual(self.pasted(out), [], out)

    def test_a_repository_with_coverage_in_its_name(self):  # AC-3, AC-4
        """The repository's name is in the address of its badges and says nothing about what
        they show."""
        self.project(name="pytest-cov")
        lines = self.pasted(self.output())
        self.assertEqual(len(lines), 4, lines)
        self.write("README.md", "# pytest-cov\n\n" + "\n".join(lines) + "\n")
        self.assertEqual(self.pasted(self.output()), [])

    def test_a_workflow_result_is_no_version_badge(self):  # AC-1, AC-4
        """GitHub's own "Create status badge" puts the workflow's name in the alt text, and its
        starter workflow is called "Python package". Neither shows a version."""
        self.project(
            readme="[![Python package](%sci.yml/badge.svg)](%sci.yml)\n" % (ACTIONS, ACTIONS)
            + "[![Release](%srelease.yml/badge.svg)](%srelease.yml)\n" % (ACTIONS, ACTIONS)
            # nor does the result of a workflow that runs a tool say the project supports it
            + "![Claude Code Review](%sclaude.yml/badge.svg)\n" % ACTIONS,
            badges='tools = ["Claude Code"]\n',
        )
        self.write(".github/workflows/release.yml", ON_TAG)
        self.write(".github/workflows/claude.yml", ON_PR)
        out = self.output()
        self.assertIn(RELEASE_IMAGE, out)
        self.assertIn("![Claude Code](", out)
        self.assertEqual(len([ln for ln in self.pasted(out) if "3.12" in ln]), 1, out)


class Contradictions(BadgesCase):
    def test_each_wrong_badge_is_named(self):  # AC-2
        self.project(
            readme="![License](%sbadge/license-MIT-green)\n" % SHIELD
            + "![Python](%sbadge/python-3.9%%2B-blue)\n" % SHIELD
            + "![Python](%sbadge/3.8%%2B-blue?logo=python)\n" % SHIELD
            + "![test](%sold.yml/badge.svg)\n" % ACTIONS
        )
        reasons = [ln for ln in self.output().splitlines() if "![" not in ln]
        for said, fact in (
            ("MIT", "Apache-2.0"),
            ("3.9", "3.12"),
            ("3.8", "3.12"),  # the word Python stands in the alt text only
            ("old.yml", "not exist"),
        ):
            self.assertTrue([ln for ln in reasons if said in ln and fact in ln], (said, reasons))

    def test_a_badge_that_fits_is_not_named(self):  # AC-2, AC-3
        self.project(
            readme="![License](%sbadge/License-Apache_2.0-green)\n" % SHIELD
            + "![Python](%sbadge/python-3.12%%20%%7C%%203.13-blue)\n" % SHIELD
            # the version of something written in Python, not a version of Python
            + "![Python SDK](%sbadge/version-0.9.1-blue)\n" % SHIELD
            + "![CI](%sci.yml/badge.svg)\n" % ACTIONS
            + "![release](%s)\n" % RELEASE_IMAGE
            + "![docs](https://github.com/other/repo/actions/workflows/old.yml/badge.svg)\n"
        )
        out = self.output().strip()
        self.assertEqual(len(out.splitlines()), 1, out)

    def test_a_dual_license_badge_that_names_the_projects_license_fits(self):  # AC-2
        self.project(readme="![License](%sbadge/license-MIT%%20OR%%20Apache--2.0-blue)\n" % SHIELD)
        out = self.output()
        self.assertNotIn("MIT OR Apache", out)


if __name__ == "__main__":
    unittest.main()
