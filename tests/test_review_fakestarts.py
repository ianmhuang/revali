"""Acceptance tests for feature/lighter-test-processes (M3.75.2), AC-2 and AC-3.

AC-3: each fake is started the way the suite starts it (`python <stub> <args>`, the call log
set) under `-X importtime`, which names every module the process loads, one imported inside a
function included. No module of the `revali` package is among them, and the call is in the
log, so the line that needed revali before this change was written without it.

AC-2, from outside the fakes:

* The fake gh answers a table of calls with the exit code and the output it always gave, and
  leaves one JSON line per call, LF only, beside a `<log>.lock`.
* While another process holds the lock on `<log>.lock` and never frees it, a fake neither
  writes nor ends for seconds, then writes its whole line all the same and exits 0: no sooner
  than the 10 seconds of the window, and long before a second window would be over.

That a writer waits for a lock that is freed, and that overlapping writers lose no line, is
checked by tests/test_review_fakelogwriters.py, which this change leaves as it is.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

from tests.helpers import FAKE_BIN, ROOT, rmtree_force

HOLDER = """import os, sys
kept = []
for lock in sys.argv[1:]:
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    kept.append(fd)
sys.stdout.write("locked\\n")
sys.stdout.flush()
sys.stdin.read()
"""

# knobs of the ssh and wsl stubs a developer's shell may have set
KNOBS = (
    "REVALI_FAKE_WSL_PLAN",
    "REVALI_FAKE_SSH_DOWN",
    "REVALI_FAKE_SSH_BASH_FAILS",
    "REVALI_FAKE_SSH_SCRIPT_DROP",
    "REVALI_FAKE_SSH_RM_FAILS",
    "REVIEW_FAKE_WSL_DOWN",
)

WSL = ["-d", "Ubuntu", "-e", "bash", "-c", "git --version"]
WINDOW_S = 10.0  # AC-2: how long a fake waits for the lock before it writes anyway


def stub(name):
    return os.path.join(FAKE_BIN, name + "_stub.py")


def _stop(proc):
    if proc.poll() is None:
        proc.kill()
    proc.wait()
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        if pipe and not pipe.closed:
            pipe.close()


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali fakestarts "))
        self.addCleanup(rmtree_force, self.tmp)
        self.log = os.path.join(self.tmp, "fake.log")
        self.wsl_calls = os.path.join(self.tmp, "wsl-calls.txt")
        self.scenario = os.path.join(self.tmp, "scenario.json")
        self.set_scenario({})
        self.env = dict(os.environ)
        for name in KNOBS:
            self.env.pop(name, None)
        self.env.update(
            REVALI_FAKE_LOG=self.log,
            REVALI_FAKE_WSL_CALLS=self.wsl_calls,
            REVALI_FAKE_SCENARIO=self.scenario,
            REVALI_FAKE_REMOTE=os.path.join(self.tmp, "remote"),
            REVALI_HOME=os.path.join(self.tmp, "home"),
        )

    def set_scenario(self, data):
        with open(self.scenario, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh)

    def raw(self, path):
        if not os.path.isfile(path):
            return b""
        with open(path, "rb") as fh:
            return fh.read()

    def logged(self, path=None):
        """The call log's lines as objects; a line that is not whole JSON fails the test."""
        data = self.raw(path or self.log)
        self.assertNotIn(b"\r", data)
        if data:
            self.assertTrue(data.endswith(b"\n"), data[-80:])
        return [json.loads(line.decode("utf-8")) for line in data.split(b"\n") if line]

    def run_python(self, argv, env=None):
        return subprocess.run(
            [sys.executable] + argv,
            env=env or self.env,
            cwd=self.tmp,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )


def loaded_modules(res):
    """The modules `-X importtime` reported on the process's standard error."""
    return [
        line.rsplit("|", 1)[-1].strip()
        for line in res.stderr.splitlines()
        if line.startswith("import time:")
    ]


def of_revali(names):
    return sorted(name for name in names if name.split(".")[0] == "revali")


class ARunningFakeLoadsNoRevali(Case):
    """AC-3."""

    # one logging call of each fake that writes a call log, and the `exe` it logs
    CALLS = {
        "gh": (["auth", "status"], "gh"),
        "claude": (["-p", "hello"], "claude"),
        "ssh": (["winbox", "true"], "ssh"),
        "scp": (["-q", "winbox:nowhere"], "scp"),
        "agy": (["--version"], "agy-query"),
    }

    def test_the_listing_names_a_revali_import(self):
        # the checks below would pass on anything if the listing could not show an import
        code = "import sys; sys.path.insert(0, sys.argv[1]); import revali.state"
        res = self.run_python(["-X", "importtime", "-c", code, ROOT])
        self.assertEqual(res.returncode, 0, res.stderr[-500:])
        self.assertIn("revali.state", of_revali(loaded_modules(res)))

    def test_no_fake_that_logs_a_call_loads_revali(self):
        for name, (argv, exe) in self.CALLS.items():
            with self.subTest(fake=name):
                log = os.path.join(self.tmp, name + ".log")
                env = dict(self.env, REVALI_FAKE_LOG=log)
                res = self.run_python(["-X", "importtime", stub(name)] + argv, env=env)
                names = loaded_modules(res)
                self.assertIn("json", names, "no import listing: %s" % res.stderr[-300:])
                self.assertEqual(of_revali(names), [], "%s_stub.py loaded revali" % name)
                calls = self.logged(log)
                self.assertEqual([call.get("exe") for call in calls], [exe], res.stderr[-300:])
                self.assertEqual(calls[0]["argv"], argv)

    def test_the_wsl_stub_that_records_its_calls_neither(self):
        res = self.run_python(["-X", "importtime", stub("wsl_flaky")] + WSL)
        names = loaded_modules(res)
        self.assertIn("json", names, "no import listing: %s" % res.stderr[-300:])
        self.assertEqual(of_revali(names), [])
        self.assertEqual(self.raw(self.wsl_calls), b"probe\n")


