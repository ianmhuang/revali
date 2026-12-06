"""Review tests for fix/test-temp-cleanup: tests remove their temporary directories and a
removal that fails is reported.

AC-1: an `InitCase` test that ends inside a subdirectory of its temporary directory (`proj`,
      `proj/src`, `plain`) has that directory removed, and the cleanup is back in the previous
      working directory before it removes the tree. The order is observed on every platform
      through the working directory at the moment the tree is removed, since only Windows
      refuses to delete a working directory.
AC-2: `rmtree_force` raises an error naming the path when the directory is still there after
      its retries, so the test that registered it errors. The removal is made to fail by
      standing in for `shutil.rmtree` (nothing fails the same way on every platform), and
      once for real on Windows with a file held open. With the real `rmtree` and one entry
      refused, the error names that entry and not the directories above it; a directory a
      test made read-only (Linux, macOS) is removed and is no error. A refused call that
      removes nothing (entering, listing, closing or inspecting a directory) is the error
      itself, with the path, and does not end the attempts; a refused removal is tried again
      once the entry is unlocked.
AC-3: nothing under `tests/` removes a tree with `ignore_errors` set, called directly or
      handed to a cleanup; the fake ssh stub is exempt.
"""

import ast
import contextlib
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from tests import test_init
from tests.helpers import ROOT, rmtree_force

TESTS_DIR = os.path.join(ROOT, "tests")
EXEMPT = {"fixtures/fake_bin/ssh_stub.py"}  # emulates `rm -rf`


