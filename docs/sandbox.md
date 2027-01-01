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

- [The pages](#the-pages)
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

## The pages

| Page | What it answers |
|---|---|
| [docs/sandbox/session.md](sandbox/session.md) | Which tests run, how a session can end, its limits, what it removes |
| [docs/sandbox/wsl.md](sandbox/wsl.md) | Where the clone is in the distro, what the distro needs, when WSL does not answer |
| [docs/sandbox/ssh.md](sandbox/ssh.md) | What the host needs, what a session does there, a lost connection |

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

Where the clone is, and what goes in and out:
[docs/sandbox/wsl.md](sandbox/wsl.md#where-the-clone-is).

## Which tests run

The steps, what `{files}` names, and when the existing suite is left out:
[docs/sandbox/session.md](sandbox/session.md#which-tests-run).

## The rerun on the base

What a failure of the Reviewer's tests starts:
[docs/sandbox/session.md](sandbox/session.md#the-rerun-on-the-base).

## Times, and what the distro needs

- Times: [docs/sandbox/session.md](sandbox/session.md#times)
- What the distro needs: [docs/sandbox/wsl.md](sandbox/wsl.md#what-the-distro-needs)

## When WSL does not answer

The retries, and `wsl --shutdown`:
[docs/sandbox/wsl.md](sandbox/wsl.md#when-wsl-does-not-answer).

## A session that ends early

- Every message and what to do: [docs/sandbox/session.md](sandbox/session.md#a-session-that-ends-early)
- A lost ssh connection: [docs/sandbox/ssh.md](sandbox/ssh.md#when-the-connection-is-lost)

## Limits on processes and file size

`max_procs`, and what counts against it:
[docs/sandbox/session.md](sandbox/session.md#limits-on-processes-and-file-size).

## The local runner

`runner = "local"` uses a git worktree on the host with no isolation.

- The local runner records a step's standard output and standard error as one stream, in the order the step wrote them, as the
  wsl and ssh step logs do. So the end of a step's log, and the last 200 lines the diagnosis session reads, are
  what the step printed last.
- The order is that of the writes reaching the pipe. A program that buffers one stream (Python's standard output,
  when it is not a terminal and not flushed) shows that stream's lines when its buffer is written, as in the wsl
  and ssh logs.
- A step that times out under the local runner leaves none of its output in the log, which then has the command
  and `(exit -1, timed out)` only; the wsl and ssh logs keep what it had printed.

## The ssh runner

What the host needs, what a session does there, and a port that does not change:
[docs/sandbox/ssh.md](sandbox/ssh.md#what-the-host-needs).

## Cleaning up

What each runner removes, and a cleanup that fails:
[docs/sandbox/session.md](sandbox/session.md#cleaning-up).

## Verification record

The ssh runner was verified end to end on 2026-08-30 on the author's
machine: sshd inside the WSL Ubuntu 24.04 distro, `ListenAddress
127.0.0.1` on a non-default port, key-only login, a `Host` entry for it in
the host's `~/.ssh/config`, and `runner = "ssh"` naming that entry in a
throwaway private repository's `revali.toml`.

One run went APPROVE, PASS,
`revali merge`, with the validation steps executed on the ssh host; the
staging directories under `sandbox_dir` were gone afterwards. The WSL runner was verified the same
way on 2026-08-30, and again on 2026-09-04 with two worktrees of one
repository validating at the same time in separate `<repo>/<branch>/<label>`
directories (the layout of that time).

A Windows host over ssh has not been run end to end: the `windows`
platform, alone or listed with `linux`, has only been exercised with the
test suite's stand-ins for ssh and for the sandbox.

[Back to top](#sandbox)
