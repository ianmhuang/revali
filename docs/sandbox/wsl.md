# The wsl runner

`[validate.linux] runner = "wsl"`, the default, tests in a WSL distro on a Windows host: where the copy of the
branch is, what the distro needs, and what happens when WSL does not answer. What runs in it is in
[docs/sandbox/session.md](session.md).

## Where the clone is

It clones the branch into the WSL distro's own filesystem, as `repo/` in the session's directory, which is at
`<sandbox_dir>/<repo>/<branch>-<key>/<label>/` (`sandbox_dir` defaults to `~/.revali/sandbox`; the other parts are
below). It runs the steps there, and deletes the clone, and the `<branch>-<key>` and `<repo>` directories once
empty.

- `<repo>` is the checkout's directory name.
- `<branch>` is the run's branch with `/` written as `__` and any other character outside `[A-Za-z0-9._-]` as `_`.
- `<key>` is 8 hex characters derived from the checkout's real path and the exact branch name.
- `<label>` names the session.

With the key, worktrees of one repository, repositories whose directories share a name, and branches such as
`feature/x` and `feature__x` validate side by side, while one checkout and branch keep the same directory from run
to run.

| Session | Label | With more than one platform listed |
|---|---|---|
| baseline | `baseline` | `baseline-<platform>` |
| smoke run | `smoke-r1-1` | the same |
| validation | `validate-r1` | `validate-r<round>-<platform>` |
| rerun on the base | `base-r1` | `base-r<round>-<platform>` |

So two platforms on one runner never share a directory.

### Directories of earlier versions

Earlier revali versions used `<repo>/<branch>/<label>`; a session that was killed may have left such a directory
behind. revali does not remove directories of the old layout; delete them by hand when no run is in progress.

### What goes in and out

- The clone is made from the repository's common git directory, with the commit resolved on the host first. So a
  linked worktree added on Windows (whose `.git` file names a Windows path that git inside WSL cannot read)
  validates like the primary tree.
- The script writes the step logs and the results file straight into the host's logs directory, through its `/mnt`
  path; nothing is copied back (only the ssh runner copies logs back).

## What the distro needs

The distro needs git, bash, coreutils `timeout` and whatever `setup` installs; on Ubuntu 24.04 that means
`python3-venv` and `python3-pip` for a Python project. The preflight of `revali run` checks the first three.

## When WSL does not answer

The WSL service itself sometimes fails a call for a while (`Wsl/Service/WSAETIMEDOUT`, in windows of about 30
seconds that can recur). Every `wsl.exe` call the runner makes (the preflight probe, `wslpath`, the sandbox script)
is retried when its output matches `wsl_transient_errors`.

| What | Value |
|---|---|
| the wait before a retry | `wsl_retry_wait_s` seconds |
| how many retries | up to `wsl_retries`; with `wsl_retries = 0` there is one attempt, and the same message |
| not retried | the sandbox script once it has started (its first line creates the results file) |

Each retry is one log line, and you can see it in three places:

- in run.log, as a `wsl:` stage line
- in the run's `logs/wsl-retries.log`, which each run starts empty
- in `revali wait`: while the run goes on, it adds the number of retries so far and the latest one under its
  `still running` line; once the run has ended, it names the file before the result

When the last attempt fails too, the run stops with exit 1, and the message adds "the WSL service did not answer;
`wsl --shutdown` restarts WSL, which stops every running distro, then run revali again" (other projects' distros
included); revali never runs it.
