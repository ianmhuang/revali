"""Acceptance tests for feature/lighter-test-processes (M3.75.2), AC-4.

The workflow is read as text with the standard library (no YAML library): its steps, and of
each step the keys and the `run:` script.

* One step that only Windows jobs run adds a directory to the PATH of the steps after it
  (`GITHUB_PATH`), and it comes before the step that runs the suite, which runs on every job
  as it did.
* That step's own script is run with bash, as the runner runs it, against a Git for Windows
  directory built in a temporary directory: `<Git>/cmd/git.exe` (the launcher) and, under
  `<Git>/mingw64` or `<Git>/ucrt64`, `libexec/git-core` and `bin/git.exe` (the real one).
  `git` and `cygpath` are shell functions put before the script: `git --exec-path` prints the
  directory's `libexec/git-core`, as git does, and `cygpath` prints the path it is given.
  With the real `git.exe` there, the one directory added to the PATH is the one that holds
  it. Without it nothing is added, the step prints a `::warning::` line and still exits 0, so
  the job goes on through the launcher.

The matrix, the shards and the trigger are pinned by tests/test_review_eightshards.py and the
other workflow tests, which this change leaves as they are.
"""

import os
import re
import shlex
import subprocess
import sys
import tempfile
import textwrap
import unittest

from tests.helpers import FAKE_BIN, ROOT, rmtree_force

if FAKE_BIN not in sys.path:
    sys.path.insert(0, FAKE_BIN)

import hostbash  # noqa: E402  (the bash the suite's stubs use: Git Bash on Windows)

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "test.yml")

# what stands in for the runner's git and cygpath; a function is found before a program
FAKES = """git() {
    if [ "$#" -eq 1 ] && [ "$1" = "--exec-path" ]; then
        printf '%%s\\n' %(exec_path)s
        return 0
    fi
    echo "the stand-in git answers --exec-path only, not: $*" >&2
    return 1
}
cygpath() {
    for last; do :; done
    printf '%%s\\n' "$last"
}
"""


def indent_of(line):
    return len(line) - len(line.lstrip())


def workflow_steps():
    """The job's steps in order, each a dict of its keys; a `run: |` block is its script."""
    with open(WORKFLOW, "r", encoding="utf-8", newline="") as fh:
        text = fh.read().replace("\r\n", "\n")
    body = text.split("\n    steps:\n", 1)[1]
    steps = []
    for chunk in re.split(r"^      - ", body, flags=re.M)[1:]:
        lines = ("        " + chunk).split("\n")
        step = {}
        at = 0
        while at < len(lines):
            line = lines[at]
            at += 1
            if not line.strip() or line.lstrip().startswith("#") or indent_of(line) != 8:
                continue
            key, _, value = line.strip().partition(":")
            value = value.strip()
            if value == "|":
                block = []
                while at < len(lines) and (not lines[at].strip() or indent_of(lines[at]) > 8):
                    block.append(lines[at])
                    at += 1
                value = textwrap.dedent("\n".join(block)).strip("\n") + "\n"
            step[key.strip()] = value
        steps.append(step)
    return steps


def windows_only(step):
    cond = step.get("if", "")
    return "windows" in cond.lower() and "!=" not in cond


def path_steps(steps):
    """Where the Windows-only steps that add to the PATH of later steps are."""
    return [
        at
        for at, step in enumerate(steps)
        if windows_only(step) and "GITHUB_PATH" in step.get("run", "")
    ]


class TheStepInTheWorkflow(unittest.TestCase):
    def test_one_windows_only_step_adds_to_path_before_the_suite_runs(self):
        steps = workflow_steps()
        added = path_steps(steps)
        self.assertEqual(len(added), 1, "Windows-only steps that add to PATH: %r" % added)
        suite = [at for at, step in enumerate(steps) if "run_parallel.py" in step.get("run", "")]
        self.assertEqual(len(suite), 1, "steps that run the suite: %r" % suite)
        self.assertLess(added[0], suite[0], "the suite step would not see the new PATH")

    def test_the_suite_step_still_runs_on_every_job(self):
        steps = workflow_steps()
        suite = [step for step in steps if "run_parallel.py" in step.get("run", "")]
        self.assertEqual(len(suite), 1)
        self.assertNotIn("if", suite[0])
        self.assertEqual(suite[0]["run"].strip(), "python tests/run_parallel.py")