def same_path(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


# what rmtree calls on a directory besides the removals; none of them removes anything
REMOVES_NOTHING = (os.open, os.close, os.scandir, os.lstat, os.path.islink)


def hand(kw, func, path, exc):
    """Report a refused call to the handler `rmtree_force` gave rmtree, the way rmtree does:
    `onexc` takes the exception, `onerror` (Python before 3.12) what `sys.exc_info()` held."""
    if kw.get("onexc") is not None:
        kw["onexc"](func, path, exc)
    else:
        kw["onerror"](func, path, (type(exc), exc, exc.__traceback__))


class InitCaseEndsElsewhere(unittest.TestCase):
    """AC-1"""

    def end_in(self, *parts):
        seen = {}

        class Probe(test_init.InitCase):
            def runTest(self):
                place = os.path.join(self.tmp, *parts)
                os.makedirs(place, exist_ok=True)
                os.chdir(place)
                seen["tmp"] = self.tmp

        start = os.getcwd()
        self.addCleanup(os.chdir, start)
        removals = []  # (the tree removed, the working directory at that moment)
        real = shutil.rmtree

        def recording(path, *a, **kw):
            removals.append((os.path.realpath(str(path)), os.getcwd()))
            return real(path, *a, **kw)

        result = unittest.TestResult()
        with mock.patch.object(shutil, "rmtree", recording):
            Probe().run(result)
        after = os.getcwd()
        os.chdir(start)
        tmp = seen.get("tmp")
        if tmp:
            self.addCleanup(rmtree_force, tmp)  # what a failing cleanup left behind

        problems = ["%s\n%s" % (test, text) for test, text in result.errors + result.failures]
        self.assertEqual(problems, [])
        self.assertEqual(result.testsRun, 1)
        self.assertTrue(tmp, "the probe did not run")
        self.assertTrue(same_path(after, start), "left in %s, started in %s" % (after, start))
        self.assertFalse(os.path.exists(tmp), "%s is still there" % tmp)
        stood_in = [cwd for path, cwd in removals if same_path(path, tmp)]
        self.assertTrue(stood_in, "no removal of %s was seen in %r" % (tmp, removals))
        for cwd in stood_in:
            self.assertTrue(
                same_path(cwd, start),
                "the tree was removed while the working directory was %s" % cwd,
            )

    def test_in_the_repository(self):
        self.end_in("proj")

    def test_in_a_subdirectory_of_the_repository(self):
        self.end_in("proj", "src")

    def test_in_a_directory_beside_the_repository(self):
        self.end_in("plain")


class DirectoryThatStays(unittest.TestCase):
    """AC-2"""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali review tempcleanup "))
        self.addCleanup(rmtree_force, self.tmp)
        self.victim = os.path.join(self.tmp, "stays")
        os.makedirs(os.path.join(self.victim, "sub"))
        with open(os.path.join(self.victim, "sub", "f.txt"), "w", encoding="utf-8") as fh:
            fh.write("x\n")

    @contextlib.contextmanager
    def removal(self, stand_in):
        """`shutil.rmtree` replaced by `stand_in`, and no waiting between the retries. The
        cleanup of this test runs after the block, with the real one."""
        with mock.patch.object(shutil, "rmtree", stand_in), mock.patch("time.sleep"):
            yield

    def test_a_removal_that_does_nothing_raises_with_the_path(self):
        with self.removal(lambda path, *a, **kw: None):
            with self.assertRaises(OSError) as caught:
                rmtree_force(self.victim)
        self.assertIn(self.victim, str(caught.exception))
        self.assertTrue(os.path.isdir(self.victim))

    def test_a_removal_that_is_refused_raises_with_the_path(self):
        def refused(path, *a, **kw):
            raise PermissionError(13, "Access is denied")  # carries no path of its own

        with self.removal(refused):
            with self.assertRaises(OSError) as caught:
                rmtree_force(self.victim)
        self.assertIn(self.victim, str(caught.exception))
        self.assertTrue(os.path.isdir(self.victim))

    def test_the_test_that_registered_it_errors(self):
        victim = self.victim

        class Leaves(unittest.TestCase):
            def runTest(self):
                self.addCleanup(rmtree_force, victim)

        result = unittest.TestResult()
        with self.removal(lambda path, *a, **kw: None):
            Leaves().run(result)
        self.assertFalse(result.wasSuccessful())
        self.assertEqual(len(result.errors), 1, result.errors)
        self.assertEqual(result.failures, [])
        self.assertIn(victim, result.errors[0][1])

    def test_a_removal_that_works_on_a_later_attempt_is_not_an_error(self):
        real = shutil.rmtree
        calls = []

        def second_time(path, *a, **kw):
            calls.append(path)
            if len(calls) == 1:
                raise PermissionError(13, "Access is denied")
            return real(path, *a, **kw)

        with self.removal(second_time):
            rmtree_force(self.victim)
        self.assertFalse(os.path.exists(self.victim))
        self.assertGreaterEqual(len(calls), 2)

    def test_a_directory_that_goes_and_one_that_never_was_are_fine(self):
        rmtree_force(self.victim)
        self.assertFalse(os.path.exists(self.victim))
        rmtree_force(self.victim)
        rmtree_force(os.path.join(self.tmp, "never made"))

    @unittest.skipUnless(os.name == "nt", "only Windows refuses to delete a file held open")
    def test_a_file_held_open_on_windows(self):
        fh = open(os.path.join(self.victim, "held.txt"), "w", encoding="utf-8")
        try:
            with mock.patch("time.sleep"):
                with self.assertRaises(OSError) as caught:
                    rmtree_force(self.victim)
        finally:
            fh.close()
        self.assertIn(self.victim, str(caught.exception))
        self.assertIn("held.txt", str(caught.exception))  # the entry, not "not empty" above it
        self.assertTrue(os.path.isdir(self.victim))
        rmtree_force(self.victim)  # nothing holds it now
        self.assertFalse(os.path.exists(self.victim))

    def test_the_error_names_the_entry_that_was_refused(self):
        # the real rmtree goes on after a refusal and then fails on every directory above the
        # entry ("not empty"), the last of them the tree itself; the error is the refusal
        held = os.path.join(self.victim, "sub", "f.txt")
        real = os.unlink

        def unlink(path, *a, **kw):
            if os.path.basename(os.fspath(path)) == "f.txt":
                raise PermissionError(13, "held by the test", path)
            return real(path, *a, **kw)

        with mock.patch.object(os, "unlink", unlink), mock.patch("time.sleep"):
            with self.assertRaises(OSError) as caught:
                rmtree_force(self.victim)
        self.assertTrue(os.path.isfile(held))
        text = str(caught.exception)
        self.assertIn(self.victim, text)
        self.assertIn("held by the test", text)
        cause = caught.exception.__cause__
        self.assertIsInstance(cause, PermissionError)
        self.assertTrue(same_path(cause.filename, held), cause.filename)

    def test_a_refused_call_that_removes_nothing_raises_with_the_path(self):
        # rmtree also reports to its handler the calls that enter, list, close or inspect a
        # directory. Calling one of them again removes nothing, and `os.open` and `os.close`
        # do not take a path alone; the error is the refusal, with the tree's path
        sub = os.path.join(self.victim, "sub")
        for func in REMOVES_NOTHING:
            with self.subTest(func=func.__name__):

                def refused(path, *a, func=func, **kw):
                    hand(kw, func, sub, PermissionError(13, "refused by the test", sub))

                with self.removal(refused):
                    with self.assertRaises(OSError) as caught:
                        rmtree_force(self.victim)
                text = str(caught.exception)
                self.assertIn(self.victim, text)
                self.assertIn("refused by the test", text)
                cause = caught.exception.__cause__
                self.assertIsInstance(cause, PermissionError)
                self.assertEqual(cause.filename, sub)
                self.assertTrue(os.path.isdir(sub))

    def test_a_refused_close_reaches_the_test_as_an_error_with_the_path(self):
        victim = self.victim

        class Leaves(unittest.TestCase):
            def runTest(self):
                self.addCleanup(rmtree_force, victim)

        def refused(path, *a, **kw):
            hand(kw, os.close, path, OSError(9, "refused by the test", path))

        result = unittest.TestResult()
        with self.removal(refused):
            Leaves().run(result)
        self.assertEqual(len(result.errors), 1, result.errors)
        self.assertEqual(result.failures, [])
        self.assertIn(victim, result.errors[0][1])
        self.assertNotIn("TypeError", result.errors[0][1])

    def test_a_refused_close_does_not_end_the_attempts(self):
        real = shutil.rmtree
        calls = []

        def first_refused(path, *a, **kw):
            calls.append(path)
            if len(calls) == 1:
                hand(kw, os.close, path, OSError(9, "refused by the test", path))
                return None
            return real(path, *a, **kw)

        with self.removal(first_refused):
            rmtree_force(self.victim)
        self.assertFalse(os.path.exists(self.victim))
        self.assertEqual(len(calls), 2)

    def test_a_refused_removal_is_tried_again_once_unlocked(self):
        # what rmtree reports for a read-only file on Windows and for the directories above
        # it. The stand-in removes nothing itself, so the tree goes only when the handler
        # unlocks each entry and repeats the removal, within the one attempt
        sub = os.path.join(self.victim, "sub")
        held = os.path.join(sub, "f.txt")
        os.chmod(held, stat.S_IREAD)
        calls = []

        def reports(path, *a, **kw):
            calls.append(path)
            hand(kw, os.unlink, held, PermissionError(13, "Access is denied", held))
            hand(kw, os.rmdir, sub, OSError(39, "Directory not empty", sub))
            hand(kw, os.rmdir, path, OSError(39, "Directory not empty", path))

        with self.removal(reports):
            rmtree_force(self.victim)
        self.assertFalse(os.path.exists(self.victim))
        self.assertEqual(len(calls), 1)

    @unittest.skipIf(os.name == "nt", "permission bits do not lock a directory on Windows")
    def test_a_directory_made_read_only_is_removed(self):
        if os.geteuid() == 0:
            self.skipTest("root removes entries from a read-only directory")
        sub = os.path.join(self.victim, "sub")
        os.chmod(sub, stat.S_IRUSR | stat.S_IXUSR)  # its file cannot be unlinked

        def unlock():  # for this test's own cleanup, when the removal did not work
            for path in (self.victim, sub):
                if os.path.isdir(path):
                    os.chmod(path, stat.S_IRWXU)

        self.addCleanup(unlock)
        with mock.patch("time.sleep"):
            rmtree_force(self.victim)
        self.assertFalse(os.path.exists(self.victim))


def is_rmtree(node):
    if isinstance(node, ast.Attribute):
        return node.attr == "rmtree"
    return isinstance(node, ast.Name) and node.id == "rmtree"


def may_be_true(node):
    """False only for a literal that is false (`False`, `None`, `0`)."""
    return not (isinstance(node, ast.Constant) and not node.value)


def ignoring_removals(source):
    """Line numbers of the calls in `source` that remove a tree with `ignore_errors` set:
    `rmtree(path, True)` and `rmtree(path, ignore_errors=True)`, and the same handed to a
    function that calls it later (`addCleanup(shutil.rmtree, path, True)`)."""
    lines = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        keyword = any(kw.arg == "ignore_errors" and may_be_true(kw.value) for kw in node.keywords)
        if is_rmtree(node.func):
            if keyword or (len(node.args) > 1 and may_be_true(node.args[1])):
                lines.append(node.lineno)
            continue
        for at, arg in enumerate(node.args):
            if not is_rmtree(arg):
                continue
            # the path follows the function, ignore_errors follows the path
            if keyword or (len(node.args) > at + 2 and may_be_true(node.args[at + 2])):
                lines.append(node.lineno)
            break
    return sorted(lines)


class NoRemovalIgnoresErrors(unittest.TestCase):
    """AC-3"""

    def test_the_scan_sees_each_spelling_and_nothing_else(self):
        source = "\n".join(
            (
                "shutil.rmtree(tmp, ignore_errors=True)",  # 1
                "shutil.rmtree(tmp, True)",  # 2
                "rmtree(tmp, True)",  # 3
                "self.addCleanup(shutil.rmtree, tmp, True)",  # 4
                "self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)",  # 5
                "cls.addClassCleanup(shutil.rmtree, cls.copy, True)",  # 6
                "shutil.rmtree(tmp)",
                "shutil.rmtree(tmp, ignore_errors=False)",
                "shutil.rmtree(tmp, onexc=handler)",
                "self.addCleanup(shutil.rmtree, tmp)",
                "self.addCleanup(rmtree_force, tmp)",
                "rmtree_force(tmp)",
                "mock.patch.object(shutil, 'rmtree', rmtree)",
                "kw.get('ignore_errors')",
            )
        )
        self.assertEqual(ignoring_removals(source), [1, 2, 3, 4, 5, 6])

    def test_no_file_under_tests_removes_a_tree_ignoring_errors(self):
        found = []
        scanned = 0
        for dirpath, dirnames, filenames in os.walk(TESTS_DIR):
            dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
            for name in sorted(filenames):
                if not name.endswith(".py"):
                    continue
                path = os.path.join(dirpath, name)
                rel = os.path.relpath(path, TESTS_DIR).replace(os.sep, "/")
                if rel in EXEMPT:
                    continue
                with open(path, "r", encoding="utf-8", newline="") as fh:
                    source = fh.read()
                scanned += 1
                found += ["%s:%d" % (rel, line) for line in ignoring_removals(source)]
        self.assertGreater(scanned, 100, "the scan did not find the tests")
        self.assertEqual(found, [], "these remove a tree and ignore what could not be removed")

    def test_the_two_modules_that_left_git_repositories_use_the_helper(self):
        # the repositories whose read-only objects a plain rmtree cannot delete on Windows
        for name in ("test_ci_followups.py", "test_review_ciidentity.py"):
            with self.subTest(name=name):
                with open(os.path.join(TESTS_DIR, name), "r", encoding="utf-8", newline="") as fh:
                    tree = ast.parse(fh.read())
                names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
                self.assertIn("rmtree_force", names)


if __name__ == "__main__":
    unittest.main()
