"""The base rerun is evidence for the diagnosis: a session that cannot run there is a reason on
the result, whatever kept it from running, and never the end of the run (M3.94)."""

import os
import types
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR, runners
from revali.config import UserConfig, load_project_config
from revali.procs import ExeNotFound, ProcTimeout
from revali.state import RunLog, State
from revali.validate import rerun_on_base
from tests.helpers import RepoCase, claude_entry, git, run_cli
from tests.test_base_rerun import (
    BASE_OUT,
    REVALI_LOG,
    TESTS_MD,
    diagnosis,
    failing_new_test,
)
from tests.test_ssh_runner import SshCase, without_scp

CANNOT_RUN = (
    ProcTimeout("timed out after 300s: git"),
    ExeNotFound("executable not found on PATH: scp"),
    OSError(28, "No space left on device"),
)


class Pipeline(RepoCase):
    def run_with(self, label, exc):
        """A whole run whose sandbox session `label` raises `exc`."""
        real = runners.FakeRunner.run

        def session(runner, repo_root, ref, steps, extra_files, logs_dir, name, *args, **kw):
            if name == label:
                raise exc
            return real(runner, repo_root, ref, steps, extra_files, logs_dir, name, *args, **kw)

        self.runner_scenario(failing_new_test())
        self.claude(claude_entry(), claude_entry(diagnosis("code", "unknown"), write_tests=False))
        with mock.patch.object(runners.FakeRunner, "run", session):
            return run_cli(["run", "--foreground"])

    def assert_goes_on(self, exc):
        code, out = self.run_with("base-r1", exc)
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertNotIn("the run stopped with", out)
        section = self.read(TESTS_MD).split("## Validation 1")[1]
        self.assertIn("### Base rerun", section)
        self.assertIn("unavailable", section)
        self.assertIn(str(exc), section)
        self.assertNotIn(BASE_OUT, section)
        self.assertRegex(self.read(REVALI_LOG), r"base rerun: unavailable, sandbox error: ")
        sessions = self.fake_calls("claude")
        self.assertEqual(len(sessions), 2)  # the review and the diagnosis
        self.assertIn("no `new_test` result from the base branch", sessions[1]["prompt"])
        self.assertIn(str(exc), sessions[1]["prompt"])
        state = State.load(self.rdir())
        self.assertEqual([v["result"] for v in state.validations], ["FAIL"])
        self.assertEqual(state.stage, "needs_action")

    def test_a_timeout_goes_on(self):
        self.assert_goes_on(CANNOT_RUN[0])

    def test_a_missing_program_goes_on(self):
        self.assert_goes_on(CANNOT_RUN[1])

    def test_an_os_error_goes_on(self):
        self.assert_goes_on(CANNOT_RUN[2])

    def test_a_bug_still_stops_the_run(self):
        code, out = self.run_with("base-r1", TypeError("a bug"))
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("the run stopped with TypeError: a bug", out)

    def test_the_validation_itself_still_stops(self):
        code, out = self.run_with("validate-r1", CANNOT_RUN[0])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("the run stopped with ProcTimeout: timed out after 300s: git", out)

    def test_the_baseline_still_stops(self):
        code, out = self.run_with("baseline", CANNOT_RUN[1])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("the baseline crashed: ExeNotFound: executable not found on PATH: scp", out)


class RealSshRunner(SshCase):
    """rerun_on_base over the real SshRunner; the host is the stubs' directory."""

    def rerun(self):
        rdir = self.rdir()
        os.makedirs(rdir, exist_ok=True)
        ctx = types.SimpleNamespace(
            cfg=load_project_config(self.repo, UserConfig()),
            base="main",
            base_sha=git(["rev-parse", "origin/main"], self.repo).strip(),
            branch="feature/mul",
            repo_root=self.repo,
            rdir=rdir,
            logs=os.path.join(rdir, "logs"),
        )
        self.write("tests/test_review_mul.py", "# the reviewer's\n")
        state = State(test_files=["tests/test_review_mul.py"])
        log = RunLog(rdir, quiet=True, logs_dir="logs")
        out = rerun_on_base(ctx, state, types.SimpleNamespace(name="new_test"), 1, log)
        self.assertTrue(out.ran)
        self.assertFalse(out.available)
        self.assertTrue(out.reason.startswith("sandbox error: "), out.reason)
        return out.reason

    def assert_cleaned_up(self):
        commands = [argv[-1] for exe, argv in self.calls() if exe == "ssh"]
        self.assertTrue(any(c.startswith("rm -rf ") for c in commands), commands)
        self.assertEqual(self.remote_leftovers(), [])

    def test_scp_missing(self):
        os.environ.pop("REVALI_SCP_CMD")
        with without_scp():
            self.assertIn("executable not found on PATH: scp", self.rerun())
        self.assert_cleaned_up()

    def test_scp_over_its_limit(self):
        real = runners.SshRunner._scp

        def hurried(runner, args, cwd, timeout, log=None):
            return real(runner, args, cwd, 0.001, log)

        with mock.patch.object(runners.SshRunner, "_scp", hurried):
            self.assertIn("timed out after 0.001s", self.rerun())
        self.assert_cleaned_up()

    def test_git_bundle_over_its_limit(self):
        # before the first ssh call: there is nothing on the host to clean up
        with mock.patch.object(runners, "BUNDLE_TIMEOUT_S", 0.0001):
            self.assertIn("timed out after 0.0001s", self.rerun())
        self.assertEqual(self.calls(), [])
