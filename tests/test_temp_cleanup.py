"""Tests remove their temporary directories and say so when they cannot (M3.50)."""

import ast
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from tests import test_init
from tests.helpers import ROOT, rmtree_force

TESTS_DIR = os.path.join(ROOT, "tests")
# emulates `rm -rf`, which ignores what it cannot remove
EXEMPT = {os.path.join("fixtures", "fake_bin", "ssh_stub.py")}
CLEANUP_HOOKS = {"addCleanup", "addClassCleanup", "enterContext", "callback"}


def _is_rmtree(node):
    if isinstance(node, ast.Attribute):
        return node.attr == "rmtree"
    return isinstance(node, ast.Name) and node.id == "rmtree"


def _ignores_errors(args, keywords):
    """True when rmtree's own arguments (path first) ask it to ignore errors."""
    for kw in keywords:
        if kw.arg == "ignore_errors" and not (
            isinstance(kw.value, ast.Constant) and kw.value.value is False
        ):
            return True
    if len(args) > 1:  # rmtree(path, ignore_errors, ...)
        second = args[1]
        return not (isinstance(second, ast.Constant) and second.value is False)
    return False


def silent_rmtree_calls(source):
    """Line numbers of the rmtree calls in `source` that ignore errors, called directly or
    registered as a cleanup (`addCleanup(shutil.rmtree, path, True)`)."""
    lines = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        if _is_rmtree(node.func) and _ignores_errors(node.args, node.keywords):
            lines.append(node.lineno)
        elif (
            isinstance(node.func, ast.Attribute)
            and node.func.attr in CLEANUP_HOOKS
            and node.args
            and _is_rmtree(node.args[0])
            and _ignores_errors(node.args[1:], node.keywords)
        ):
            lines.append(node.lineno)
    return sorted(lines)


class NoSilentRmtreeInTests(unittest.TestCase):
    """AC-3"""

    def test_the_scan_finds_every_spelling(self):
        source = "\n".join(
            (
                "shutil.rmtree(a, ignore_errors=True)",
                "shutil.rmtree(a, True)",
                "self.addCleanup(shutil.rmtree, a, True)",
                "self.addCleanup(shutil.rmtree, a, ignore_errors=True)",
                "cls.addClassCleanup(shutil.rmtree, a, True)",
                "self.addCleanup(rmtree, a, True)",
                "shutil.rmtree(a)",
                "shutil.rmtree(a, ignore_errors=False)",
                "self.addCleanup(shutil.rmtree, a)",
                "self.addCleanup(rmtree_force, a)",
                "shutil.rmtree(a, onexc=handler)",
            )
        )
        self.assertEqual(silent_rmtree_calls(source), [1, 2, 3, 4, 5, 6])

    def test_no_test_removes_a_tree_ignoring_errors(self):
        found = []
        for dirpath, dirnames, filenames in os.walk(TESTS_DIR):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for name in filenames:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(dirpath, name)
                rel = os.path.relpath(path, TESTS_DIR)
                if rel in EXEMPT:
                    continue
                with open(path, "r", encoding="utf-8", newline="") as fh:
                    source = fh.read()
                found += ["%s:%d" % (rel, n) for n in silent_rmtree_calls(source)]
        self.assertEqual(found, [], "use tests.helpers.rmtree_force, which reports failures")


