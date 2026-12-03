"""Reviewer acceptance tests for feature/guard-tests, the validation side: the files listed in
`[validate] guard_tests` follow the reviewer's files in new_test's `{files}`, each once, on
every listed platform, whether validation reuses the baseline or runs `test` (AC-1); an empty
list, or a round without a reviewer file, leaves the commands as they were (AC-2); the smoke
run and the base rerun name the reviewer's files only (AC-4); the validate log line and the
tests.md section name the guards that were added (AC-5).

Black box through `revali run --foreground` with the fake gh, claude and runner: the fake
runner records the command of every step of every sandbox session."""

import json
import re
import unittest

from revali import EXIT_ACTION, EXIT_OK
from tests.fixtures.make_sample_repo import LOCAL_TEST, toml_str
from tests.helpers import RepoCase, approve_response, claude_entry, run_cli

RDIR = ".revali/feature__mul"
LOGS = RDIR + "/logs"
REVIEWER_FILE = "tests/test_review_mul.py"
REGISTRY = "tests/test_registry.py"
LAYOUT = "tests/checks/test_layout.py"
GUARD_TEXT = """import unittest


class Registered(unittest.TestCase):
    def test_every_test_file_is_registered(self):
        pass
"""
WINDOWS_TABLE = """
[validate.windows]
runner = "ssh"
host = "winbox"
test = %s
new_test = "win-new {files}"
""" % toml_str(LOCAL_TEST)


def finding():
    return {
        "id": "F1",
        "file": "src/calc.py",
        "line": 3,
        "severity": "high",
        "kind": "correctness",
        "text": "mul ignores negative numbers",
        "suggestion": "handle them",
    }


def no_tests_response():
    return approve_response(
        tests=[],
        not_testable=[
            {"ac": "AC-1", "reason": "covered by the existing suite"},
            {"ac": "AC-2", "reason": "covered by the existing suite"},
        ],
    )


def diagnoser():
    data = {
        "summary": "the registration guard does not list the new test file",
        "cause": "test",
        "introduced_by": "branch",
        "failures": [
            {
                # no path here: the section must name the guard file on its own account
                "test": "Registered.test_every_test_file_is_registered",
                "cause": "test",
                "introduced_by": "branch",
                "note": "not registered",
            }
        ],
        "recommendation": "register the file",
    }
    return claude_entry(data, write_tests=False)


class GuardRunCase(RepoCase):
    """The fixture with two committed guard files and `new_test = "run-new {files}"`."""

    def setUp(self):
        super().setUp()
        self.write(REGISTRY, GUARD_TEXT)
        self.write(LAYOUT, GUARD_TEXT)
        toml, n = re.subn(
            r"^new_test = .*$", 'new_test = "run-new {files}"', self.read("revali.toml"), flags=re.M
        )
        self.assertEqual(n, 1, toml)
        self.write("revali.toml", toml)
        self.commit_all("guards and a new_test that names its files")

    def validate_keys(self, **keys):
        """Add the keys to the fixture's [validate] table and commit."""
        toml = self.read("revali.toml")
        self.assertIn("[validate]\n", toml)
        lines = "".join("%s = %s\n" % (k, json.dumps(v)) for k, v in keys.items())
        self.write("revali.toml", toml.replace("[validate]\n", "[validate]\n" + lines, 1))
        self.commit_all("configure validation")

    def go(self, expected):
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, expected, out)
        self.assertNotIn("Traceback", out)
        return out

    def sessions(self):
        return self.fake_calls("runner")

    def session(self, label):
        found = [c for c in self.sessions() if c["label"] == label]
        self.assertEqual(len(found), 1, [c["label"] for c in self.sessions()])
        return found[0]

    def new_test(self, label):
        return self.session(label)["cmds"].get("new_test")

    def validation_section(self, number=1):
        text = self.read(RDIR + "/tests.md")
        marker = "## Validation %d" % number
        self.assertIn(marker, text)
        return text.split(marker, 1)[1].split("\n## ", 1)[0]

    def validate_lines(self):
        log = self.read(LOGS + "/revali.log")
        return [ln for ln in log.splitlines() if "] validate: " in ln]


