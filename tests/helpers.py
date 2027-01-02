"""Shared test scaffolding: temp repos, fake gh/claude/runner, isolated REVALI_HOME."""

import contextlib
import functools
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from revali import config, procs  # noqa: E402
from revali.engines.base import GIT_SETTINGS, names_credential  # noqa: E402
from tests.fixtures import make_sample_repo  # noqa: E402

FAKE_BIN = os.path.join(HERE, "fixtures", "fake_bin")
GH_STUB = os.path.join(FAKE_BIN, "gh_stub.py")
CLAUDE_STUB = os.path.join(FAKE_BIN, "claude_stub.py")

if FAKE_BIN not in sys.path:
    sys.path.insert(0, FAKE_BIN)

import gh_stub  # noqa: E402

TEST_REVIEW_MUL = """import unittest

from src.calc import mul


class MulTests(unittest.TestCase):
    def test_product(self):
        self.assertEqual(mul(3, 4), 12)

    def test_zero(self):
        self.assertEqual(mul(9, 0), 0)
"""


def git(args, cwd):
    return subprocess.run(
        ["git"] + args, cwd=cwd, check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout


def approve_response(**overrides):
    """A complete, schema-shaped reviewer answer that approves and covers both fixture ACs."""
    data = {
        "verdict": "APPROVE",
        "summary": "mul is implemented correctly and both acceptance criteria are met.",
        "questions": [],
        "findings": [],
        "previous_findings": [],
        "scope_mismatch": [],
        "dependencies_changed": [],
        "test_changes": [],
        "tests": [
            {
                "path": "tests/test_review_mul.py",
                "purpose": "product and zero",
                "covers": ["AC-1", "AC-2"],
                "expected": "mul(3,4)=12; mul(9,0)=0 per AC-1/AC-2",
            }
        ],
        "not_testable": [],
        "suggestions": [],
    }
    data.update(overrides)
    return data


def claude_entry(data=None, write_tests=True, **kw):
    entry = {
        "exit": 0,
        "structured_output": data if data is not None else approve_response(),
        "model": "claude-opus-5",
        "cost": 0.5,
    }
    if write_tests:
        entry["write_files"] = {"tests/test_review_mul.py": TEST_REVIEW_MUL}
    entry.update(kw)
    return entry


_RUN, _POPEN = subprocess.run, subprocess.Popen


def answers_gh(cmd, frame):
    """Whether `subprocess.run(cmd)`, called in `frame`, is revali asking the fake gh: by itself,
    or through a test's stand-in for `run` that passes the call on. Not when a test has replaced
    `Popen`: its replacement is then what it gets."""
    if not isinstance(cmd, list) or cmd[:2] != [sys.executable, GH_STUB]:
        return False
    while frame and frame.f_globals is not procs.__dict__:
        frame = frame.f_back
    return frame is not None and subprocess.Popen is _POPEN


@functools.wraps(subprocess.run)
def _run(*args, **kw):
    """`subprocess.run` during a RepoCase: revali's calls of the fake gh, some 29,000 in the
    suite, are answered in this process, with the environment and the directory of the call."""
    cmd = args[0] if args else kw.get("args")
    if not answers_gh(cmd, sys._getframe(1)):
        return _RUN(*args, **kw)
    code, out, err = gh_stub.answer(list(cmd[2:]), kw["env"], kw.get("cwd") or "")
    # line ends as the program writes them and `text=True` reads them
    out, err = (
        text.replace("\n", os.linesep).replace("\r\n", "\n").replace("\r", "\n")
        for text in (out, err)
    )
    return subprocess.CompletedProcess(cmd, code, out, err)


def _ended_child(pid):
    """Whether pid is a child of this process that has ended. It stays there, and alive to
    `os.kill(pid, 0)`, until this process collects it, which is left to the test. In use
    `revali stop` is no parent of the run it ends."""
    if os.name == "nt":  # an ended process is not alive there
        return False
    if not hasattr(os, "waitid"):  # macOS before Python 3.13
        state = _RUN(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
        return state.stdout.strip().startswith("Z")
    try:
        return bool(os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT))
    except OSError:
        return False


class RepoCase(unittest.TestCase):
    """A fixture repo in a temp dir (with a space in the path), fake gh/claude/runner,
    private REVALI_HOME. Subclasses set `runner`, `with_remote`, `with_branch`, and
    `real_pause` when they check the pause before a command is tried again."""

    real_pause = False
    with_remote = True
    with_branch = True
    runner = "local"

    def setUp(self):
        # the long form: git and revali print it even when TEMP is an 8.3 short path (the default
        # on GitHub's Windows runners: C:\Users\RUNNER~1\...), so expected paths built from it match
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali test "))
        self.addCleanup(self._cleanup)
        self.info = make_sample_repo.create(
            os.path.join(self.tmp, "sample"),
            with_remote=self.with_remote,
            with_branch=self.with_branch,
            runner=self.runner,
        )
        self.repo = self.info["repo"]
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.scenario_path = os.path.join(self.tmp, "scenario.json")
        self.runner_path = os.path.join(self.tmp, "runner.json")
        self.fake_log = os.path.join(self.tmp, "fake.log")
        self._scenario = {}
        self.scenario({})
        self.runner_scenario({"default": 0})
        self._env_backup = dict(os.environ)
        os.environ["REVALI_HOME"] = self.home
        os.environ["REVALI_GH_CMD"] = "%s %s" % (_quote(sys.executable), _quote(GH_STUB))
        os.environ["REVALI_CLAUDE_CMD"] = "%s %s" % (_quote(sys.executable), _quote(CLAUDE_STUB))
        os.environ["REVALI_FAKE_SCENARIO"] = self.scenario_path
        os.environ["REVALI_FAKE_LOG"] = self.fake_log
        os.environ.pop("REVALI_DISABLE", None)
        # the user's Claude Code settings that preflight reads (M3.49.2): a private, empty
        # directory, so a test never reads the machine's own ~/.claude
        os.environ["CLAUDE_CONFIG_DIR"] = os.path.join(self.tmp, "claude-config")
        os.environ.pop("FORCE_PROMPT_CACHING_5M", None)
        # the machine's credentials: preflight notes each one the sessions go without.
        # GIT_CONFIG_KEY_<n> reads as one, and git stops on a part of its set
        for name in [n for n in os.environ if names_credential(n) or GIT_SETTINGS.match(n)]:
            del os.environ[name]
        os.environ["REVALI_FAKE_LOG_PLANTED"] = "1"  # fakelog.PLANTED_ENV
        self._cwd_backup = os.getcwd()
        os.chdir(self.repo)
        # this checkout's own .git/revali.toml, which review_bench reads (M3.74): the
        # machine's must not decide either
        path_of = config.local_config_path
        patch = mock.patch.object(
            config,
            "local_config_path",
            lambda root: "" if os.path.normcase(root) == os.path.normcase(ROOT) else path_of(root),
        )
        patch.start()
        self.addCleanup(patch.stop)
        self._wait_for_less()

    def _wait_for_less(self):
        """What the suite would only wait for: a process for each gh call, the pause before a
        retry, and the 5 s `revali stop` gives a process that has ended."""
        from revali import merge, pipeline, pr

        alive = pipeline.pid_alive
        patches = [
            mock.patch.object(subprocess, "run", _run),
            mock.patch.object(
                pipeline, "pid_alive", lambda pid: not _ended_child(pid) and alive(pid)
            ),
        ]
        if not self.real_pause:
            retries, _wait = procs.run_retry.__defaults__
            patches += [
                mock.patch.object(procs.run_retry, "__defaults__", (retries, 0.0)),
                mock.patch.object(merge, "RETRY_WAIT_S", 0.0),
                mock.patch.object(pr, "RETRY_WAIT_S", 0.0),
            ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def _cleanup(self):
        os.chdir(self._cwd_backup)
        os.environ.clear()
        os.environ.update(self._env_backup)
        rmtree_force(self.tmp)

    def scenario(self, data):
        """Merge into the gh/claude scenario file; resets the claude answer cursor."""
        self._scenario.update(data)
        with open(self.scenario_path, "w", encoding="utf-8") as fh:
            json.dump(self._scenario, fh)
        idx = self.scenario_path + ".claude_idx"
        if os.path.isfile(idx):
            os.remove(idx)

    def claude(self, *entries):
        self.scenario({"claude": list(entries)})

    def runner_scenario(self, data):
        with open(self.runner_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.environ["REVALI_FAKE_RUNNER"] = self.runner_path

    def use_real_local_runner(self):
        os.environ.pop("REVALI_FAKE_RUNNER", None)

    def fake_calls(self, exe=None):
        if not os.path.isfile(self.fake_log):
            return []
        with open(self.fake_log, "r", encoding="utf-8") as fh:
            calls = [json.loads(line) for line in fh if line.strip()]
        return [c for c in calls if exe is None or c.get("exe") == exe]

    def write(self, relpath, text):
        path = os.path.join(self.repo, relpath)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        return path

    def read(self, relpath):
        with open(os.path.join(self.repo, relpath), "r", encoding="utf-8", newline="") as fh:
            return fh.read()

    def exists(self, relpath):
        return os.path.exists(os.path.join(self.repo, relpath))

    def commit_all(self, message="wip"):
        git(["add", "-A"], self.repo)
        git(["commit", "-q", "-m", message], self.repo)

    def sequential_baseline(self):
        """`[validate] parallel_baseline = false`, committed: the baseline runs inside preflight
        as before feature/parallel-baseline, for tests that pin that order."""
        toml = self.read("revali.toml")
        assert "[validate]\n" in toml, toml
        self.write(
            "revali.toml",
            toml.replace("[validate]\n", "[validate]\nparallel_baseline = false\n", 1),
        )
        self.commit_all("baseline inside preflight")

    def change_md(self):
        return os.path.join(self.repo, ".revali", "feature__mul", "change.md")

    def rdir(self):
        return os.path.join(self.repo, ".revali", "feature__mul")


def _quote(path):
    if os.name == "nt":
        return '"%s"' % path if " " in path else path
    return "'%s'" % path if " " in path else path


@contextlib.contextmanager
def captured():
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        yield out


def run_cli(argv):
    """Run revali.cli.main in-process, returning (exit_code, stdout). argparse ends
    --version, -h and usage errors with SystemExit; its code is returned like any other."""
    from revali.cli import main

    with captured() as out:
        try:
            code = main(argv)
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, out.getvalue()


def without_status(out):
    """`out` without preflight's line on whether the API key fallback is on (M3.74), for a
    test that nothing else speaks of an API key."""
    return "\n".join(ln for ln in out.splitlines() if "preflight: API key fallback: " not in ln)


def rmtree_force(path):
    """rmtree that copes with read-only files (git objects on Windows) and raises OSError
    naming the path when the directory is still there after the retries, so a cleanup that
    fails makes its test error instead of leaving the directory behind unnoticed. The error
    carries what the operating system said on the first refusal of the last attempt: rmtree
    goes on after a refusal and then fails on every directory above it ("not empty"), so
    the first one names the entry that is held.

    The handler adds the owner's write permission (and read and search on a directory, which
    a test may have taken away on Linux or macOS) to what is there, and retries the call
    when it removes a file or a directory. Any other call rmtree hands it (`os.open`,
    `os.scandir`, `os.close`, `os.lstat`) is not retried: its failure is recorded and what
    it left is removed on the next attempt."""
    import stat
    import time

    first = []  # the first OSError of the current attempt
    retried = (os.unlink, os.remove, os.rmdir)

    def _onexc(func, p, exc):
        try:
            mode = os.stat(p).st_mode
            extra = stat.S_IRWXU if stat.S_ISDIR(mode) else stat.S_IWRITE
            os.chmod(p, stat.S_IMODE(mode) | extra)
            if func not in retried:
                raise exc
            func(p)
        except OSError as again:
            if not first:
                first.append(again)

    def _onerror(func, p, exc_info):  # Python < 3.12
        _onexc(func, p, exc_info[1])

    for attempt in range(4):  # a detached child may still hold the directory briefly
        if not os.path.isdir(path):
            return
        first.clear()
        try:
            if sys.version_info >= (3, 12):
                shutil.rmtree(path, onexc=_onexc)
            else:
                shutil.rmtree(path, onerror=_onerror)
        except OSError as exc:
            if not first:
                first.append(exc)
        if os.path.isdir(path):
            time.sleep(0.5 * (attempt + 1))
    if os.path.isdir(path):
        if first:
            raise OSError("could not remove %s: %s" % (path, first[0])) from first[0]
        raise OSError("could not remove %s: still there after the removal" % path)
