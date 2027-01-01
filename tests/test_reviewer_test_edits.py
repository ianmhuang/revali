"""Preflight says which edits to an earlier Reviewer's tests need the user's approval."""

import os
import unittest
from unittest import mock

from revali import EXIT_OK, gitops, readynotes, testedits
from revali.procs import ProcError
from tests.helpers import ROOT, RepoCase, approve_response, claude_entry, git, run_cli

OLD = '''"""What the calculator does."""

import os
import unittest
from unittest import mock

from calc import add, total

LIMIT = 3


def build(size):
    return [1] * size


class Adds(unittest.TestCase):
    def setUp(self):
        self.items = build(2)

    def test_sum(self):
        # two numbers
        result = add(1, 2)
        self.assertEqual(
            result,
            3,
            "the sum",
        )
        self.assertTrue(result < LIMIT + 1)

    def test_total(self):
        got = total(self.items)
        other = total([])
        with mock.patch.object(os, "getcwd"):
            self.assertEqual(got, 2)
        with self.assertRaises(ValueError):
            total(None)
        self.assertNotEqual(got, other)
'''


def edit(*pairs, source=OLD):
    for old, new in pairs:
        assert old in source, old
        source = source.replace(old, new)
    return source


class Judged(unittest.TestCase):
    def check(self, cases, said):
        for name, source in cases.items():
            with self.subTest(name):
                reason = testedits.reason(OLD, source)
                if said:
                    self.assertIn(said, reason)
                else:
                    self.assertEqual(reason, "")

    def test_edits_that_leave_the_checks_alone(self):
        test = "    def test_more(self):\n        self.assertEqual(add(5, 5), 10)\n"
        self.check(
            {
                "nothing": OLD,
                "a comment": edit(("# two numbers", "# 1 and 2")),
                "a docstring": edit(("What the calculator does.", "The calculator.")),
                "line breaks": edit(
                    (
                        '(\n            result,\n            3,\n            "the sum",\n        )',
                        '(result, 3, "the sum")',
                    )
                ),
                "quotes": edit(('"the sum"', "'the sum'")),
                "CRLF": OLD.replace("\n", "\r\n"),
                "an import more": edit(("import os\n", "import os\nimport sys\n")),
                "imports in another order": edit(
                    ("import os\nimport unittest", "import unittest\nimport os")
                ),
                "the module moved": edit(("from calc import", "from pkg.calc import")),
                "the function renamed": edit(
                    ("import add,", "import plus,"), ("= add(", "= plus(")
                ),
                "called through the module": edit(
                    ("from calc import add, total", "import calc\nfrom calc import total"),
                    ("= add(", "= calc.add("),
                ),
                "a local name": edit(("result", "answer")),
                "a helper": edit(("build", "make")),
                "a constant's name": edit(("LIMIT", "MOST")),
                "an attribute of the test": edit(("self.items", "self.rows")),
                "a parameter": edit(("size", "count")),
                "a test more": OLD + "\n" + test,
                "a test more in front": edit(("    def test_sum", test + "\n    def test_sum")),
                "a class more": OLD + "\n\nclass More(unittest.TestCase):\n" + test,
                "a function more": OLD + "\n\ndef extra():\n    return 1\n",
                "a constant more": edit(("LIMIT = 3\n", "LIMIT = 3\nSIZES = (1, 2)\n")),
                "the tests in another order": OLD[: OLD.index("    def test_sum")]
                + OLD[OLD.index("    def test_total") :]
                + "\n"
                + OLD[OLD.index("    def test_sum") : OLD.index("    def test_total")],
            },
            "",
        )

    def test_an_assertion(self):
        first = "        self.assertTrue(result < LIMIT + 1)\n"
        self.check(
            {
                "only a later line of it": edit(("            3,\n", "            4,\n")),
                "its message": edit(('"the sum"', '"sum"')),
                "another assertion": edit(("assertTrue", "assertFalse")),
                "removed": edit((first, "")),
                "one more": edit((first, first * 2)),
                "its operator": edit(("result < LIMIT", "result <= LIMIT")),
                "compared with itself": edit(
                    ("assertNotEqual(got, other)", "assertNotEqual(got, got)")
                ),
                "another exception": edit(("assertRaises(ValueError)", "assertRaises(Exception)")),
                "another known name": edit(
                    ("self.assertEqual(got, 2)", "self.assertEqual(other, 2)")
                ),
                "into a comment": edit((first, "        # " + first.strip() + "\n")),
                "two in another order": edit(
                    (
                        OLD[OLD.index("        self.assertEqual(\n") : OLD.index(first)] + first,
                        first + '        self.assertEqual(result, 3, "the sum")\n',
                    )
                ),
            },
            "assertion",
        )

    def test_a_bare_assert_and_what_it_reads(self):
        old = (
            "from m import run\n\n\ndef test_it():\n    got = run()\n    assert got.errors == []\n"
        )
        for new in (
            old.replace("got.errors", "got.warnings"),
            old.replace("== []", "!= []"),
            old.replace("    assert got.errors == []\n", "    got\n"),
        ):
            self.assertIn("assertion", testedits.reason(old, new))
        self.assertEqual(testedits.reason(old, old.replace("got", "answer")), "")
        # a name outside the assertions
        old = old.replace("run()", "m.run()")
        self.assertEqual(testedits.reason(old, old.replace("m.run()", "m.start()")), "")

    def test_a_name_that_becomes_another_known_one(self):
        """review-1 F1: a rename is one to one over the file, also outside the assertions."""
        old = (
            "import fake\nimport calc\nfrom calc import add, total\n\n\ndef test_it():\n"
            "    got = add(1, 2)\n    more = calc.scale(value=got, factor=more_of)\n"
            "    page = calc.first.body\n    last = calc.second.text\n"
            "    data = dict(left=1)\n    assert got and more and page and last and data\n"
        )
        for name, before, after in (
            ("an imported function", "= add(", "= total("),
            ("another function of the module", "= add(", "= calc.total("),
            ("the same name of another module", "= add(", "= fake.add("),
            ("another module", "calc.scale", "fake.scale"),
            ("keywords swapped", "value=got, factor=", "factor=got, value="),
            ("an attribute in use", "first.body", "first.text"),
            ("a builtin", "= add(", "= max("),
            ("a key", "left=1", "right=1"),
        ):
            with self.subTest(name):
                self.assertNotEqual(testedits.reason(old, old.replace(before, after)), "")
        for before, after in (("scale", "grow"), ("factor", "times"), (".body", ".content")):
            with self.subTest(after):
                self.assertEqual(testedits.reason(old, old.replace(before, after)), "")

    def test_a_hook_is_not_a_helper(self):
        """review-1 F2"""
        for hook in ("tearDown", "setUp", "setUpClass", "run"):
            old = OLD + "\n    def %s(self):\n        self.assertTrue(self.items)\n" % hook
            old = old.replace("    def setUp(self):\n        self.items = build(2)\n\n", "")
            with self.subTest(hook):
                self.assertNotEqual(testedits.reason(old, old.replace(hook, "check_items")), "")
                self.assertNotEqual(testedits.reason(old.replace(hook, "check_items"), old), "")
        for hook, other in (
            ("def setUpModule():\n    pass\n", "def prepare():\n    pass\n"),
            ("pytestmark = MARKS\n", "marks = MARKS\n"),
        ):
            self.assertNotEqual(testedits.reason(OLD + "\n\n" + hook, OLD + "\n\n" + other), "")

    def test_a_parameter_that_names_a_fixture(self):
        """review-1 F4"""
        old = (
            "import pytest\n\n\n@pytest.fixture\ndef strict():\n    return 1\n\n\n"
            "@pytest.fixture\ndef lenient():\n    return 2\n\n\n"
            "def test_mode(strict):\n    assert strict\n\n\n"
            "def test_tmp(tmp_path):\n    assert tmp_path\n"
        )
        mode = "def test_mode(strict):\n    assert strict"
        for before, after in ((mode, mode.replace("strict", "lenient")), ("tmp_path", "tmpdir")):
            with self.subTest(after):
                self.assertNotEqual(testedits.reason(old, old.replace(before, after)), "")
        self.assertEqual(testedits.reason(old, old.replace("strict", "severe")), "")

    def test_a_property_with_its_setter(self):
        old = (
            "class Box:\n    @property\n    def size(self):\n        return self.n\n\n"
            "    @size.setter\n    def size(self, n):\n        self.n = n\n\n\n" + OLD
        )
        self.assertEqual(testedits.reason(old, old.replace("# two numbers", "# 1, 2")), "")
        self.assertNotEqual(testedits.reason(old, old.replace("self.n = n", "self.m = n")), "")

    def test_a_checker_of_the_file_is_an_assertion_too(self):
        old = (
            "from h import Base\n\n\ndef fine(r):\n    assert r.ok\n\n\nclass T(Base):\n"
            "    def test_it(self):\n        r = self.go()\n        fine(r.first)\n"
        )
        self.assertIn("assertion", testedits.reason(old, old.replace("r.first", "r.second")))
        for name, new in (("fine", "check"), ("self.go", "self.start"), ("Base", "Case")):
            with self.subTest(name):
                self.assertEqual(testedits.reason(old, old.replace(name, new)), "")

    def test_an_assertion_that_no_longer_counts(self):
        line = "        self.assertTrue(result < LIMIT + 1)\n"
        inner = "    " + line
        for name, new in (
            (
                "its failure is caught",
                "        try:\n%s        except Exception:\n            pass\n",
            ),
            ("in a function nobody calls", "        def later():\n%s"),
            ("in a loop over nothing", "        for _ in []:\n%s"),
        ):
            with self.subTest(name):
                self.assertNotEqual(testedits.reason(OLD, edit((line, new % inner))), "")
        for late in ("Adds.test_sum = None\n", "del Adds\n", "Adds = 1\n"):
            self.assertNotEqual(testedits.reason(OLD, OLD + "\n\n" + late), "")

    def test_a_test_that_is_gone(self):
        for name, source, test in (
            ("renamed", edit(("def test_sum", "def test_add")), "Adds.test_sum"),
            ("no test any more", edit(("def test_sum", "def check_sum")), "Adds.test_sum"),
            ("removed", OLD[: OLD.index("    def test_total")], "Adds.test_total"),
            ("its class renamed", edit(("class Adds", "class Sums")), "Adds.test_sum"),
        ):
            with self.subTest(name):
                self.assertEqual(
                    testedits.reason(OLD, source), "the test %s is removed or renamed" % test
                )
        again = OLD + "\n    def test_sum(self):\n        pass\n"
        self.assertIn("test_sum", testedits.reason(OLD, again))

    def test_a_skip(self):
        def over(line):
            return edit(("    def test_sum", "    %s\n    def test_sum" % line))

        self.check(
            {
                "always": over('@unittest.skip("later")'),
                "on a condition": over('@unittest.skipIf(os.name == "nt", "later")'),
                "expected to fail": over("@unittest.expectedFailure"),
                "pytest": over("@pytest.mark.xfail"),
                "pytest, on a condition": over("@pytest.mark.skipif(True, reason='later')"),
                "in the test": edit(
                    ("        # two numbers\n", '        self.skipTest("later")\n')
                ),
                "raised": edit(("        # two numbers\n", "        raise unittest.SkipTest\n")),
                "the whole file": edit(
                    ("LIMIT = 3\n", "LIMIT = 3\npytestmark = pytest.mark.skip\n")
                ),
                "on a new test": OLD
                + "\n    @unittest.skip('later')\n    def test_new(self):\n        pass\n",
            },
            "skip",
        )

    def test_a_literal(self):
        self.check(
            {
                "a number": edit(("add(1, 2)", "add(2, 1)")),
                "a string": edit(('"getcwd"', '"getcwdb"')),
                "a constant": edit(("LIMIT = 3", "LIMIT = 30")),
                "none": edit(("total(None)", "total(False)")),
                "in setUp": edit(("build(2)", "build(3)")),
                "another type": edit(("add(1, 2)", "add(1, 2.0)")),
            },
            "literal",
        )

    def test_other_code(self):
        self.check(
            {
                "a statement more": edit(
                    (
                        "        other = total([])\n",
                        "        other = total([])\n        got += other\n",
                    )
                ),
                "an assertion under a condition": edit(
                    (
                        "        self.assertTrue(result < LIMIT + 1)\n",
                        "        if result:\n            self.assertTrue(result < LIMIT + 1)\n",
                    )
                ),
                "an early end": edit(("        # two numbers\n", "        return\n")),
                "an argument less": edit(("total([])", "total()")),
                "setUp removed": edit(
                    ("    def setUp(self):\n        self.items = build(2)\n\n", "")
                ),
                "setUp added to a class": OLD + "\n    def tearDown(self):\n        pass\n",
                "a fixture of the module": OLD + "\n\ndef setUpModule():\n    pass\n",
                "a function that hides an import": OLD + "\n\ndef add(a, b):\n    return a + b\n",
                "a class that hides a helper": OLD + "\n\nclass build(list):\n    pass\n",
                "another base": edit(("(unittest.TestCase)", "(Base, unittest.TestCase)")),
            },
            "code",
        )

    def test_what_cannot_be_read(self):
        for old, new in ((OLD, "def broken(:\n"), ("def broken(:\n", OLD), (OLD, "\0")):
            self.assertIn("cannot be read as Python", testedits.reason(old, new))


