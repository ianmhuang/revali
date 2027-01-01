# The files of one branch

Everything revali keeps about a branch is in `.revali/<branch>/`, where `feature/x`
becomes `feature__x`. `[paths] state_dir` moves `.revali/`. What `state.json` holds is
in [docs/files/state.md](state.md).

## On this page

- [Written in a review](#written-in-a-review)
- [The self-check](#the-self-check)
- [Issue texts](#issue-texts)
- [Logs](#logs)
- [Acceptance tests](#acceptance-tests)
- [Locks](#locks)

## Written in a review

| Document | Written by | Read by | Default location | Config key |
|---|---|---|---|---|
| `change.md` (request, goal, AC-n) | Developer | Reviewer, diagnosis session | `.revali/<branch>/` | `[paths] state_dir` |
| `response-n.md` | Developer | Reviewer, next round | same | same |
| `selfcheck.md` ([below](#the-self-check)) | Developer | preflight before round 1; not the Reviewer | same | `[review] selfcheck`, `selfcheck_min_lines` |
| `review-n.md` / `.json` | revali, from the Reviewer's answer | you, the PR; the `.json` also the next round's Reviewer prompt (prior findings) | same | `[paths] state_dir` |
| `tests.md` | revali, from the Reviewer's answer; validation results appended | you, diagnosis session | same | same |
| `diagnose-n.json` | revali, from the diagnosis session | you | same | same |
| `state.json` ([its fields](state.md#what-it-records)) | revali | `wait`, `status`, `preflight`, `stop`, `reset`, the next `run`, `merge`, `archive` | same | same; `[paths] write_retry_s` is how long a write waits for a reader, and a read (`wait`, `status` and every other command under Read by) waits for a writer, to release the file (Windows) |

What they hold beyond their name:

- `review-n.md` opens with a header: the round, the `engine`, the model requested and
  why, the model that ran, the prompt version, the cost, `tokens` when the engine
  reported tokens without a price, and the duration.
- `tests.md` gets, on a FAIL, a `### Base rerun` block (the reviewer's tests on the base
  tip) and the diagnosis.
- `diagnose-n.json` has `tokens` in its `meta` when the engine reported tokens without a
  price.

With more than one platform listed:

- `tests.md` has one `### <platform>: PASS` or `FAIL` block per platform, its own
  headings one level down.
- Each failing platform has a `diagnose-n-<platform>.json` of its own.
- Labels and other names in `logs/` end in the platform ([below](#sandbox-sessions)).

[Back to top](#the-files-of-one-branch)

## The self-check

`selfcheck.md` is the Developer's check of each AC before the first round. It has one
line per AC of `change.md`:

```
- AC-n: <code location>; <test name>
- AC-n: not met: <reason>
```

The id starts the line, after optional blanks and a `-` or `*` bullet, followed by `:`.
When preflight asks for the file and what it refuses:
[docs/configuration/review.md](../configuration/review.md#selfcheck).

The Reviewer does not get it, neither in the prompt nor in the working tree:

| When | Where the file is |
|---|---|
| until the first Reviewer session | `.revali/<branch>/` |
| before every Reviewer session | moved out of the repository to `~/.revali/held/<key>/` ([docs/files/user.md](user.md#held-self-checks)) |
| a file found before a later round | kept there as `selfcheck-r<n>.md` |
| `merge`, `archive` | put back into `.revali/<branch>/` before that directory is archived or deleted, as `selfcheck-checked.md` when a `selfcheck.md` is there again |
| `clean` | deleted |

- Preflight reads the moved copy when the branch directory has none, and names it in its
  messages.
- A session that reads files outside the repository still could find it.
- A `REVALI_HOME` inside the repository stops the run with exit 1 instead.

## Issue texts

revali opens an issue for a bug the base already had
([docs/side-effects/comments-issues.md](../side-effects/comments-issues.md#issues-for-bugs-the-base-already-had)),
and comments on it once the fix is merged. Of both it keeps the text it sent.

| Document | Written by | Read by | Default location | Config key |
|---|---|---|---|---|
| issue body for a pre-existing bug | revali, from [templates/issue.md](../../templates/issue.md) | GitHub (`gh issue create`) | a copy in `logs/issue-<validation>.md`, numbered by the validation that opened it | `[validate] issue_template` |
| issue comment after the merge (the merged PR, the fixing commit, the cause and fix recorded with the issue) | `revali merge` | GitHub (`gh issue comment`) | a copy in `logs/issue-<issue number>-merged.md` | `[paths] logs_dir` |

With more than one platform listed the first is `issue-<validation>-<platform>.md`. Both
are archived with `.revali/<branch>/` after the merge.

## Logs

They are in `.revali/<branch>/logs/` (`[paths] logs_dir`). revali writes them for you,
and reads back only what a sandbox leaves and `wsl-retries.log`.

| Name | What it holds | When it is there |
|---|---|---|
| `revali.log` | the progress lines and details of the branch's commands, appended | from the first `preflight` or `run`; `merge`, `archive` and the cleanup of `reset` add to it |
| `run.log` | what a detached run printed, appended | after a `revali run` without `--foreground` or `--dry-run` |
| `wsl-retries.log` | one line per retry of a wsl call, the same `wsl:` line `run.log` and `revali.log` get | wsl runner only, after the first retry; emptied when a `run` starts |
| `pr-body.md` | the PR body as last sent | once a run has opened or updated the PR |
| `comment-review-<round>.md`, `comment-validate-<validation>.md` | each PR comment as sent | after that round or validation |
| `merge-body.md` | the merge commit's text | once `revali merge` has made it; not with `[merge] method = "rebase"`, nor when the branch's commits could not be read |
| `ci-no-machine.jsonl` | one line per CI job and attempt that got no machine: the check, the workflow run, the job, when it was created and when it ended | once `revali merge` has met one |
| `issue-...` | the texts sent to an issue | see [Issue texts](#issue-texts) |

`wait` reads `wsl-retries.log`: it shows the count and the latest line while the run
goes on, and the count and the path once it ended. A wsl call may be retried up to
`wsl_retries` times.

### Model sessions

| Name | What it holds | When it is there |
|---|---|---|
| `prompt-r<round>-<attempt>.md` | the Reviewer's prompt; an answer revali sends back gets another attempt in the same round | every Reviewer session |
| `review-r<round>-<attempt>.raw.json` | the Reviewer's raw answer | after that session |
| `prompt-diagnose-<validation>.md`, `diagnose-<validation>.raw.json` | the same two for a diagnosis session | after a failed validation |
| `<name>-subscription.raw.json` | the attempt on the login, beside `<name>.raw.json` | a session that ran again on the API key |

- On claude a session that timed out or was cancelled leaves no raw answer; on agy and
  codex it leaves what had arrived.
- An agy session's raw answer is agy's stream-json, one event per line, with a resumed
  turn after a `--- resumed turn ---` line.
- An agy session's `prompt-*.md` is the prompt revali rendered, without the tool policy
  the agy engine puts above it
  ([docs/configuration/agy.md](../configuration/agy.md#what-a-session-may-do)).
- A codex session's raw answer is what `codex exec --json` printed, one event per line.

### Sandbox sessions

Each session has a label, and its files start with it:

| `<label>` | The session |
|---|---|
| `baseline` | the existing suite before the first review |
| `smoke-r<round>-<attempt>` | the Reviewer's new tests, before they are committed |
| `validate-r<round>` | the validation after an APPROVE |
| `base-r<round>` | the rerun on the base tip |

| Name | What it holds | When it is there |
|---|---|---|
| `<label>-<step>.log` | what the step printed | every step that ran |
| `<label>-<step>.cmd` | the command line of the step | wsl and ssh |
| `<label>.sh` | the sandbox script | wsl and ssh |
| `<label>-clone.log` | the script's clone and checkout | wsl and ssh |
| `<label>.results` | the step results the sandbox script writes and revali reads back | wsl and ssh |
| `<label>-script.log` | the script's own errors, often empty | wsl and ssh |
| `<label>-extra/` | test files sent in beside the clone | wsl and ssh, only while the session runs |
| `<label>.bundle` | the commits sent to the host | ssh, only while the session runs |

With more than one platform listed every label but the smoke run's ends in the platform:
`baseline-<platform>`, `validate-r<round>-<platform>`, `base-r<round>-<platform>`. So do
`prompt-diagnose-<validation>-<platform>.md` and
`diagnose-<validation>-<platform>.raw.json`.

[Back to top](#the-files-of-one-branch)

## Acceptance tests

The Reviewer writes them as `tests/test_review_<topic>.py` (`[project] test_dir`,
`test_file_pattern`), and the Validator runs them. `[review] tests` says where they
stay:

| | `tests = "commit"` (the default) | `tests = "archive"` |
|---|---|---|
| In the repository | committed, and merged into `main` | never committed |
| Kept in | `test_dir` | `.revali/<branch>/tests/<repository path>` |
| For a review round | already there | copied into `test_dir` |
| In the sandbox | part of the clone in the validation; sent in as extra files for the smoke run and the base rerun | sent in as extra files |
| In a diagnosis | named to the diagnosis session by its path in `test_dir` | named to the diagnosis session by that path |
| At merge | nothing more | moved to `archive_dir` with the branch directory |

## Locks

| Document | Written by | Read by | Default location | Config key |
|---|---|---|---|---|
| `tree.lock` | revali | `run`, `stop`, `merge`, `archive`, `wait` (removes it when stale, after a run that ended before it recorded anything) | `.revali/` | `[paths] state_dir` |
| `lock` | revali | `run`, `wait`, `status`, `stop`, `reset`, `clean`, `merge`, `archive` | `.revali/<branch>/` | `[paths] state_dir` |

- `tree.lock` holds the pid, branch and since of the run, `merge` or `archive` that
  holds the working tree.
- `lock` holds the pid and since of the one that holds the branch's state.
- `lock` also holds `cmd: run` when a run took it, which `wait` and `status` need to
  tell a run that ended before it recorded anything.

[Back to top](#the-files-of-one-branch)
