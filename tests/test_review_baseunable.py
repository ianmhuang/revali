"""A base rerun whose sandbox session cannot run is missing evidence, not the end of the run
(AC-3), over the real ssh runner too (AC-4); a bug there, and the same errors in the baseline
and the validation, still stop the run (AC-5)."""

import errno
import os
import types
import unittest
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR, runners
from revali.config import UserConfig, load_project_config
from revali.procs import ExeNotFound, ProcTimeout
from revali.state import RunLog, State
from revali.validate import rerun_on_base
from tests.helpers import RepoCase, claude_entry, git, run_cli
from tests.test_ssh_runner import HAVE_BASH, SshCase, without_scp

DIAGNOSIS = {
    "summary": "the product test fails on the branch.",
    "cause": "code",
    "introduced_by": "unknown",
    "failures": [
        {
            "test": "tests/test_review_mul.py::MulTests::test_product",
            "cause": "code",
            "introduced_by": "unknown",
            "note": "expected 12, got 7",
        }
    ],
    "recommendation": "return a * b",
}


class WholeRun(RepoCase):
    """`revali run` whose validation fails in new_test, with one sandbox session raising."""

    def run_raising(self, label, exc):
        real = runners.FakeRunner.run

        def session(runner, root, ref, steps, extra, logs, name, *args, **kw):
            if name == label:
                raise exc
            return real(runner, root, ref, steps, extra, logs, name, *args, **kw)

        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        self.claude(claude_entry(), claude_entry(DIAGNOSIS, write_tests=False))
        with mock.patch.object(runners.FakeRunner, "run", session):
            return run_cli(["run", "--foreground"])

    def assert_unavailable(self, exc):
        code, out = self.run_raising("base-r1", exc)
        self.assertEqual(code, EXIT_ACTION, out)
        reason = str(exc)
        section = self.read(".revali/feature__mul/tests.md").split("## Validation 1")[1]
        lines = [ln for ln in section.splitlines() if "unavailable" in ln and reason in ln]
        self.assertEqual(len(lines), 1, section)
        log = self.read(".revali/feature__mul/logs/revali.log").splitlines()
        self.assertTrue([ln for ln in log if "unavailable" in ln and reason in ln], log)
        sessions = self.fake_calls("claude")
        self.assertEqual(len(sessions), 2)  # the review, then the diagnosis
        self.assertIn("no `new_test` result from the base branch", sessions[1]["prompt"])
        self.assertIn(reason, sessions[1]["prompt"])
        state = State.load(self.rdir())
        self.assertEqual([v["result"] for v in state.validations], ["FAIL"])
        self.assertEqual(state.validations[0]["cause"], "code")  # the diagnosis is recorded
        self.assertEqual(state.last_exit, EXIT_ACTION)

    def test_an_ssh_timeout_is_missing_evidence(self):
        self.assert_unavailable(ProcTimeout("timed out after 75s: ssh"))

    def test_a_full_disk_is_missing_evidence(self):
        self.assert_unavailable(OSError(errno.ENOSPC, "No space left on device"))

    def assert_stops(self, label, exc, message):
        code, out = self.run_raising(label, exc)
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn(message, out)
        self.assertEqual(State.load(self.rdir()).validations, [])

    def test_a_bug_in_the_base_rerun_stops_the_run(self):
        self.assert_stops(
            "base-r1", AttributeError("no such thing"), "AttributeError: no such thing"
        )

    def test_a_missing_program_in_the_validation_stops_the_run(self):
        self.assert_stops(
            "validate-r1",
            ExeNotFound("executable not found on PATH: git"),
            "the run stopped with ExeNotFound: executable not found on PATH: git",
        )

    def test_a_timeout_in_the_baseline_stops_the_run(self):
        self.assert_stops(
            "baseline",
            ProcTimeout("timed out after 300s: git"),
            "the baseline crashed: ProcTimeout: timed out after 300s: git",
        )


class OverSsh(SshCase):
    """The rerun over the real SshRunner; the stubs' directory plays the host."""

    def rerun(self):
        rdir = self.rdir()
        os.makedirs(rdir, exist_ok=True)
        rel = "tests/test_review_mul.py"
        self.write(rel, "import unittest\n")
        ctx = types.SimpleNamespace(
            cfg=load_project_config(self.repo, UserConfig()),
            base="main",
            base_sha=git(["rev-parse", "origin/main"], self.repo).strip(),
            branch="feature/mul",
            repo_root=self.repo,
            rdir=rdir,
            logs=os.path.join(rdir, "logs"),
        )
        log = RunLog(rdir, quiet=True, logs_dir="logs")
        failed = types.SimpleNamespace(name="new_test")
        return rerun_on_base(ctx, State(test_files=[rel]), failed, 1, log)

    def rerun_with_slow(self, stub, nth):
        """The rerun with the `nth` call of `stub` running into its time limit."""
        real = runners.run
        seen = []

        def run(cmd, *args, **kw):
            if any(str(part).endswith(stub) for part in cmd):
                seen.append(cmd)
                if len(seen) == nth:
                    kw["timeout"] = 0.001
            return real(cmd, *args, **kw)

        with mock.patch.object(runners, "run", run):
            return self.rerun()

    def assert_unavailable_and_cleaned(self, result, reason):
        self.assertFalse(result.available)
        self.assertIn(reason, result.reason)
        removals = [
            argv for exe, argv in self.calls() if exe == "ssh" and argv[-1].startswith("rm -rf ")
        ]
        self.assertEqual(len(removals), 1, self.calls())
        self.assertEqual(self.remote_leftovers(), [])

    def test_scp_missing(self):
        os.environ.pop("REVALI_SCP_CMD")
        with without_scp():
            result = self.rerun()
        self.assert_unavailable_and_cleaned(result, "executable not found on PATH: scp")

    def test_the_upload_takes_too_long(self):
        result = self.rerun_with_slow("scp_stub.py", 1)
        self.assert_unavailable_and_cleaned(result, "timed out after 0.001s")

    @unittest.skipUnless(HAVE_BASH, "needs bash")
    def test_the_copy_of_the_logs_takes_too_long(self):
        result = self.rerun_with_slow("scp_stub.py", 2)
        self.assert_unavailable_and_cleaned(result, "timed out after 0.001s")
