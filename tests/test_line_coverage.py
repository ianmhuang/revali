"""docs/faster-ci (M3.96.3.4.5): `tools/line_coverage.py` says which lines of revali/ the suite
runs. Each test measures a small checkout of its own with the real suite runner."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.helpers import ROOT, rmtree_force
from tools import line_coverage

TOOL = os.path.join(ROOT, "tools", "line_coverage.py")
NEEDS = "sys.monitoring came with Python 3.12"

# run by the test: lines 1, 4, 5, 7, 11; by the process it starts: 8; by nothing: 12
CODE = """import sys


def pick(name):
    if name == "here":
        # a comment is no line that runs
        return 1
    return 2


def never():
    return 3
"""

SUITE = """import os
import subprocess
import sys
import unittest

from revali.code import pick

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Case(unittest.TestCase):
    def test_here(self):
        self.assertEqual(pick("here"), 1)

    def test_in_a_process(self):
        code = "from revali.code import pick; import os; pick('there'); os._exit(0)"
        subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)
"""

FAILING = """import unittest

from revali.code import pick


class Broken(unittest.TestCase):
    def test_wrong(self):
        self.assertEqual(pick("here"), 2)
"""


class Measured(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="revali line coverage ")
        self.addCleanup(rmtree_force, self.tmp)
        self.root = os.path.join(self.tmp, "check out")
        self.temp = os.path.join(self.tmp, "temp")
        os.mkdir(self.temp)
        self.write("revali/__init__.py", "")
        self.write("revali/code.py", CODE)
        self.write("revali/sub/__init__.py", "")
        self.write("revali/sub/unused.py", "A = 1\nB = 2\n\nC = 3\n")
        self.write("tests/__init__.py", "")
        self.write("tests/test_code.py", SUITE)

    def write(self, rel, text):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)

    def files(self):
        return sorted(
            os.path.relpath(os.path.join(base, name), self.root)
            for base, _, names in os.walk(self.root)
            for name in names
            if "__pycache__" not in base
        )

    def measure(self, *extra):
        res = subprocess.run(
            [sys.executable, TOOL, "--root", self.root, "-j", "2"] + list(extra),
            env=dict(os.environ, TMPDIR=self.temp, TEMP=self.temp, TMP=self.temp),
            cwd=self.tmp,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        return res.returncode, res.stdout + res.stderr

    @unittest.skipUnless(hasattr(sys, "monitoring"), NEEDS)
    def test_the_share_and_the_lines_that_did_not_run(self):
        # AC-7
        before = self.files()
        code, out = self.measure()
        self.assertEqual(code, 0, out)
        # 7 lines of code.py, one of them not run; 3 of unused.py, which nothing imports
        self.assertIn("6 of 10 lines of revali/ ran: 60.0%", out)
        self.assertRegex(out, r"(?m)^ +1 of +7 not run  revali/code\.py  12$")
        self.assertRegex(out, r"(?m)^ +3 of +3 not run  revali/sub/unused\.py  1-2, 4$")
        # AC-10
        self.assertEqual(self.files(), before)
        self.assertEqual(os.listdir(self.temp), [])

    @unittest.skipUnless(hasattr(sys, "monitoring"), NEEDS)
    def test_a_line_only_another_process_runs_counts(self):
        # AC-7: without the test that starts one, line 8 is missing too
        code, out = self.measure("tests.test_code.Case.test_here")
        self.assertEqual(code, 0, out)
        self.assertIn("5 of 10 lines of revali/ ran: 50.0%", out)
        self.assertRegex(out, r"(?m)^ +2 of +7 not run  revali/code\.py  8, 12$")

    @unittest.skipUnless(hasattr(sys, "monitoring"), NEEDS)
    def test_a_failed_test_gives_no_share(self):
        # AC-8, AC-10
        self.write("tests/test_broken.py", FAILING)
        code, out = self.measure()
        self.assertEqual(code, 1, out)
        self.assertIn("test_wrong", out)
        self.assertIn("the suite failed, so there is no coverage to give", out)
        self.assertNotIn("%", out)
        self.assertEqual(os.listdir(self.temp), [])

    def test_an_older_python_is_told_before_a_test_runs(self):
        # AC-9
        err = io.StringIO()
        with (
            mock.patch.object(line_coverage, "sys", mock.Mock(spec=["version", "stderr"])) as fake,
            mock.patch.object(line_coverage.subprocess, "run") as run,
        ):
            fake.version, fake.stderr = "3.11.9 (main)", err
            self.assertEqual(line_coverage.main(["--root", self.root]), 1)
        self.assertEqual(run.call_args_list, [])
        self.assertIn("needs Python 3.12 or newer, this is 3.11.9", err.getvalue())

    def test_a_folder_in_use_is_tried_again_and_then_named(self):
        # PR #219 round 1 F1: Windows deletes no file that a process which outlived the suite
        # has open. That must not cost the figures or end in a traceback
        for failures, said in ((3, ""), (99, "could not delete %s: " % self.temp)):
            calls, err = [], io.StringIO()

            def rmtree(path, ignore_errors, calls=calls, failures=failures):
                self.assertTrue(ignore_errors)
                calls.append(path)
                if len(calls) > failures:
                    os.rmdir(path)

            with (
                self.subTest(failures=failures),
                mock.patch.object(line_coverage.shutil, "rmtree", rmtree),
                mock.patch.object(line_coverage, "REMOVE_PAUSE_S", 0),
                contextlib.redirect_stderr(err),
            ):
                os.makedirs(self.temp, exist_ok=True)
                line_coverage.remove(self.temp)
                self.assertEqual(len(calls), min(failures + 1, line_coverage.REMOVE_TRIES))
                self.assertEqual(err.getvalue()[: len(said) or None], said)

    def test_a_folder_without_revali_is_refused(self):
        err = io.StringIO()
        with (
            mock.patch.object(line_coverage.subprocess, "run") as run,
            contextlib.redirect_stderr(err),
            mock.patch.object(line_coverage.sys, "monitoring", object(), create=True),
        ):
            self.assertEqual(line_coverage.main(["--root", self.temp]), 1)
        self.assertEqual(run.call_args_list, [])
        self.assertIn("no revali/ and tests/ in " + self.temp, err.getvalue())


class Ranges(unittest.TestCase):
    def test_neighbours_join(self):
        for lines, text in (([], ""), ([3], "3"), ([1, 2, 3, 7, 9, 10], "1-3, 7, 9-10")):
            with self.subTest(lines=lines):
                self.assertEqual(line_coverage.ranges(lines), text)


if __name__ == "__main__":
    unittest.main()
