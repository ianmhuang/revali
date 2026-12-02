"""Reviewer's acceptance tests for fix/manifest-rename-list.

AC-1: a manifest renamed to a name no manifest pattern matches (setup.cfg to setup.cfg.bak) is
      on the prompt's "Dependency manifests" line with both names, and the line says which
      name is the old one.
AC-2: a rename into a manifest name and one between two manifest names are listed with both
      names the same way; an added, a modified and a deleted manifest are listed by name.
AC-3: a manifest the review's diff leaves out (`[review] exclude`) is not listed, renamed or
      not; a renamed file no pattern matches is not listed either.
AC-4: item 9 of the built-in checklist, as the prompt renders it, keeps its rule and lets the
      change that releases a version carry `skip-changelog` with the audit's document fixes.
AC-6: PROMPT_VERSION is 22 or later.

Black-box: the fixture repository goes through `preflight` and `build_prompt`, and the
rendered prompt is read. The manifest line is found by its fixed opening. Every scenario of
the manifest line holds a rename whose old name the earlier line never showed, so none of
them passes on a revali that lists a changed file by its current name only.
"""

import re
import unittest

from revali import PROMPT_VERSION
from revali.preflight import preflight
from revali.review import build_prompt
from revali.state import State
from tests.helpers import RepoCase, git

SETUP_CFG = "[metadata]\nname = sample\nversion = 1.0\n\n[options]\npackages = find:\n"
REQS = "pytest\nrequests\nrich\ntomli\n"
DEPS = "attrs\nclick\njinja2\nmarkupsafe\n"
GO_MOD = "module example.invalid/sample\n\ngo 1.22\n\nrequire example.invalid/dep v1.2.3\n"
CARGO = '[package]\nname = "sample"\nversion = "0.1.0"\n\n[dependencies]\nserde = "1"\n'


def manifest_line(prompt):
    """What follows the head of the prompt line that lists the dependency manifests."""
    found = re.search(r"^Dependency manifests[^\n:]*: ([^\n]*)$", prompt, re.M)
    assert found, "the prompt has no line of dependency manifests"
    return found.group(1).strip()


def omitted_line(prompt):
    found = re.search(r"^Files changed but omitted from the diff above: ([^\n]*)$", prompt, re.M)
    assert found, "the prompt has no line of omitted files"
    return found.group(1).strip()


def shown(prompt):
    return re.search(r"```diff\n(.*?)\n```", prompt, re.S).group(1)


def times_named(line, name):
    """How often `name` stands in `line` as a whole path: not as the tail of a longer path and
    not as the start of a longer name."""
    return len(re.findall(r"(?<![\w./-])%s(?![\w.-])" % re.escape(name), line))


def says_which_is_old(line, old, new):
    """The line calls `new` the name the file was renamed to, or `old` the one it had."""
    to = re.search(r"(?i)\brenamed to %s(?![\w.-])" % re.escape(new), line)
    was = re.search(
        r"(?i)\b(renamed from|formerly|previously|was) %s(?![\w.-])" % re.escape(old), line
    )
    return bool(to or was)


