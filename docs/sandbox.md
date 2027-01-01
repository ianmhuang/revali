# Sandbox

## In short

| Your machine | Use | Isolation |
|---|---|---|
| Windows with WSL, to test on Linux | `runner = "wsl"`, the default | its own Linux system |
| Windows, to test on Windows itself | `runner = "local"` in `[validate.windows]` | none: the tests run on your machine |
| another machine reached by ssh | `runner = "ssh"` | another machine |
| Linux or macOS without one, or a first look | `runner = "local"` | none: the tests run on your machine |

- The sandbox gets a fresh copy of the branch every time and is deleted
  afterwards.
- It runs `setup`, `build`, the existing suite and the Reviewer's tests,
  each with a time limit.
- When the Reviewer's tests fail, they run once more on the base, to tell
  whether the branch broke them.
- A session cut off half-way is an error, never a pass.

## On this page

- [The three runners](#the-three-runners)
- [The wsl runner](#the-wsl-runner)
- [Which tests run](#which-tests-run)
- [The rerun on the base](#the-rerun-on-the-base)
- [Times, and what the distro needs](#times-and-what-the-distro-needs)
- [When WSL does not answer](#when-wsl-does-not-answer)
- [A session that ends early](#a-session-that-ends-early)
- [Limits on processes and file size](#limits-on-processes-and-file-size)
- [The local runner](#the-local-runner)
- [The ssh runner](#the-ssh-runner)
- [Cleaning up](#cleaning-up)
- [Verification record](#verification-record)

## The three runners

Where the Validator runs the existing suite and the Reviewer's tests, and
what the three runners need.

A project validates on `linux`, `windows` or both (`[project] platforms`), and
`[validate.<platform>] runner` picks where each platform's sandbox runs:

| Runner | Where the sandbox runs | Isolation | Platforms | Verified end to end |
|---|---|---|---|---|
| `runner = "wsl"` (default) | a clone inside a WSL distro (Ubuntu) on a Windows host | its own Linux system | `linux` | yes, 2026-08-30 and 2026-09-04 |
| `runner = "ssh"` | a clone on a machine reached by key-based ssh, with git, bash and coreutils installed (a Mac: Homebrew's coreutils, its `gnubin` on the PATH of the non-interactive ssh shell; not verified end to end) | another machine | `linux`; `windows` when bash is its ssh shell | `linux` yes, 2026-08-30; `windows` not yet |
| `runner = "local"` | a git worktree on the host itself: a host that is its own sandbox, or a first look before setting one up | no isolation | `linux`; `windows` on a Windows host | no record |

## The wsl runner

`[validate.linux] runner = "wsl"` clones the branch into the WSL distro's own
filesystem, as `repo/` in the session's directory, which is
at `<sandbox_dir>/<repo>/<branch>-<key>/<label>/` (`sandbox_dir`
defaults to `~/.revali/sandbox`; `<repo>` is the
checkout's directory name, `<branch>` is the run's branch with `/` written
as `__` and any other character outside `[A-Za-z0-9._-]` as `_`, and `<key>`
is 8 hex characters derived from the checkout's real path and the exact
branch name, so worktrees of one repository, repositories
whose directories share a name, and branches such as `feature/x` and
`feature__x` validate side by side, while one checkout and branch keep the
same directory from run to run; `<label>` names the session, such as
`baseline`, `smoke-r1-1`, `validate-r1` or `base-r1`, and with more than one
platform listed every label but the smoke run's ends in the platform,
`baseline-<platform>`, `validate-r<round>-<platform>` and
`base-r<round>-<platform>`, so two platforms on one runner never share a
directory), runs `setup`, `build`,
`test`, `new_test` there with a per-step timeout, and deletes the clone and the `<branch>-<key>` and `<repo>` directories once
empty. Earlier revali versions used `<repo>/<branch>/<label>`; a session
that was killed may have left such a directory behind. revali does not
remove directories of the old layout; delete them by hand when no run is
in progress. The script writes the step logs and the results file straight
into the host's logs directory, through its `/mnt` path; nothing is copied
back (only the ssh runner copies logs back). The clone is made from the repository's common git directory,
with the commit resolved on the host first, so a linked worktree added on
Windows (whose `.git` file names a Windows path that git inside WSL cannot
read) validates like the primary tree.

[Back to top](#sandbox)

## Which tests run

A
`new_test` command may contain `{files}`: it is replaced by the reviewer's
test files (paths relative to the repository root, space separated, quoted
when they contain whitespace): in the smoke run the reviewer's files under
`test_dir` that differ from HEAD (plus the earlier rounds' with `tests =
"archive"`), and in validation every reviewer file on the branch, so only the new tests run rather
than everything a pattern matches; when `{files}` would name no file the
step is skipped and the log says so. Without `{files}` the command runs as
written. Validation leaves `test` out when the baseline already ran it on
the same tree (every commit since the baseline is a reviewer test commit
touching only `test_dir`; `[validate] reuse_baseline = false` disables
this), and says so in the log, in `tests.md` and in the PR comment; a fix
round, an author commit or a rewritten history brings the full suite back.
Test files of the suite that check the test files themselves, listed in `[validate]
guard_tests`, are added to validation's `{files}` after the reviewer's files, so they run
next to the new tests in either case
([docs/configuration/validation.md](configuration/validation.md#guard_tests)).

## The rerun on the base

When validation fails in `new_test`, the reviewer's test files are run once
more on the base tip (the commit preflight compared the branch against),
copied into a sandbox clone of that commit, with `setup` and `build` first,
under the label `base-r<round>` (`[validate] rerun_on_base = false`
disables this). With more than one platform listed, each platform that
failed gets its own rerun, labelled `base-r<round>-<platform>`. The result is evidence for the diagnosis session, which
answers `introduced_by` per failure: `branch` when the test passes on base
or fails there only because the change is absent, `base` when it fails on
both for the same reason, `unknown` otherwise. The rerun never changes the
PASS / FAIL result; when it cannot produce a result (`setup` or `build`
failing on base, a sandbox error, a timeout) `tests.md` records it as
unavailable and the run goes on. It does not happen when the existing
suite (`test`) is what failed, or when the reviewer wrote no test file.

## Times, and what the distro needs

The wall time of a sandbox session that returned a result appears in the log line that
reports the result and, with the per-stage times, in the run's final
`run: timing` line; a validation that stopped at `setup` or `build` has it in
`run: timing` only. A session that a sandbox error ended is not timed, except a
base rerun. The distro needs git, bash, coreutils `timeout` and
whatever `setup` installs; on
Ubuntu 24.04 that means `python3-venv` and `python3-pip` for a Python project.

## When WSL does not answer

The WSL service itself sometimes fails a call for a while
(`Wsl/Service/WSAETIMEDOUT`, in windows of about 30 seconds that can recur).
Every `wsl.exe` call the runner makes (the preflight probe, `wslpath`, the
sandbox script) is retried when its output matches `wsl_transient_errors`:
after `wsl_retry_wait_s` seconds, up to `wsl_retries` times, with one log line
per retry. That line is a `wsl:` stage line, so it shows in run.log, and it
is also kept in the run's `logs/wsl-retries.log`, which each run starts
empty: while the run goes on, `revali wait` adds the number of retries so far
and the latest one under its `still running` line, and once the run has
ended it names the file before the result. The sandbox script is not run again once it has started (its
first line creates the results file). When the last attempt fails too, the
run stops with exit 1 as before, and the message adds "the WSL service did not
answer; `wsl --shutdown` restarts WSL, which stops every running distro, then run revali
again" (other projects' distros included); revali never runs it. With `wsl_retries = 0` there is one attempt and the
same message.

## A session that ends early

A wsl or ssh sandbox session counts only when its results file has a row
for every step it was given, in order, up to the last one or up to the
first that failed (the script stops there). A session that ended before
that, because `wsl --shutdown` ran (for any project), the WSL VM or the ssh
connection went away, or the script was killed for memory, is a sandbox
error: the run stops with exit 1 and a message saying the session ended
before the first step without a result finished (a row is written when its
step finishes, so that step may have been running, and its log may be
partly filled), never a pass for steps that did not finish. A session with
no row at all is reported the same way for its first step; the message
adds that a script unable to write under its logs directory ends the same
way. A base rerun
records it as unavailable. Rows that do not match the session's steps (an
unknown, repeated or out-of-order step) and a row cut off while being
written are refused the same way.

### A lost ssh connection

On the ssh runner, when the ssh call
that runs the script ends with exit 255 (the connection went away) and
no results came back or they stop early (a row cut off while being
written included), the message adds that the script may
still be running on the host until its steps time out: revali has no
connection left to stop it. Every ssh session therefore works in
directories of its own on the host: the session's directory (the clone is
`repo/` in it), the uploaded inputs and the remote logs are `<label>-<id>`,
`<label>-<id>-in` and `<label>-<id>-logs` under `<repo>/<branch>-<key>`,
where `<id>` is 8 random hex characters new for each session, so a later
session of the same checkout, branch and label never reads that script's
results or deletes its clone, and its cleanup removes only its own
directories. The message names this session's three directories and says
whether revali removed them; when the removal failed they are left on the
host, and you delete them once the script has ended.
A script still running can create them again after revali removed them,
so check for them once it has ended in that case too.
The names in your logs directory (`<label>.results`, `<label>-<step>.log`)
do not carry the id. The wsl runner keeps `<label>`: ending `wsl.exe` ends
the script inside the distro too. A results row cut off while being
written counts as a session stopped from outside only when it is the last
row; a broken row with rows after it means the results file is damaged,
and the run stops with exit 1 saying so.

[Back to top](#sandbox)

## Limits on processes and file size

A wsl or ssh sandbox caps the size of a file a step writes (`ulimit -f
4000000`, in 1024-byte blocks) and the number of processes (`ulimit -u`,
`[validate.<platform>] max_procs`, default 4096; 0 sets no process limit).
The process limit is not per sandbox: Linux counts every process and
thread of the user in that WSL distro or on that ssh host against it, so
other sandboxes running at the same time (other projects', other
worktrees') and the user's own programs share it. Each WSL distro counts
separately. On 2026-11-10 the suites of four projects peaked at 36 to 116
tasks each, in the WSL distro with nothing else running; the old fixed
limit was 512. When a step fails (not by timeout) with `Resource
temporarily unavailable`, `can't start new thread` or `EAGAIN` in its
output while the limit is set, the script appends a line starting
`revali:` to that step's log naming `max_procs` and its value as a likely
cause (the strings are matched as text, and socket I/O can print
`EAGAIN` too); the step's result is unchanged. The script's own errors go
to `<label>-script.log` in the logs directory. When a session ends early
(no result for a step, or a last row cut off) and that file is not empty,
the error names it and quotes its first non-empty line (up to 200
characters); when the file also holds one of those strings and a limit is
set, it adds a sentence naming `max_procs` as a likely cause, which is what
happens when the script itself cannot start a step because the user's
processes already fill the limit. A host whose hard limit is below
`max_procs` keeps its own, lower limit, and the file-size cap still applies. Linux does not apply
the process limit to root (or to a user with `CAP_SYS_RESOURCE`), so
`max_procs` has no effect when the sandbox runs as root. The local runner
sets neither limit.

[Back to top](#sandbox)

## The local runner

`runner = "local"` uses a git worktree on the host with no isolation.
The local runner records a step's standard output and standard error as one stream, in
the order the step wrote them, as the wsl and ssh step logs do, so the end of a step's
log, and the last 200 lines the diagnosis session reads, are what the step printed last.
The order is that of the writes reaching the pipe: a program that buffers one stream
(Python's standard output, when it is not a terminal and not flushed) shows that stream's
lines when its buffer is written, as in the wsl and ssh logs. A step that times out under
the local runner leaves none of its output in the log, which then has the command and
`(exit -1, timed out)` only; the wsl and ssh logs keep what it had printed.

## The ssh runner

`runner = "ssh"` with `host = "<destination>"` does the same as `wsl` on a Linux
host reached over ssh (a Windows host only with bash as its ssh shell; see
[docs/configuration.md](configuration.md)): the repository travels as a git bundle of all its
refs (`git bundle create --all`; the host needs no GitHub access), from which the
script checks out the commit to validate, the sandbox script and the step commands go up with scp, the
per-step logs come back the same way, and the staging directories under
`sandbox_dir` are removed afterwards (the repository's directory name is
reduced to `[A-Za-z0-9._-]` on the host, and `sandbox_dir` may not contain
whitespace). `host` is anything `ssh` accepts, so user, port and key belong
in `~/.ssh/config`; `connect_timeout_s` and `transfer_timeout_min` bound the
connection and each scp transfer. Every call runs with
`BatchMode=yes`: nothing prompts, so key-based login must already work and
the host key must be known (run `ssh <host>` once by hand). The preflight of `revali run`
probes the host (reachable, git, bash and coreutils `timeout` present) before anything is
pushed, and `revali preflight` and `run --dry-run` probe none; the same probe runs inside
the WSL distro for `runner = "wsl"`. The ssh runner was
verified against sshd inside WSL (`ListenAddress 127.0.0.1`, a non-default
port, key-only login); on Ubuntu 24.04 `Port` in `sshd_config` is ignored
while `ssh.socket` is active, so disable the socket and enable `ssh.service`
if the port does not change.

[Back to top](#sandbox)

## Cleaning up

Every runner cleans up after its session: the local runner's worktree and
temp directory, the `<label>-extra` directory and the ssh runner's
`<label>.bundle` in the logs directory, the staging directories on the ssh
host. A cleanup that fails is logged, naming what is left for you to delete,
and never changes the session's result: the report, or the error that ended
the session, stands. A file held open on Windows (an antivirus scan, an
editor) is the usual cause. The wsl runner's clone is the exception: the
sandbox script removes it itself, and when that fails, or the script was
killed first, the clone stays under `sandbox_dir` in the distro and the log
does not name it; the error, if there was one, is in `<label>-script.log`.

## Verification record

The ssh runner was verified end to end on 2026-08-30 on the author's
machine: sshd inside the WSL Ubuntu 24.04 distro, `ListenAddress
127.0.0.1` on a non-default port, key-only login, a `Host` entry for it in
the host's `~/.ssh/config`, and `runner = "ssh"` naming that entry in a
throwaway private repository's `revali.toml`. One run went APPROVE, PASS,
`revali merge`, with the validation steps executed on the ssh host; the
staging directories under `sandbox_dir` were gone afterwards. The WSL runner was verified the same
way on 2026-08-30, and again on 2026-09-04 with two worktrees of one
repository validating at the same time in separate `<repo>/<branch>/<label>`
directories (the layout of that time).

A Windows host over ssh has not been run end to end: the `windows`
platform, alone or listed with `linux`, has only been exercised with the
test suite's stand-ins for ssh and for the sandbox.

[Back to top](#sandbox)
