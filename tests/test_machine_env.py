"""What of the machine's own environment a test built on `RepoCase` keeps (PR #182 F1, F3)."""

import os
import unittest
from unittest import mock

from revali import gitops
from tests.helpers import RepoCase

GIT_SETTING = {
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "safe.directory",
    "GIT_CONFIG_VALUE_0": "*",
}


class MachinesGitSettings(RepoCase):
    def setUp(self):
        machine = mock.patch.dict(os.environ, GIT_SETTING)
        machine.start()
        self.addCleanup(machine.stop)  # after RepoCase has put its own environment back
        super().setUp()

    def test_a_git_setting_goes_as_a_set(self):
        """GIT_CONFIG_KEY_0 reads as a credential's name; git stops when only the count and
        the value are left"""
        self.assertEqual([name for name in GIT_SETTING if name in os.environ], [])
        self.assertTrue(gitops.repo_root(self.repo))


if __name__ == "__main__":
    unittest.main()
