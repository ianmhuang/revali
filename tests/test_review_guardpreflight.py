"""Reviewer acceptance tests for feature/guard-tests, the refusals (AC-3) and the shipped
toml files (AC-6): `revali preflight`, `run --dry-run` and `revali run` stop with exit 1 and
name the key and the entry when a `[validate] guard_tests` entry is not a string, is absolute,
leaves the repository or names no file in HEAD, and when guards are listed while a listed
platform's new_test has no `{files}`; defaults.toml and templates/revali.toml list the key
with an empty list.

Black box through the CLI with the fake gh, claude and runner. The run is started with
`--foreground`, the form the detached `revali run` starts and reports through `wait`."""

import json
import os
import re
import tomllib
import unittest

from revali import EXIT_ERROR, EXIT_OK
from tests.fixtures.make_sample_repo import LOCAL_TEST, toml_str
from tests.helpers import RepoCase, claude_entry, git, run_cli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = "guard_tests"
REGISTRY = "tests/test_registry.py"
LAYOUT_DIR = "tests/checks"
LAYOUT = LAYOUT_DIR + "/test_layout.py"
GUARD_TEXT = """import unittest


class Registered(unittest.TestCase):
    def test_every_test_file_is_registered(self):
        pass
"""
COMMANDS = (["preflight"], ["run", "--dry-run"], ["run", "--foreground"])


WINDOWS_TABLE = """
[validate.windows]
runner = "ssh"
host = "winbox"
test = %s
new_test = %s
"""


def windows_table(new_test):
    return WINDOWS_TABLE % (toml_str(LOCAL_TEST), toml_str(new_test))


class RefusalCase(RepoCase):
    """The fixture with committed guard files and `new_test = "run-new {files}"`."""

    def setUp(self):
        super().setUp()
        self.write(REGISTRY, GUARD_TEXT)
        self.write(LAYOUT, GUARD_TEXT)
        self.commit_all("add the guards")
        self.set_new_test("run-new {files}")
        self.claude(claude_entry())

    def set_new_test(self, command):
        toml, n = re.subn(
            r"^new_test = .*$",
            "new_test = %s" % toml_str(command),
            self.read("revali.toml"),
            flags=re.M,
        )
        self.assertEqual(n, 1, toml)
        self.write("revali.toml", toml)
        self.commit_all("set new_test")

    def set_guards(self, guards):
        """Set `[validate] guard_tests`, replacing what an earlier call set, and commit."""
        toml = re.sub(r"(?m)^guard_tests = .*\n", "", self.read("revali.toml"))
        self.assertIn("[validate]\n", toml)
        line = "%s = %s\n" % (KEY, json.dumps(guards))
        self.write("revali.toml", toml.replace("[validate]\n", "[validate]\n" + line, 1))
        self.commit_all("list the guards")

    def assert_refused(self, *needles):
        """Each command stops with exit 1 naming the key and `needles`; the run started no
        sandbox session and no reviewer, and pushed nothing."""
        for args in COMMANDS:
            with self.subTest(args=args):
                code, out = run_cli(args)
                self.assertEqual(code, EXIT_ERROR, out)
                self.assertNotIn("Traceback", out)
                self.assertIn(KEY, out)
                for needle in needles:
                    self.assertIn(needle, out)
        self.assertEqual(self.fake_calls("runner"), [])
        self.assertEqual(self.fake_calls("claude"), [])
        self.assertEqual(git(["ls-remote", "--heads", "origin", "feature/mul"], self.repo), "")

    def assert_accepted(self):
        for args in (["preflight"], ["run", "--dry-run"]):
            with self.subTest(args=args):
                code, out = run_cli(args)
                self.assertEqual(code, EXIT_OK, out)


class EntriesThatAreNotFilesOfTheRepository(RefusalCase):
    def test_an_entry_that_is_not_a_string(self):
        self.set_guards([REGISTRY, 424242])
        self.assert_refused("424242")

    def test_an_absolute_path(self):
        for entry in ("/abs/test_registry.py", "C:/abs/test_registry.py"):
            with self.subTest(entry=entry):
                self.set_guards([entry])
                self.assert_refused(entry)

    def test_a_path_that_leaves_the_repository(self):
        for entry in ("../test_registry.py", "tests/../../test_registry.py"):
            with self.subTest(entry=entry):
                self.set_guards([entry])
                self.assert_refused(entry)

    def test_a_path_head_does_not_hold(self):
        self.set_guards([REGISTRY, "tests/test_absent.py"])
        self.assert_refused("tests/test_absent.py")

    def test_a_file_on_disk_that_head_does_not_hold(self):
        # ignored by the fixture's .gitignore: on disk, the tree still clean, not in HEAD
        self.write(".venv/test_registry.py", GUARD_TEXT)
        self.set_guards([".venv/test_registry.py"])
        self.assert_refused(".venv/test_registry.py")

    def test_a_directory_is_not_a_file(self):
        self.set_guards([LAYOUT_DIR])
        self.assert_refused(LAYOUT_DIR)

    def test_guards_head_holds_are_accepted(self):
        """The control for the refusals above: the same commands pass with entries that are
        files in HEAD."""
        self.set_guards([REGISTRY, LAYOUT])
        self.assert_accepted()


class ANewTestWithoutFiles(RefusalCase):
    def test_guards_with_nothing_to_add_them_to(self):
        self.set_new_test("run-new tests")
        self.set_guards([])
        self.assert_accepted()  # without guards the command is fine as written
        self.set_guards([REGISTRY])
        self.assert_refused("new_test")

    def test_a_later_listed_platform_without_files(self):
        toml = self.read("revali.toml")
        listed = toml.replace('platforms = ["linux"]', 'platforms = ["linux", "windows"]')
        self.assertNotEqual(listed, toml, "fixture platforms line not found")
        self.write("revali.toml", listed + windows_table("win-new"))
        self.set_guards([])
        self.assert_accepted()
        self.set_guards([REGISTRY])
        self.assert_refused("new_test")


class TheShippedTomlFilesListTheKey(unittest.TestCase):
    """AC-6, the two toml files: the key is there, with the empty default."""

    def test_defaults_and_template(self):
        for name in ("defaults.toml", os.path.join("templates", "revali.toml")):
            with self.subTest(file=name):
                with open(os.path.join(ROOT, name), "rb") as fh:
                    table = tomllib.load(fh)
                self.assertEqual(table["validate"].get(KEY), [])


if __name__ == "__main__":
    unittest.main()
