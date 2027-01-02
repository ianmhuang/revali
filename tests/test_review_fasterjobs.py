"""Acceptance tests for ci-faster-jobs, the CI workflow and the runner (AC-1 to AC-7).

The workflow is read from its text with the standard library (no YAML library).

* AC-1, AC-2: the matrix is 20 jobs, and the shards of each system and Ubuntu Python version,
  applied to this repository's collected suite, hold every test once with no shard empty.
* AC-3 to AC-5: for each system, the steps its jobs run before the suite and that write to
  GITHUB_ENV are run with bash, and what they wrote is what the suite step would get. A
  `sitecustomize` module gives the step's Python the number of CPUs of the pretended machine.
* AC-6: lint, the other steps, the trigger, the permissions and the time limit.
* AC-7: the test classes that pin the matrix accept the committed workflow and report a failure
  on copies with a shard missing, doubled or misnumbered. Their tests that start a process are
  skipped there: the matrix checks are the ones asked about, and they need none.
"""

import importlib
import io
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from collections import Counter
from unittest import mock

from tests import run_parallel
from tests.helpers import FAKE_BIN, ROOT, rmtree_force

if FAKE_BIN not in sys.path:
    sys.path.insert(0, FAKE_BIN)

import hostbash  # noqa: E402  (the bash the suite's stubs use: Git Bash on Windows)

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "test.yml")
RUNNER = os.path.join(ROOT, "tests", "run_parallel.py")
SHARD_VAR = "RUN_PARALLEL_SHARD"
JOBS_VAR = "RUN_PARALLEL_JOBS"
SUITE = "python tests/run_parallel.py"
RUNNER_TEMP = "D:\\a\\_temp"

# (name or action, condition) of the steps there were before the change, in order
STEPS_BEFORE = [
    ("actions/checkout", ""),
    ("actions/setup-python", ""),
    ("runner facts", ""),
    ("install lint tools", "matrix.lint"),
    ("lint", "matrix.lint"),
    ("GNU coreutils", "runner.os == 'macOS'"),
    ("git without its launcher", "runner.os == 'Windows'"),
    ("suite", ""),
]

# the step's `python`, whatever this machine calls its own
PYTHON_FUNCTIONS = """python() { "$REVIEW_PYTHON" "$@"; }
python3() { "$REVIEW_PYTHON" "$@"; }
"""
FAKE_CPUS = """import os

_n = int(os.environ["REVIEW_CPUS"])
os.cpu_count = lambda: _n
if hasattr(os, "process_cpu_count"):
    os.process_cpu_count = lambda: _n
"""

THREE_CLASSES = """import os
import unittest


class One(unittest.TestCase):
    def test_the_worker_has_no_worker_count(self):
        self.assertNotIn("RUN_PARALLEL_JOBS", os.environ)


class Two(unittest.TestCase):
    def test_b(self):
        pass


class Three(unittest.TestCase):
    def test_c(self):
        pass
"""


def workflow_text():
    with open(WORKFLOW, "r", encoding="utf-8", newline="") as fh:
        return fh.read().replace("\r\n", "\n")


def indent(line):
    return len(line) - len(line.lstrip())


def under(text, head):
    """The lines that are no comment below the first `head` line and indented deeper."""
    lines = [ln for ln in text.split("\n") if ln.strip() and not ln.lstrip().startswith("#")]
    at = next(i for i, ln in enumerate(lines) if ln.strip() == head)
    out = []
    for ln in lines[at + 1 :]:
        if indent(ln) <= indent(lines[at]):
            break
        out.append(ln)
    return out


def matrix(text):
    jobs = []
    for ln in under(text, "include:"):
        item = ln.strip()
        if item.startswith("- "):
            jobs.append({})
            item = item[2:]
        key, _, value = item.partition(":")
        jobs[-1][key.strip()] = value.strip().strip("\"'")
    return jobs


def steps_of(text):
    """The job's steps in order, each a dict of its keys; a `run: |` block is its script."""
    body = text.split("\n    steps:\n", 1)[1]
    steps = []
    for chunk in re.split(r"^      - ", body, flags=re.M)[1:]:
        lines = ("        " + chunk).split("\n")
        step = {}
        at = 0
        while at < len(lines):
            line = lines[at]
            at += 1
            if not line.strip() or line.lstrip().startswith("#") or indent(line) != 8:
                continue
            key, _, value = line.strip().partition(":")
            value = value.strip()
            if value == "|":
                block = []
                while at < len(lines) and (not lines[at].strip() or indent(lines[at]) > 8):
                    block.append(lines[at])
                    at += 1
                value = textwrap.dedent("\n".join(block)).strip("\n") + "\n"
            step[key.strip()] = value
        steps.append(step)
    return steps


def runs_on(step, system):
    """Whether a job without lint on `system` (Windows, macOS, Linux) runs the step."""
    condition = step.get("if", "")
    if not condition:
        return True
    if condition == "matrix.lint":
        return False
    m = re.fullmatch(r"(?:\$\{\{\s*)?runner\.os\s*(==|!=)\s*'(\w+)'(?:\s*\}\})?", condition)
    if not m:
        raise AssertionError("a condition this test cannot evaluate: %r" % condition)
    return (m.group(2) == system) == (m.group(1) == "==")