class GuardsFollowTheReviewerFiles(GuardRunCase):
    """AC-1, AC-5"""

    def test_with_the_baseline_reused_they_run_after_the_reviewer_files(self):
        self.validate_keys(guard_tests=[REGISTRY, LAYOUT])
        self.claude(claude_entry())
        self.go(EXIT_OK)
        # the premise: validation left `test` out, the case the guards exist for
        self.assertEqual(self.session("validate-r1")["steps"], ["new_test"])
        # AC-1: after the reviewer's file, in the order listed
        self.assertEqual(
            self.new_test("validate-r1"), "run-new %s %s %s" % (REVIEWER_FILE, REGISTRY, LAYOUT)
        )
        # AC-4: the smoke run of the review stage names the reviewer's file only
        self.assertEqual(self.new_test("smoke-r1-1"), "run-new " + REVIEWER_FILE)
        # AC-5: one validate line of the log and the tests.md section name both guards
        lines = self.validate_lines()
        self.assertTrue(any(REGISTRY in ln and LAYOUT in ln for ln in lines), lines)
        section = self.validation_section()
        self.assertIn(REGISTRY, section)
        self.assertIn(LAYOUT, section)

    def test_with_the_suite_run_they_are_added_as_well(self):
        self.validate_keys(guard_tests=[REGISTRY], reuse_baseline=False)
        self.claude(claude_entry())
        self.go(EXIT_OK)
        self.assertEqual(self.session("validate-r1")["steps"], ["test", "new_test"])
        self.assertEqual(self.new_test("validate-r1"), "run-new %s %s" % (REVIEWER_FILE, REGISTRY))
        self.assertIn(REGISTRY, self.validation_section())

    def test_a_guard_that_is_a_reviewer_file_is_named_once_after_a_fix_round(self):
        """Round 1 asks for changes and commits its test file; the author's fix commit lists
        that file and the registry as guards; round 2 approves. The validation that follows
        runs the suite (an author commit came after the baseline) and names the reviewer's
        file once, then the guard that is not one of the reviewer's files."""
        cr = approve_response(verdict="CHANGES_REQUESTED", findings=[finding()])
        ok = approve_response(
            previous_findings=[{"id": "F1", "status": "resolved", "note": "fixed"}]
        )
        self.claude(claude_entry(cr), claude_entry(ok, write_tests=False))
        self.go(EXIT_ACTION)
        self.write("src/calc.py", self.read("src/calc.py") + "\n# handles negatives\n")
        self.validate_keys(guard_tests=[REVIEWER_FILE, REGISTRY])  # commits the fix with it
        self.write(RDIR + "/response-1.md", "- F1: fixed in the last commit\n")
        self.go(EXIT_OK)
        self.assertEqual(self.session("validate-r2")["steps"], ["test", "new_test"])
        self.assertEqual(self.new_test("validate-r2"), "run-new %s %s" % (REVIEWER_FILE, REGISTRY))

    def test_every_listed_platform_gets_them(self):
        toml = self.read("revali.toml")
        listed = toml.replace('platforms = ["linux"]', 'platforms = ["linux", "windows"]')
        self.assertNotEqual(listed, toml, "fixture platforms line not found")
        self.write("revali.toml", listed + WINDOWS_TABLE)
        self.validate_keys(guard_tests=[REGISTRY])
        self.claude(claude_entry())
        self.go(EXIT_OK)
        self.assertEqual(
            self.new_test("validate-r1-linux"), "run-new %s %s" % (REVIEWER_FILE, REGISTRY)
        )
        self.assertEqual(
            self.new_test("validate-r1-windows"), "win-new %s %s" % (REVIEWER_FILE, REGISTRY)
        )
        self.assertTrue(any(REGISTRY in ln for ln in self.validate_lines()))
        self.assertIn(REGISTRY, self.validation_section())


class NothingChangesWithoutThem(GuardRunCase):
    """AC-2"""

    def test_an_empty_list_leaves_the_commands_as_they_were(self):
        self.validate_keys(guard_tests=[])
        self.claude(claude_entry())
        self.go(EXIT_OK)
        self.assertEqual(
            self.session("validate-r1")["cmds"], {"new_test": "run-new " + REVIEWER_FILE}
        )
        self.assertEqual(self.new_test("smoke-r1-1"), "run-new " + REVIEWER_FILE)
        for call in self.sessions():
            for cmd in call["cmds"].values():
                self.assertNotIn(REGISTRY, cmd, call["label"])
        self.assertFalse([ln for ln in self.validate_lines() if "guard" in ln])
        self.assertNotIn("guard", self.validation_section())

    def test_a_round_without_a_reviewer_file_runs_no_guard(self):
        self.validate_keys(guard_tests=[REGISTRY])
        self.claude(claude_entry(no_tests_response(), write_tests=False))
        self.go(EXIT_OK)
        # new_test is skipped as before, and the guard with it: no validation session at all
        self.assertEqual([c for c in self.sessions() if c["label"].startswith("validate")], [])
        for call in self.sessions():
            for cmd in call["cmds"].values():
                self.assertNotIn(REGISTRY, cmd, call["label"])
        self.assertFalse([ln for ln in self.validate_lines() if REGISTRY in ln])
        self.assertNotIn(REGISTRY, self.validation_section())


class TheBaseRerunLeavesThemOut(GuardRunCase):
    """AC-4, AC-5"""

    def test_a_failed_validation_reruns_the_reviewer_files_alone_on_base(self):
        self.validate_keys(guard_tests=[REGISTRY])
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        self.claude(claude_entry(), diagnoser())
        self.go(EXIT_ACTION)
        self.assertEqual(self.new_test("validate-r1"), "run-new %s %s" % (REVIEWER_FILE, REGISTRY))
        # AC-4: neither the base rerun nor the smoke run names the guard
        self.assertEqual(self.new_test("base-r1"), "run-new " + REVIEWER_FILE)
        self.assertEqual(self.new_test("smoke-r1-1"), "run-new " + REVIEWER_FILE)
        # AC-5: the section of the failed validation says which guard ran with the new tests
        section = self.validation_section()
        self.assertIn("FAIL", section.splitlines()[0])
        self.assertIn(REGISTRY, section)
        self.assertTrue(any(REGISTRY in ln for ln in self.validate_lines()))


if __name__ == "__main__":
    unittest.main()
