"""docs/faster-ci, AC-7 to AC-10: what `python tools/line_coverage.py` prints, how it exits and
what it leaves behind. It measures small checkouts made here, each with a suite of its own."""

import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.helpers import ROOT, rmtree_force
from tools import line_coverage

TOOL = os.path.join(ROOT, "tools", "line_coverage.py")
MEASURES = sys.version_info >= (3, 12)
NEEDS = "the tool measures on Python 3.12 or newer"

# Lines that can run: 1, 4-8, 10, 13-15. The test runs 1, 4, 5, 6 and 13 (the `def` itself),
# only the process it starts runs 7 and 8, and nothing runs 10, 14 and 15.
PICK = """import os


def pick(name):
    if name == "here":
        return "test"
    if name == "there":
        return os.sep
    # nobody asks for another name
    return "never"


def unused():
    value = 1
    return value
"""

# two lines that can run, in a file nothing imports
LONELY = """A = 1

B = 2
"""

PASSING = """import os
import subprocess
import sys
import unittest

from revali.pick import pick

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHILD = "from revali.pick import pick; pick('there')"


class Case(unittest.TestCase):
    def test_here(self):
        self.assertEqual(pick("here"), "test")

    def test_there_in_a_process(self):
        subprocess.run([sys.executable, "-c", CHILD], cwd=ROOT, check=True)
"""

WRONG = """import unittest

from revali.pick import pick


class Wrong(unittest.TestCase):
    def test_wrong(self):
        self.assertEqual(pick("here"), "something else")
"""

NO_IMPORT = """import revali.there_is_no_such_module
"""

MARKS = """import os
import unittest


class Marks(unittest.TestCase):
    def test_marks(self):
        with open(os.environ["REVIEW_LINECOVERAGE_MARK"], "w", encoding="utf-8") as fh:
            fh.write("ran")
"""


def write(root, rel, text):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def make_checkout(root, **suites):
    write(root, "revali/__init__.py", 'NAME = "sample"\n')
    write(root, "revali/pick.py", PICK)
    write(root, "revali/lonely.py", LONELY)
    write(root, "tests/__init__.py", "")
    for name, text in suites.items():
        write(root, "tests/test_%s.py" % name, text)


def tree(root):
    """{path: content} of a checkout, without the bytecode Python keeps and git ignores."""
    found = {}
    for base, folders, names in os.walk(root):
        folders[:] = [name for name in folders if name != "__pycache__"]
        for name in names:
            path = os.path.join(base, name)
            with open(path, "rb") as fh:
                found[os.path.relpath(path, root)] = fh.read()
    return found


