"""Sandbox runners: run a list of shell steps on a fresh checkout of a ref.

`local`  git worktree on the host; not isolated (documented as such).
`wsl`    fresh clone inside the WSL distro's own filesystem (Windows hosts).
`ssh`    fresh clone from a git bundle on a host reached over ssh; same script as wsl.
`fake`   scenario-driven, selected by REVALI_FAKE_RUNNER=<json path> (tests).
"""

import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from revali.config import PlatformCfg
from revali.procs import ExeNotFound, ProcError, ProcTimeout, one_line, resolve, run, run_shell
from revali.state import FAKE_LOG_WINDOW_S, append_line, write_text

Logger = Optional[Callable[[str], None]]
FAKE_ENV = "REVALI_FAKE_RUNNER"
# no password or host-key prompts: a prompt would hang the pipeline
SSH_OPTS = ["-o", "BatchMode=yes"]
SSH_CONNECTION_LOST = 255  # ssh's own exit code when the connection fails
SSH_PROBE = "git --version && command -v timeout && command -v bash"
# safety margins on top of the configured timeouts (not tunables): a short remote
# command beyond its connect time, the remote session beyond its steps, one git bundle
SHORT_MARGIN_S = 60
SESSION_MARGIN_S = 300
BUNDLE_TIMEOUT_S = 300
# what `timeout(1)` returns when a step overruns; the sandbox script and the fake runner
# both mark that exit as a timeout
TIMEOUT_EXIT = 124
# what bash, Python and Node print when fork / clone fails with EAGAIN (RLIMIT_NPROC reached)
FORK_ERRORS = ("Resource temporarily unavailable", "can't start new thread", "EAGAIN")
# appended to a wsl failure that matched [validate.<platform>] wsl_transient_errors
SHUTDOWN_HINT = (
    "the WSL service did not answer; `wsl --shutdown` restarts WSL, which stops every running "
    "distro, then run revali again"
)


class RunnerError(Exception):
    pass


class SessionEndedEarly(RunnerError):
    """The results stop before the session's own end: it was stopped from outside."""


def session_id() -> str:
    """8 hex characters, new for every ssh sandbox session: the session's remote directories
    carry it, so a script a lost connection left running on the host shares nothing with a
    later session of the same checkout, branch and label."""
    return secrets.token_hex(4)


def _pause(seconds: float) -> None:
    """The wait before a wsl retry; its own name so a test can replace it without also
    catching the sleeps `subprocess` makes while it waits for a child."""
    time.sleep(seconds)


def wsl_text(text: str) -> str:
    """wsl.exe prints its own errors in UTF-16; read as UTF-8 they keep a NUL between the
    letters. Output from inside the distro has none, so removing them changes nothing there."""
    return (text or "").replace("\x00", "")


@dataclass
class StepResult:
    name: str
    cmd: str
    returncode: int
    stdout: str = ""
    stderr: str = ""
    duration: float = 0.0
    timed_out: bool = False
    log_path: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    @property
    def text(self) -> str:
        return (self.stdout or "") + (self.stderr or "")


