"""ci/lighter-tests (M3.96.3.4.2): what `RepoCase` does so that a test waits for less.

revali's calls of the fake `gh` are answered in the test process, its pause before a retry takes
no time, and `revali stop` sees at once that a child of the test has ended."""

import os
import re
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

from revali import merge, pipeline, pr, procs
from revali.state import acquire_lock
from tests import helpers
from tests.helpers import GH_STUB, RepoCase, _quote, run_cli

API = "repos/{owner}/{repo}/"
LIST = ["--json", "number,title,url"]
# (the command, the scenario it is asked under), for every command gh_stub.py answers
CALLS = [
    ([], {}),
    (["auth", "status"], {}),
    (["auth", "status"], {"auth_exit": 1}),
    (["api", "user"], {"login": "J\u00fcrgen \u6e2c\u8a66"}),
    (["api", API + "labels/good%20first%20issue"], {"labels": ["Good First Issue"]}),
    (["api", API + "labels/none"], {}),
    (["api", API + "labels/none"], {"label_view_exit": 1}),
    (["api", API + "license"], {"license": {"path": "LICENSE"}}),
    (["api", API + "releases/latest"], {"latest_release": "v1.0.0"}),
    (["api", API + "releases/latest"], {}),
    (["api", API + "license"], {"badge_api_exit": 1}),
    (["api", API + "releases/generate-notes", "-f", "tag_name=v2"], {}),
    (["api", API + "releases/generate-notes"], {"generate_notes_raw": "a\r\nb\rc"}),
    (["api", API + "releases/generate-notes"], {"generate_notes_exit": 1}),
    (["api", API + "commits/abc/check-runs"], {"commit_checks": [{"name": "a"}]}),
    (["api", API + "commits/abc/check-runs", "--jq", "."], {"commit_checks": [{"name": "a"}]}),
    (["api", API + "commits/abc/check-runs"], {"commit_checks_exit": 1}),
    (["api", API + "actions/runs/5"], {"runs": {"5": {"run_attempt": 1}}}),
    (["api", API + "actions/jobs/5"], {}),
    (["run", "rerun", "5", "--failed"], {}),
    (["run", "rerun", "5", "--failed"], {"rerun_exit": 1}),
    (["release", "view", "v1"], {"releases": {"v1": "https://github.example/v1"}}),
    (["release", "view", "v1"], {}),
    (["release", "view", "v1"], {"release_view_exit": 1}),
    (["release", "view"], {}),  # the stub itself fails: a traceback and exit 1
    (["release", "create", "v1"], {}),
    (["release", "create", "v1"], {"release_create_exit": 1}),
    (["release", "create", "v1", "--notes-file", "src/calc.py"], {}),
    (["repo", "view"], {}),
    (["repo", "view"], {"repo_view_exit": 1}),
    (["pr", "list", "--state", "all"], {"prs_all": [{"number": 3}]}),
    (["pr", "create", "--body-file", "src/calc.py"], {}),
    (["pr", "view"], {}),
    (["pr", "view"], {"pr_view_exit": 4}),
    (["pr", "comment", "7"], {"comment_exit": 1}),
    (["pr", "checks", "7"], {"checks": [{"name": "a", "bucket": "pass"}]}),
    (["pr", "checks", "7"], {"checks": {"exit": 8, "error": "late", "stdout": "x\ty"}}),
    (["pr", "checks", "7"], {"checks_sequence": [[], [{"name": "a"}]]}),
    (["pr", "checks", "7"], {}),
    (["pr", "edit", "7", "--title", "t"], {"title_edit_exit": 1}),
    (["pr", "edit", "7", "--add-label", "x"], {"label_edit_exit": 1}),
    (["pr", "edit", "7"], {}),
    (["pr", "ready", "7"], {}),
    (["pr", "merge", "7"], {"merge_exit": 1}),
    (["label", "list"], {}),
    (["label", "list"], {"label_list_exit": 1}),
    (["label", "create", "bug"], {"label_create_exists": ["Bug"]}),
    (["label", "create", "bug"], {"label_create_exit": 1}),
    (["label", "create", "bug"], {}),
    (["issue", "create"], {}),
    (["issue", "create"], {"issue_exit": 1}),
    (["issue", "comment", "4"], {"issue_comment_exit": 1}),
    (["issue", "list", "--state", "all"] + LIST, {"issues": [{"number": 4, "title": "t"}]}),
    (["issue", "list"], {"issue_list_raw": "not json"}),
    (["issue", "list"], {"issue_list_exit": 1}),
    (["no", "such", "command"], {}),
]


def no_process():
    """A process that is started now makes the test fail; `subprocess.Popen` stays itself."""
    return mock.patch.object(
        subprocess.Popen, "__init__", side_effect=AssertionError("a process was started")
    )