FIRST = "tests/test_review_first.py"  # an earlier change's, on the base
MINE = "tests/test_mine.py"


class InPreflight(RepoCase):
    def put(self, path, text, message="wip"):
        self.write(path, text)
        self.commit_all(message)

    def said(self):
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        return out

    def test_a_file_on_the_base(self):
        git(["checkout", "-q", "main"], self.repo)
        for name in ("first", "second", "third", "same"):
            self.write("tests/test_review_%s.py" % name, OLD)
        self.write("tests/test_review_page.sh", "true\n")
        self.write(MINE, OLD)
        self.commit_all("earlier tests")
        git(["push", "-q", "origin", "main"], self.repo)
        git(["checkout", "-q", "-"], self.repo)
        git(["merge", "-q", "--no-edit", "main"], self.repo)
        self.assertNotIn("test_review_", self.said())
        self.write(FIRST, edit(("# two numbers", "# 1 and 2")))
        self.write("tests/test_review_second.py", edit(("LIMIT = 3", "LIMIT = 4")))
        self.write(MINE, edit(("LIMIT = 3", "LIMIT = 4")))
        os.remove(os.path.join(self.repo, "tests", "test_review_third.py"))
        self.write("tests/test_review_new.py", OLD)
        self.commit_all("edits")
        out = self.said()
        self.assertIn("  %s: no approval needed\n" % FIRST, out)
        self.assertRegex(out, r"  tests/test_review_second.py: ask the user: .*literal")
        self.assertIn(
            "  tests/test_review_third.py: ask the user: the file is deleted or renamed", out
        )
        for other in (MINE, "test_review_same", "test_review_new"):
            self.assertNotIn(other, out)

    def test_a_file_the_reviewer_wrote_on_this_branch(self):
        path = "tests/test_review_round.py"
        self.put(path, OLD, "test: review tests (round 1)\n\nRevali-Round: 1")
        self.assertNotIn(path, self.said())
        self.put(path, edit(("result", "answer")))
        self.assertIn("  %s: no approval needed\n" % path, self.said())
        self.put(path, edit(("assertTrue", "assertFalse")))
        self.assertRegex(self.said(), r"  %s: ask the user: .*assertion" % path)
        # what the Reviewer itself changed in a later round is not the author's edit
        self.put(
            path, edit(("assertTrue", "assertFalse")) + "\n", "test: round 2\n\nRevali-Round: 2"
        )
        self.assertNotIn(path, self.said())
        git(["rm", "-q", path], self.repo)
        git(["commit", "-q", "-m", "drop it"], self.repo)
        self.assertIn("  %s: ask the user: the file is deleted or renamed" % path, self.said())

    def test_another_language(self):
        config = self.read("revali.toml")
        self.write(
            "revali.toml",
            config.replace("[project]", '[project]\ntest_file_pattern = "review_{topic}.sh"', 1),
        )
        self.put("tests/review_a.sh", "true\n", "test: review tests\n\nRevali-Round: 1")
        self.put("tests/review_a.sh", "# a comment\ntrue\n")
        self.assertRegex(self.said(), r"  tests/review_a.sh: ask the user: .*not Python")

    def test_a_git_failure_stops_nothing(self):
        for error in (gitops.GitError("no\nmore"), ProcError("no\nmore")):  # review-1 F5
            with mock.patch.object(testedits.gitops, "trailer_commits", side_effect=error):
                out = self.said()
            self.assertIn(
                "edits to an earlier Reviewer's test files: not checked this time: no\n", out
            )


