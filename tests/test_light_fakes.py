"""feature/lighter-test-processes (M3.75.2): the fakes start without importing revali, their
own log append does what revali.state.append_line does, and the Windows CI jobs run git
without its launcher.

What the lock on the call log protects is tested from outside the writers in
test_fake_log_append.py and test_review_fakelogwriters.py."""

import errno
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from revali import state
from revali.state import FAKE_LOG_WINDOW_S, append_line
from tests.helpers import FAKE_BIN, GH_STUB, ROOT, rmtree_force
from tests.test_fake_log_append import append_mode_opens

if FAKE_BIN not in sys.path:
    sys.path.insert(0, FAKE_BIN)

import fakelog  # noqa: E402

STUBS = sorted(name[:-3] for name in os.listdir(FAKE_BIN) if name.endswith("_stub.py"))

IMPORTS = """import sys
sys.path.insert(0, sys.argv[1])
__import__(sys.argv[2])
print(" ".join(sorted(m for m in sys.modules if m.split(".")[0] == "revali")))
"""


class NoRevaliImport(unittest.TestCase):
    """AC-3: a stub is started thousands of times, and revali.state doubled its start."""

    def loaded(self, module):
        res = subprocess.run(
            [sys.executable, "-c", IMPORTS, FAKE_BIN, module],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        return res.stdout.strip()

    def test_no_stub_loads_revali(self):
        self.assertIn("gh_stub", STUBS)
        for name in STUBS:
            with self.subTest(stub=name):
                self.assertEqual(self.loaded(name), "", "%s.py imports revali" % name)

    def test_no_stub_opens_a_log_for_append_itself(self):
        for name in STUBS:
            with self.subTest(stub=name):
                with open(os.path.join(FAKE_BIN, name + ".py"), "r", encoding="utf-8") as fh:
                    self.assertEqual(append_mode_opens(fh.read()), [])

    def test_the_probe_sees_revali(self):
        # the check above would pass on anything if the probe could not see an import
        res = subprocess.run(
            [sys.executable, "-c", IMPORTS, ROOT, "revali.state"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        self.assertIn("revali.state", res.stdout.split())


class LabelLookup(unittest.TestCase):
    """AC-2: the fake gh decodes a label's name, as GitHub does; its import of urllib.parse
    moved to this one call."""

    def test_a_quoted_name_is_decoded(self):
        tmp = tempfile.mkdtemp(prefix="revali lightfakes ")
        self.addCleanup(rmtree_force, tmp)
        scenario = os.path.join(tmp, "scenario.json")
        with open(scenario, "w", encoding="utf-8") as fh:
            json.dump({"labels": ["good first issue"]}, fh)
        env = dict(os.environ, REVALI_FAKE_SCENARIO=scenario)
        env.pop("REVALI_FAKE_LOG", None)
        res = subprocess.run(
            [sys.executable, GH_STUB, "api", "repos/{owner}/{repo}/labels/good%20first%20issue"],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), {"name": "good first issue"})


class Append(unittest.TestCase):
    """AC-2: fakelog.append beside revali.state.append_line."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="revali lightfakes ")
        self.addCleanup(rmtree_force, self.tmp)
        self.log = os.path.join(self.tmp, "fake.log")

    def raw(self, path):
        with open(path, "rb") as fh:
            return fh.read()

    def test_same_window_and_errors_as_revali(self):
        self.assertEqual(fakelog.WINDOW_S, FAKE_LOG_WINDOW_S)
        self.assertEqual(fakelog.HELD_ERRNOS, state._LOCK_HELD_ERRNOS)

    def test_only_a_held_lock_is_waited_for(self):
        # PermissionError is both: EACCES is a held lock on Windows, EPERM is not
        for code, waits in ((errno.EACCES, True), (errno.EDEADLK, True), (errno.EPERM, False)):
            with self.subTest(errno=errno.errorcode[code]):
                refusal = OSError(code, "refused")
                with mock.patch.object(fakelog, "WINDOW_S", 0.3):
                    with mock.patch.object(fakelog, "lock", side_effect=refusal) as lock:
                        self.assertFalse(fakelog.wait_for_lock(0))
                self.assertEqual(lock.call_count > 1, waits)

    def test_an_unlock_that_fails_does_not_raise(self):
        fd = os.open(self.log, os.O_RDWR | os.O_CREAT, 0o644)
        os.close(fd)
        fakelog.unlock(fd)

    def test_same_bytes_and_lock_file_as_append_line(self):
        other = os.path.join(self.tmp, "other.log")
        for line in ('{"n": 1}', "caf\u00e9 \u4e2d", ""):
            fakelog.append(self.log, line)
            append_line(other, line, retry_s=1)
        self.assertEqual(self.raw(self.log), self.raw(other))
        self.assertTrue(os.path.isfile(self.log + ".lock"))

    def test_the_lock_is_free_again_after_an_append(self):
        fakelog.append(self.log, "a")
        self.assertEqual(append_line(self.log, "b", retry_s=0), "")

    def test_a_lock_held_past_the_window_still_writes_the_line(self):
        fd = os.open(self.log + ".lock", os.O_RDWR | os.O_CREAT, 0o644)
        self.addCleanup(os.close, fd)
        fakelog.lock(fd)
        started = time.monotonic()
        with mock.patch.object(fakelog, "WINDOW_S", 0.3):
            fakelog.append(self.log, "x")
        took = time.monotonic() - started
        self.assertGreaterEqual(took, 0.3)
        self.assertLess(took, 5)
        self.assertEqual(self.raw(self.log), b"x\n")

    def test_a_lock_that_is_not_supported_does_not_wait(self):
        started = time.monotonic()
        with mock.patch.object(fakelog, "lock", side_effect=OSError("not supported")):
            fakelog.append(self.log, "x")
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(self.raw(self.log), b"x\n")

    def test_a_lock_file_that_cannot_be_opened_still_writes_the_line(self):
        os.mkdir(self.log + ".lock")  # a directory where the lock file goes
        fakelog.append(self.log, "x")
        append_line(self.log, "y", retry_s=1)
        self.assertEqual(self.raw(self.log), b"x\ny\n")


class WindowsGit(unittest.TestCase):
    """AC-4, as text: what the step does on a runner shows in the job's log."""

    def setUp(self):
        path = os.path.join(ROOT, ".github", "workflows", "test.yml")
        with open(path, "r", encoding="utf-8", newline="") as fh:
            text = fh.read().replace("\r\n", "\n")
        self.steps = re.split(r"^      - ", text.split("    steps:\n", 1)[1], flags=re.M)[1:]

    def at(self, wanted):
        found = [i for i, step in enumerate(self.steps) if wanted in step]
        self.assertEqual(len(found), 1, wanted)
        return found[0]

    def test_the_step_is_windows_only_and_before_the_suite(self):
        at = self.at("name: git without its launcher\n")
        self.assertIn("if: runner.os == 'Windows'\n", self.steps[at])
        self.assertIn('>> "$GITHUB_PATH"', self.steps[at])
        self.assertIn("::warning::", self.steps[at])
        self.assertLess(at, self.at("run: python tests/run_parallel.py\n"))


if __name__ == "__main__":
    unittest.main()
