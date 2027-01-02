# Files outside the project

What revali keeps on your machine and not in the project. Most of it is under
`~/.revali/`, which moves with the `REVALI_HOME` environment variable.

## On this page

- [Where everything is](#where-everything-is)
- [The run history](#the-run-history)
- [The archive](#the-archive)
- [Held self-checks](#held-self-checks)
- [The sandbox clone](#the-sandbox-clone)

## Where everything is

| Document | Written by | Read by | Default location | Config key |
|---|---|---|---|---|
| your settings | you | every command that reads the configuration | `~/.revali/config.toml` | none |
| run history | revali | `revali stats` | `~/.revali/history.jsonl` | `history_path` or `[paths] history_file` in `~/.revali/config.toml` (user level only) |
| run history lock | revali | revali, while appending a row | `history.jsonl.lock` next to the history file | follows the history file |
| the archive of a merged branch, or of one whose PR was closed | `revali merge`, `revali archive`, [tools/backfill_archive.py](../../tools/backfill_archive.py) | you; no `revali` command | `~/.revali/archive/<owner>__<repo>/<pr>-<branch>/` | `[paths] archive_dir` |
| held self-checks | revali, before a Reviewer session | preflight, `merge`, `archive` | `~/.revali/held/<key>/` | none |
| README badge differences already named (`shown`: one line per difference) | preflight, with `[badges] check = true` | preflight, so each is named once | `~/.revali/badges/<owner>__<repo>.json` | none |
| the codex login of revali's own ([docs/configuration/codex.md](../configuration/codex.md#the-sessions-home-and-login)) | you, with `codex login` | codex sessions with `[review] user_context = false` | `~/.revali/codex/` | none |
| sandbox clone | Validator | Validator | see [The sandbox clone](#the-sandbox-clone) | `[validate.<platform>] sandbox_dir` (wsl and ssh only) |

## The run history

`history.jsonl` has one row per outcome.

| A row is written by | When |
|---|---|
| `run` | it started and then ended, stopped or failed; a `run --dry-run` only when it stopped or failed |
| `merge` | it passed the checks at its start (the branch is ready, no run holds it), whatever it ends with: merged, or a stop before `gh pr merge` (a dirty tree, HEAD moved, failed or pending CI) included |
| `stop` | it killed a live run, `merge` or `archive`, or closed a dead run |
| `archive` | it recorded the PR as merged or closed, even when the move of the state directory then fails; the `revali archive` that finishes the move writes another |

| No row is written by | When |
|---|---|
| `run` | it was refused before it began: no branch to run on, a run holds the branch or the working tree, `state.json` cannot be used, or the tree is dirty and the run had not detached yet |
| `run --dry-run` | it finished |
| `run` | its process was killed or interrupted; `revali stop` then closes it and writes the row |
| `merge` | it was refused by the checks at its start |
| `stop` | it found nothing to stop, or no `state.json` it could read and write |
| `archive` | it stopped before it recorded the PR |
| `merge`, `archive` | its process was killed by anything but `revali stop`, or met an error revali does not expect |
| any of them | the history file could not be written; the command goes on and says nothing |

When `~/.revali/config.toml` cannot be used, the row goes to the default file.

### The fields of a row

| Field | What it holds | When it is there |
|---|---|---|
| `at`, `revali_version`, `prompt_version` | the time, and the revali and Reviewer prompt that wrote the row | always |
| `revali_build` | the version plus `git describe` of the revali checkout that wrote it ([docs/workflow/running.md](../workflow/running.md#which-run-a-line-is-about)) | every row of a revali that records it |
| `repo`, `branch`, `base`, `pr` | the branch and its PR | always |
| `stage`, `exit` | the [stage](state.md#stages) and the exit code | always |
| `rounds`, `fixes`, `last_verdict` | the rounds, the fix cycles used, the last result | always |
| `cost_usd`, `models` | what the branch has cost so far, the models that ran | always |
| `fallback` | whether a Reviewer round ran on a fallback model; a diagnosis that did is not counted | always |
| `issues` | how many issues revali opened, without the open ones it reused | always |
| `tokens` | the branch's tokens without a price | above 0 |
| `stage_s`, `sandbox_s` | the seconds each stage and each sandbox session took, rounded to the millisecond | `run` |
| `kind` | the `kind:` of `change.md` | `run` that ended after a review round or a validation |
| `failed_causes` | the cause of each failed platform: `test`, `code`, `env`, or `unknown` without a diagnosis | `run` whose validation failed |
| `acs`, `acs_untested` | the acceptance criteria, and those the last round covers with no test | `run` that reached `ready_to_merge` |
| `code_lines`, `test_lines`, `reviewer_test_lines` | the lines the change adds; the Reviewer's are among `test_lines` | the same, when git could count them |
| `escaped_from`, `found_by`, `ac_gap` | where the bug came from ([docs/workflow.md](../workflow.md#how-good-the-changes-are)) | the same, for a fix that gives them |
| `stage_before` | the stage recorded before the archive | `archive` |
| `merged_outside` | `true` | `archive` of a PR merged elsewhere |

- An `archive` after a `revali merge` that had recorded the merge and stopped before its
  archive move has no `merged_outside`. The state's own `merged_outside` tells the two
  apart.
- With `[validate] parallel_baseline` the baseline's sandbox session overlaps the `pr`
  and `review` stages, so `sandbox_s.baseline` is no longer inside `stage_s.preflight`,
  and a wait for it after the reviewer answered counts in `review`.

### Its lock

The lock is an empty file. An OS lock on it keeps the `run`, `merge`, `archive` and
`stop` of different projects and worktrees from writing their rows at the same moment,
which lost rows on Windows.

- The OS drops the lock with the process, so a leftover file is not a held lock.
- A writer waits for it up to `[paths] write_retry_s` as set in `~/.revali/config.toml`,
  then appends without it. A project's `revali.toml` does not apply to this per-user
  file.
- A `run` that appended without it says so in the branch's `logs/revali.log`; a `merge`,
  `archive` or `stop` leaves no note.

[Back to top](#files-outside-the-project)

## The archive

A branch's whole `.revali/<branch>/` (state, reviews, `tests.md`, logs) is moved here
after `revali merge`, or by `revali archive` once the PR was merged or closed elsewhere.

- A taken name gets a `-<YYYYMMDD-HHMMSS>` suffix.
- A relative `archive_dir` is under `~/.revali/`; `""` deletes the directory instead.
- [tools/bench_case.py](../../tools/bench_case.py), which builds a benchmark case from
  an archived round, reads it.
- `backfill_archive.py` rebuilds it for PRs merged before the key existed, from the PR
  body and comments and `history.jsonl` (no logs, no state).

## Held self-checks

Before every Reviewer session revali moves the branch's `selfcheck.md` here, where no
tool reading the working tree finds it ([docs/files/branch.md](branch.md#the-self-check)
has its whole way).

- `<key>` is made from the branch directory's path, so each checkout has its own.
- The checked file stays `selfcheck.md`; one found before a later round is
  `selfcheck-r<n>.md`.
- `clean` deletes the directory.

## The sandbox clone

A session's own directory holds the clone in `repo/`, and is deleted when the session
ends.

| Runner | Where |
|---|---|
| wsl | `~/.revali/sandbox/<repo>/<branch>-<key>/<label>/` inside WSL (`<key>`: [docs/sandbox/wsl.md](../sandbox/wsl.md#where-the-clone-is)) |
| ssh | `<label>-<id>/` in the same place on the host, with `<label>-<id>-in/` and `<label>-<id>-logs/` beside it, `<id>` new for each session ([docs/sandbox/ssh.md](../sandbox/ssh.md#its-directories-on-the-host)) |
| local | not a clone but a detached git worktree at `revali-<label>-*/wt` in the system temporary directory |

[Back to top](#files-outside-the-project)