@dataclass
class RunReport:
    label: str
    steps: List[StepResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(s.ok for s in self.steps)

    @property
    def failed(self) -> Optional[StepResult]:
        for s in self.steps:
            if not s.ok:
                return s
        return None

    def step(self, name: str) -> Optional[StepResult]:
        for s in self.steps:
            if s.name == name:
                return s
        return None


def tail(text: str, n: int = 40) -> str:
    return "\n".join(text.strip().splitlines()[-n:])


class Runner:
    name = "base"

    def __init__(self, plat: PlatformCfg, notice: Logger = None):
        self.plat = plat
        # where a retry of the runner's own calls is announced (the run's stage line and
        # retry record); without it the retry goes to the `log` of the call
        self.notice = notice

    def run(
        self,
        repo_root: str,
        ref: str,
        steps: List[Tuple[str, str]],
        extra_files: Dict[str, str],
        logs_dir: str,
        label: str,
        log: Logger = None,
        scope: str = "",
        key: str = "",
    ) -> RunReport:
        """`scope` is the run's branch as a directory name (`feature__x`) and `key` the
        checkout's sandbox_key: the wsl and ssh runners clone under
        <sandbox_dir>/<repo>/<scope>-<key>/<label>, so worktrees of one repository, checkouts
        that share a directory name and branches that share a directory name run side by
        side; without a key <repo>/<scope>/<label>, without a scope <repo>/<label>
        (a key without a scope is ignored)."""
        raise NotImplementedError


def sandbox_dir(*parts: str) -> str:
    """Join the non-empty path parts with `/` (remote paths, never os.path)."""
    return "/".join(p for p in parts if p)


def sandbox_key(repo_root: str, branch: str) -> str:
    """8 hex characters from the checkout's real path and the exact branch name: the part of
    the sandbox directory that `<repo>` (a directory name) and `<scope>` (the branch with `/`
    as `__`) cannot tell apart."""
    where = os.path.normcase(os.path.realpath(repo_root))
    return hashlib.sha1(("%s\n%s" % (where, branch)).encode("utf-8")).hexdigest()[:8]


def clone_source(repo_root: str, ref: str, log: Logger = None) -> Tuple[str, str]:
    """(directory to clone from, commit sha) for a sandbox session of `ref` in `repo_root`.
    The directory is the repository's common git directory: a linked worktree's `.git` file
    names its own git directory by a host path, which git inside WSL cannot resolve when the
    worktree was added on Windows (`/mnt/e/<tree>/E:/...`), while the common directory holds
    every ref and object. A clone of it has the primary tree's HEAD, so `ref` is resolved here,
    on the host, to the commit it names in `repo_root`. When either cannot be resolved (no such
    directory, no such commit, git missing or hanging) the pair comes back unchanged and the
    script's clone or checkout fails as it always did, with its log and its cleanup."""

    def unchanged(reason: str) -> Tuple[str, str]:
        if log:
            log(
                "[sandbox] clone source not resolved on the host (%s); cloning %s as is, ref %s"
                % (reason, repo_root, ref)
            )
        return repo_root, ref

    if not os.path.isdir(repo_root):
        return unchanged("no such directory")
    try:
        git = resolve("git")
        common = run(git + ["rev-parse", "--git-common-dir"], cwd=repo_root, timeout=SHORT_MARGIN_S)
        sha = run(
            git + ["rev-parse", "--verify", "--quiet", "%s^{commit}" % ref],
            cwd=repo_root,
            timeout=SHORT_MARGIN_S,
        )
    except (ProcTimeout, ExeNotFound) as exc:
        return unchanged(str(exc))
    if not common.ok or not common.stdout.strip():
        return unchanged(
            "git rev-parse --git-common-dir: %s" % (common.text.strip()[:200] or "no output")
        )
    if not sha.ok or not sha.stdout.strip():
        return unchanged("no commit `%s`" % ref)
    source = os.path.normpath(os.path.join(repo_root, common.stdout.strip()))
    if log:
        log("[sandbox] clone source %s, %s = %s" % (source, ref, sha.stdout.strip()[:10]))
    return source, sha.stdout.strip()


def sandbox_scope(scope: str, key: str) -> str:
    """The branch level of the sandbox directory: `<scope>-<key>`, or `<scope>` alone."""
    return "%s-%s" % (scope, key) if scope and key else scope


CLEANUP_FAILURES = (ProcError, OSError)  # OSError: a spawn error, a file held open on Windows


def remove_dir(path: str, label: str, log: Logger = None) -> None:
    """Remove a directory a session made; one that is still there is logged with the first
    error, never raised, so the session's report or error stands."""
    if not os.path.lexists(path):
        return
    errors: List[BaseException] = []
    try:
        shutil.rmtree(path, onexc=lambda _f, _p, exc: errors.append(exc))
    except TypeError:  # Python 3.11: no onexc
        shutil.rmtree(path, onerror=lambda _f, _p, info: errors.append(info[1]))
    if os.path.lexists(path) and log:
        reason = ": %s" % one_line(str(errors[0])) if errors else ""
        log("[%s] could not remove %s (left for you to delete)%s" % (label, path, reason))


def remove_file(path: str, label: str, log: Logger = None) -> None:
    """remove_dir for one file."""
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError as exc:
        if log:
            log(
                "[%s] could not remove %s (left for you to delete): %s"
                % (label, path, one_line(str(exc)))
            )


def _cleanup_git(
    git: list, args: list, cwd: str, timeout: float, about: str, label: str, log: Logger
) -> None:
    """`git worktree <args>` after a local session: a failure, or git that cannot be run, is
    logged on one line and never raised."""
    try:
        res = run(git + ["worktree"] + args, cwd=cwd, timeout=timeout)
    except CLEANUP_FAILURES as exc:
        reason = str(exc)
    else:
        if res.ok:
            return
        reason = res.text or "exit %d" % res.returncode
    if log:
        log(
            "[%s] could not clean up %s: git worktree %s failed: %s"
            % (label, about, args[0], one_line(reason))
        )


class LocalRunner(Runner):
    """git worktree on the host. Every step runs through the host shell."""

    name = "local"

    def run(self, repo_root, ref, steps, extra_files, logs_dir, label, log=None, scope="", key=""):
        os.makedirs(logs_dir, exist_ok=True)
        tmp = tempfile.mkdtemp(prefix="revali-%s-" % label)
        wt = os.path.join(tmp, "wt")
        # prune works on the whole repository: its failure line names both
        pruned = "%s from the worktree list of %s" % (wt, repo_root)
        git = None
        try:
            git = resolve("git")
            res = run(
                git + ["worktree", "add", "--detach", "--quiet", wt, ref],
                cwd=repo_root,
                log=log,
                timeout=300,
            )
            if not res.ok:
                raise RunnerError("git worktree add failed: %s" % res.text.strip())
        except BaseException:
            # an add that failed or timed out midway may have registered the worktree: the
            # temp dir goes first, then the prune drops that entry
            remove_dir(tmp, label, log)
            if git is not None:
                _cleanup_git(git, ["prune"], repo_root, 60, pruned, label, log)
            raise
        report = RunReport(label=label)
        try:
            for rel, content in (extra_files or {}).items():
                write_text(os.path.join(wt, rel), content)
            timeout = self.plat.command_timeout_min * 60
            for name, cmd in steps:
                if not cmd.strip():
                    continue
                if log:
                    log("[%s] %s: %s" % (label, name, cmd))
                start = time.monotonic()
                try:
                    # one stream, as in the wsl and ssh logs: the diagnosis prompt's tail
                    # is then the last lines the step printed, whichever stream they took
                    r = run_shell(cmd, cwd=wt, timeout=timeout, log=None, merge_stderr=True)
                    step = StepResult(
                        name=name,
                        cmd=cmd,
                        returncode=r.returncode,
                        stdout=r.stdout,
                        stderr=r.stderr,
                        duration=r.duration,
                    )
                except ProcTimeout:
                    step = StepResult(
                        name=name,
                        cmd=cmd,
                        returncode=-1,
                        timed_out=True,
                        duration=time.monotonic() - start,
                    )
                step.log_path = os.path.join(logs_dir, "%s-%s.log" % (label, name))
                write_text(
                    step.log_path,
                    "$ %s\n(exit %d%s)\n\n%s"
                    % (cmd, step.returncode, ", timed out" if step.timed_out else "", step.text),
                )
                report.steps.append(step)
                if log:
                    log(
                        "[%s] %s -> exit %d in %.0fs"
                        % (label, name, step.returncode, step.duration)
                    )
                if not step.ok:
                    break
        finally:
            # the temp dir goes before the prune, so a worktree git could not remove is
            # dropped from the repository's list as well
            _cleanup_git(git, ["remove", "--force", wt], repo_root, 120, wt, label, log)
            remove_dir(tmp, label, log)
            _cleanup_git(git, ["prune"], repo_root, 60, pruned, label, log)
        return report


class FakeRunner(Runner):
    """Scenario file: {"default": 0, "results": {"<label>": {"<step>": <exit>}}, "outputs":
    {...}, "errors": {"<label>": "<message>"}}. Exit TIMEOUT_EXIT counts as a timeout, as in
    the sandbox script; a label under "errors" raises RunnerError instead of running."""

    name = "fake"

    def __init__(self, plat: PlatformCfg, scenario_path: str):
        super().__init__(plat)
        self.scenario_path = scenario_path

    def _scenario(self) -> dict:
        try:
            with open(self.scenario_path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def run(self, repo_root, ref, steps, extra_files, logs_dir, label, log=None, scope="", key=""):
        sc = self._scenario()
        os.makedirs(logs_dir, exist_ok=True)
        t0 = time.time()
        # "block_until": {"<label>": "<path>"} holds the session until that file exists (up to
        # "block_timeout_s"), then "delay_after_block_s": {"<label>": s} more: lets a test prove
        # two things overlap without relying on sleeps
        held = False
        marker = (sc.get("block_until") or {}).get(label)
        if marker:
            deadline = time.monotonic() + float(sc.get("block_timeout_s", 30))
            while time.monotonic() < deadline:
                if os.path.exists(marker):
                    held = True
                    break
                time.sleep(0.05)
        delay = float((sc.get("delay_after_block_s") or {}).get(label, 0))
        if delay:
            time.sleep(delay)
        log_file = os.environ.get("REVALI_FAKE_LOG")
        if log_file:
            # under the lock the stubs take too: on Windows a stub process appending at the
            # same moment as this thread would otherwise tear the line (M3.31)
            append_line(
                log_file,
                json.dumps(
                    {
                        "exe": "runner",
                        "label": label,
                        "ref": ref,
                        "scope": scope,
                        "key": key,
                        "steps": [n for n, c in steps if c.strip()],
                        "cmds": {n: c for n, c in steps if c.strip()},
                        "extra_files": sorted(extra_files or {}),
                        "t0": t0,
                        "t1": time.time(),
                        "held": held,
                        "finished": True,
                    }
                ),
                retry_s=FAKE_LOG_WINDOW_S,
            )
        error = (sc.get("errors") or {}).get(label)
        if error:
            raise RunnerError(str(error))
        report = RunReport(label=label)
        results = (sc.get("results") or {}).get(label, {})
        outputs = (sc.get("outputs") or {}).get(label, {})
        for name, cmd in steps:
            if not cmd.strip():
                continue
            rc = int(results.get(name, sc.get("default", 0)))
            out = outputs.get(name, "fake %s output\n" % name)
            step = StepResult(
                name=name,
                cmd=cmd,
                returncode=rc,
                stdout=out,
                timed_out=(rc == TIMEOUT_EXIT),
                log_path=os.path.join(logs_dir, "%s-%s.log" % (label, name)),
            )
            write_text(step.log_path, "$ %s\n(exit %d)\n\n%s" % (cmd, rc, out))
            report.steps.append(step)
            if rc != 0:
                break
        return report


SANDBOX_SCRIPT = r"""#!/usr/bin/env bash
# generated by revali; runs one sandbox session and reports per-step exit codes
set -u
SB="__SANDBOX__"
HOST="__HOST__"
LOGS="__LOGS__"
CMDS="__CMDS__"
EXTRA="__EXTRA__"
LABEL="__LABEL__"
REF="__REF__"
SCOPE="__SCOPE__"
STEP_TIMEOUT=__TIMEOUT__
MAX_PROCS=__MAX_PROCS__
RES="$LOGS/$LABEL.results"
: > "$RES"
# from here on the script's own errors (a fork it could not make) go where revali reads them
exec 2>"$LOGS/$LABEL-script.log"
cleanup() {
    rm -rf "$SB"
    rmdir "$(dirname "$SB")" 2>/dev/null
    if [ -n "$SCOPE" ]; then rmdir "$(dirname "$(dirname "$SB")")" 2>/dev/null; fi
    return 0
}
rm -rf "$SB" && mkdir -p "$SB"
if ! git -c safe.directory='*' clone -q --no-checkout "$HOST" "$SB/repo" > "$LOGS/$LABEL-clone.log" 2>&1; then
    printf "clone\t128\t0\n" >> "$RES"; cleanup; exit 0
fi
if ! (cd "$SB/repo" && git checkout -q --detach "$REF") >> "$LOGS/$LABEL-clone.log" 2>&1; then
    printf "clone\t1\t0\n" >> "$RES"; cleanup; exit 0
fi
if [ -d "$EXTRA" ]; then cp -r "$EXTRA/." "$SB/repo/"; fi
# one ulimit per option: bash skips the options after one it cannot set (a host hard limit)
ulimit -f 4000000 2>/dev/null
__PROC_LIMIT__
hint_limit() {
    # the result row is written first: this needs a process, and the user may still have none
    grep -q __FORK_PATTERNS__ "$1" 2>/dev/null || return 0
    printf "\nrevali: this log shows a failed attempt to start a process or thread (or another EAGAIN). If the process limit caused it: max_procs = %s counts every process and thread of this user in this WSL distro or on this ssh host, other sandboxes and the user's own programs included; raise [validate.<platform>] max_procs, or set it to 0 for no limit.\n" "$MAX_PROCS" >> "$1"
}
run_step() {
    local name="$1" rc to log="$LOGS/$LABEL-$1.log"
    (cd "$SB/repo" && timeout "${STEP_TIMEOUT}s" bash "$CMDS/$LABEL-$name.cmd") > "$log" 2>&1
    rc=$?; to=0; if [ "$rc" -eq __TIMEOUT_EXIT__ ]; then to=1; fi
    printf "%s\t%s\t%s\n" "$name" "$rc" "$to" >> "$RES"
    if [ "$rc" -ne 0 ] && [ "$to" -eq 0 ] && [ "$MAX_PROCS" -gt 0 ]; then hint_limit "$log"; fi
    [ "$rc" -eq 0 ]
}
__STEPS__
cleanup
exit 0
"""  # noqa: E501  (two bash lines of the template run long; splitting them changes the script)


def sandbox_root(plat: PlatformCfg) -> Tuple[str, str]:
    """(shell form, scp form) of sandbox_dir: "~/x" -> ("$HOME/x", "x"), so a remote shell
    expands the home directory and scp gets a home-relative path (sftp mode expands no $HOME)."""
    root = plat.sandbox_dir.strip().rstrip("/")
    if root == "~":
        return "$HOME", "."
    if root.startswith("~/"):
        return "$HOME" + root[1:], root[2:]
    return root, root


def remote_name(repo_root: str) -> str:
    """The repository's directory name reduced to [A-Za-z0-9._-], so remote paths never
    need quoting on the scp side (sftp and legacy scp disagree on how to quote)."""
    name = os.path.basename(os.path.normpath(repo_root)) or "repo"
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name) or "repo"


def shell_path(path: str) -> str:
    """Quote a remote path for a shell command line, keeping a leading $HOME expandable."""
    if path == "$HOME":
        return '"$HOME"'
    if path.startswith("$HOME/"):
        return '"$HOME"/' + shlex.quote(path[6:])
    return shlex.quote(path)


def render_script(
    source: str,
    logs: str,
    extra: str,
    ref: str,
    steps: List[Tuple[str, str]],
    label: str,
    sandbox: str,
    timeout_s: int,
    cmds: str = "",
    scope: str = "",
    max_procs: int = 0,
) -> str:
    """The sandbox script with its placeholders filled; `source` is what git clone reads
    (a repository path or a bundle file); `logs`, `extra` and `cmds` (where the per-step
    .cmd files sit, default `logs`) are paths on the executing side. `max_procs` > 0 sets
    `ulimit -u` (the runners pass [validate.<platform>] max_procs; 0 sets none)."""
    max_procs = max(0, int(max_procs))
    proc_limit = "ulimit -u %d 2>/dev/null" % max_procs if max_procs else ""
    step_lines = []
    for name, cmd in steps:
        if cmd.strip():
            step_lines.append("run_step %s || { cleanup; exit 0; }" % name)
    text = SANDBOX_SCRIPT
    for key, value in (
        ("__SANDBOX__", sandbox),
        ("__HOST__", source),
        ("__LOGS__", logs),
        ("__CMDS__", cmds or logs),
        ("__EXTRA__", extra),
        ("__LABEL__", label),
        ("__REF__", ref),
        ("__TIMEOUT_EXIT__", str(TIMEOUT_EXIT)),
        ("__TIMEOUT__", str(int(timeout_s))),
        ("__STEPS__", "\n".join(step_lines)),
        ("__SCOPE__", scope),
        ("__MAX_PROCS__", str(max_procs)),
        ("__PROC_LIMIT__", proc_limit),
        ("__FORK_PATTERNS__", " ".join("-e %s" % shlex.quote(p) for p in FORK_ERRORS)),
    ):
        text = text.replace(key, value)
    return text


def stage_inputs(
    logs_dir: str,
    label: str,
    steps: List[Tuple[str, str]],
    extra_files: Dict[str, str],
    log: Logger = None,
) -> Tuple[List[Tuple[str, str]], str]:
    """Write one .cmd file per non-empty step and the extra files under logs_dir; drop a
    stale results file and script log. Returns (non-empty steps, extra dir)."""
    os.makedirs(logs_dir, exist_ok=True)
    steps = [(n, c) for n, c in steps if c.strip()]
    extra_dir = os.path.join(logs_dir, "%s-extra" % label)
    # an earlier session's directory that cannot go is reused: its files would travel with
    # this session's, so the log names it
    remove_dir(extra_dir, label, log)
    os.makedirs(extra_dir, exist_ok=True)
    try:
        for rel, content in (extra_files or {}).items():
            write_text(os.path.join(extra_dir, rel), content)
        for name, cmd in steps:
            write_text(os.path.join(logs_dir, "%s-%s.cmd" % (label, name)), cmd + "\n")
        for stale in ("%s.results" % label, "%s-script.log" % label):
            # an earlier session's file must not be read as this session's
            path = os.path.join(logs_dir, stale)
            if os.path.isfile(path):
                os.remove(path)
    except BaseException:
        # the runner's own cleanup only starts once this returns
        remove_dir(extra_dir, label, log)
        raise
    return steps, extra_dir


OUTSIDE_STOP = (
    "it was stopped from outside: `wsl --shutdown`, the WSL VM or the ssh connection went "
    "away, or the script was killed for memory"
)


SCRIPT_LOG_QUOTE = 200  # characters of the script log's first line quoted in the message


def script_log_note(logs_dir: str, label: str, max_procs: int) -> str:
    """A sentence for a session that ended early whose script wrote anything to its own
    stderr (<label>-script.log): the file and its first non-empty line, plus the process
    limit as a likely cause when that file shows a failed fork and a limit was set; "" for
    an empty or missing file."""
    path = os.path.join(logs_dir, "%s-script.log" % label)
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    note = ". The sandbox script's own errors (%s) begin `%s`" % (
        path,
        lines[0][:SCRIPT_LOG_QUOTE],
    )
    if max_procs <= 0 or not any(p in text for p in FORK_ERRORS):
        return note
    # a substring match, so it names a likely cause, not a certain one
    return note + (
        " and show a failed attempt to start a process; if the process limit caused it, "
        "max_procs = %d counts every process and thread of this user in the WSL distro or on "
        "the ssh host, other sandboxes and the user's own programs included: raise "
        "[validate.<platform>] max_procs, or set it to 0 for no limit" % max_procs
    )


def report_from_results(
    logs_dir: str,
    label: str,
    steps: List[Tuple[str, str]],
    log: Logger = None,
    max_procs: int = 0,
) -> RunReport:
    """Build the report from <label>.results and the per-step logs the script wrote.
    `max_procs` is the process limit the script ran under, for the message when it ended
    early because it could not fork."""
    results_path = os.path.join(logs_dir, "%s.results" % label)
    rows = []
    if os.path.isfile(results_path):
        with open(results_path, "r", encoding="utf-8", errors="replace") as fh:
            rows = [line.rstrip("\n").split("\t") for line in fh if line.strip()]
    report = RunReport(label=label)
    cmds = dict(steps)
    # the script runs the steps that have a command, in order, and stops at the first failure
    expected = [name for name, cmd in steps if cmd.strip()]
    for index, row in enumerate(rows):
        if len(row) != 3 or not re.fullmatch(r"-?\d+", row[1]) or row[2] not in ("0", "1"):
            # the script writes name, exit code and timeout flag in one printf; a last row
            # that is anything else was cut off while being written and must not read as a
            # pass; one with rows after it was not cut off, the file is damaged
            if index < len(rows) - 1:
                raise RunnerError(
                    "the sandbox results file is damaged: row %d is not a complete result "
                    "(`%s`) and rows follow it; nothing in it is trusted; see %s"
                    % (index + 1, "\\t".join(row), results_path)
                )
            raise SessionEndedEarly(
                "row %d of the sandbox results is not a complete result (`%s`); the session "
                "was stopped while writing it; see %s%s"
                % (
                    index + 1,
                    "\\t".join(row),
                    results_path,
                    script_log_note(logs_dir, label, max_procs),
                )
            )
        name, rc, to = row
        if name != "clone" and (
            index >= len(expected)
            or name != expected[index]
            or (report.steps and not report.steps[-1].ok)
        ):
            raise RunnerError(
                "the sandbox results do not match the session's steps (row %d is `%s`, the "
                "steps were %s); see %s" % (index + 1, name, ", ".join(expected), results_path)
            )
        log_path = os.path.join(logs_dir, "%s-%s.log" % (label, name))
        text = ""
        if os.path.isfile(log_path):
            with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        if name == "clone":
            raise RunnerError("sandbox clone/checkout failed; see %s" % log_path)
        step = StepResult(
            name=name,
            cmd=cmds.get(name, ""),
            returncode=int(rc),
            stdout=text,
            timed_out=(to == "1"),
            log_path=log_path,
        )
        report.steps.append(step)
        if log:
            log(
                "[%s] %s -> exit %d%s"
                % (label, name, step.returncode, ", timed out" if step.timed_out else "")
            )
    if not report.steps and expected:
        # a row is written when its step finishes, so no row means the session ended before
        # or while running the first step, or the script could not write its results at all
        raise SessionEndedEarly(
            "the sandbox session ended before `%s` finished (no result for it, nor for any "
            "step); usually %s, but a script that cannot write under its logs directory ends "
            "the same way. Nothing was checked; see %s and %s%s"
            % (
                expected[0],
                OUTSIDE_STOP,
                os.path.join(logs_dir, "%s-%s.log" % (label, expected[0])),
                os.path.join(logs_dir, "%s-clone.log" % label),
                script_log_note(logs_dir, label, max_procs),
            )
        )
    done = len(report.steps)
    if done < len(expected) and report.steps[-1].ok:
        # the rows stop after a passing step: the session was stopped from outside during or
        # before the next step, and what did not finish must not read as passed
        raise SessionEndedEarly(
            "the sandbox session ended before `%s` finished (no result for it; the last result "
            "is `%s` passing); %s. Nothing after `%s` was checked; see %s%s"
            % (
                expected[done],
                report.steps[-1].name,
                OUTSIDE_STOP,
                report.steps[-1].name,
                results_path,
                script_log_note(logs_dir, label, max_procs),
            )
        )
    return report


class WslRunner(Runner):
    """Fresh clone inside the WSL distro's own filesystem, steps run by a generated
    bash script; per-step logs and exit codes come back through the host logs dir."""

    name = "wsl"

    def __init__(self, plat: PlatformCfg, notice: Logger = None):
        super().__init__(plat, notice)
        self.distro = plat.distro or "Ubuntu"

    def transient(self, res) -> str:
        """The configured pattern a failed call's output carries, or "" (also for success)."""
        if res.ok:
            return ""
        text = wsl_text(res.text)
        for pattern in self.plat.wsl_transient_errors:
            if pattern and pattern in text:
                return pattern
        return ""

    def failure(self, res, limit: int = 0) -> str:
        """A failed call's output for a message: NULs removed, cut to `limit` when given,
        and the `wsl --shutdown` hint when the error was transient."""
        text = wsl_text(res.text).strip()
        if limit:
            text = text[:limit]
        if self.transient(res):
            text = "%s; %s" % (text, SHUTDOWN_HINT)
        return text

    def _wsl(
        self,
        args: list,
        timeout: float,
        log: Logger = None,
        may_retry: Optional[Callable[[], bool]] = None,
    ):
        """One wsl.exe call, repeated after `wsl_retry_wait_s` up to `wsl_retries` times while
        it fails with a `wsl_transient_errors` pattern (and `may_retry()` agrees). A timeout
        of revali's own (ProcTimeout) is not retried. Each retry is announced to `notice`
        when the runner has one, else logged to `log`."""
        cmd = resolve("wsl") + ["-d", self.distro, "-e"] + args
        res = run(cmd, timeout=timeout, log=log)
        retries = max(self.plat.wsl_retries, 0)
        attempt = 0
        while attempt < retries:
            pattern = self.transient(res)
            if not pattern or (may_retry is not None and not may_retry()):
                break
            attempt += 1
            wait = max(self.plat.wsl_retry_wait_s, 0)
            msg = "%s: %s; retry %d of %d in %gs" % (self.distro, pattern, attempt, retries, wait)
            if self.notice:
                self.notice(msg)
            elif log:
                log("[wsl] " + msg)
            _pause(wait)
            res = run(cmd, timeout=timeout, log=log)
        return res

    def wslpath(self, host_path: str, log: Logger = None) -> str:
        try:
            res = self._wsl(["wslpath", "-a", host_path], timeout=60, log=log)
        except (ProcTimeout, ExeNotFound) as exc:
            raise RunnerError("wslpath failed for %s: %s" % (host_path, exc)) from exc
        if not res.ok or not res.stdout.strip():
            raise RunnerError("wslpath failed for %s: %s" % (host_path, self.failure(res)))
        return res.stdout.strip()

    def script(
        self,
        host_repo_wsl: str,
        logs_wsl: str,
        extra_wsl: str,
        ref: str,
        steps: List[Tuple[str, str]],
        label: str,
        sandbox: str,
        timeout_s: int,
        scope: str = "",
    ) -> str:
        return render_script(
            host_repo_wsl,
            logs_wsl,
            extra_wsl,
            ref,
            steps,
            label,
            sandbox,
            timeout_s,
            scope=scope,
            max_procs=self.plat.max_procs,
        )

    def run(self, repo_root, ref, steps, extra_files, logs_dir, label, log=None, scope="", key=""):
        scope = sandbox_scope(scope, key)
        source, ref = clone_source(repo_root, ref, log)
        steps, extra_dir = stage_inputs(logs_dir, label, steps, extra_files, log)
        results_path = os.path.join(logs_dir, "%s.results" % label)
        # everything from here on can fail (a wslpath, writing the script, the session); the
        # extra files are only for this session and never stay in the logs directory
        try:
            repo_name = os.path.basename(os.path.normpath(repo_root)) or "repo"
            root, _ = sandbox_root(self.plat)
            sandbox = sandbox_dir(root, repo_name, scope, label)
            timeout_s = self.plat.command_timeout_min * 60
            script = self.script(
                self.wslpath(source, log),
                self.wslpath(logs_dir, log),
                self.wslpath(extra_dir, log),
                ref,
                steps,
                label,
                sandbox,
                timeout_s,
                scope=scope,
            )
            script_path = os.path.join(logs_dir, "%s.sh" % label)
            write_text(script_path, script)
            if log:
                log("[%s] wsl %s: %d step(s) on %s" % (label, self.distro, len(steps), ref[:10]))
            try:
                res = self._wsl(
                    ["bash", self.wslpath(script_path, log)],
                    timeout=timeout_s * max(1, len(steps)) + 300,
                    log=log,
                    # a script that wrote its results ran; running it again would redo the steps
                    may_retry=lambda: not os.path.isfile(results_path),
                )
            except ProcTimeout as exc:
                raise RunnerError("wsl session for %s did not finish in time" % label) from exc
        finally:
            remove_dir(extra_dir, label, log)
        if not res.ok and not os.path.isfile(results_path):
            raise RunnerError(
                "wsl could not start the sandbox script (exit %d): %s"
                % (res.returncode, self.failure(res, 400))
            )
        return report_from_results(logs_dir, label, steps, log, max_procs=self.plat.max_procs)


class SshRunner(Runner):
    """Fresh clone from a git bundle on a host reached over ssh: the inputs (bundle, script,
    step commands, extra files) go up with scp, the script runs under bash there, the
    per-step logs come back with scp, and the staging directories are removed whatever
    happened. Port, user and key come from ~/.ssh/config; nothing here prompts."""

    name = "ssh"

    def __init__(self, plat: PlatformCfg):
        super().__init__(plat)
        self.host = plat.host.strip()

    def _opts(self) -> list:
        # 0 (a PlatformCfg built by hand) leaves ssh at its own default
        if self.plat.connect_timeout_s > 0:
            return SSH_OPTS + ["-o", "ConnectTimeout=%d" % self.plat.connect_timeout_s]
        return list(SSH_OPTS)

    def _ssh(self, command: str, timeout: float, log: Logger = None):
        """Run one shell command line on the host (ssh hands it to the remote shell as is)."""
        return run(resolve("ssh") + self._opts() + [self.host, command], timeout=timeout, log=log)

    def _scp(self, args: list, cwd: str, timeout: float, log: Logger = None):
        return run(
            resolve("scp") + self._opts() + ["-q", "-r"] + args, cwd=cwd, timeout=timeout, log=log
        )

    def _short(self) -> float:
        """Budget for a call that only connects and runs a trivial command."""
        return max(self.plat.connect_timeout_s, 0) + SHORT_MARGIN_S

    def _failure(self, what: str, res) -> str:
        return "ssh: %s host '%s' (exit %d): %s" % (
            what,
            self.host,
            res.returncode,
            res.text.strip()[:400] or "no output",
        )

    def probe(self):
        resolve("scp")  # the transport needs both; report a missing scp before anything is pushed
        return self._ssh(SSH_PROBE, timeout=self._short())

    def script(
        self,
        bundle: str,
        logs: str,
        extra: str,
        ref: str,
        steps: List[Tuple[str, str]],
        label: str,
        sandbox: str,
        timeout_s: int,
        scope: str = "",
    ) -> str:
        # the .cmd files travel with the bundle, so they live in the inbox, not the logs dir
        return render_script(
            bundle,
            logs,
            extra,
            ref,
            steps,
            label,
            sandbox,
            timeout_s,
            cmds=os.path.dirname(bundle),
            scope=scope,
            max_procs=self.plat.max_procs,
        )

    def run(self, repo_root, ref, steps, extra_files, logs_dir, label, log=None, scope="", key=""):
        scope = sandbox_scope(scope, key)
        steps, extra_dir = stage_inputs(logs_dir, label, steps, extra_files, log)
        bundle = "%s.bundle" % label
        bundle_path = os.path.join(logs_dir, bundle)
        try:
            return self._session(
                repo_root, ref, steps, logs_dir, label, log, scope, extra_dir, bundle, bundle_path
            )
        finally:
            # whatever ended the session, before or after the ssh calls; a failure here is
            # logged and the report or error stands
            remove_dir(extra_dir, label, log)
            remove_file(bundle_path, label, log)

    def _session(
        self, repo_root, ref, steps, logs_dir, label, log, scope, extra_dir, bundle, bundle_path
    ):
        # --all: a bare sha has no ref name and git refuses to bundle it; the script checks out
        # `ref`
        res = run(
            resolve("git") + ["bundle", "create", "--quiet", bundle_path, "--all"],
            cwd=repo_root,
            timeout=BUNDLE_TIMEOUT_S,
            log=log,
        )
        if not res.ok:
            raise RunnerError("git bundle create failed: %s" % res.text.strip()[:400])
        repo_name = remote_name(repo_root)
        shell_root, scp_root = sandbox_root(self.plat)
        repo_base = "%s/%s" % (shell_root, repo_name)
        base = sandbox_dir(repo_base, scope)  # <root>/<repo>/<branch>-<key>, or <root>/<repo>
        # this session's own name on the host: a script that a lost connection left running
        # keeps its directories, and this session never touches them
        own = "%s-%s" % (label, session_id())
        inbox = "%s/%s-in" % (base, own)
        rlogs = "%s/%s-logs" % (base, own)
        sandbox = "%s/%s" % (base, own)
        scp_base = sandbox_dir(scp_root, repo_name, scope)
        scp_inbox = "%s/%s-in" % (scp_base, own)
        scp_logs = "%s/%s-logs" % (scp_base, own)
        timeout_s = self.plat.command_timeout_min * 60
        script = self.script(
            "%s/%s" % (inbox, bundle),
            rlogs,
            "%s/%s" % (inbox, os.path.basename(extra_dir)),
            ref,
            steps,
            label,
            sandbox,
            timeout_s,
            scope=scope,
        )
        script_name = "%s.sh" % label
        write_text(os.path.join(logs_dir, script_name), script)
        uploads = [bundle, script_name, os.path.basename(extra_dir)] + [
            "%s-%s.cmd" % (label, n) for n, _ in steps
        ]
        results_path = os.path.join(logs_dir, "%s.results" % label)
        if log:
            log("[%s] ssh %s: %d step(s) on %s" % (label, self.host, len(steps), ref[:10]))
        transfer_s = self.plat.transfer_timeout_min * 60 or None  # None: no limit
        res = None
        removed = False
        try:
            try:
                r = self._ssh(
                    "mkdir -p %s %s" % (shell_path(inbox), shell_path(rlogs)),
                    timeout=self._short(),
                    log=log,
                )
                if not r.ok:
                    raise RunnerError(self._failure("could not reach", r))
                r = self._scp(
                    uploads + ["%s:%s/" % (self.host, scp_inbox)],
                    cwd=logs_dir,
                    timeout=transfer_s,
                    log=log,
                )
                if not r.ok:
                    raise RunnerError(self._failure("could not copy the inputs to", r))
                try:
                    res = self._ssh(
                        "bash %s" % shell_path("%s/%s" % (inbox, script_name)),
                        timeout=timeout_s * max(1, len(steps)) + SESSION_MARGIN_S,
                        log=log,
                    )
                except ProcTimeout as exc:
                    raise RunnerError(
                        "ssh session on %s for %s did not finish in time" % (self.host, label)
                    ) from exc
                r = self._scp(
                    ["%s:%s/." % (self.host, scp_logs), "."],
                    cwd=logs_dir,
                    timeout=transfer_s,
                    log=log,
                )
                if not r.ok and not os.path.isfile(results_path):
                    raise RunnerError(self._failure("could not copy the logs back from", r))
            except ExeNotFound as exc:
                raise RunnerError(str(exc)) from exc
            finally:
                removed = self._cleanup(
                    [inbox, rlogs, sandbox], [base, repo_base] if scope else [base], log
                )
            if res is not None and not res.ok and not os.path.isfile(results_path):
                raise RunnerError(
                    "the sandbox script on %s could not start (exit %d): %s"
                    % (self.host, res.returncode, res.text.strip()[:400])
                )
            return report_from_results(logs_dir, label, steps, log, max_procs=self.plat.max_procs)
        except RunnerError as exc:
            # only when nothing shows the script reached its own end: no results came back, or
            # they stop early or mid-row (SessionEndedEarly); a clone row or a failing step's
            # row means it had exited, and rows that do not match the steps prove neither
            cut_short = isinstance(exc, SessionEndedEarly) or not os.path.isfile(results_path)
            if res is not None and res.returncode == SSH_CONNECTION_LOST and cut_short:
                dirs = ", ".join((sandbox, inbox, rlogs))
                if removed:
                    left = (
                        "revali removed this session's directories there (%s); a script still "
                        "running may create them again, so delete any of them left once it "
                        "has ended" % dirs
                    )
                else:
                    left = (
                        "this session's directories %s are left there; delete them once the "
                        "script has ended" % dirs
                    )
                raise RunnerError(
                    "%s. The ssh connection to %s went away (exit %d), so the script may still "
                    "be running on %s until its steps time out (%d min each); %s. A later "
                    "session uses directories of its own"
                    % (
                        exc,
                        self.host,
                        SSH_CONNECTION_LOST,
                        self.host,
                        self.plat.command_timeout_min,
                        left,
                    )
                ) from exc
            raise

    def _cleanup(self, paths: List[str], parents: List[str], log: Logger = None) -> bool:
        """Remove the staging dirs and the clone on the host, then the parent dirs (innermost
        first) when nothing else is in them; a failure is logged, never raised. True when the
        removal succeeded."""
        # the exit code is rm's
        command = "rm -rf %s && rmdir --ignore-fail-on-non-empty %s" % (
            " ".join(shell_path(p) for p in paths),
            " ".join(shell_path(p) for p in parents),
        )
        try:
            r = self._ssh(command, timeout=self._short())
        except CLEANUP_FAILURES as exc:
            r = None
            reason = one_line(str(exc))
        else:
            reason = one_line(r.text)
        ok = r is not None and r.ok
        if log:
            if ok:
                log("[ssh] removed %s on %s" % (", ".join(paths), self.host))
            else:
                log(
                    "[ssh] could not remove %s on %s (left for you to delete): %s"
                    % (", ".join(paths), self.host, reason or "no output")
                )
        return ok


def probe_runner(plat: PlatformCfg, log: Logger = None, notice: Logger = None) -> str:
    """Return "" when the runner can start, else one line for preflight. The fake runner always
    can. The wsl runner's retries go to `notice`, or to `log` without one."""
    if os.environ.get(FAKE_ENV):
        return ""
    try:
        if plat.runner == "ssh":
            res = SshRunner(plat).probe()
            if not res.ok:
                return (
                    "ssh host '%s' is unreachable or lacks git, bash or coreutils timeout "
                    "(exit %d, ssh = %s): %s; if the host is new, run `ssh %s` once by hand "
                    "to accept its key"
                    % (
                        plat.host,
                        res.returncode,
                        resolve("ssh")[0],
                        res.text.strip()[:300] or "no output",
                        plat.host,
                    )
                )
        elif plat.runner == "wsl":
            runner = WslRunner(plat, notice)
            res = runner._wsl(
                ["bash", "-c", SSH_PROBE], timeout=plat.connect_timeout_s + 60, log=log
            )
            if not res.ok:
                return (
                    "WSL distro '%s' did not start or lacks git, bash or coreutils timeout "
                    "(exit %d): %s"
                    % (runner.distro, res.returncode, runner.failure(res, 300) or "no output")
                )
    except ExeNotFound as exc:
        return str(exc)
    except ProcTimeout as exc:
        return "%s runner probe timed out: %s" % (plat.runner, exc)
    return ""


def get_runner(plat: PlatformCfg, notice: Logger = None) -> Runner:
    """The runner for `plat`; `notice` announces the wsl runner's retries (see WslRunner._wsl)."""
    fake = os.environ.get(FAKE_ENV)
    if fake:
        return FakeRunner(plat, fake)
    if plat.runner == "local":
        return LocalRunner(plat)
    if plat.runner == "wsl":
        return WslRunner(plat, notice)
    if plat.runner == "ssh":
        return SshRunner(plat)
    raise RunnerError("unknown runner '%s'" % plat.runner)


FILES_PLACEHOLDER = "{files}"


def wants_files(cmd: str) -> bool:
    """True when a new_test command names the reviewer's files through `{files}`."""
    return FILES_PLACEHOLDER in cmd


def files_argument(files: List[str]) -> str:
    """The `{files}` expansion: paths relative to the repository root, forward slashes, space
    separated. A path is double-quoted only when it contains whitespace, with the characters
    a POSIX shell still interprets inside double quotes (`"`, `$`, backquote, backslash)
    escaped; double quotes work for both the sandbox runners' shells and the Windows shell
    of `local`, where such characters do not occur in test paths."""
    out = []
    for path in files:
        path = path.replace("\\", "/")
        if any(ch.isspace() for ch in path):
            for ch in ("\\", '"', "$", "`"):
                path = path.replace(ch, "\\" + ch)
            path = '"%s"' % path
        out.append(path)
    return " ".join(out)


def steps_for(
    plat: PlatformCfg, which: List[str], files: Optional[List[str]] = None
) -> List[Tuple[str, str]]:
    """(name, command) for each step in `which`. With `files` given, a new_test command that
    contains `{files}` gets the expansion; an empty list turns it into an empty command (the
    step is skipped, see `steps_with_files`). `files=None` leaves every command as written."""
    table = {"setup": plat.setup, "build": plat.build, "test": plat.test, "new_test": plat.new_test}
    steps = []
    for name in which:
        cmd = table[name]
        if name == "new_test" and files is not None and wants_files(cmd):
            cmd = cmd.replace(FILES_PLACEHOLDER, files_argument(files)) if files else ""
        steps.append((name, cmd))
    return steps


def steps_with_files(
    plat: PlatformCfg,
    which: List[str],
    files: List[str],
    log: Optional[Callable[[str, str], None]],
    stage: str,
) -> List[Tuple[str, str]]:
    """`steps_for` with the placeholder filled and empty commands dropped. When new_test
    asks for `{files}` and there is no file to name, the step is skipped and `log(stage,
    message)` says so rather than running the command with an empty list."""
    if "new_test" in which and wants_files(plat.new_test) and not files and log:
        log(stage, "new_test skipped: {files} names no test file")
    return [s for s in steps_for(plat, which, files=files) if s[1].strip()]
