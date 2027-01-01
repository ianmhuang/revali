"""feature/badges-command: `revali badges`, the README badges that fit a project and the ones
that contradict it, and the reminders of preflight, `revali init` and `revali release`."""

import hashlib
import os
import unittest

from revali import EXIT_ERROR, EXIT_OK, badges
from revali.config import BadgesCfg, ConfigError, load_defaults, parse_project_config
from revali.gitops import RepoInfo
from tests.helpers import RepoCase, git, run_cli

LICENSE = "MIT License\n\nCopyright (c) someone\n"
SHA = hashlib.sha1(b"blob %d\0" % len(LICENSE) + LICENSE.encode()).hexdigest()
ON_PUSH = "name: test\non: push\njobs: {}\n"
PYPROJECT = '[project]\nname = "x"\nrequires-python = ">=3.11"\n'
SHIELD = "https://img.shields.io/"
TEST_URL = "https://github.com/me/sample/actions/workflows/test.yml"
TEST_BADGE = "[![test](%s/badge.svg?branch=main)](%s)" % (TEST_URL, TEST_URL)
LICENSE_BADGE = "[![license: MIT](%sbadge/license-MIT-blue)](LICENSE)" % SHIELD
PYTHON_BADGE = "[![Python 3.11+](%sbadge/python-3.11%%2B-blue)](pyproject.toml)" % SHIELD
RELEASE_BADGE = (
    "[![release](%sgithub/v/release/me/sample)](https://github.com/me/sample/releases/latest)"
    % SHIELD
)
PROJECT = '[project]\nconfig_version = 1\n[validate.linux]\nnew_test = "pytest tests"\n'


def shown(text, workflows=("test.yml",)):
    """What the badges of a README show, each kind once."""
    found = set()
    for image in badges.images(text):
        found |= badges.kinds_shown(image, "me", "sample", workflows)
    return found


NAMES = ("pytest-cov", "coverage", "codecov-action", "license", "release", "python-ci", "test")


