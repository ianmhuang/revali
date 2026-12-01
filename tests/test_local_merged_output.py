"""fix/local-merged-output (M3.45): a `local` runner step's standard output and standard error
are one stream, in the order the step wrote them, as in the wsl and ssh logs (AC-1, AC-2), so
the diagnosis prompt's "last 200 lines" holds what the step printed last (AC-3). `run_shell`
without the option is unchanged (AC-4); PROMPT_VERSION (AC-5) and docs/sandbox.md (AC-6).

The runner runs for real: a real worktree of the fixture repository and a real child Python."""

import os
import subprocess
import unittest
from unittest import mock

from revali import EXIT_ACTION, PROMPT_VERSION, procs
from revali.config import PlatformCfg
from revali.procs import ProcTimeout
from revali.runners import LocalRunner
from tests.fixtures.make_sample_repo import LOCAL_NEW_TEST, PY, toml_str
from tests.helpers import ROOT, RepoCase, claude_entry, git, run_cli

LABEL = "validate-r1"

# writes to the two streams in turn, flushing each line, then fails
ALTERNATE = """import sys
for i in range(5):
    print("out %d" % i, flush=True)
    print("err %d" % i, file=sys.stderr, flush=True)
sys.exit(3)
"""
ORDER = [line for i in range(5) for line in ("out %d" % i, "err %d" % i)]

# fails only inside the validation's worktree (revali-validate-r1-*): 300 lines on standard
# error, then the test runner's summary on standard output
NOISY = """import os
import sys
if "revali-validate-" not in os.getcwd():
    sys.exit(0)
for i in range(300):
    print("warning %d" % i, file=sys.stderr, flush=True)
print("SUMMARY: FAILED (failures=1)", flush=True)
sys.exit(1)
"""
SUMMARY = "SUMMARY: FAILED (failures=1)"


def repo_file(*parts):
    with open(os.path.join(ROOT, *parts), "r", encoding="utf-8") as fh:
        return fh.read()


class LocalStep(RepoCase):
    def session(self, steps, extra):
        logs = os.path.join(self.tmp, "logs")
        head = git(["rev-parse", "HEAD"], self.repo).strip()
        runner = LocalRunner(PlatformCfg(runner="local", command_timeout_min=1))
        return logs, runner.run(self.repo, head, steps, extra, logs, LABEL)

    def test_output_keeps_the_order_written(self):
        # AC-1
        _, report = self.session([("test", PY + " alt.py")], {"alt.py": ALTERNATE})
        step = report.failed
        self.assertEqual(step.returncode, 3)
        self.assertEqual(step.text.splitlines(), ORDER)
        self.assertEqual(step.stderr, "")

    def test_step_log_holds_the_same_order(self):
        # AC-2
        logs, report = self.session([("test", PY + " alt.py")], {"alt.py": ALTERNATE})
        with open(os.path.join(logs, "%s-test.log" % LABEL), "r", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        self.assertEqual(lines[0], "$ %s alt.py" % PY)
        self.assertEqual(lines[1], "(exit 3)")
        self.assertEqual(lines[2], "")
        self.assertEqual(lines[3:], ORDER)

    def test_a_step_that_times_out_has_no_output(self):
        # AC-4: the timeout path is unchanged
        with mock.patch("revali.runners.run_shell", side_effect=ProcTimeout("timed out")):
            _, report = self.session([("test", "anything")], {})
        step = report.failed
        self.assertTrue(step.timed_out)
        self.assertEqual(step.text, "")


class DiagnosisSeesTheLastLines(RepoCase):
    """AC-3: the whole pipeline on the real local runner."""

    def test_summary_after_long_stderr_reaches_the_prompt(self):
        self.use_real_local_runner()
        self.write("noisy.py", NOISY)
        cfg = self.read("revali.toml").replace(
            "new_test = %s" % toml_str(LOCAL_NEW_TEST),
            "new_test = %s" % toml_str(PY + " noisy.py"),
        )
        self.assertNotEqual(cfg, self.read("revali.toml"))
        self.write("revali.toml", cfg)
        self.commit_all("noisy new_test")
        diagnosis = {
            "summary": "the new test fails.",
            "cause": "code",
            "introduced_by": "branch",
            "failures": [
                {
                    "test": "noisy.py",
                    "cause": "code",
                    "introduced_by": "branch",
                    "note": "fails",
                }
            ],
            "recommendation": "fix it",
        }
        self.claude(claude_entry(), claude_entry(diagnosis, write_tests=False))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)
        prompt = self.read(".revali/feature__mul/logs/prompt-diagnose-1.md")
        section = prompt.split("## Output of the failed step (last 200 lines)")[1]
        section = section.split("## The same test files on the base branch")[0]
        self.assertIn(SUMMARY, section)
        self.assertIn("warning 299", section)
        self.assertNotIn("warning 0\n", section)


class RunShellDefault(unittest.TestCase):
    """AC-4: without the option the call is what it was; with it, one pipe."""

    def kwargs(self, **opts):
        done = subprocess.CompletedProcess("x", 0, stdout="o", stderr=None)
        with mock.patch("revali.procs.subprocess.run", return_value=done) as sp:
            res = procs.run_shell("echo x", **opts)
        return sp.call_args.kwargs, res

    def test_default_captures_the_streams_apart(self):
        kw, _ = self.kwargs()
        self.assertTrue(kw.get("capture_output"))
        self.assertNotIn("stdout", kw)
        self.assertNotIn("stderr", kw)

    def test_merged_sends_stderr_into_stdout(self):
        kw, res = self.kwargs(merge_stderr=True)
        self.assertNotIn("capture_output", kw)
        self.assertEqual(kw.get("stdout"), subprocess.PIPE)
        self.assertEqual(kw.get("stderr"), subprocess.STDOUT)
        self.assertEqual(res.stdout, "o")
        self.assertEqual(res.stderr, "")

    def test_merged_timeout_is_still_reported(self):
        boom = subprocess.TimeoutExpired("x", 1)
        with mock.patch("revali.procs.subprocess.run", side_effect=boom):
            with self.assertRaises(ProcTimeout):
                procs.run_shell("echo x", timeout=1, merge_stderr=True)


class VersionAndDocs(unittest.TestCase):
    def test_prompt_version(self):
        # AC-5: "21" for this change; a later bump keeps the test true
        self.assertGreaterEqual(int(PROMPT_VERSION), 21)

    def test_sandbox_page(self):
        # AC-6
        text = " ".join(repo_file("docs", "sandbox.md").split())
        self.assertIn(
            "The local runner records a step's standard output and standard error as one"
            " stream, in the order the step wrote them",
            text,
        )


if __name__ == "__main__":
    unittest.main()
