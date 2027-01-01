# The ssh runner

`runner = "ssh"` with `host = "<destination>"` does the same as `wsl` on a Linux host reached over ssh: what the
host needs, what a session does there, and what to do when the connection is lost. What runs in it is in
[docs/sandbox/session.md](session.md).

## What the host needs

- A Linux host, or a Windows host with bash as its ssh shell
  ([docs/configuration.md](../configuration.md#platforms-and-test_dir)).
- git, bash and coreutils `timeout`, and whatever `setup` installs. It needs no
  GitHub access.
- On a Mac that means Homebrew's coreutils, with its `gnubin` on the PATH of the
  non-interactive ssh shell; this is not verified end to end.
- `host` is anything `ssh` accepts, so user, port and key belong in `~/.ssh/config`.
- `sandbox_dir` may not contain whitespace.

Every call runs with `BatchMode=yes`: nothing prompts, so key-based login must already work and the host key must be
known (run `ssh <host>` once by hand).

The preflight of `revali run` probes the host (reachable, git, bash and coreutils `timeout` present) before
anything is pushed, and `revali preflight` and `run --dry-run` probe none; the same probe runs inside the WSL
distro for `runner = "wsl"`.

## What a session does

1. On this machine, the repository travels as a git bundle of all its refs (`git bundle create --all`).
2. The bundle, the sandbox script and the step commands go up with scp.
3. The script checks out the commit to validate from the bundle, and runs the steps.
4. The per-step logs come back with scp.
5. The session's directories under `sandbox_dir` are removed.

`connect_timeout_s` bounds the connection, and `transfer_timeout_min` each scp transfer.

### Its directories on the host

Every ssh session works in directories of its own, under `<repo>/<branch>-<key>` in `sandbox_dir`:

| Directory | Holds |
|---|---|
| `<label>-<id>` | the clone, as `repo/` in it |
| `<label>-<id>-in` | the uploaded inputs |
| `<label>-<id>-logs` | the remote logs |

- `<id>` is 8 random hex characters new for each session. The other parts are as
  [on the wsl runner](wsl.md#where-the-clone-is), and the repository's directory name is reduced to
  `[A-Za-z0-9._-]`.
- A later session of the same checkout, branch and label never reads that script's results or deletes its clone,
  and its cleanup removes only its own directories.
- The names in your logs directory (`<label>.results`, `<label>-<step>.log`) do not carry the id.

The wsl runner keeps `<label>`: ending `wsl.exe` ends the script inside the distro too.

## When the connection is lost

When the ssh call that runs the script ends with exit 255 (the connection went away) and no results came back or
they stop early (a row cut off while being written included), the script may still be running on the host until
its steps time out: revali has no connection left to stop it. The message says so, names this session's three
directories, and says whether revali removed them:

| revali | Then |
|---|---|
| could not remove them | they are left on the host: delete them once the script has ended |
| removed them | a script still running can create them again: check for them once it has ended |

A session that `did not finish in time` can leave the script running in the same way, but its message does not say
so: check for the directories once the steps have timed out.

## A port that does not change

On Ubuntu 24.04 `Port` in `sshd_config` is ignored while `ssh.socket` is active, so disable the socket and enable
`ssh.service` if the port does not change. The ssh runner was verified against sshd inside WSL (`ListenAddress
127.0.0.1`, a non-default port, key-only login); the record is in
[docs/sandbox.md](../sandbox.md#verification-record).