class Answers(RepoCase):
    with_remote = False

    def gh(self, argv, **kw):
        return procs.run(procs.resolve("gh") + argv, cwd=self.repo, **kw)

    def seen(self, scenario, argv, as_a_program):
        """What one call gives its caller, and what it leaves beside the scenario."""
        for name in os.listdir(self.tmp):
            if name.startswith(("fake.log", "scenario.json.")):
                os.remove(os.path.join(self.tmp, name))
        self._scenario = {}
        self.scenario(scenario)
        out = []
        while len(out) < 2:
            if as_a_program:
                with mock.patch.object(helpers, "answers_gh", return_value=False):
                    res = self.gh(argv, env={"GH_TOKEN": "planted", "VAULT_TOKEN": None})
            else:
                with no_process():
                    res = self.gh(argv, env={"GH_TOKEN": "planted", "VAULT_TOKEN": None})
            # of a traceback the last line: the frames are those of the caller
            err = res.stderr
            if "Traceback" in err:
                err = err.strip().splitlines()[-1]
            out.append((res.returncode, res.stdout, err))
            if not [name for name in os.listdir(self.tmp) if name.startswith("scenario.json.")]:
                break  # a second call would find nothing that the first one left
        left = {}
        for name in sorted(os.listdir(self.tmp)):
            if name.startswith("scenario.json."):
                with open(os.path.join(self.tmp, name), encoding="utf-8") as fh:
                    left[name] = fh.read()
        return out, self.fake_calls(), left

    def test_the_same_as_the_program_gives(self):
        # AC-1, AC-2
        os.chdir(self.tmp)  # a relative path is one of the call's directory, not of this one
        for argv, scenario in CALLS:
            with self.subTest(argv=argv, scenario=scenario):
                here = self.seen(scenario, argv, as_a_program=False)
                self.assertEqual(here, self.seen(scenario, argv, as_a_program=True))
                self.assertEqual(len(here[1]), len(here[0]))
                self.assertEqual(here[1][0]["planted"], ["GH_TOKEN"])
                # an error in the stub is the same both ways, so the lines above miss it
                broke = re.match(r"\w+Error: ", here[0][0][2])
                self.assertEqual(bool(broke), argv == ["release", "view"], here[0])

    def test_every_command_of_the_stub_is_compared(self):
        # AC-2: a command added to the stub needs a line in CALLS
        with open(GH_STUB, "r", encoding="utf-8") as fh:
            known = set(re.findall(r'argv\[:2\] == \["(\w+)", "(\w+)"\]', fh.read()))
        self.assertGreater(len(known), 15)
        self.assertEqual(known - {tuple(argv[:2]) for argv, _ in CALLS}, set())

    def test_a_whole_run_starts_no_gh(self):
        # AC-1
        started = []
        real = subprocess.Popen.__init__

        def start(popen, args, *a, **kw):
            started.append([str(x) for x in args])
            real(popen, args, *a, **kw)

        with mock.patch.object(subprocess.Popen, "__init__", start):
            run_cli(["preflight"])
        self.assertTrue([c for c in started if "git" in os.path.basename(c[0])], started)
        self.assertEqual([c for c in started if GH_STUB in c], [])
        self.assertTrue(self.fake_calls("gh"))

    def test_another_gh_is_started(self):
        # AC-3
        script = os.path.join(self.tmp, "other gh.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write("import sys\nprint('other', *sys.argv[1:])\n")
        os.environ["REVALI_GH_CMD"] = "%s %s" % (_quote(sys.executable), _quote(script))
        self.assertEqual(self.gh(["api", "user"]).stdout, "other api user\n")
        self.assertEqual(self.fake_calls("gh"), [])

    def test_a_test_that_replaces_the_start_of_processes_sees_the_call(self):
        # AC-3
        done = subprocess.CompletedProcess([], 5, "mine", "")
        with mock.patch.object(subprocess, "run", return_value=done) as run:
            self.assertEqual(self.gh(["api", "user"]).stdout, "mine")
        self.assertIn(GH_STUB, run.call_args.args[0])
        with mock.patch.object(subprocess, "Popen", side_effect=OSError("mine")) as popen:
            with self.assertRaises(procs.ExeNotFound):
                self.gh(["api", "user"])
        self.assertIn(GH_STUB, popen.call_args.args[0])

    def test_a_stand_in_that_passes_the_call_on_starts_no_gh(self):
        # AC-1, AC-3
        real, seen = subprocess.run, []

        def run(cmd, *args, **kw):
            seen.append(cmd)
            return real(cmd, *args, **kw)

        with mock.patch.object(subprocess, "run", run), no_process():
            self.assertEqual(self.gh(["api", "user"]).returncode, 0)
        self.assertEqual(len(seen), 1)

    def test_a_test_that_starts_the_stub_itself_gets_a_process(self):
        # AC-3: only revali's own calls are answered here
        with no_process(), self.assertRaises(AssertionError):
            subprocess.run([sys.executable, GH_STUB, "api", "user"], capture_output=True)


class AfterTheTest(unittest.TestCase):
    def test_everything_is_put_back(self):
        # AC-3: a test that is no RepoCase, and the next one, get revali as it is
        before = self.state()

        class Inner(RepoCase):
            with_remote = False

            def test_changed(inner):
                inner.assertNotEqual(self.state(), before)

        result = unittest.TestResult()
        Inner("test_changed").run(result)
        self.assertEqual(result.errors + result.failures, [])
        self.assertEqual(self.state(), before)
        self.assertEqual(before[:3], ((1, 3.0), 3.0, 3.0))

    def state(self):
        pauses = (procs.run_retry.__defaults__, merge.RETRY_WAIT_S, pr.RETRY_WAIT_S)
        return pauses + (subprocess.run, pipeline.pid_alive)


class Pause(RepoCase):
    with_remote = False

    def test_a_retry_does_not_wait(self):
        # AC-4
        self.scenario({"label_list_exit": 1})
        with mock.patch.object(procs.time, "sleep") as slept:
            res = procs.run_retry(procs.resolve("gh") + ["label", "list"])
        self.assertFalse(res.ok)
        self.assertEqual(len(self.fake_calls("gh")), 2)
        self.assertEqual([c.args for c in slept.call_args_list], [(0.0,)])
        self.assertEqual((merge.RETRY_WAIT_S, pr.RETRY_WAIT_S), (0.0, 0.0))


class RealPause(unittest.TestCase):
    """AC-5: the tests of the pause run with it, and fail without it."""

    TESTS = (
        "tests.test_review_pullretry.RetriedPull."
        "test_one_failed_pull_is_run_again_after_a_pause_and_reads_like_a_success",
        "tests.test_review_fetchretry.PreflightFetchRetry."
        "test_one_failed_fetch_is_tried_again_after_a_pause_and_leaves_no_note",
        "tests.test_review_fetchretry.MergeFetchRetry."
        "test_a_retried_fetch_ends_detached_at_the_merged_base",
        "tests.test_review_clockstep.PullPause."
        "test_the_pause_is_measured_while_the_wall_clock_steps_back",
        "tests.test_review_clockstep.PreflightFetchPause."
        "test_the_pause_is_measured_while_the_wall_clock_steps_back",
        "tests.test_review_clockstep.MergeFetchPause."
        "test_the_pause_is_measured_while_the_wall_clock_steps_back",
    )

    def test_they_ask_for_it_and_fail_without_it(self):
        for name in self.TESTS:
            with self.subTest(name=name):
                (case,) = unittest.defaultTestLoader.loadTestsFromName(name)
                self.assertTrue(case.real_pause)
                case.real_pause = False
                result = unittest.TestResult()
                case.run(result)
                self.assertEqual(result.errors, [])
                self.assertEqual(len(result.failures), 1)
                self.assertIn("not greater than or equal to 1.0", result.failures[0][1])


class EndedChild(RepoCase):
    """AC-6"""

    with_remote = False

    def child(self):
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True
        )  # a group of its own: `revali stop` ends the group
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        return proc

    def test_an_ended_child_is_not_alive_and_can_still_be_collected(self):
        proc = self.child()
        self.assertTrue(pipeline.pid_alive(proc.pid))
        proc.terminate()
        deadline = time.monotonic() + 20
        while pipeline.pid_alive(proc.pid):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)
        # revali's own answer is what it was: on Windows an ended child is not alive
        self.assertEqual(procs.pid_alive(proc.pid), os.name != "nt")
        self.assertEqual(proc.wait(), 1 if os.name == "nt" else -signal.SIGTERM)
        self.assertTrue(pipeline.pid_alive(os.getpid()))  # no child of this process

    def test_the_same_without_waitid(self):
        # macOS before Python 3.13
        if hasattr(os, "waitid"):
            waitid = os.waitid
            self.addCleanup(setattr, os, "waitid", waitid)
            del os.waitid
        self.test_an_ended_child_is_not_alive_and_can_still_be_collected()

    def test_stop_goes_on_when_the_process_has_ended(self):
        proc = self.child()
        acquire_lock(self.rdir(), pid=proc.pid)
        looks = []
        real = time.sleep

        def sleep(seconds):
            looks.append(seconds)
            real(seconds)

        with mock.patch.object(pipeline, "time", mock.Mock(wraps=time, sleep=sleep)):
            code, out = run_cli(["stop"])
        self.assertIn("stopped pid %d" % proc.pid, out)
        self.assertEqual(code, 0, out)
        self.assertLess(len(looks), 40, "revali stop looked for the full 5 seconds")


if __name__ == "__main__":
    unittest.main()
