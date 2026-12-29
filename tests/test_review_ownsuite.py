"""Reviewer acceptance tests for feature/full-suite-validation.

AC-1: this repository's `revali.toml` sets `[validate] reuse_baseline = false`, so revali's
validation of itself runs the existing suite in every round. The file is read as written, then
through the layered configuration a run uses, and the loaded value is handed to the decision
validation takes after a reviewer test commit (the history round 1 of a review leaves behind).
The default of the key stays true: only this project's own configuration changes.
"""

import os
import tomllib
import types
import unittest

from revali.config import UserConfig, load_defaults, load_project_config
from revali.state import State
from revali.validate import baseline_reusable
from tests.helpers import ROOT, RepoCase, git


def own_config():
    """The project's configuration without the user's layer or the local file."""
    return load_project_config(ROOT, UserConfig(), local=False)


class OwnConfigFile(unittest.TestCase):
    def test_the_file_sets_the_key_to_false_under_validate(self):
        # AC-1: the key is written in the file, in the [validate] table, as a boolean false
        with open(os.path.join(ROOT, "revali.toml"), "rb") as fh:
            data = tomllib.load(fh)
        self.assertIn("reuse_baseline", data["validate"])
        self.assertIs(data["validate"]["reuse_baseline"], False)

    def test_the_loaded_configuration_has_it_off_and_the_default_stays_on(self):
        # AC-1: what a run of revali on itself reads; the default is out of scope and unchanged
        self.assertIs(own_config().validate.reuse_baseline, False)
        self.assertIs(load_defaults()["validate"]["reuse_baseline"], True)


class AfterAReviewerTestCommit(RepoCase):
    """The baseline passed, then the reviewer committed a test file (AC-1's reason)."""

    with_remote = False

    def ctx(self, validate):
        return types.SimpleNamespace(
            repo_root=self.repo,
            head_sha=git(["rev-parse", "HEAD"], self.repo).strip(),
            cfg=types.SimpleNamespace(
                validate=validate,
                project=types.SimpleNamespace(test_dir="tests", platforms=["linux"]),
            ),
        )

    def test_the_own_configuration_brings_the_suite_back(self):
        state = State()
        state.baseline_sha = git(["rev-parse", "HEAD"], self.repo).strip()
        path = os.path.join(self.repo, "tests", "test_review_x.py")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write("# a reviewer test\n")
        git(["add", "--", "tests/test_review_x.py"], self.repo)
        message = "test: review tests (round 1)\n\nRevali-Round: 1\n"
        git(["commit", "-q", "-m", message], self.repo)
        # with the key on (the default) this history lets validation leave the suite out ...
        default = types.SimpleNamespace(reuse_baseline=True)
        self.assertEqual(baseline_reusable(self.ctx(default), state), state.baseline_sha)
        # ... AC-1: with this repository's own [validate] table it does not
        self.assertEqual(baseline_reusable(self.ctx(own_config().validate), state), "")


if __name__ == "__main__":
    unittest.main()