class ManifestCase(RepoCase):
    """main (and origin's main) holds setup.cfg, go.mod, requirements.txt, deps.txt and
    legacy/Cargo.toml; feature/mul is rebased on it, so a rename on the branch is a change
    against a base that has the file."""

    def setUp(self):
        super().setUp()
        git(["checkout", "-q", "main"], self.repo)
        self.write("setup.cfg", SETUP_CFG)
        self.write("go.mod", GO_MOD)
        self.write("requirements.txt", REQS)
        self.write("deps.txt", DEPS)
        self.write("legacy/Cargo.toml", CARGO)
        self.commit_all("manifests on main")
        git(["push", "-q", "origin", "main"], self.repo)
        git(["checkout", "-q", "feature/mul"], self.repo)
        git(["rebase", "-q", "main"], self.repo)

    def exclude(self, *patterns):
        toml = self.read("revali.toml")
        old = 'exclude = ["*.lock"]'
        self.assertIn(old, toml)
        new = "exclude = [%s]" % ", ".join('"%s"' % p for p in ("*.lock",) + patterns)
        self.write("revali.toml", toml.replace(old, new))

    def move(self, old, new):
        """Rename `old` to `new` with its content unchanged; the directory of `new` is made."""
        text = self.read(old)
        git(["rm", "-q", old], self.repo)
        self.write(new, text)

    def build(self):
        ctx = preflight(self.repo)
        ctx.log = None
        return build_prompt(ctx, State(), self.rdir(), 1)

    def assert_rename_listed(self, line, old, new):
        """Both names once each, and the line says which of them is the old one."""
        self.assertEqual(times_named(line, old), 1, line)
        self.assertEqual(times_named(line, new), 1, line)
        self.assertTrue(says_which_is_old(line, old, new), line)


class RenamedManifest(ManifestCase):
    def test_a_manifest_renamed_to_a_plain_name_is_listed_with_both_names(self):
        """AC-1: setup.cfg becomes setup.cfg.bak, a name no manifest pattern matches. The
        line is not `(none)`: it holds both names and says which one is the old one. A
        renamed file that is no manifest under either name (AC-3) stays off the line."""
        self.move("setup.cfg", "setup.cfg.bak")
        self.move("deps.txt", "deps-old.txt")
        self.commit_all("rename setup.cfg away, and deps.txt")
        prompt = self.build()
        self.assertIn("rename from setup.cfg", shown(prompt))
        line = manifest_line(prompt)
        self.assertNotEqual(line, "(none)")
        self.assert_rename_listed(line, "setup.cfg", "setup.cfg.bak")
        self.assertNotIn("deps", line)

    def test_a_file_renamed_into_a_manifest_name_is_listed_with_both_names(self):
        """AC-2: deps.txt becomes requirements-dev.txt; the old name, which no pattern
        matches, is on the line next to the new one."""
        self.move("deps.txt", "requirements-dev.txt")
        self.commit_all("deps.txt becomes requirements-dev.txt")
        line = manifest_line(self.build())
        self.assert_rename_listed(line, "deps.txt", "requirements-dev.txt")

    def test_a_rename_between_two_manifest_names_is_listed_once_with_both_names(self):
        """AC-2: requirements.txt becomes requirements-dev.txt, both manifest names: one
        entry with both names, not one entry per name."""
        self.move("requirements.txt", "requirements-dev.txt")
        self.commit_all("requirements.txt becomes requirements-dev.txt")
        line = manifest_line(self.build())
        self.assert_rename_listed(line, "requirements.txt", "requirements-dev.txt")
        self.assertEqual(len(re.findall(r"(?i)\brenamed\b", line)), 1, line)

    def test_added_modified_and_deleted_manifests_keep_their_plain_names(self):
        """AC-2: next to a renamed manifest, an added (package.json), a modified
        (requirements.txt) and a deleted (go.mod) manifest are listed by their name alone, as
        before. The entries split at ", ": no name here holds a comma."""
        self.write("package.json", '{"name": "sample", "private": true}\n')
        self.write("requirements.txt", REQS + "httpx\n")
        git(["rm", "-q", "go.mod"], self.repo)
        self.move("setup.cfg", "setup.cfg.bak")
        self.commit_all("add, modify, delete and rename manifests")
        line = manifest_line(self.build())
        entries = line.split(", ")
        plain = sorted(e for e in entries if "setup.cfg" not in e)
        self.assertEqual(plain, ["go.mod", "package.json", "requirements.txt"])
        renamed = [e for e in entries if "setup.cfg" in e]
        self.assertEqual(len(renamed), 1, line)
        self.assert_rename_listed(renamed[0], "setup.cfg", "setup.cfg.bak")