class Summary(RepoCase):
    def ready(self, **kw):
        self.claude(claude_entry(**kw))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        return out[out.index("READY TO MERGE") :]

    def test_what_the_tests_did_not_cover(self):
        self.write("src/more.py", "import os  # noqa: F401\nX = 1  # type: ignore\n")
        self.write("docs/more.md", "Write `# noqa` and `@unittest.skip`.\n")
        self.write(
            "tests/test_more.py",
            'import unittest\n\n\nclass More(unittest.TestCase):\n    @unittest.skip("later")\n'
            "    def test_more(self):\n        pass\n",
        )
        self.write(".github/workflows/ci.yml", "on: push\n")
        self.write("ruff.toml", "line-length = 100\n")
        self.write("pyproject.toml", '[project]\nname = "x"\n\n[tool.black]\nline-length = 100\n')
        self.commit_all("more")
        out = self.ready()
        self.assertIn("added by the branch: 1 skip, 2 lint suppressions", out)
        self.assertIn(
            "changed CI workflow and lint configuration: "
            ".github/workflows/ci.yml, pyproject.toml, ruff.toml",
            out,
        )

    def test_the_criteria_without_a_test(self):
        answer = approve_response(
            not_testable=[{"ac": "AC-2", "reason": "needs a real board"}],
        )
        answer["tests"][0]["covers"] = ["AC-1"]
        out = self.ready(data=answer)
        self.assertIn("no test covers:\n    - AC-2: needs a real board\n", out)
        self.assertNotIn("- AC-1", out)

    def test_a_git_failure_is_one_line(self):
        """review-1 F5"""
        for error in (gitops.GitError("no\nmore"), ProcError("no\nmore")):
            with mock.patch.object(readynotes.gitops, "diff_text", side_effect=error):
                self.assertEqual(
                    readynotes.lines({}, [], "origin/main", self.repo),
                    ["what the branch changes was not read this time: no"],
                )

    def test_an_external_diff_changes_nothing(self):
        """review-1 F6"""
        self.write("src/more.py", "import os  # noqa: F401\n")
        self.commit_all("more")
        git(["config", "diff.external", "echo"], self.repo)
        self.assertIn(
            "added by the branch: 1 lint suppression",
            readynotes.lines({}, [], "origin/main", self.repo),
        )

    def test_words_in_a_string_or_an_import_do_not_count(self):
        self.write(
            "src/more.py",
            "from unittest import SkipTest\nA = '@unittest.skip'\nB = \"x  # noqa\"\n",
        )
        self.commit_all("more")
        self.assertEqual(readynotes.lines({}, [], "origin/main", self.repo), [])

    def test_nothing_to_say(self):
        self.write("pyproject.toml", '[project]\nname = "x"\n')
        self.commit_all("more")
        out = self.ready()
        for words in ("added by the branch", "changed CI workflow", "no test covers"):
            self.assertNotIn(words, out)


class Texts(unittest.TestCase):
    def read(self, *path):
        with open(os.path.join(ROOT, *path), encoding="utf-8") as fh:
            return " ".join(fh.read().split())

    def test_pages_and_skill(self):
        for path in (("skill", "SKILL.md"), ("docs", "workflow", "test-edits.md")):
            text = self.read(*path)
            self.assertIn("`no approval needed`", text)
            self.assertIn("`ask the user`", text)
        skill = self.read("skill", "SKILL.md")  # review-1 F7
        self.assertIn("edits to an earlier Reviewer's test files", skill)
        self.assertIn("no test covers", skill)
        self.assertIn("no test covers", self.read("docs", "workflow", "ready.md"))


if __name__ == "__main__":
    unittest.main()
