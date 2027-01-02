"""Shared test scaffolding: temp repos, fake gh/claude/runner, isolated REVALI_HOME."""

import atexit
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from revali import config  # noqa: E402
from revali.engines.base import GIT_SETTINGS, names_credential  # noqa: E402
from tests.fixtures import make_sample_repo  # noqa: E402

FAKE_BIN = os.path.join(HERE, "fixtures", "fake_bin")
GH_STUB = os.path.join(FAKE_BIN, "gh_stub.py")
CLAUDE_STUB = os.path.join(FAKE_BIN, "claude_stub.py")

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


# --- prototype M3.96.3.4 ---
import subprocess as _sp  # noqa: E402

from revali import merge as _merge  # noqa: E402
from revali import pr as _pr  # noqa: E402
from revali import procs as _procs  # noqa: E402

_procs.run_retry.__defaults__ = (1, 0.0)
_merge.RETRY_WAIT_S = _pr.RETRY_WAIT_S = 0.0
_REAL_RUN = _sp.run
_BIN = os.path.dirname(GH_STUB)
with open(GH_STUB, encoding="utf-8") as _fh:
    _GH_CODE = compile(_fh.read(), GH_STUB, "exec")


class _Env:
    def __init__(self, mod, **over):
        self.__dict__.update(over)
        self._mod = mod

    def __getattr__(self, name):
        return getattr(self._mod, name)


def _gh_here(argv, env, cwd):
    out, err = io.StringIO(), io.StringIO()
    if _BIN not in sys.path:
        sys.path.append(_BIN)

    def say(*a, file=None, end="\n", sep=" "):
        (err if file is err else out).write(sep.join(map(str, a)) + end)

    ns = {"__name__": "gh_stub", "__file__": GH_STUB}
    path = list(sys.path)
    exec(_GH_CODE, ns)
    sys.path[:] = path
    ns["print"] = say
    ns["os"] = _Env(os, environ=env)
    ns["sys"] = _Env(sys, stderr=err, stdout=out)
    flog = ns["fakelog"]

    class _Log:
        @staticmethod
        def record(p, entry):
            given = [n for n in flog.PLANTED if n in env and flog.PLANTED_ENV in env]
            flog.append(p, json.dumps(dict(entry, planted=given) if given else entry))

    ns["fakelog"] = _Log
    argv = list(argv)
    for flag in ("--body-file", "--notes-file"):
        if flag in argv and cwd:
            i = argv.index(flag) + 1
            argv[i] = os.path.join(cwd, argv[i])
    try:
        code = ns["main"](argv)
    except SystemExit as exc:
        code = int(exc.code or 0)
    return code, out.getvalue(), err.getvalue()


def _run(cmd, *a, **kw):
    if _sp.run is _REAL_RUN and len(cmd) > 1 and cmd[1] == GH_STUB and cmd[0] == sys.executable:
        code, out, err = _gh_here(cmd[2:], kw["env"], kw.get("cwd"))
        return _sp.CompletedProcess(cmd, code, out, err)
    if _sp.run is _REAL_RUN and _sp.Popen.__init__ is _POPEN and _is_read(cmd):
        key = (kw.get("cwd"), tuple(cmd), tuple(sorted((kw.get("env") or {}).items())))
        if key not in _MEMO:
            res = _sp.run(cmd, *a, **kw)
            _MEMO[key] = res
        return _MEMO[key]
    return _sp.run(cmd, *a, **kw)


_MEMO = {}
_READS = {"rev-parse", "diff", "merge-base", "log", "ls-tree", "rev-list", "show"}


def _is_read(cmd):
    if not isinstance(cmd, (list, tuple)) or len(cmd) < 2:
        return False
    if not os.path.basename(str(cmd[0])).lower().startswith("git"):
        return False
    verb = cmd[1]
    if verb == "diff" and not any(
        ".." in str(x) or str(x).startswith(("origin/", "main")) for x in cmd[2:]
    ):
        return False
    return verb in _READS or list(cmd[1:3]) == ["remote", "get-url"]


_OLD_INIT = _sp.Popen.__init__
_CONSOLE = False
if os.name == "nt":
    import ctypes

    _CONSOLE = ctypes.windll.kernel32.GetConsoleCP() != 0


def _POPEN(self, args, *a, **kw):
    if not _is_read(args):
        _MEMO.clear()
    if kw.get("creationflags") == 0x08000000 and _CONSOLE:
        kw["creationflags"] = 0
    _OLD_INIT(self, args, *a, **kw)
    if not _is_read(args):
        _MEMO.clear()


_sp.Popen.__init__ = _POPEN

_procs.subprocess = _Env(_sp, run=_run)


_CASE = [None]
_SAVED = {}
_STORE = []
_STATS = {"runs": 0, "run_s": 0.0, "hits": 0, "hit_s": 0.0, "saved_s": 0.0, "save_s": 0.0}


_ACTIVE = []  # the mock patches in force
_P = mock._patch
_ENTER, _EXIT = _P.__enter__, _P.__exit__


def _enter(self):
    res = _ENTER(self)
    _ACTIVE.append(self)
    return res


def _exit(self, *exc):
    _ACTIVE[:] = [x for x in _ACTIVE if x is not self]
    return _EXIT(self, *exc)