class WhatABadgeShows(unittest.TestCase):
    """AC-4"""

    def test_each_service_and_style(self):
        for text, kind in (
            ("![License](https://img.shields.io/github/license/me/sample)", "license"),
            ("![l](https://img.shields.io/pypi/l/sample)", "license"),
            ("![l](https://badgen.net/npm/license/sample)", "license"),
            ("![](https://img.shields.io/badge/License-MIT-yellow.svg)", "license"),
            ("![](https://badgen.net/badge/license/MIT/blue)", "license"),
            ("![](https://img.shields.io/static/v1?label=licence&message=MIT)", "license"),
            ("![Build Status](https://travis-ci.org/me/sample.svg?branch=main)", "test"),
            ("![x](https://circleci.com/gh/me/sample.svg?style=shield)", "test"),
            ("![x](%s/badge.svg)" % TEST_URL, "test"),
            ("![v](https://img.shields.io/github/v/tag/me/sample)", "release"),
            ("![v](https://badge.fury.io/py/sample.svg)", "release"),
            ("![v](https://img.shields.io/pypi/v/sample)", "release"),
            ("![v](https://img.shields.io/maven-central/v/me/sample)", "release"),
            ("![p](https://img.shields.io/pypi/pyversions/sample)", "python"),
            ("![Python](https://img.shields.io/badge/python-3.11-blue)", "python"),
        ):
            with self.subTest(text=text):
                self.assertEqual(shown(text), {kind})

    def test_the_names_in_an_address_say_nothing(self):
        # round 2 F1: a repository or package may be called like anything a badge shows
        for name in NAMES:
            for url, kind in (
                (SHIELD + "github/v/release/me/%s", "release"),
                (SHIELD + "github/license/me/%s", "license"),
                (SHIELD + "pypi/pyversions/%s", "python"),
                (SHIELD + "github/actions/workflow/status/me/%s/test.yml", "test"),
                ("https://github.com/me/%s/workflows/CI/badge.svg", "test"),
                ("https://codecov.io/gh/me/%s/badge.svg", None),
                (SHIELD + "github/stars/me/%s", None),
            ):
                for alt in ("", name, "%s badge" % name):
                    if kind is None and alt == name:
                        continue  # `![license](...)`: its words do say so
                    with self.subTest(name=name, url=url, alt=alt):
                        image = badges.images("![%s](%s)" % (alt, url % name))[0]
                        found = badges.kinds_shown(image, "me", name, ["test.yml"])
                        self.assertLessEqual(found - {name}, {kind})
                        self.assertTrue(kind is None or kind in found)

    def test_every_way_to_write_an_image(self):
        url = SHIELD + "github/license/me/sample"
        for text in (
            '[![a](%s "title")](LICENSE)' % url,
            '<p align="center">\n<a href="LICENSE"><img\n  alt="a" src="%s"></a></p>' % url,
            "<img src='%s'/>" % url,
            "[![a][lic]](LICENSE)\n\n[lic]: %s" % url,
            "![lic][]\n\n[LIC]: <%s>" % url,
            "![lic]\n\n[lic]: %s" % url,
        ):
            with self.subTest(text=text):
                self.assertEqual(shown(text), {"license"})

    def test_what_is_no_badge_of_the_page(self):
        badge = "![license](%sgithub/license/me/sample)" % SHIELD
        for text in (
            "```\n%s\n```" % badge,
            "`%s`" % badge,
            "<!-- %s -->" % badge,
            "<!--\n%s\n-->" % badge,
            "![the license screen](docs/license.png)",
            "![coverage of the test suite](https://codecov.io/gh/me/sample/badge.svg)",
            "![Release](https://github.com/me/sample/actions/workflows/deploy.yml/badge.svg)",
            "![Python package](https://github.com/me/sample/workflows/Package/badge.svg)",
            "![license](https://[your-host]/badge.svg)",
        ):
            with self.subTest(text=text):
                self.assertEqual(shown(text), set())

    def test_a_tool_by_its_name(self):
        image = badges.images("![Claude Code](%sbadge/x-y-blue)" % SHIELD)[0]
        self.assertTrue(badges.names_tool(image, "claude code"))
        image = badges.images("![](%sbadge/Claude%%20Code-D97757?logo=claude)" % SHIELD)[0]
        self.assertTrue(badges.names_tool(image, "Claude Code"))
        self.assertFalse(badges.names_tool(image, "Cla"))
        image = badges.images("![Claude Code Review](%s/badge.svg)" % TEST_URL)[0]
        self.assertFalse(badges.names_tool(image, "Claude Code"))  # a workflow's result


class PushWorkflows(unittest.TestCase):
    """AC-1: a workflow that runs on a push to the default branch"""

    def test_the_forms_of_on(self):
        for text in (
            "on: push\n",
            "on: [push, pull_request]  # both\n",
            '"on":\n  push:\n',
            "on:\n  - pull_request\n  - push\n",
            "on:\n  pull_request:\n  push:\n    branches: [main]\n",
            "on:\n  push:\n    branches:\n      - 'release/**'\n      - \"ma*\"\n",
            "on:\n  push:\n    branches-ignore: [gh-pages]\n",
            "on:\n  # every push\n\n  push:\n    paths: ['src/**']\njobs:\n  a: {}\n",
            "on:\n  push:\n    branches: [main]\n    tags: ['v*']\n",
            "on: {push: {branches: [main]}}\n",
        ):
            with self.subTest(text=text):
                self.assertTrue(badges.runs_on_push(text, "main"))

    def test_what_does_not_count(self):
        for text in (
            "on: pull_request\n",
            "on:\n  workflow_dispatch:\njobs:\n  push:\n    steps: []\n",
            "on:\n  push:\n    tags: ['v*']\n",
            "on:\n  push:\n    tags:\n      - 'v*'\n",
            "on:\n  push:\n    branches: [gh-pages]\n",
            "on:\n  push:\n    branches-ignore:\n      - main\n",
            "on:\n  push:\n    branches: ['**', '!main']\n",
            "on: {push: {tags: ['v*']}}\n",
            "on: {push: {branches: [gh-pages]}}\n",
            "on:\n  push: {branches-ignore: [main]}\n",
            "name: push\n",
            "",
        ):
            with self.subTest(text=text):
                self.assertFalse(badges.runs_on_push(text, "main"))