class TheFakeGhAnswersAsBefore(Case):
    """AC-2: output, exit codes and the call log of the fake the suite starts most."""

    def test_a_table_of_calls(self):
        label = "repos/{owner}/{repo}/labels/"
        checks = [{"name": "test", "state": "SUCCESS", "bucket": "pass"}]
        merge = ["pr", "merge", "7", "--squash"]
        # (scenario, argv, exit code, standard output: text, or the JSON it parses to)
        table = [
            ({}, ["auth", "status"], 0, ""),
            ({"auth_exit": 1}, ["auth", "status"], 1, ""),
            ({}, ["api", "user"], 0, "me\n"),
            (
                {"labels": ["good first issue"]},
                ["api", label + "good%20first%20issue"],
                0,
                {"name": "good first issue"},
            ),
            ({"labels": ["bug"]}, ["api", label + "Bug"], 0, {"name": "Bug"}),
            ({"labels": ["bug"]}, ["api", label + "good%20first%20issue"], 1, ""),
            ({"label_view_exit": 4}, ["api", label + "bug"], 4, ""),
            ({}, merge, 0, ""),
            ({"merge_exit": 3}, merge, 3, ""),
            ({}, ["pr", "checks", "7"], 1, ""),
            ({"checks": checks}, ["pr", "checks", "7"], 0, checks),
            ({}, ["no", "such", "call"], 2, ""),
        ]
        for scenario, argv, code, out in table:
            with self.subTest(argv=argv, scenario=scenario):
                self.set_scenario(scenario)
                res = self.run_python([stub("gh")] + argv)
                self.assertEqual(res.returncode, code, res.stderr[-300:])
                if isinstance(out, str):
                    self.assertEqual(res.stdout, out)
                else:
                    self.assertEqual(json.loads(res.stdout), out)
        self.assertEqual(self.logged(), [{"exe": "gh", "argv": row[1]} for row in table])
        self.assertTrue(os.path.isfile(self.log + ".lock"), "no lock file beside the call log")

    def test_a_missing_label_and_an_unknown_call_say_so_on_standard_error(self):
        self.set_scenario({"labels": ["bug"]})
        res = self.run_python([stub("gh"), "api", "repos/{owner}/{repo}/labels/nope"])
        self.assertEqual((res.returncode, res.stdout), (1, ""))
        self.assertIn("Not Found (HTTP 404)", res.stderr)
        res = self.run_python([stub("gh"), "no", "such", "call"])
        self.assertEqual((res.returncode, res.stdout), (2, ""))
        self.assertIn("unhandled", res.stderr)


class ALockThatIsNeverFreed(Case):
    """AC-2: at most the window is waited for the lock, then the line is written anyway."""

    def test_a_fake_waits_the_window_then_writes_its_line(self):
        holder_py = os.path.join(self.tmp, "holder.py")
        with open(holder_py, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(HOLDER)
        holder = subprocess.Popen(
            [sys.executable, holder_py, self.log + ".lock", self.wsl_calls + ".lock"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        self.addCleanup(_stop, holder)
        self.assertEqual(holder.stdout.readline().strip(), "locked", "the holder got no lock")

        commands = {
            "gh": [stub("gh"), "auth", "status"],
            "wsl_flaky": [stub("wsl_flaky")] + WSL,
        }
        started = time.monotonic()
        procs = {}
        for name, cmd in commands.items():
            procs[name] = subprocess.Popen(
                [sys.executable] + cmd,
                env=self.env,
                cwd=self.tmp,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.addCleanup(_stop, procs[name])

        # well inside the window: a fake that ignored the lock would be done by now
        time.sleep(3.0)
        ended_early = sorted(name for name, proc in procs.items() if proc.poll() is not None)
        written_early = self.raw(self.log) + self.raw(self.wsl_calls)

        ended = {}
        for name, proc in procs.items():
            _out, err = proc.communicate(timeout=120)
            ended[name] = (proc.returncode, time.monotonic() - started, err.strip()[-500:])
        self.assertIsNone(holder.poll(), "the holder let go of the lock before the fakes ended")

        self.assertEqual(ended_early, [], "ended while the lock was held, inside the window")
        self.assertEqual(written_early, b"", "written while the lock was held, inside the window")
        for name, (code, took, err) in ended.items():
            with self.subTest(fake=name):
                self.assertEqual(code, 0, err)
                # each fake was started after `started` and waits from its own start
                self.assertGreaterEqual(took, WINDOW_S - 0.5, "wrote before the window was over")
                self.assertLess(took, WINDOW_S * 3, "waited far longer than the window")
        self.assertEqual(self.logged(), [{"exe": "gh", "argv": ["auth", "status"]}])
        self.assertEqual(self.raw(self.wsl_calls), b"probe\n")


if __name__ == "__main__":
    unittest.main()
