"""Acceptance tests for ci/lighter-tests, AC-1 to AC-3: in a test built on `RepoCase` revali's
calls of the fake `gh` start no process, the answer is the one the program gives, and a test that
asks for another `gh` or another way to start processes gets it.

A start is seen in `subprocess.Popen.__init__`, which every process of this suite goes through.
The program's answers come from starting the stub here, as the suite did for every call before."""

import json
import os
import subprocess
import sys
import unittest
from contextlib import contextmanager
from unittest import mock

from revali import EXIT_OK, procs
from revali.state import State
from tests.helpers import GH_STUB, RepoCase, _quote, git, run_cli

PASSED = [{"name": "ci", "state": "SUCCESS", "bucket": "pass"}]
RUN = "repos/{owner}/{repo}/actions/runs/9"
BODY = "caf\u00e9\r\n\u4e2d\u6587\n"
ISSUES = [
    {"number": 4, "title": "open \u4e2d", "url": "https://github.example/4"},
    {"number": 5, "title": "closed", "url": "https://github.example/5", "state": "CLOSED"},
]
# (the scenario, the calls made under it one after the other)
TABLE = [
    ({"login": "J\u00f6rg \u4e2d"}, [["api", "user"]]),
    ({}, [["pr", "create", "--title", "t", "--body-file", "body.md"]]),
    (
        {"checks_sequence": [{"exit": 1, "error": "HTTP 502", "stdout": "x"}, PASSED]},
        [["pr", "checks", "7"]] * 3,
    ),
    (
        {"runs": {"9": {"status": "queued", "run_attempt": 1}}},
        [["api", RUN], ["run", "rerun", "9", "--failed"], ["api", RUN]],
    ),
    ({}, [["release", "view", "v1"]]),
    ({"issues": ISSUES}, [["issue", "list", "--state", "closed", "--json", "number,title"]]),
    ({"issue_list_raw": "a\r\nb\rc\n\n"}, [["issue", "list"]]),
    ({"label_create_exists": ["Bug"]}, [["label", "create", "bug"]]),
    ({"merge_exit": 3}, [["pr", "merge", "7", "--squash"]]),
    ({}, [["no", "such", "call"]]),
]


@contextmanager
def started():
    """The command lines of the processes that are started meanwhile."""
    seen = []
    real = subprocess.Popen.__init__

    def init(popen, *args, **kw):
        cmd = args[0] if args else kw["args"]
        seen.append([cmd] if isinstance(cmd, str) else [str(part) for part in cmd])
        real(popen, *args, **kw)

    with mock.patch.object(subprocess.Popen, "__init__", init):
        yield seen


def of_gh(commands):
    return [cmd for cmd in commands if any("gh_stub" in part for part in cmd)]


