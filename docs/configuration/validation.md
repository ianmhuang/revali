# Validation

How revali runs the tests: on which platforms, when it runs the existing suite, what it does after a
failure, and the lint and format lines. Each key with its default is in
[docs/configuration/keys.md](keys.md#validate), what happens inside the sandbox in
[docs/sandbox/session.md](../sandbox/session.md).

## Several platforms in one run

`[project] platforms` may list more than one. They are taken one after another, in the order of the
list:

- The preflight of `revali run` probes the runner of every listed platform in list order (`revali
  preflight` and `run --dry-run` probe none) and stops at the first that cannot start, naming it
  (`validate.<name>: ...`) when more than one platform is listed.
- The baseline stops at the first platform that fails.
- The reviewer's smoke run uses the first platform only.
- Validation runs every listed platform and FAILs when any of them does. Each failing platform has its
  own base rerun and its own diagnosis.
- A `setup` or `build` step that fails on any platform stops validation at once with exit 1 (an
  environment problem, not a verdict): no diagnosis, and the platforms after it are not run.
- Times add up, and so do costs: each diagnosis has its own `[validate] budget_usd`, so one validation
  can spend up to that budget times the number of failing platforms.
- With more than one platform listed, the sandbox labels, logs and diagnosis files carry the platform's
  name ([docs/files/branch.md](../files/branch.md#sandbox-sessions)).

The diagnosis prompt and the issue for a bug the base already had name the platform and the runner that
failed, with one platform listed too. With more than one, the prompt also lists how the others of the
same validation went: PASS, FAIL at a step, or not run and why.

### A diagnosis prompt of your own

A project's own `[validate] prompt` gets the diagnosis prompt's placeholders
(`$branch`, `$base`, `$kind`, `$platform`, `$runner`, `$other_platforms`,
`$failed_step`, `$failed_cmd`, `$failed_exit`, `$timed_out_note`,
`$change_md`, `$tests_md`, `$test_files`, `$guard_tests`, `$log_lines`, `$log_tail`,
`$base_sha`, `$base_rerun`); one written before a placeholder existed
leaves that text out.

## When the existing suite runs

### `reuse_baseline`

`[validate] reuse_baseline` (default true) lets validation skip the existing suite (`test`) when the
baseline already ran it on the same tree, which means that:

- every commit since the baseline carries the reviewer's `Revali-Round` trailer and touches only
  `test_dir`
- the baseline ran on every platform listed now (a state file that does not record the platforms,
  written before validation covered every platform, counts as the first platform only)

A fix round, an author commit or a rebase brings the full suite back; `revali reset` makes the next run
redo the baseline, after which validation may reuse it again. Set the key to false to run the suite
every time.

### `parallel_baseline`

`[validate] parallel_baseline` (default true) starts the baseline when the other preflight checks have
passed and lets it run while the PR stage and the round 1 reviewer run, instead of before them. When it
fails:

- the reviewer session is stopped (its cost is then not known) or its answer is discarded
- the run ends as a failed baseline always did (exit 1, "branch is broken before review")
- the branch may already be pushed, with its draft PR open

Set it to false for the old order: nothing is pushed and no reviewer is paid for a branch whose suite
fails.

### `guard_tests`

`[validate] guard_tests` (default `[]`) lists repository-relative test files of the project's own suite
that check the test files themselves, such as a test that fails when a test file is not registered. A
reviewer test file that breaks a guard then fails validation in the round that added it.

- Every validation, on every listed platform, adds them to `new_test`'s `{files}` after the reviewer's
  files, whether it runs `test` or reuses the baseline. A guard that is one of those files is not named
  twice.
- When no reviewer file is named, `new_test` is skipped and the guards with it.
- The validation's log line, its `tests.md` section and the PR comment name the guards added to
  `new_test` (also when an earlier step failed and `new_test` did not run), and so does the diagnosis
  prompt when the failed step is `new_test`, saying that the guards belong to the project's suite and
  that the base rerun leaves them out.
- The base rerun and the review stage's smoke run do not add them.
- The preflight of `revali run`, `revali preflight` and `run --dry-run` stop with exit 1 when an entry
  is not a path inside the repository, names no file in HEAD, or when a listed platform's `new_test`
  has no `{files}` to add them to.

## After a failure

### `rerun_on_base`

`[validate] rerun_on_base` (default true) makes a validation that fails in the reviewer's tests
(`new_test`) run the same test files once more on the base tip, so the diagnosis session can tell
whether the branch introduced the failure or inherited it (`introduced_by` in its answer); see
[docs/sandbox/session.md](../sandbox/session.md#the-rerun-on-the-base). False skips that rerun.

### `issue_on`

`[validate] issue_on` (default true) opens one GitHub issue when the diagnosis of a failed validation
marks a failure `cause: code` and `introduced_by: base`: the reviewer's test fails on the base tip for
the same reason as on the branch, so the code was wrong before the branch. False opens nothing.

| Part of the issue | What it is |
|---|---|
| author | you: it is created with `gh issue create` |
| title | `Pre-existing: <test id> fails on <base>`; with several, `Pre-existing: <test id> and <n> more fail on <base>`, `<test id>` the first in sort order |
| label | `bug` when the repository has that label (revali does not create `bug`) |
| assignee | the author's gh login when `issue_assignee = "author"` (the default); `""` leaves it unassigned |
| body | [templates/issue.md](../../templates/issue.md) in revali, or the project file `issue_template` names |

The body is a `$placeholder` template (`$pr`, `$pr_url`, `$round`, `$validation`,
`$platform`, the platform the failure was seen on, `$version`, `$branch`,
`$base`, `$base_sha`, `$tests`, `$evidence`, `$diagnosis`, `$acceptance`, `$fix`).
On a repository that is not private the output, the diagnosis text and the suggested fix are withheld,
as in PR comments.

How many there are:

- Each failing platform is diagnosed on its own, and each diagnosis opens at most one issue for its
  base-introduced failures, so a validation that fails on two platforms with different failing tests
  opens two.
- When the branch's earlier issues already name every failing test, revali links them instead of
  opening one.
- When there is an open issue in the repository with exactly the same title (opened from another branch
  or worktree), it is reused: recorded as found, not opened.

The numbers are in `state.json` (`issues`), `tests.md`, the PR comment and the `ACTION NEEDED` summary.
`revali merge` comments on every one a branch commit references with `Fixes #n` or another closing
keyword
([docs/side-effects/comments-issues.md](../side-effects/comments-issues.md#the-comment-after-the-merge)).

## Limits and retries in the sandbox

These are keys of `[validate.platform]` or of one platform's table. More on the limit is in
[docs/sandbox/session.md](../sandbox/session.md#limits-on-processes-and-file-size), on the retries in
[docs/sandbox/wsl.md](../sandbox/wsl.md#when-wsl-does-not-answer).

| Runner | Keys | What they do |
|---|---|---|
| `wsl` | `wsl_transient_errors` (default `["Wsl/Service/WSAETIMEDOUT"]`), `wsl_retry_wait_s` (30), `wsl_retries` (2; 0 turns it off) | a `wsl.exe` call whose output carries one of the errors is tried again after that many seconds, up to that many times |
| `wsl`, `ssh` | `max_procs` (4096; 0 for none) | the `ulimit -u` the sandbox sets |

The errors are matched after the NUL bytes of wsl.exe's UTF-16 messages are removed. `max_procs` is a
total for every process and thread of the user in that WSL distro or on that ssh host, other sandboxes
and the user's own programs included, not an allowance per sandbox.

## Lint and format

`[project] lint` is one shell line (`ruff check . && black --check .`, say) that your diff and the
reviewer's tests have to pass:

- The preflight of `revali run` runs it on the working tree and stops with exit 2 when it fails
  (`revali preflight` and `run --dry-run` print it and do not run it).
- After the reviewer writes its tests the same line runs again, and a failure sends the reviewer back,
  once per round whatever the reason, so a failure on the attempt after that bounce ends the run
  ([docs/side-effects/run.md](../side-effects/run.md#the-lint-line)).
- Whenever the line runs over the reviewer's tests, its new files are intent-to-add (`git add -N`), so
  `git ls-files` lists them and a line that checks only tracked files sees them; they are untracked
  again afterwards ([docs/side-effects/run.md](../side-effects/run.md#the-lint-line)).
- Empty, the default, means that nothing checks formatting or style, for your diff or for the
  reviewer's files; preflight prints a note when that is so.

### `format`

`[project] format` (default empty) is the formatter for the reviewer's tests, one shell line with
`{files}` (`black {files}`, say). The reviewer has no shell to run a formatter, so after each reviewer
attempt revali runs this line on the host, then the `lint` line: a file that only needed formatting
passes without sending the reviewer back.

- It runs over the files under `test_dir` that differ from HEAD after the attempt: those the reviewer
  wrote or changed in it, and with `[review] tests = "archive"` also the earlier rounds' files placed
  back for the round.
- `{files}` is required, so the line touches nothing else; preflight stops with exit 2 without it.
- The line's exit code is logged, not judged; lint decides. With `lint` empty the format line still
  runs and nothing checks its result; preflight's empty-lint note says so.
