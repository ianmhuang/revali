# What happens in the sandbox

Which tests a session runs, how it can end, and what it leaves behind.
Where it runs is in [docs/sandbox.md](../sandbox.md).

## Which tests run

A session runs the project's commands in a fresh copy of the branch, each with a time limit: `setup`, `build`,
`test` (the existing suite) and `new_test` (the Reviewer's tests).

### The files `new_test` gets

A `new_test` command may contain `{files}`: it is replaced by the reviewer's test files (paths relative to the
repository root, space separated, quoted when they contain whitespace), so only the new tests run rather than
everything a pattern matches.

| Run | What `{files}` names |
|---|---|
| the smoke run, during the review | the reviewer's files under `test_dir` that differ from HEAD (plus the earlier rounds' with `tests = "archive"`) |
| validation | every reviewer file on the branch, then the guard tests |
| the rerun on the base | the reviewer's files |

- When `{files}` would name no file the step is skipped and the log says so.
- Without `{files}` the command runs as written.
- Test files of the suite that check the test files themselves, listed in `[validate] guard_tests`, are added to
  validation's `{files}` after the reviewer's files, so they run next to the new tests whether the suite runs or
  not ([docs/configuration/validation.md](../configuration/validation.md#guard_tests)).

### When the existing suite is left out

Validation leaves `test` out when the baseline already ran it on the same tree: every commit since the baseline is
a reviewer test commit touching only `test_dir`. It says so in the log, in `tests.md` and in the PR comment.

- `[validate] reuse_baseline = false` disables this.
- A fix round, an author commit or a rewritten history brings the full suite back.

## The rerun on the base

When validation fails in `new_test`, the reviewer's test files are run once more on the base tip (the commit
preflight compared the branch against), copied into a sandbox clone of that commit, with `setup` and `build` first.
The result is evidence for the diagnosis session, which answers `introduced_by` per failure:

| `introduced_by` | The test |
|---|---|
| `branch` | passes on the base, or fails there only because the change is absent |
| `base` | fails on both for the same reason |
| `unknown` | anything else |

- Its label is `base-r<round>`. With more than one platform listed, each platform that failed gets its own rerun,
  labelled `base-r<round>-<platform>`.
- It never changes the PASS / FAIL result.
- When it cannot produce a result (`setup` or `build` failing on base, a sandbox error, a timeout), `tests.md`
  records it as unavailable and the run goes on.

There is no rerun when:

- the existing suite (`test`) is what failed
- the reviewer wrote no test file, or one of them cannot be read
- `[validate] rerun_on_base = false`

## Times

The wall time of a sandbox session that returned a result appears in the log line that reports the result and,
with the per-stage times, in the run's final `run: timing` line; a validation that stopped at `setup` or `build`
has it in `run: timing` only. A session that a sandbox error ended is not timed, except a base rerun.

## A session that ends early

A wsl or ssh session counts only when its results file has a row for every step it was given, in order, up to the
last one or up to the first that failed (the script stops there). Anything else is a sandbox error, never a pass
for steps that did not finish: the run stops with exit 1 and one of the messages below. A base rerun records it
as unavailable.

| The message | Runner | What happened | Left behind | What to do |
|---|---|---|---|---|
| `the sandbox session ended before ... finished` | wsl, ssh | it was stopped from outside: `wsl --shutdown` ran (for any project), the WSL VM or the ssh connection went away, or the script was killed for memory | the wsl clone | run again |
| the same, with `nor for any step` | wsl, ssh | the same, or the script cannot write under its logs directory | the wsl clone, if it was made | read the two logs it names, run again |
| `row <n> of the sandbox results is not a complete result` | wsl, ssh | it was stopped in its last row | the wsl clone | run again |
| `the sandbox results file is damaged` | wsl, ssh | a broken row has rows after it, so nothing in it is trusted | the wsl clone, if the script was stopped | read the file it names, run again |
| `the sandbox results do not match the session's steps` | wsl, ssh | a step is unknown, repeated or out of order | the same | the same |
| `sandbox clone/checkout failed` | wsl, ssh | git could not make the copy | nothing | read the `<label>-clone.log` it names |
| `... did not finish in time` | wsl, ssh | the session took longer than all its steps may | the wsl clone; on ssh [perhaps its directories](ssh.md#when-the-connection-is-lost) | look for what hangs, run again |
| `wsl could not start the sandbox script`, `the sandbox script on <host> could not start` | wsl, ssh | the script wrote no results file | nothing | see the error it quotes |
| `wslpath failed for <path>` | wsl | WSL could not translate a path, did not answer, or is not installed | nothing | [When WSL does not answer](wsl.md#when-wsl-does-not-answer) |
| `git bundle create failed` | ssh | git could not pack the repository | nothing | see git's error |
| `ssh: could not reach host`, `ssh: could not copy the inputs to host`, `ssh: could not copy the logs back from host` | ssh | the connection or a transfer failed | the session's directories, when the connection is still down | try `ssh <host>` by hand, run again |
| `git worktree add failed` | local | git could not make the worktree | nothing | see git's error |
| `executable not found on PATH: <name>` | ssh, local | git, ssh or scp is not on the PATH | nothing | install it |
| `timed out after <n>s: <command>` | ssh, local | a git, ssh or scp call took longer than it may | nothing | run again; for a slow copy raise `transfer_timeout_min` |
| another error | all | a full disk, say | nothing | see the error, run again |

- `sandbox failed` or `sandbox failed during baseline` stands before the message. For the last three rows it can
  be `the run stopped with` or `the baseline crashed:`.
- In a base rerun only an error in revali itself ends the run.
- "Nothing" holds when the [cleanup](#cleaning-up) works.
- `revali stop` or a crash ends a session without a message and without a cleanup.

A row is written when its step finishes, so the step that the first message names may have been running, and its
log may be partly filled. A lost ssh connection adds [more](ssh.md#when-the-connection-is-lost) to the message.

### The script's own errors

They go to `<label>-script.log` in the logs directory. When a session ends early (no result for a step, or a last
row cut off) and that file is not empty, the message names it and quotes its first non-empty line (up to 200
characters). When the file also shows that no process could be started and a limit is set, it names `max_procs` as
a likely cause: the user's processes already fill the limit.

## Limits on processes and file size

| What a wsl or ssh sandbox limits | How | Value |
|---|---|---|
| the size of a file a step writes | `ulimit -f 4000000` | 4000000 blocks of 1024 bytes |
| the number of processes | `ulimit -u` | `[validate.<platform>] max_procs`, default 4096; 0 sets no limit |

The process limit is not per sandbox: Linux counts every process and thread of the user in that WSL distro or on
that ssh host against it, so other sandboxes running at the same time (other projects', other worktrees') and the
user's own programs share it. Each WSL distro counts separately.

- On 2026-11-10 the suites of four projects peaked at 36 to 116 tasks each, in the WSL distro with nothing else
  running; the old fixed limit was 512.
- A host whose hard limit is below `max_procs` keeps its own, lower limit, and the file-size cap still applies.
- Linux does not apply the process limit to root (or to a user with `CAP_SYS_RESOURCE`), so `max_procs` has no
  effect when the sandbox runs as root.
- The local runner sets neither limit.

### A step that may have met the limit

When a step fails (not by timeout) with `Resource temporarily unavailable`, `can't start new thread` or `EAGAIN` in
its output while the limit is set, the script appends a line starting `revali:` to that step's log. The line names
`max_procs` and its value as a likely cause; the step's result is unchanged. The strings are matched as text, and
socket I/O can print `EAGAIN` too.

## Cleaning up

| Runner | What it removes after a session |
|---|---|
| wsl | the clone, which the sandbox script removes itself; `<label>-extra` in the logs directory |
| ssh | the session's directories on the host; `<label>-extra` and `<label>.bundle` in the logs directory |
| local | the worktree and its temp directory |

A cleanup that fails is logged, naming what is left for you to delete, and never changes the session's result: the
report, or the error that ended the session, stands. A file held open on Windows (an antivirus scan, an editor) is
the usual cause.

The wsl runner's clone is the exception. When the script cannot remove it, or was killed first, the clone stays
under `sandbox_dir` in the distro and the log does not name it; the error, if there was one, is in
`<label>-script.log`. The next session with the same label removes it first.