class Contradictions(unittest.TestCase):
    """AC-2"""

    def test_a_python_version(self):
        for badge, spec, wrong in (
            ("python-3.10%2B", ">=3.11", True),
            ("python-3.11%2B", ">=3.11", False),
            ("python-3.11%2B", ">=3.11.2", False),
            ("python-3.11%2B", ">=3.11,<4", False),
            ("python-3.11%20%7C%203.12", ">=3.11", False),
            ("python-3.9%20%7C%203.12", ">=3.11", True),
            ("python-3.11%2B", "~=3.11.0", False),
            ("python-3-blue", ">=3.11", False),
            ("python-3.10", "<4", False),
            ("python-3.1", ">=3.10", True),
        ):
            with self.subTest(badge=badge, spec=spec):
                image = badges.images("![x](%sbadge/%s-blue)" % (SHIELD, badge))[0]
                self.assertEqual(bool(badges.stale_python(image, spec)), wrong)

        image = badges.images("![Python](%sbadge/3.8%%2B-blue?logo=python)" % SHIELD)[0]
        self.assertEqual(badges.stale_python(image, ">=3.11"), "3.8")
        image = badges.images("![Python SDK](%sbadge/version-0.9.1-blue)" % SHIELD)[0]
        self.assertEqual(badges.stale_python(image, ">=3.11"), "")

    def test_a_license(self):
        for badge, spdx, wrong in (
            ("license-MIT", "Apache-2.0", True),
            ("license-MIT", "MIT", False),
            ("license-Apache%202.0", "Apache-2.0", False),
            ("license-GPLv2", "GPL-3.0", True),
            ("license-GPL%20v3", "GPL-3.0", False),
            ("license-LGPL--3.0", "GPL-3.0", True),
            ("License-BSD%203--Clause", "BSD-3-Clause", False),
            ("License-BSD%202--Clause", "BSD-3-Clause", True),
            ("license-see%20file", "MIT", False),  # names no license it knows
            ("license-MIT%20OR%20Apache--2.0", "Apache-2.0", False),
            ("license-MIT%20OR%20Apache--2.0", "GPL-3.0", True),
        ):
            with self.subTest(badge=badge, spdx=spdx):
                image = badges.images("![x](%sbadge/%s-blue)" % (SHIELD, badge))[0]
                self.assertEqual(bool(badges.stale_license(image, spdx)), wrong)

    def test_a_badge_that_asks_a_service_is_never_stale(self):
        image = badges.images("![license](%sgithub/license/me/sample)" % SHIELD)[0]
        self.assertEqual(badges.stale_license(image, "Apache-2.0"), "")
        image = badges.images("![python 3.8](%spypi/pyversions/sample)" % SHIELD)[0]
        self.assertEqual(badges.stale_python(image, ">=3.11"), "")


class Keys(unittest.TestCase):
    """AC-5, AC-6: `[badges]`"""

    def parsed(self, text="", user=None):
        return parse_project_config(PROJECT + text, defaults=load_defaults(), user_sections=user)

    def test_the_defaults(self):
        cfg = self.parsed().badges
        self.assertEqual((cfg.check, cfg.skip, cfg.tools), (False, [], []))

    def test_the_project_wins_over_the_user(self):
        cfg = self.parsed("[badges]\ncheck = false\n", {"badges": {"check": True, "tools": ["A"]}})
        self.assertEqual((cfg.badges.check, cfg.badges.tools), (False, ["A"]))

    def test_what_is_refused(self):
        for text, words in (
            ("[badges]\nskip = [1]\n", "badges.skip"),
            ('[badges]\ntools = [""]\n', "badges.tools"),
            ('[badges]\ntools = ["a]b"]\n', "badges.tools"),
            ('[badges]\ntools = ["Test"]\n', "badges.tools"),
            ('[badges]\ncheck = "yes"\n', "badges.check must be true/false"),
            ("[badges]\nshow = 1\n", "unknown key 'show'"),
        ):
            with self.subTest(text=text), self.assertRaises(ConfigError) as caught:
                self.parsed(text)
            self.assertIn(words, "\n".join(caught.exception.problems))

    def test_skip_takes_a_kind_or_a_tool_in_any_case(self):
        cfg = self.parsed('[badges]\ntools = ["Codex"]\nskip = ["codex", "License"]\n').badges
        self.assertEqual(cfg.skip, ["codex", "License"])
        cfg = self.parsed('[badges]\nskip = ["licence"]\n')  # said, and stops nothing
        self.assertIn("badges.skip names licence", "\n".join(cfg.warnings))


