"""feature/reviewer-test-edits: what `revali preflight` prints for each edited test file of an
earlier Reviewer (AC-1 to AC-8). Every case is a file of its own, so one preflight judges all
the cases of a test."""

import os
import re
import unittest
from unittest import mock

from revali import EXIT_OK, gitops
from revali.procs import ProcTimeout
from tests.helpers import RepoCase, git, run_cli

ALONE = "no approval needed"
ASK = "ask the user"

CLASS_STYLE = '''"""Totals."""

import unittest

from calc import add, scale, total


class Totals(unittest.TestCase):
    def setUp(self):
        self.items = [1, 2]

    def test_sum(self):
        # two numbers
        got = add(1, 2)
        self.assertEqual(
            got,
            3,
        )

    def test_total(self):
        got = total(self.items)
        scaled = scale(value=got, factor=got)
        self.assertTrue(got)
        self.assertLess(got, scaled)
'''

PYTEST_STYLE = """import pytest

from calc import run


@pytest.fixture
def strict():
    return run("strict")


@pytest.fixture
def lenient():
    return run("lenient")


def test_mode(strict):
    assert strict.ok
"""

LAST = "        self.assertTrue(got)\n        self.assertLess(got, scaled)\n"
MORE = "\n    def test_more(self):\n        self.assertEqual(add(5, 5), 10)\n"


def edit(old, new, source=CLASS_STYLE):
    assert old in source, old
    return source.replace(old, new)


class EditLines(RepoCase):
    def verdicts(self, cases):
        """{topic: what preflight says} after `cases`, {topic: (on the base, on the branch)};
        None on the branch deletes the file."""
        git(["checkout", "-q", "main"], self.repo)
        for topic, (old, _) in cases.items():
            self.write("tests/test_review_%s.py" % topic, old)
        self.commit_all("tests of earlier Reviewers")
        git(["push", "-q", "origin", "main"], self.repo)
        git(["checkout", "-q", "feature/mul"], self.repo)
        git(["merge", "-q", "--no-edit", "main"], self.repo)
        for topic, (_, new) in cases.items():
            path = "tests/test_review_%s.py" % topic
            if new is None:
                os.remove(os.path.join(self.repo, path))
            else:
                self.write(path, new)
        self.commit_all("edit them")
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)  # AC-8: whatever the lines say
        found = re.findall(r"tests/test_review_(\w+)\.py: ((?:%s|%s).*)" % (ALONE, ASK), out)
        self.assertEqual(len(found), len(dict(found)), out)
        return dict(found)

    def test_each_kind_of_edit(self):
        alone = {
            "comment": edit("# two numbers", "# one and two"),
            "layout": edit("(\n            got,\n            3,\n        )", "(got, 3)"),
            "imports": edit("import unittest\n", "import sys\nimport unittest\n"),
            "localname": edit("got", "answer"),
            "newtest": CLASS_STYLE + MORE,
            # the function has another name everywhere in the file, the old one is gone
            "callrenamed": edit("add", "plus"),
        }
        ask = {
            "laterline": (edit("            3,\n", "            4,\n"), "assertion"),
            "dropped": (edit("        self.assertTrue(got)\n", ""), "assertion"),
            "swapped": (edit(LAST, "".join(LAST.splitlines(True)[::-1])), "assertion"),
            "testgone": (CLASS_STYLE[: CLASS_STYLE.index("\n    def test_total")], "test_total"),
            "testrenamed": (edit("def test_sum", "def test_add"), "test_sum"),
            "skipped": (
                edit("    def test_sum", '    @unittest.skip("later")\n    def test_sum'),
                "skip",
            ),
            "mayfail": (
                edit("    def test_sum", "    @unittest.expectedFailure\n    def test_sum"),
                "expected failure",
            ),
            "number": (edit("add(1, 2)", "add(1, 5)"), "literal"),
            "fixturedata": (edit("[1, 2]", "[1, 3]"), "literal"),
            "broken": ("def broken(:\n", "Python"),
            "deleted": (None, "deleted"),
        }
        cases = {topic: (CLASS_STYLE, new) for topic, new in alone.items()}
        cases.update({topic: (CLASS_STYLE, new) for topic, (new, _) in ask.items()})
        cases["untouched"] = (CLASS_STYLE, CLASS_STYLE)
        # a fixture of the file renamed together with the parameter that asks for it
        severe = edit("(strict)", "(severe)", edit("strict.ok", "severe.ok", PYTEST_STYLE))
        cases["fixturerenamed"] = (PYTEST_STYLE, edit("def strict(", "def severe(", severe))
        said = self.verdicts(cases)
        for topic in [*alone, "fixturerenamed"]:
            with self.subTest(topic):
                self.assertEqual(said.get(topic), ALONE)
        for topic, (_, word) in ask.items():
            with self.subTest(topic):
                self.assertTrue(said.get(topic, "").startswith(ASK), said.get(topic))
                self.assertIn(word, said[topic])
        self.assertNotIn("untouched", said)

    def test_edits_that_change_what_is_checked_without_touching_an_assertion(self):
        new = '\n\ndef test_new():\n    assert run("x")\n'
        skipif = new.replace("def", '@pytest.mark.skipif(True, reason="later")\ndef')
        teardown = "\n    def tearDown(self):\n        self.assertEqual(self.items, [1, 2])\n"
        checked = CLASS_STYLE + teardown
        asks = PYTEST_STYLE + "\n\ndef test_place(tmp_path):\n    assert tmp_path\n"
        cases = {
            # both functions are imported before and after: another one is called, none renamed
            "othercall": (CLASS_STYLE, edit("got = add(1, 2)", "got = total(1, 2)")),
            "otherkeyword": (
                edit("factor=got", "factor=self.items"),
                edit("value=got, factor=got", "factor=got, value=self.items"),
            ),
            # unittest no longer calls it, so the assertion in it never runs
            "hookrenamed": (checked, edit("def tearDown", "def check_items", checked)),
            # and a helper nobody called now runs after every test
            "hookmade": (edit("def tearDown", "def check_items", checked), checked),
            # a pytest parameter names the fixture the test gets, here one pytest itself has
            "builtinfixture": (asks, edit("tmp_path", "tmpdir", asks)),
            "otherfixture": (
                PYTEST_STYLE,
                edit(
                    "def test_mode(strict):\n    assert strict.ok",
                    "def test_mode(lenient):\n    assert lenient.ok",
                    PYTEST_STYLE,
                ),
            ),
            "newskipif": (PYTEST_STYLE, PYTEST_STYLE + skipif),
        }
        said = self.verdicts(cases)
        for topic in cases:
            with self.subTest(topic):
                self.assertTrue(said.get(topic, "").startswith(ASK), said.get(topic))

    def test_a_file_of_this_branch_that_is_not_python(self):
        line = 'test_dir = "tests"\n'
        config = self.read("revali.toml")
        self.assertIn(line, config)
        self.write(
            "revali.toml",
            config.replace(line, line + 'test_file_pattern = "check_{topic}.sh"\n', 1),
        )
        self.write("tests/check_mul.sh", "true\n")
        self.commit_all("test: reviewer tests\n\nRevali-Round: 1")
        self.write("tests/check_mul.sh", "# only a comment\ntrue\n")
        self.commit_all("comment it")
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertRegex(out, r"tests/check_mul\.sh: ask the user: .*Python")

    def test_a_git_call_that_times_out_stops_nothing(self):
        timeout = ProcTimeout("timed out after 120s: git")
        with mock.patch.object(gitops, "trailer_commits", side_effect=timeout):
            code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)


if __name__ == "__main__":
    unittest.main()