class TheStepRun(unittest.TestCase):
    def setUp(self):
        steps = workflow_steps()
        added = path_steps(steps)
        self.assertEqual(len(added), 1, "Windows-only steps that add to PATH: %r" % added)
        self.step = steps[added[0]]
        self.assertEqual(self.step.get("shell"), "bash", "this test runs the script with bash")
        self.bash = hostbash.find_bash()
        if not self.bash:
            self.skipTest(hostbash.missing_message())
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali gitstep "))
        self.addCleanup(rmtree_force, self.tmp)

    def program(self, *parts):
        path = os.path.join(*parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("#!/bin/sh\nexit 0\n")
        os.chmod(path, 0o755)
        return path

    def git_dir(self, name, arch, real, bin_dir=True):
        """A Git for Windows directory: the launcher, git's exec path and, with `real`, the
        git.exe the launcher starts."""
        root = os.path.join(self.tmp, name)
        self.program(root, "cmd", "git.exe")
        os.makedirs(os.path.join(root, arch, "libexec", "git-core"))
        if bin_dir:
            os.makedirs(os.path.join(root, arch, "bin"))
        if real:
            self.program(root, arch, "bin", "git.exe")
        return root

    def run_step(self, root, arch):
        """(the finished process, the lines the step added to GITHUB_PATH)."""
        # git prints its exec path with forward slashes on Windows as well
        exec_path = "/".join([root.replace("\\", "/"), arch, "libexec", "git-core"])
        script = os.path.join(root, "step.sh")
        with open(script, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(FAKES % {"exec_path": shlex.quote(exec_path)})
            fh.write(self.step["run"])
        github_path = os.path.join(root, "github_path")
        with open(github_path, "w", encoding="utf-8"):
            pass  # the runner hands the step an empty file
        res = subprocess.run(
            [self.bash, "--noprofile", "--norc", "-eo", "pipefail", script.replace("\\", "/")],
            env=dict(os.environ, GITHUB_PATH=github_path),
            cwd=root,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        with open(github_path, "r", encoding="utf-8", errors="replace") as fh:
            added = [line.strip() for line in fh.read().splitlines() if line.strip()]
        return res, added

    def test_the_directory_of_the_real_git_is_put_on_path(self):
        for arch in ("mingw64", "ucrt64"):
            with self.subTest(arch=arch):
                root = self.git_dir("Git " + arch, arch, real=True)
                res, added = self.run_step(root, arch)
                self.assertEqual(res.returncode, 0, res.stderr[-500:])
                self.assertEqual(len(added), 1, "added to PATH: %r" % added)
                self.assertTrue(os.path.isdir(added[0]), "not a directory: %r" % added[0])
                self.assertTrue(
                    os.path.samefile(added[0], os.path.join(root, arch, "bin")),
                    "%r is not the directory of the real git.exe" % added[0],
                )
                self.assertNotIn("::warning::", res.stdout + res.stderr)

    def test_without_the_real_git_the_step_warns_and_adds_nothing(self):
        for name, bin_dir in (("no bin", False), ("empty bin", True)):
            with self.subTest(case=name):
                root = self.git_dir("Git " + name, "mingw64", real=False, bin_dir=bin_dir)
                res, added = self.run_step(root, "mingw64")
                self.assertEqual(res.returncode, 0, res.stderr[-500:])
                self.assertEqual(added, [], "added to PATH with no real git.exe there")
                warned = [ln for ln in res.stdout.splitlines() if ln.startswith("::warning::")]
                self.assertEqual(len(warned), 1, res.stdout[-500:])


if __name__ == "__main__":
    unittest.main()