class Case(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def facts(self, **more):
        """A project every badge fits, on a public repository."""
        self.write("LICENSE", LICENSE)
        self.write("pyproject.toml", PYPROJECT)
        self.write(".github/workflows/test.yml", ON_PUSH)
        license = {"path": "LICENSE", "sha": SHA, "license": {"spdx_id": "MIT"}}
        facts = {"visibility": "PUBLIC", "license": license, "latest_release": "v1.0.0"}
        self.scenario({**facts, **more})

    def configure(self, text):
        self.write("revali.toml", self.read("revali.toml") + "\n[badges]\n" + text)

    def badges(self):
        code, out = run_cli(["badges"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("Traceback", out)
        return out


class Command(Case):
    def test_everything_that_fits_with_its_reason_and_line(self):  # AC-1
        self.facts()
        self.configure('tools = ["Claude Code", "My Tool-2"]\n')
        before = git(["status", "--porcelain"], self.repo)
        out = self.badges()
        for line in (TEST_BADGE, LICENSE_BADGE, PYTHON_BADGE, RELEASE_BADGE):
            self.assertIn(line, out)
        self.assertIn("[![Claude Code](%sbadge/Claude%%20Code-D97757" % SHIELD, out)
        self.assertIn("![My Tool-2](%sbadge/My%%20Tool--2-" % SHIELD, out)  # it has no style
        for reason in ("LICENSE", "test.yml", "v1.0.0", ">=3.11", "[badges] tools"):
            self.assertIn(reason, out)
        self.assertEqual(git(["status", "--porcelain"], self.repo), before)

    def test_nothing_fits_an_empty_project(self):  # AC-1, AC-3
        self.write("README.md", "# sample\n")
        out = self.badges()
        self.assertEqual(out.strip(), "badges: nothing to add or correct in README.md")

    def test_what_it_prints_is_what_it_looks_for(self):  # AC-3, AC-4
        self.facts()
        self.configure('tools = ["Claude Code", "Codex", "Antigravity", "My Tool-2"]\n')
        lines = [ln.strip() for ln in self.badges().splitlines() if "![" in ln]
        self.assertEqual(len(lines), 8)
        self.write("README.md", "# x\n\n" + "\n".join(lines))
        self.assertEqual(self.badges(), "badges: nothing to add or correct in README.md\n")

    def test_the_same_in_a_repository_of_any_name(self):  # AC-3, AC-4
        self.facts()
        cfg = BadgesCfg(tools=["Claude Code"])
        for name in NAMES:
            with self.subTest(name=name):
                repo = RepoInfo("me", name, "PUBLIC", "main")
                self.write("README.md", "# x\n")
                lines = [item.line for item in badges.look(self.repo, cfg, repo).items]
                self.assertEqual(len(lines), 5)
                self.write("README.md", "\n".join(lines))
                self.assertEqual(badges.look(self.repo, cfg, repo).items, [])

    def test_which_workflow_stands_for_the_tests(self):
        self.facts()
        os.remove(os.path.join(self.repo, ".github", "workflows", "test.yml"))
        self.write(".github/workflows/deploy.yml", "on: push\n")
        out = self.badges()
        self.assertIn("[![deploy](", out)  # it runs on a push, and is called what it is
        self.write(".github/workflows/suite.yml", "name: CI\non: push\n")
        self.write("README.md", "![d](%s/badge.svg)" % TEST_URL.replace("test.yml", "deploy.yml"))
        self.assertIn("suite.yml/badge.svg", self.badges())

    def test_what_contradicts_the_project(self):  # AC-2
        self.facts()
        page = ["# x", TEST_BADGE.replace("test.yml", "gone.yml")]
        page.append(LICENSE_BADGE.replace("MIT", "Apache--2.0"))
        page += [PYTHON_BADGE.replace("3.11", "3.8"), RELEASE_BADGE]
        self.write("README.md", "\n".join(page))
        out = self.badges()
        for where, said, fact in (
            ("README.md:2", "gone.yml", "does not exist"),
            ("README.md:3", "Apache", "MIT"),
            ("README.md:4", "3.8", ">=3.11"),
        ):
            line = next(ln for ln in out.splitlines() if where in ln)
            self.assertIn(said, line)
            self.assertIn(fact, line)
        self.assertIn(LICENSE_BADGE, out)  # the line to put in its place
        self.assertIn(PYTHON_BADGE, out)

    def test_skip(self):  # AC-5
        self.facts()
        self.configure(
            'tools = ["Codex"]\nskip = ["license", "python", "test", "release", "codex"]\n'
        )
        self.write("README.md", PYTHON_BADGE.replace("3.11", "3.8"))
        self.assertIn("nothing to add or correct", self.badges())
        # what is skipped is not asked about either
        self.assertEqual([c for c in self.fake_calls("gh") if c["argv"][0] == "api"], [])

    def test_a_repository_that_is_not_public(self):  # AC-10
        self.facts(visibility="INTERNAL")
        out = self.badges()
        self.assertNotIn("github/v/release", out)
        self.assertIn("shields.io cannot read those of an internal repository", out)
        self.facts(visibility="PRIVATE", latest_release=None)
        self.assertNotIn("release", self.badges())  # nothing to say about one

    def test_a_license_file_github_has_not_read_yet(self):
        self.facts()
        self.write("LICENSE", "another text\n")
        self.write("README.md", LICENSE_BADGE.replace("MIT", "ISC"))
        out = self.badges()
        self.assertNotIn(LICENSE_BADGE, out)
        self.assertNotIn("README.md:1", out)
        self.assertIn("license: not checked", out)

    def test_a_license_github_does_not_recognise(self):
        self.facts(license={"path": "LICENSE", "sha": SHA, "license": {"spdx_id": "NOASSERTION"}})
        self.assertNotIn("badge/license", self.badges())

    def test_github_out_of_reach(self):
        self.facts(repo_view_exit=1)
        out = self.badges()
        self.assertIn(PYTHON_BADGE, out)
        self.assertIn("not checked", out)
        self.facts(repo_view_exit=0, badge_api_exit=1)
        out = self.badges()
        self.assertIn(PYTHON_BADGE, out)
        self.assertIn(TEST_BADGE, out)
        self.assertIn("license: not checked", out)
        self.assertIn("release: not checked", out)

    def test_a_readme_in_docs_gets_links_that_work_from_there(self):
        self.facts()
        os.remove(os.path.join(self.repo, "README.md"))
        self.write("docs/README.md", "# x\n")
        out = self.badges()
        self.assertIn("(../LICENSE)", out)
        self.assertIn("(../pyproject.toml)", out)

    def test_a_readme_that_is_not_markdown(self):
        self.facts()
        os.remove(os.path.join(self.repo, "README.md"))
        self.write("README.rst", "x\n=\n")
        out = self.badges()
        self.assertIn("README.rst is not Markdown", out)
        self.assertNotIn("![", out)

    def test_before_revali_init(self):
        self.facts()
        os.remove(os.path.join(self.repo, "revali.toml"))
        self.assertIn(LICENSE_BADGE, self.badges())

    def test_a_configuration_that_does_not_load(self):
        self.configure("skip = [1]\n")
        code, out = run_cli(["badges"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("badges.skip must list names", out)

    def test_outside_a_repository(self):
        os.chdir(self.tmp)
        code, out = run_cli(["badges"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("not inside a git working tree", out)


class Preflight(Case):
    HEAD = "README badges"

    def setUp(self):
        super().setUp()
        self.facts()
        self.write("README.md", "# sample\n\n[guide](docs/guide.md)\n")
        self.write("docs/guide.md", "# guide\n")

    def ready(self, text="check = true\n"):
        """The project as it is, on the base and on the branch: the branch changes none of it."""
        self.configure(text)
        self.commit_all("the project")
        git(["push", "-q", "origin", "HEAD:main"], self.repo)
        self.write("src/more.py", "X = 1\n")
        self.commit_all("the change")

    def preflight(self, code=EXIT_OK):
        got, out = run_cli(["preflight"])
        self.assertEqual(got, code, out)
        return out

    def stored(self):
        return os.path.join(self.home, "badges", "me__sample.json")

    def test_each_difference_once(self):  # AC-6, AC-7
        self.ready()
        out = self.preflight()
        for line in (TEST_BADGE, LICENSE_BADGE, PYTHON_BADGE, RELEASE_BADGE):
            self.assertIn(line, out)
        self.assertTrue(os.path.isfile(self.stored()))
        self.assertNotIn(self.HEAD, self.preflight())
        # a new difference is printed alone
        self.write("pyproject.toml", PYPROJECT.replace("3.11", "3.12"))
        self.commit_all("python")
        out = self.preflight()
        self.assertIn("3.12%2B", out)
        self.assertNotIn(LICENSE_BADGE, out)

    def test_again_when_the_branch_changes_the_readme_or_what_it_links_to(self):  # AC-7
        self.ready()
        self.preflight()
        self.write("docs/other.md", "# not linked\n")
        self.commit_all("a page nobody links to")
        self.assertNotIn(self.HEAD, self.preflight())
        self.write("docs/guide.md", "# guide\n\nmore\n")
        self.commit_all("the guide")
        self.assertIn(LICENSE_BADGE, self.preflight())

    def test_the_links_of_a_readme_markdown(self):  # AC-7
        self.write("README.markdown", "[g](docs/g.markdown#part)\n")
        self.assertTrue(badges._readme_touched(self.repo, "README.markdown", ["docs/g.markdown"]))

    def test_not_again_when_it_went_away_and_came_back(self):  # AC-7: another branch, say
        self.ready()
        self.preflight()
        for tag in (None, "v1.0.0"):
            self.scenario({"latest_release": tag})
            self.assertNotIn(self.HEAD, self.preflight())

    def test_github_out_of_reach_changes_nothing(self):  # AC-8
        self.ready()
        self.preflight()
        self.scenario({"badge_api_exit": 1})
        self.assertNotIn(self.HEAD, self.preflight())
        self.scenario({"badge_api_exit": 0})
        self.assertNotIn(self.HEAD, self.preflight())  # and nothing was forgotten meanwhile

    def test_files_it_cannot_use(self):  # AC-8
        self.write("pyproject.toml", "[project\n")
        self.ready()
        out = self.preflight()
        self.assertIn("preflight OK", out)
        self.assertIn(LICENSE_BADGE, out)
        for text in ("not json", "[]", '{"shown": 3}'):
            with open(self.stored(), "w", encoding="utf-8") as fh:
                fh.write(text)
            self.assertIn(LICENSE_BADGE, self.preflight())

    def test_a_record_it_cannot_write(self):  # AC-8
        self.ready()
        with open(os.path.join(self.home, "badges"), "w", encoding="utf-8") as fh:
            fh.write("a file where the directory should be\n")
        self.assertIn("preflight OK", self.preflight())


class InitAndRelease(Case):
    """AC-9"""

    with_branch = False

    def release(self, version="1.0.0", readme="# sample\n", extra=()):
        self.write(".github/release.yml", "changelog:\n  categories: []\n")
        self.write("README.md", readme)
        self.write("version.txt", version + "\n")
        self.commit_all("ready to release " + version)
        git(["push", "-q", "origin", "HEAD:main"], self.repo)
        code, out = run_cli(["release", version] + list(extra))
        self.assertEqual(code, EXIT_OK, out)
        return out

    def test_not_when_it_has_one_or_is_not_asked_to(self):
        config = self.read("revali.toml")
        for n, (name, text, latest, readme, extra) in enumerate(
            (
                ("default", "", None, "# x\n", ()),
                ("has the badge", "check = true\n", None, RELEASE_BADGE, ()),
                ("skipped", 'check = true\nskip = ["release"]\n', None, "# x\n", ()),
                ("dry run", "check = true\n", None, "# x\n", ("--dry-run",)),
            )
        ):
            with self.subTest(name=name):
                self.facts(latest_release=latest)
                self.write("revali.toml", config)
                self.configure(text)
                out = self.release("1.0.%d" % n, readme, extra)
                self.assertNotIn("github/v/release", out)

    def test_a_private_repository_says_why_not(self):  # AC-10
        self.facts(visibility="PRIVATE", latest_release=None)
        self.configure("check = true\n")
        out = self.release()
        self.assertNotIn("github/v/release", out)
        self.assertIn("shields.io", out)


if __name__ == "__main__":
    unittest.main()
