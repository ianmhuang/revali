"""fix/manifest-rename-list (M3.47): the prompt's "Dependency manifests" line lists a manifest
the branch renames, whichever of its two names a manifest pattern matches, with both names
(AC-1, AC-2); a file the review's diff leaves out stays off the line (AC-3). Checklist item 9
lets the release change keep `skip-changelog` with the audit's fixes (AC-4), and
docs/side-effects/comments-issues.md describes the per-platform blocks of the validation summary
(AC-5).

The fixture's main has requirements.txt as its only manifest; `on_base` commits more there
and merges main into feature/mul, so the rename is the branch's own change against a base
that has the file.
"""

import os
import re
import unittest

from revali import PROMPT_VERSION
from revali.preflight import preflight
from revali.review import build_prompt
from revali.state import State
from tests.helpers import ROOT, RepoCase, git

HEAD = "Dependency manifests in the diff above (a file omitted from it is not listed)"
SETUP_CFG = "[metadata]\nname = sample\nversion = 1.0\n\n[options]\npackages = find:\n"
REQS = "pytest\nrequests\nrich\n"


def manifest_line(prompt):
    return re.search(r"^%s: (.*)$" % re.escape(HEAD), prompt, re.M).group(1)


def flat(text):
    return " ".join(text.split())


def raw(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", newline="") as fh:
        return fh.read()


class ManifestLine(RepoCase):
    def on_base(self, files):
        """Commit `files` on main (and origin's main), then merge main into feature/mul."""
        git(["checkout", "-q", "main"], self.repo)
        for path, text in files.items():
            self.write(path, text)
        self.commit_all("manifests on main")
        git(["push", "-q", "origin", "main"], self.repo)
        git(["checkout", "-q", "feature/mul"], self.repo)
        git(["merge", "-q", "--no-edit", "main"], self.repo)

    def rename(self, old, new):
        os.makedirs(os.path.join(self.repo, os.path.dirname(new)), exist_ok=True)
        git(["mv", old, new], self.repo)
        self.commit_all("rename %s to %s" % (old, new))

    def exclude(self, *patterns):
        toml = self.read("revali.toml")
        old = 'exclude = ["*.lock"]'
        self.assertIn(old, toml)
        new = "exclude = [%s]" % ", ".join('"%s"' % p for p in ("*.lock",) + patterns)
        self.write("revali.toml", toml.replace(old, new))
        self.commit_all("exclude %s" % ", ".join(patterns))

    def line(self):
        ctx = preflight(self.repo)
        ctx.log = None
        return manifest_line(build_prompt(ctx, State(), self.rdir(), 1))

    def test_a_manifest_renamed_to_a_plain_name_is_listed_with_both_names(self):
        """AC-1: the 0.7.2 known issue"""
        self.on_base({"setup.cfg": SETUP_CFG})
        self.rename("setup.cfg", "setup.cfg.bak")
        self.assertEqual(self.line(), "setup.cfg (renamed to setup.cfg.bak)")

    def test_a_file_renamed_into_a_manifest_name_is_listed_with_both_names(self):
        """AC-2"""
        self.on_base({"deps.txt": REQS})
        self.rename("deps.txt", "requirements-dev.txt")
        self.assertEqual(self.line(), "deps.txt (renamed to requirements-dev.txt)")

    def test_a_rename_between_two_manifest_names_is_listed_with_both_names(self):
        """AC-2"""
        self.on_base({"requirements.txt": REQS})
        self.rename("requirements.txt", "requirements-dev.txt")
        self.assertEqual(self.line(), "requirements.txt (renamed to requirements-dev.txt)")

    def test_a_renamed_file_no_pattern_matches_is_not_listed(self):
        """AC-2: only manifests are listed"""
        self.on_base({"deps.txt": REQS})
        self.rename("deps.txt", "deps-old.txt")
        self.assertEqual(self.line(), "(none)")

    def test_added_modified_and_deleted_manifests_are_listed_by_name(self):
        """AC-2: as before, in git's order"""
        self.on_base({"setup.cfg": SETUP_CFG, "go.mod": "module sample\n"})
        self.write("setup.cfg", SETUP_CFG + "python_requires = >=3.11\n")
        git(["rm", "-q", "go.mod"], self.repo)
        self.write("package.json", "{}\n")
        self.commit_all("add, modify and delete manifests")
        self.assertEqual(self.line(), "go.mod, package.json, setup.cfg")

    def test_a_manifest_renamed_into_an_excluded_name_is_not_listed(self):
        """AC-3: left out under both names, as `gitops.left_out` has it"""
        self.on_base({"setup.cfg": SETUP_CFG})
        self.exclude("legacy/**")
        self.rename("setup.cfg", "legacy/setup.cfg")
        self.assertEqual(self.line(), "(none)")

    def test_a_manifest_renamed_out_of_an_excluded_name_is_listed(self):
        """AC-3: the review shows it, so the line lists it"""
        self.on_base({"legacy/setup.cfg": SETUP_CFG})
        self.exclude("legacy/**")
        self.rename("legacy/setup.cfg", "setup.cfg")
        self.assertEqual(self.line(), "legacy/setup.cfg (renamed to setup.cfg)")

    def test_an_excluded_manifest_is_not_listed(self):
        """AC-3"""
        self.exclude("requirements.txt")
        self.write("requirements.txt", REQS)
        self.commit_all("an excluded dependency")
        self.assertEqual(self.line(), "(none)")


class Checklist(unittest.TestCase):
    def item9(self):
        text = raw("checklists", "default.md")
        return flat(re.search(r"^9\. .*?(?=^\d+\. |\Z)", text, re.M | re.S).group(0))

    def test_item_9_keeps_its_rule(self):
        """AC-4: the rest of item 9 is unchanged"""
        self.assertIn(
            "9. The PR's release label (change.md's `release:`, else the label its kind maps "
            "to) fits the diff: `internal` or `skip-changelog` on a change a user of the "
            "project can notice (a behaviour, an interface, a document a user reads) is a "
            "finding.",
            self.item9(),
        )

    def test_item_9_lets_the_release_change_keep_skip_changelog(self):
        """AC-4"""
        item = self.item9()
        self.assertIn("The change that releases a version may carry `skip-changelog`", item)
        self.assertIn("also when it fixes documents a user reads", item)
        self.assertIn("the release's changelog section records those fixes", item)


class SideEffects(unittest.TestCase):
    def test_the_per_platform_blocks_are_described(self):
        """AC-5"""
        text = flat(raw("docs", "side-effects", "comments-issues.md"))
        self.assertIn(
            "When several platforms are listed and the validation is not skipped as a whole, "
            "the validation summary has one "
            "`### <platform>: RESULT` block per platform, with that platform's step exit "
            "codes and, on a FAIL, the lines above for that platform, or its skipped reason",
            text,
        )


class Version(unittest.TestCase):
    def test_prompt_version_moved(self):
        """AC-6: "22" for this change; a later bump keeps the test true"""
        self.assertGreaterEqual(int(PROMPT_VERSION), 22)


if __name__ == "__main__":
    unittest.main()