_P.__enter__, _P.__exit__ = _enter, _exit


def _patched():
    """The patches in force, for the key; None when one is not a plain value."""
    out = []
    for x in _ACTIVE:
        if x.attribute == "local_config_path":  # RepoCase.setUp
            continue
        if not isinstance(x.new, (str, int, float, tuple, type(None))):
            return None
        out.append((x.attribute, x.new))
    return out


def _write_stats():
    if os.environ.get("EXP_STATS") and _STATS["runs"]:
        with open(os.environ["EXP_STATS"], "a", encoding="utf-8") as fh:
            fh.write(json.dumps(_STATS) + "\n")


atexit.register(_write_stats)


def _walk(root):
    for d, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            yield os.path.join(d, name)


def _key(case, argv, chain):
    """What the run sees: the files, the branch, the commit messages and the environment, with
    the random part of the temporary directory's name taken out."""
    tag = os.path.basename(case.tmp)[-8:]
    h = hashlib.sha1(repr((type(case).__qualname__, type(case).__module__, argv, chain)).encode())
    env = sorted((k, v.replace(tag, "#")) for k, v in os.environ.items())
    h.update(repr(env).encode())
    for path in _walk(case.tmp):
        rel = os.path.relpath(path, case.tmp).replace(os.sep, "/")
        inside = rel.split("/.git/", 1)[1] if "/.git/" in rel else None
        if rel.startswith("sample.git/") or (
            inside and inside not in ("HEAD", "config", "logs/HEAD")
        ):
            continue
        with open(path, "rb") as fh:
            data = fh.read().replace(tag.encode(), b"#")
        if inside == "logs/HEAD":
            data = b"\n".join(ln.split(b"\t", 1)[-1] for ln in data.split(b"\n"))
        h.update(rel.encode() + b"\0" + data + b"\0")
    return h.hexdigest()


def _put(src, dst, old, new):
    old, new = old.encode(), new.encode()
    for d, _dirs, files in os.walk(src):
        to = os.path.join(dst, os.path.relpath(d, src))
        os.makedirs(to, exist_ok=True)
        for name in files:
            a, b = os.path.join(d, name), os.path.join(to, name)
            with open(a, "rb") as fh:
                data = fh.read()
            if "objects" not in d:
                data = data.replace(old, new)
            with open(b, "wb") as fh:
                fh.write(data)
            shutil.copystat(a, b)


def run_cli(argv):
    case = _CASE[0]
    first = case is not None and list(argv) == ["run", "--foreground"] and not case.exp_ran
    if case is not None:
        case.exp_ran = True
    if not first:
        return _run_cli(argv)
    chain, frame = [], sys._getframe(1)
    while frame is not None and frame.f_code.co_filename.startswith(HERE):
        chain.append(frame.f_code.co_name)
        frame = frame.f_back
    _STATS["runs"] += 1
    patched = _patched()
    if os.environ.get("EXP_SAVED") != "1" or chain[0].startswith("test") or patched is None:
        start = time.perf_counter()
        res = _run_cli(argv)
        _STATS["run_s"] += time.perf_counter() - start
        return res
    chain = [n for n in chain if not n.startswith("test")]
    start = time.perf_counter()
    key = _key(case, argv, (chain, patched))
    tag = os.path.basename(case.tmp)[-8:]
    if key in _SAVED:
        src, old, code, out, took = _SAVED[key]
        os.chdir(os.path.dirname(case.tmp))
        for name in os.listdir(case.tmp):
            path = os.path.join(case.tmp, name)
            rmtree_force(path) if os.path.isdir(path) else os.remove(path)
        _put(src, case.tmp, old, tag)
        os.chdir(case.repo)
        _MEMO.clear()
        _STATS["hits"] += 1
        _STATS["hit_s"] += time.perf_counter() - start
        _STATS["saved_s"] += took
        return code, out.replace(old, tag)
    _STATS["save_s"] += time.perf_counter() - start
    start = time.perf_counter()
    code, out = _run_cli(argv)
    took = time.perf_counter() - start
    _STATS["run_s"] += took
    if code == 0:
        start = time.perf_counter()
        if not _STORE:
            _STORE.append(tempfile.mkdtemp(prefix="revali saved ", dir=make_sample_repo._TEMP))
            atexit.register(rmtree_force, _STORE[0])
        src = os.path.join(_STORE[0], str(len(_SAVED)))
        _put(case.tmp, src, "\0none", "\0none")
        _SAVED[key] = (src, tag, code, out, took)
        _STATS["save_s"] += time.perf_counter() - start
    return code, out


class RepoCase(unittest.TestCase):
    """A fixture repo in a temp dir (with a space in the path), fake gh/claude/runner,
    private REVALI_HOME. Subclasses set `runner`, `with_remote`, `with_branch`."""

    with_remote = True
    with_branch = True
    runner = "local"

    def setUp(self):
        # the long form: git and revali print it even when TEMP is an 8.3 short path (GitHub's
        # Windows runners: C:\Users\RUNNER~1\...), so expected paths built from it match
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali test "))
        self.addCleanup(self._cleanup)
        self.exp_ran = False
        _CASE[0] = self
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

    def _cleanup(self):
        _CASE[0] = None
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


def _run_cli(argv):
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