class RmtreeForce(unittest.TestCase):
    """AC-2"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="revali cleanup ")
        self.addCleanup(rmtree_force, self.tmp)

    def test_removes_read_only_files(self):
        # git's object files are read-only; on Windows plain rmtree cannot delete them
        objects = os.path.join(self.tmp, "objects", "58")
        os.makedirs(objects)
        path = os.path.join(objects, "7be6")
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("x\n")
        os.chmod(path, stat.S_IREAD)
        rmtree_force(self.tmp)
        self.assertFalse(os.path.exists(self.tmp))

    def test_a_missing_directory_is_fine(self):
        rmtree_force(os.path.join(self.tmp, "never made"))

    def test_a_directory_that_stays_raises_with_its_path(self):
        with mock.patch.object(shutil, "rmtree"), mock.patch("time.sleep"):
            with self.assertRaises(OSError) as caught:
                rmtree_force(self.tmp)
        self.assertIn(self.tmp, str(caught.exception))
        self.assertTrue(os.path.isdir(self.tmp))  # the real cleanup above removes it

    def test_the_error_carries_what_the_system_said(self):
        def refused(path, *a, **kw):
            raise PermissionError(13, "Access is denied", path)

        with mock.patch.object(shutil, "rmtree", refused), mock.patch("time.sleep"):
            with self.assertRaises(OSError) as caught:
                rmtree_force(self.tmp)
        self.assertIn(self.tmp, str(caught.exception))
        self.assertIn("Access is denied", str(caught.exception))
        self.assertIsInstance(caught.exception.__cause__, PermissionError)

    def test_a_failure_inside_the_tree_is_reported(self):
        # rmtree hands a refusal inside the tree to the handler, then goes on and fails on
        # the directory above it; the error names the inner entry. Neither path exists, so
        # the handler's chmod and retry fail without touching the real directory.
        def handler_fails(path, onexc=None, onerror=None):
            sub = os.path.join(path, "sub")
            inner = os.path.join(sub, "held")
            calls = (
                (os.unlink, inner, FileNotFoundError(2, "first try", inner)),
                (os.rmdir, sub, OSError(39, "Directory not empty", sub)),
            )
            for func, p, exc in calls:
                if onexc is not None:
                    onexc(func, p, exc)
                else:
                    onerror(func, p, (type(exc), exc, None))

        with mock.patch.object(shutil, "rmtree", handler_fails), mock.patch("time.sleep"):
            with self.assertRaises(OSError) as caught:
                rmtree_force(self.tmp)
        cause = caught.exception.__cause__
        self.assertIsInstance(cause, OSError)
        self.assertEqual(cause.filename, os.path.join(self.tmp, "sub", "held"))
        self.assertIn(str(cause), str(caught.exception))

    def test_a_failure_of_a_call_that_removes_nothing_is_reported(self):
        # rmtree also hands the handler its failures to enter, list, close or inspect a
        # directory. Retried with the path alone they raise TypeError (os.open needs flags,
        # os.close a descriptor) or succeed without removing anything (os.scandir); the
        # error is the refusal itself
        for func in (os.open, os.close, os.scandir, os.lstat):
            with self.subTest(func=func.__name__):

                def fails(path, onexc=None, onerror=None, func=func):
                    exc = PermissionError(13, "Permission denied", path)
                    if onexc is not None:
                        onexc(func, path, exc)
                    else:
                        onerror(func, path, (PermissionError, exc, None))

                with mock.patch.object(shutil, "rmtree", fails), mock.patch("time.sleep"):
                    with self.assertRaises(OSError) as caught:
                        rmtree_force(self.tmp)
                cause = caught.exception.__cause__
                self.assertIsInstance(cause, PermissionError)
                self.assertEqual(cause.filename, self.tmp)

    @unittest.skipIf(os.name == "nt", "a directory's permission bits do not lock it on Windows")
    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads any directory")
    def test_a_directory_without_read_permission_is_removed(self):
        tree = os.path.join(self.tmp, "tree")
        locked = os.path.join(tree, "locked")
        os.makedirs(locked)
        with open(os.path.join(locked, "f"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("x\n")
        os.chmod(locked, stat.S_IWUSR)  # what the handler used to set
        with mock.patch("time.sleep"):
            rmtree_force(tree)
        self.assertFalse(os.path.exists(tree))


class InitCaseLeavesNothing(unittest.TestCase):
    """AC-1: the test ends inside a subdirectory of its temporary directory, which Windows
    cannot delete while it is the working directory."""

    def run_init_case(self, rel):
        seen = {}

        class Probe(test_init.InitCase):
            def test_ends_inside(self):
                place = os.path.join(self.tmp, rel)
                os.makedirs(place, exist_ok=True)
                os.chdir(place)
                seen["tmp"] = self.tmp

        # Linux and macOS delete a working directory, so the order is checked by what the
        # working directory is when the tree goes, not by whether it went
        real = shutil.rmtree
        removed_from = []

        def recording(path, *a, **kw):
            if os.path.normcase(str(path)) == os.path.normcase(seen.get("tmp", "")):
                removed_from.append(os.getcwd())
            return real(path, *a, **kw)

        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        result = unittest.TestResult()
        with mock.patch.object(shutil, "rmtree", recording):
            Probe("test_ends_inside").run(result)
        self.assertEqual(result.errors + result.failures, [])
        self.assertEqual(os.getcwd(), cwd)
        self.assertFalse(os.path.exists(seen["tmp"]), seen["tmp"])
        self.assertTrue(removed_from, "the tree was never removed through rmtree")
        self.assertEqual(set(removed_from), {cwd})

    def test_inside_the_repository(self):
        self.run_init_case("proj")

    def test_inside_a_repository_subdirectory(self):
        self.run_init_case(os.path.join("proj", "src"))

    def test_inside_a_sibling_directory(self):
        self.run_init_case("plain")


if __name__ == "__main__":
    unittest.main()