class LeftOutManifest(ManifestCase):
    def test_a_manifest_left_out_of_the_diff_is_not_listed_renamed_or_not(self):
        """AC-3: go.mod is renamed into a directory `legacy/**` excludes and poetry.lock is
        added under the fixture's `*.lock`; both are omitted from the diff and neither is on
        the line, under any name. The setup.cfg rename, which the diff shows, is."""
        self.exclude("legacy/**")
        self.move("go.mod", "legacy/go.mod")
        self.write("poetry.lock", "# locked\n")
        self.move("setup.cfg", "setup.cfg.bak")
        self.commit_all("move go.mod under legacy, add a lock file, rename setup.cfg")
        prompt = self.build()
        left = omitted_line(prompt)
        self.assertIn("legacy/go.mod", left)
        self.assertIn("poetry.lock", left)
        self.assertNotIn("go.mod", shown(prompt))
        line = manifest_line(prompt)
        self.assertNotIn("go.mod", line)
        self.assertNotIn("poetry.lock", line)
        self.assertNotIn("legacy", line)
        self.assert_rename_listed(line, "setup.cfg", "setup.cfg.bak")

    def test_a_manifest_renamed_out_of_an_excluded_name_is_listed_with_both_names(self):
        """AC-2 at the edge of AC-3: legacy/Cargo.toml moves to Cargo.toml, out of what
        `legacy/**` excludes. The diff shows the rename, so the line lists it like any other,
        with the old name the exclude pattern matches."""
        self.exclude("legacy/**")
        self.move("legacy/Cargo.toml", "Cargo.toml")
        self.commit_all("move Cargo.toml out of legacy")
        prompt = self.build()
        self.assertIn("rename from legacy/Cargo.toml", shown(prompt))
        line = manifest_line(prompt)
        self.assert_rename_listed(line, "legacy/Cargo.toml", "Cargo.toml")


class ChecklistItemNine(RepoCase):
    """AC-4, read from the prompt the Reviewer gets."""

    def item(self):
        ctx = preflight(self.repo)
        ctx.log = None
        prompt = build_prompt(ctx, State(), self.rdir(), 1)
        self.assertIn("### Built-in\n", prompt)
        builtin = prompt.split("### Built-in\n", 1)[1]
        builtin = re.split(r"(?m)^(?:### |# Output)", builtin, maxsplit=1)[0]
        items = re.split(r"(?m)^(?=\d+\. )", builtin)[1:]
        about = [" ".join(i.split()) for i in items if "release label" in " ".join(i.split())]
        self.assertEqual(len(about), 1, about)
        return about[0]

    def test_the_release_change_may_keep_skip_changelog_and_the_rule_stays(self):
        item = self.item()
        self.assertTrue(item.startswith("9. "), item)
        rule = (
            "The PR's release label (change.md's `release:`, else the label its kind maps to) "
            "fits the diff: `internal` or `skip-changelog` on a change a user of the project "
            "can notice (a behaviour, an interface, a document a user reads) is a finding."
        )
        self.assertIn(rule, item)
        added = item.split(rule, 1)[1]
        self.assertIn("`skip-changelog`", added)
        self.assertRegex(added, r"(?i)\bchange that releases a version\b|\brelease change\b")
        self.assertRegex(added, r"(?i)\bmay\b|\bcan\b|\bis not a finding\b")
        self.assertRegex(added, r"(?i)\bdocuments? a user reads\b")
        self.assertRegex(added, r"(?i)\bchangelog section\b")


class Version(unittest.TestCase):
    def test_prompt_version_is_22_or_later(self):
        """AC-6: the rendered prompt and a checklist change, so PROMPT_VERSION moved past 21"""
        self.assertRegex(PROMPT_VERSION, r"^\d+$")
        self.assertGreaterEqual(int(PROMPT_VERSION), 22)


if __name__ == "__main__":
    unittest.main()