class GhCase(RepoCase):
    def ask(self, argv):
        """revali's own call of gh."""
        res = procs.run(procs.resolve("gh") + argv, cwd=self.repo, env={"VAULT_TOKEN": "planted"})
        return res.returncode, res.stdout, res.stderr

    def ask_program(self, argv):
        """The fake gh started as a program, in the environment revali gives a child."""
        res = subprocess.run(
            [sys.executable, GH_STUB] + argv,
            cwd=self.repo,
            env=procs.child_env({"VAULT_TOKEN": "planted"}),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return res.returncode, res.stdout, res.stderr


class AWholeMerge(GhCase):
    """AC-1"""

    def test_revali_merge_asks_gh_and_starts_none(self):
        os.environ["REVALI_POLL_SECONDS"] = "0.01"
        State(
            repo="owner/repo",
            branch="feature/mul",
            base="main",
            stage="ready_to_merge",
            message="validation 1 passed",
            last_exit=EXIT_OK,
            pr_number=7,
            head_sha=git(["rev-parse", "HEAD"], self.repo).strip(),
            test_files=["tests/test_review_mul.py"],
        ).save(self.rdir())
        git(["push", "-q", "-u", "origin", "feature/mul"], self.repo)
        with started() as commands:
            code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        asked = [call["argv"][:2] for call in self.fake_calls("gh")]
        for words in (["auth", "status"], ["pr", "view"], ["pr", "checks"], ["pr", "merge"]):
            self.assertIn(words, asked)
        # the starts are seen at all: git is still a process
        self.assertTrue([c for c in commands if "git" in os.path.basename(c[0]).lower()], commands)
        self.assertEqual(of_gh(commands), [])


class BothWays(GhCase):
    """AC-2"""

    with_remote = False

    def answers(self, scenario, calls, ask):
        """(what each call gave, the log entries, how many processes of gh it took), from a log
        and counters that start empty."""
        for name in os.listdir(self.tmp):
            if name.startswith(("fake.log", "scenario.json.")):
                os.remove(os.path.join(self.tmp, name))
        self._scenario = {}
        self.scenario(scenario)
        with started() as commands:
            given = [ask(argv) for argv in calls]
        return given, self.fake_calls(), len(of_gh(commands))

    def test_the_same_code_output_and_log_entry(self):
        self.write("body.md", BODY)
        os.chdir(self.tmp)  # body.md is a path in the directory of the call, not in this one
        seen = {}
        for scenario, calls in TABLE:
            with self.subTest(calls=calls):
                given, logged, starts = self.answers(scenario, calls, self.ask)
                self.assertEqual(starts, 0)
                program, program_logged, starts = self.answers(scenario, calls, self.ask_program)
                self.assertEqual(starts, len(calls))
                self.assertEqual(given, program)
                self.assertEqual(logged, program_logged)
                self.assertEqual([entry["argv"] for entry in logged], calls)
                for entry in logged:
                    self.assertEqual(entry["planted"], ["VAULT_TOKEN"])
                seen[" ".join(calls[0][:2])] = (given, logged)
        # both ways could be wrong together: what a few of the answers have to be
        self.assertEqual(seen["api user"][0], [(0, "J\u00f6rg \u4e2d\n", "")])
        self.assertEqual(seen["pr create"][1][0]["body"], BODY.replace("\r\n", "\n"))
        self.assertEqual([code for code, _, _ in seen["pr checks"][0]], [1, 0, 0])
        self.assertEqual(json.loads(seen["api " + RUN][0][2][1])["run_attempt"], 2)
        self.assertEqual(seen["pr merge"][0], [(3, "", "")])
        self.assertEqual(seen["no such"][0][0][0], 2)


class AnotherWay(GhCase):
    """AC-3. Each test first asks the fake gh as it is, without a process, so that what it gets
    afterwards is due to what it asked for."""

    with_remote = False

    def setUp(self):
        super().setUp()
        with started() as commands:
            self.usual = self.ask(["api", "user"])
        self.assertEqual(self.usual, (0, "me\n", ""))
        self.assertEqual(of_gh(commands), [])

    def test_another_gh(self):
        script = os.path.join(self.tmp, "my gh.py")
        with open(script, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("import sys\nprint('mine', *sys.argv[1:])\nsys.exit(7)\n")
        os.environ["REVALI_GH_CMD"] = "%s %s" % (_quote(sys.executable), _quote(script))
        self.assertEqual(self.ask(["api", "user"]), (7, "mine api user\n", ""))
        self.assertEqual(len(self.fake_calls("gh")), 1)  # the one of setUp

    def test_a_gh_that_is_not_there(self):
        os.environ["REVALI_GH_CMD"] = _quote(os.path.join(self.tmp, "no-such-gh"))
        with self.assertRaises(procs.ExeNotFound):
            self.ask(["api", "user"])

    def test_a_run_that_times_out(self):
        late = subprocess.TimeoutExpired("gh", 1)
        with mock.patch("subprocess.run", side_effect=late):
            with self.assertRaises(procs.ProcTimeout):
                self.ask(["api", "user"])
        self.assertEqual(self.ask(["api", "user"]), self.usual)

    def test_a_popen_of_its_own_starts_the_program(self):
        seen = []

        class Counting(subprocess.Popen):
            def __init__(self, args, *rest, **kw):
                seen.append(args)
                super().__init__(args, *rest, **kw)

        with mock.patch.object(subprocess, "Popen", Counting):
            self.assertEqual(self.ask(["api", "user"]), self.usual)
        self.assertEqual(len(of_gh(seen)), 1)


if __name__ == "__main__":
    unittest.main()