def measure(root, temp):
    """(exit code, everything printed) of the tool on `root`, with `temp` as the system's
    folder for temporary files."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("RUN_PARALLEL_")}
    env.update(TMPDIR=temp, TEMP=temp, TMP=temp)
    res = subprocess.run(
        [sys.executable, TOOL, "--root", root, "-j", "2"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
        cwd=os.path.dirname(root),
        env=env,
    )
    return res.returncode, res.stdout


def missed_lines(out, name):
    """The line numbers printed after the file `name`, with `a-b` spelled out."""
    rows = [row for row in out.splitlines() if name in row]
    if len(rows) != 1:
        raise AssertionError("expected one row for %s in:\n%s" % (name, out))
    found = set()
    for first, last in re.findall(r"(\d+)(?:-(\d+))?", rows[0].split(name, 1)[1]):
        found.update(range(int(first), int(last or first) + 1))
    return found


@unittest.skipUnless(MEASURES, NEEDS)
class APassingSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp(prefix="revali review coverage ")
        cls.addClassCleanup(rmtree_force, tmp)
        root = os.path.join(tmp, "a checkout")
        cls.temp = os.path.join(tmp, "temp")
        os.mkdir(cls.temp)
        make_checkout(root, passing=PASSING)
        cls.before = tree(root)
        cls.code, cls.out = measure(root, cls.temp)
        cls.after = tree(root)

    def test_exit_0_and_the_share(self):
        # AC-7: 13 lines can run (1 + 10 + 2), 8 of them did (1 + 7 + 0)
        self.assertEqual(self.code, 0, self.out)
        shares = re.findall(r"(\d+(?:\.\d+)?)\s?%", self.out)
        self.assertEqual(len(shares), 1, self.out)
        self.assertAlmostEqual(float(shares[0]), 100.0 * 8 / 13, delta=0.1)

    def test_the_lines_that_did_not_run_per_file(self):
        # AC-7: 7 and 8 ran only in the process the test starts, so they are not listed
        self.assertEqual(missed_lines(self.out, "pick.py"), {10, 14, 15})
        self.assertEqual(missed_lines(self.out, "lonely.py"), {1, 3})

    def test_nothing_changed_and_nothing_left(self):
        # AC-10
        self.assertEqual(self.after, self.before)
        self.assertEqual(os.listdir(self.temp), [])


@unittest.skipUnless(MEASURES, NEEDS)
class AFailingSuite(unittest.TestCase):
    def test_no_share_exit_1_and_nothing_left(self):
        # AC-8, AC-10: one test fails beside those that pass, or a test module does not import
        for name, text in (("wrong", WRONG), ("no_import", NO_IMPORT)):
            with self.subTest(suite=name):
                tmp = tempfile.mkdtemp(prefix="revali review coverage ")
                self.addCleanup(rmtree_force, tmp)
                root, temp = os.path.join(tmp, "checkout"), os.path.join(tmp, "temp")
                os.mkdir(temp)
                make_checkout(root, passing=PASSING, **{name: text})
                before = tree(root)
                code, out = measure(root, temp)
                self.assertEqual(code, 1, out)
                self.assertRegex(out.strip().splitlines()[-1], "(?i)fail")
                self.assertNotRegex(out, r"\d\s?%")
                self.assertEqual(tree(root), before)
                self.assertEqual(os.listdir(temp), [])


class AFolderThatStays(unittest.TestCase):
    def test_the_result_stands_and_the_folder_is_named(self):
        # AC-7, AC-8, AC-10: the system refuses to delete the temporary folder, as Windows does
        # while a process has a file in it open. The suite's own result must still come out
        tmp = tempfile.mkdtemp(prefix="revali review coverage ")
        self.addCleanup(rmtree_force, tmp)
        root = os.path.join(tmp, "checkout")
        make_checkout(root, passing=PASSING)
        for suite, expected in ((0, 0), (1, 1)):
            temp = os.path.join(tmp, "temp %d" % suite)
            os.mkdir(temp)
            out, err = io.StringIO(), io.StringIO()
            done = subprocess.CompletedProcess([], suite)
            with (
                self.subTest(suite=suite),
                mock.patch.object(tempfile, "tempdir", temp),
                mock.patch.object(line_coverage.sys, "monitoring", object(), create=True),
                mock.patch.object(line_coverage.subprocess, "run", return_value=done),
                mock.patch.object(line_coverage.shutil, "rmtree"),
                mock.patch.object(line_coverage, "REMOVE_PAUSE_S", 0),
                contextlib.redirect_stdout(out),
                contextlib.redirect_stderr(err),
            ):
                code = line_coverage.main(["--root", root])
                self.assertEqual(code, expected, err.getvalue())
                left = os.listdir(temp)
                self.assertEqual(len(left), 1)
                self.assertIn(os.path.join(temp, left[0]), err.getvalue())
                self.assertEqual("%" in out.getvalue(), suite == 0, out.getvalue())


class AnOlderPython(unittest.TestCase):
    def test_it_says_what_it_needs_and_runs_no_test(self):
        # AC-9: on 3.12 and newer, `sys` is made to look as it does on an older one
        tmp = tempfile.mkdtemp(prefix="revali review coverage ")
        self.addCleanup(rmtree_force, tmp)
        root, mark = os.path.join(tmp, "checkout"), os.path.join(tmp, "a test ran")
        make_checkout(root, marks=MARKS)
        os.environ["REVIEW_LINECOVERAGE_MARK"] = mark
        self.addCleanup(os.environ.pop, "REVIEW_LINECOVERAGE_MARK", None)
        if hasattr(sys, "monitoring"):
            self.addCleanup(setattr, sys, "monitoring", sys.monitoring)
            del sys.monitoring
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = line_coverage.main(["--root", root, "-j", "1"])
        self.assertEqual(code, 1, said.getvalue())
        self.assertIn("3.12", said.getvalue())
        self.assertFalse(os.path.exists(mark), "a test ran before the tool refused")


if __name__ == "__main__":
    unittest.main()