class Jobs(unittest.TestCase):
    def setUp(self):
        self.text = workflow_text()
        self.jobs = matrix(self.text)

    def test_a_push_starts_twenty_jobs(self):
        # AC-1
        self.assertEqual(
            dict(Counter((job["os"], job["python"]) for job in self.jobs)),
            {
                ("ubuntu-latest", "3.11"): 2,
                ("ubuntu-latest", "3.x"): 2,
                ("windows-latest", "3.x"): 11,
                ("macos-latest", "3.x"): 5,
            },
        )
        self.assertEqual(len(self.jobs), 20)

    def test_the_jobs_of_each_system_run_the_suite_once(self):
        # AC-2: on the suite as it is, split by the class times of the Windows jobs. The macOS
        # and Ubuntu jobs have their own since ci/even-shards: see tests/test_shard_durations.py
        res = subprocess.run(
            [sys.executable, RUNNER, "--list"],
            cwd=ROOT,
            env={k: v for k, v in os.environ.items() if k not in (SHARD_VAR, JOBS_VAR)},
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        suite = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        self.assertGreater(len(suite), 1000)
        weights = run_parallel.class_weights(
            suite, run_parallel.load_durations(os.path.join(ROOT, "tests", "durations.json"))
        )
        groups = {}
        for job in self.jobs:
            value = (int(job["shard"]), int(job["shards"]))
            groups.setdefault((job["os"], job["python"]), []).append(value)
        sizes = {("windows-latest", "3.x"): 11, ("macos-latest", "3.x"): 5}
        self.assertEqual(len(groups), 4)
        for group, shards in groups.items():
            with self.subTest(group=group):
                self.assertEqual(len(shards), sizes.get(group, 2))
                parts = [run_parallel.select_shard(suite, k, n, weights) for k, n in shards]
                self.assertTrue(all(parts), "a job without tests")
                self.assertEqual(sorted(tid for part in parts for tid in part), sorted(suite))

    def test_lint_the_other_steps_and_the_limits_stay(self):
        # AC-6
        self.assertEqual(len(self.jobs), 20)
        self.assertEqual(
            [job for job in self.jobs if "lint" in job],
            [{"os": "ubuntu-latest", "python": "3.x", "lint": "true", "shard": "1", "shards": "2"}],
        )
        steps = [
            (step.get("name") or step.get("uses", "").split("@")[0], step.get("if", ""))
            for step in steps_of(self.text)
        ]
        self.assertEqual([step for step in steps if step in STEPS_BEFORE], STEPS_BEFORE)
        self.assertEqual([ln.strip() for ln in under(self.text, "on:")], ["push:"])
        permissions = [ln.strip() for ln in under(self.text, "permissions:")]
        self.assertEqual(permissions, ["contents: read"])
        self.assertEqual(re.findall(r"timeout-minutes: *(\d+)", self.text), ["70"])


class SuiteSettings(unittest.TestCase):
    """AC-3 to AC-5: what the steps before it leave in the suite step's environment."""

    def setUp(self):
        self.bash = hostbash.find_bash()
        if not self.bash:
            self.skipTest(hostbash.missing_message())
        self.text = workflow_text()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali faster jobs "))
        self.addCleanup(rmtree_force, self.tmp)
        with open(
            os.path.join(self.tmp, "sitecustomize.py"), "w", encoding="utf-8", newline="\n"
        ) as fh:
            fh.write(FAKE_CPUS)

    def settings(self, system, cpus):
        """{name: value} written to GITHUB_ENV by the steps a job on `system` runs before the
        suite, on a machine with `cpus` processors."""
        steps = steps_of(self.text)
        suite = [i for i, step in enumerate(steps) if step.get("run") == SUITE]
        self.assertEqual(len(suite), 1)
        out = os.path.join(self.tmp, "github_env")
        with open(out, "w", encoding="utf-8"):
            pass
        for step in steps[: suite[0]]:
            if "GITHUB_ENV" not in step.get("run", "") or not runs_on(step, system):
                continue
            script = os.path.join(self.tmp, "step.sh")
            with open(script, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(PYTHON_FUNCTIONS + step["run"])
            res = subprocess.run(
                [self.bash, "--noprofile", "--norc", "-eo", "pipefail", script.replace("\\", "/")],
                env=dict(
                    os.environ,
                    GITHUB_ENV=out.replace("\\", "/"),
                    RUNNER_TEMP=RUNNER_TEMP,
                    RUNNER_OS=system,
                    PYTHONPATH=self.tmp,
                    REVIEW_PYTHON=sys.executable,
                    REVIEW_CPUS=str(cpus),
                ),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        with open(out, "r", encoding="utf-8") as fh:
            lines = [line.strip() for line in fh.read().splitlines() if line.strip()]
        return dict(line.split("=", 1) for line in lines)

    def workers(self, settings, cpus):
        """The worker count the runner takes with these settings on that machine."""
        with mock.patch.object(run_parallel.os, "cpu_count", return_value=cpus):
            return run_parallel.default_jobs(settings)

    def test_windows_moves_the_temp_files_and_keeps_one_worker_per_cpu(self):
        # AC-3, AC-5
        settings = self.settings("Windows", 4)
        self.assertEqual(settings, {"TEMP": RUNNER_TEMP, "TMP": RUNNER_TEMP})
        self.assertEqual(self.workers(settings, 4), 4)

    def test_macos_and_ubuntu_run_two_workers_per_cpu_and_keep_their_temp(self):
        # AC-4, AC-3: 3 CPUs give 6 workers, 4 give 8
        for system, cpus, workers in (("macOS", 3, 6), ("Linux", 4, 8)):
            with self.subTest(system=system):
                settings = self.settings(system, cpus)
                self.assertEqual(settings, {JOBS_VAR: str(workers)})
                self.assertEqual(self.workers(settings, cpus), workers)
        # and the job itself sets nothing but the shard for every system
        job_env = [ln.strip().split(":", 1)[0] for ln in under(self.text, "env:")]
        self.assertEqual(job_env, [SHARD_VAR])

    def test_j_goes_before_the_variable_and_a_worker_gets_neither(self):
        # AC-5: with CI's variable set, `-j` still decides, and a test that starts the runner
        # itself has the default count: the variable ends at the runner
        tests = os.path.join(self.tmp, "tree", "tests")
        os.makedirs(tests)
        for name, text in (("__init__.py", ""), ("test_three.py", THREE_CLASSES)):
            with open(os.path.join(tests, name), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
        env = {k: v for k, v in os.environ.items() if k != SHARD_VAR}
        env[JOBS_VAR] = "3"
        res = subprocess.run(
            [sys.executable, RUNNER, "-j", "2", "-s", tests, "-t", os.path.dirname(tests)],
            env=env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertIn("3 tests in 2 worker(s)", res.stdout)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


# --- AC-7: the tests that pin the layout, on broken copies of the workflow ---------------


def rewritten(text, system, change):
    """`text` with the matrix entries of `system` replaced by `change(entries)`."""
    entry = re.compile(r"(?m)^ *- os: %s-latest\n(?: +(?!- )\w+: [^\n]+\n)+" % system)
    found = list(entry.finditer(text))
    entries = [m.group(0) for m in found]
    return text[: found[0].start()] + "".join(change(entries)) + text[found[-1].end() :]


def missing(entries):
    return entries[:-1]


def doubled(entries):
    return entries + entries[-1:]


def misnumbered(entries):
    return entries[:-1] + [re.sub(r"(?m)^( +shard: )\d+$", r"\g<1>1", entries[-1])]


# which kinds each class refused before the change: the last two count the jobs only
ALL = (missing, doubled, misnumbered)
PINNING = (
    ("tests.test_ci_workflow", "Workflow", ALL),
    ("tests.test_review_cishards", "Wiring", ALL),
    ("tests.test_review_eightshards", "EightWindowsJobs", ALL),
    ("tests.test_review_macosleg", "MacosLeg", ALL),
    ("tests.test_review_macosthree", "ThreeMacosJobs", ALL),
    ("tests.test_review_ubuntushards", "FourUbuntuJobs", ALL),
    ("tests.test_review_windowsleg", "Legs", (missing, doubled)),
    ("tests.test_review_ciworkflow", "Matrix", (missing, doubled)),
)


def failures_on(module, name, text):
    """The failed tests of a class of this repository, the workflow file reading as `text`."""
    case = getattr(importlib.import_module(module), name)
    target = os.path.normcase(os.path.abspath(WORKFLOW))
    real = open
    reads = []

    def fake(file, *args, **kwargs):
        if isinstance(file, (str, os.PathLike)):
            if os.path.normcase(os.path.abspath(os.fspath(file))) == target:
                reads.append(file)
                return io.StringIO(text)
        return real(file, *args, **kwargs)

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(case)
    result = unittest.TestResult()
    no_process = mock.patch("subprocess.run", side_effect=unittest.SkipTest("no process here"))
    with mock.patch("builtins.open", fake), no_process:
        suite.run(result)
    if result.errors or not reads or not result.testsRun:
        raise AssertionError("%s.%s did not run as meant: %r" % (module, name, result.errors))
    return [str(test) for test, _text in result.failures]


class PinningTests(unittest.TestCase):
    def test_they_accept_the_new_layout_and_refuse_a_wrong_shard(self):
        good = workflow_text()
        systems = Counter(job["os"] for job in matrix(good))
        self.assertEqual((systems["windows-latest"], systems["macos-latest"]), (11, 5))
        for module, name, kinds in PINNING:
            with self.subTest(test=module):
                self.assertEqual(failures_on(module, name, good), [])
            for system in ("windows", "macos"):
                for change in kinds:
                    with self.subTest(test=module, system=system, shard=change.__name__):
                        text = rewritten(good, system, change)
                        self.assertNotEqual(text, good)
                        self.assertTrue(failures_on(module, name, text), "it was not noticed")


if __name__ == "__main__":
    unittest.main()
