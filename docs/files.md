# Files

## In short

| To find | Look at |
|---|---|
| what was asked for and agreed | `change.md` |
| what the Reviewer found | `review-<n>.md`, and the PR |
| the test results and the diagnosis of a failure | `tests.md` |
| where a run stands | `revali status`, which reads `state.json` |
| why a run stopped | `logs/run.log` |
| the review of a PR already merged | `~/.revali/archive/<owner>__<repo>/<pr>-<branch>/` |
| rounds, cost and pass rate over time | `revali stats`, which reads `~/.revali/history.jsonl` |

The first five are in `.revali/<branch>/` of the project, where `feature/x`
becomes `feature__x`. revali writes them; `change.md` and `response-<n>.md`
are the author's.

## On this page

- [The files of a branch](#the-files-of-a-branch)
- [Issues, the archive and locks](#issues-the-archive-and-locks)
- [Setup files](#setup-files)
- [Logs and tests](#logs-and-tests)
- [Checklists, prompts and documents](#checklists-prompts-and-documents)
- [Sandbox, history and badges](#sandbox-history-and-badges)
- [Stages](#stages)
- [Editing state.json by hand](#editing-statejson-by-hand)

## The files of a branch

Every file revali reads or writes, who writes it, who reads it, and the key
that moves it.

| Document | Written by | Read by | Default location | Config key |
|---|---|---|---|---|
| `change.md` (request, goal, AC-n) | Developer | Reviewer, diagnosis session | `.revali/<branch>/` | `[paths] state_dir` |
| `response-n.md` | Developer | Reviewer, next round | same | same |
| `selfcheck.md` (the Developer's check of each AC before the first round: one line per AC of `change.md`, `- AC-n: <code location>; <test name>` or `- AC-n: not met: <reason>`; the id starts the line, after optional blanks and a `-` or `*` bullet, followed by `:`) | Developer | preflight before round 1, which stops with exit 2 when an AC has no line and notes the ones not met; not the Reviewer: it is not in the prompt, and before every Reviewer session revali moves it out of the repository to `~/.revali/held/<key>/`, `<key>` made from the branch directory's path, so each checkout has its own, where no tool reading the working tree finds it (a session that reads files outside the repository still could; a `REVALI_HOME` inside the repository stops the run with exit 1 instead; a file found before a later round is kept there as `selfcheck-r<n>.md`; preflight reads the moved copy when the branch directory has none, and names it in its messages), then puts it back into `.revali/<branch>/` before `merge` or `archive` archives or deletes that directory (as `selfcheck-checked.md` when a `selfcheck.md` is there again); `clean` deletes it | `.revali/<branch>/` | `[review] selfcheck`, `selfcheck_min_lines` |
| `review-n.md` / `.json` (the `.md` opens with a header: the round, the `engine`, the model requested and why, the model that ran, the prompt version, the cost, `tokens` when the engine reported tokens without a price, the duration) | revali, from the Reviewer's answer | you, the PR; the `.json` also the next round's Reviewer prompt (prior findings) | same | same |
| `tests.md` | revali, from the Reviewer's answer; validation results appended, on FAIL with a `### Base rerun` block (the reviewer's tests on the base tip) and the diagnosis; with more than one platform listed, one `### <platform>: PASS` or `FAIL` block per platform, its own headings one level down | you, diagnosis session | same | same |
| `diagnose-n.json` (`diagnose-n-<platform>.json` for each failing platform when more than one is listed; its `meta` gains `tokens` when the engine reported tokens without a price) | revali, from the diagnosis session | you | same | same |
| `state.json` (stage, rounds, validations with their base rerun result and `platforms`, one entry per listed platform with its own name, result, failed step, cause, `introduced_by` (branch, base or unknown, from the diagnosis; empty without one), base rerun, issue, diagnoser model, fallback and cost, the validation's own fields being the first failing platform's, its cost the sum and its fallback true when any platform's was; the commit the baseline passed on (`baseline_sha`) and the platforms it covered (`baseline_platforms`); the HEAD the validation that made the branch ready passed on (`validated_sha`, which `merge` reads); the sessions that ran on the API key `[engines.claude] api_key_env` names and their cost (`api_key_sessions`, `api_key_cost_usd`); the tokens an engine reported without a price (`tokens`, for the branch and in each round and validation record, 0 for a priced session); issues opened for pre-existing bugs, or reused (`found`) when an open issue already had the title, exit) | revali | `wait`, `status`, `preflight`, `stop`, `reset`, the next `run`, `merge`, `archive` | same | same; `[paths] write_retry_s` is how long a write waits for a reader, and a read (`wait`, `status` and every other command under Read by) waits for a writer, to release the file (Windows) |

[Back to top](#files)

## Issues, the archive and locks

| Document | Written by | Read by | Default location | Config key |
|---|---|---|---|---|
| issue body for a pre-existing bug | revali, from [templates/issue.md](../templates/issue.md) | GitHub (`gh issue create`); a copy in `logs/issue-<validation>.md`, numbered by the validation that opened it (`issue-<validation>-<platform>.md` when more than one platform is listed) | [templates/issue.md](../templates/issue.md) in revali | `[validate] issue_template` |
| issue comment after the merge (the merged PR, the fixing commit, the cause and fix recorded with the issue) | `revali merge` | GitHub (`gh issue comment`); a copy in `logs/issue-<issue number>-merged.md`, archived with `.revali/<branch>/` after the merge | `.revali/<branch>/logs/` | `[paths] logs_dir` |
| the archive of a merged branch, or of one whose PR was closed: its whole `.revali/<branch>/` (state, reviews, `tests.md`, logs) | `revali merge`, `revali archive`; [tools/backfill_archive.py](../tools/backfill_archive.py) rebuilds it for PRs merged before the key existed, from the PR body and comments and `history.jsonl` (no logs, no state) | you; [tools/bench_case.py](../tools/bench_case.py), which builds a benchmark case from an archived round; no `revali` command reads it | `~/.revali/archive/<owner>__<repo>/<pr>-<branch>/` (a taken name gets a `-<YYYYMMDD-HHMMSS>` suffix) | `[paths] archive_dir`; relative = under `~/.revali/`, `""` = delete instead |
| `tree.lock` (pid, branch, since of the run, `merge` or `archive` holding the working tree) | revali | `run`, `stop`, `merge`, `archive`, `wait` (removes it when stale, after a run that ended before it recorded anything) | `.revali/` | `[paths] state_dir` |
| `lock` (pid, since of the run, `merge` or `archive` holding the branch's state; `cmd: run` when a run took it, which `wait` and `status` need to tell a run that ended before it recorded anything) | revali | `run`, `wait`, `status`, `stop`, `reset`, `clean`, `merge`, `archive` | `.revali/<branch>/` | `[paths] state_dir` |

[Back to top](#files)

## Setup files

| Document | Written by | Read by | Default location | Config key |
|---|---|---|---|---|
| `.gitignore` (the state directory appended, unless git already ignores it) | revali, committed on the branch; `revali init`, not committed | git | the repository root | follows `[paths] state_dir` |
| setup files: `revali.toml`, `CONVENTIONS.md`, `.github/release.yml`, `AGENTS.md` (the block of [templates/AGENTS-snippet.md](../templates/AGENTS-snippet.md)) and the entry file of each author tool chosen with `init --author` or, in a terminal without it, at init's question (`CLAUDE.md`, the block of [templates/CLAUDE-snippet.md](../templates/CLAUDE-snippet.md), by default; `GEMINI.md`, the block of [templates/GEMINI-snippet.md](../templates/GEMINI-snippet.md), for agy; none for codex); a block is appended whole, heading included, to an existing file that does not have the block's heading, in that file's line ending (a `CLAUDE.md` that already has an `@AGENTS.md` line is kept as it is) | `revali init`, each only when missing, from [templates/revali.toml](../templates/revali.toml), [templates/CONVENTIONS.md](../templates/CONVENTIONS.md), [templates/release.yml](../templates/release.yml); then you, who edit and commit them | revali (`revali.toml`, `CONVENTIONS.md` as the checklist), GitHub releases (`release.yml`), the authoring session (`AGENTS.md`, through its tool's entry file where it has one) | the repository root | none |
| `revali.toml` in the git directory (the API key switch of this repository, [docs/configuration/api-key.md](configuration/api-key.md#the-api-key-switch)) | you | `preflight`, `run`, `reset`, `merge`, `release`; the documentation audit and, in the revali checkout, the benchmark | `.git/revali.toml` of the main working tree, shared by its worktrees | none |

[Back to top](#files)

## Logs and tests

| Document | Written by | Read by | Default location | Config key |
|---|---|---|---|---|
| logs, prompts, raw answers (an agy session's `<name>.raw.json` is agy's stream-json, one event per line, with a resumed turn after a `--- resumed turn ---` line, and its `prompt-*.md` is the prompt revali rendered, without the tool policy the agy engine puts above it (described in [docs/configuration/agy.md](configuration/agy.md#what-a-session-may-do)); a codex session's is what `codex exec --json` printed, one event per line; a session that ran again on the API key keeps its login attempt as `<name>-subscription.raw.json` beside `<name>.raw.json`; `<label>-<step>.log` per sandbox step, `<label>-script.log` for the wsl or ssh sandbox script's own errors, `<label>.results` (the step results the wsl or ssh sandbox script writes and revali reads back), `<label>-clone.log` (the script's clone and checkout), `<label>.sh` (the wsl or ssh sandbox script) and `<label>-<step>.cmd` (the command line of each step it runs); `pr-body.md` (the PR body as last sent), `merge-body.md` (the merge commit's text, written by `revali merge`) and `comment-review-<round>.md`, `comment-validate-<validation>.md` (each PR comment as sent); `base-r<round>-*` is the rerun on the base tip; with more than one platform listed every label but the smoke run's ends in the platform: `baseline-<platform>`, `validate-r<round>-<platform>`, `base-r<round>-<platform>`, and so do `prompt-diagnose-<validation>-<platform>.md` and `diagnose-<validation>-<platform>.raw.json`) | revali | you | `.revali/<branch>/logs/` | `[paths] logs_dir` |
| `wsl-retries.log` (one line per retry of a wsl call, which may be retried up to `wsl_retries` times, the same `wsl:` stage line run.log and `revali.log` get; emptied when a `run` starts) | revali, wsl runner only | `wait` (count and latest line while the run goes on, count and path once it ended) | `.revali/<branch>/logs/` | `[paths] logs_dir` |
| acceptance tests | Reviewer | Validator; merged into `main` with `[review] tests = "commit"` (the default); with `tests = "archive"` never committed: kept under `.revali/<branch>/tests/<repository path>`, copied into `test_dir` for each round, sent into the sandbox as extra files, named to the diagnosis session by that path, and moved to `archive_dir` with the branch directory at merge | `tests/test_review_<topic>.py` | `[project] test_dir`, `test_file_pattern`; `[review] tests` |

[Back to top](#files)

## Checklists, prompts and documents

| Document | Written by | Read by | Default location | Config key |
|---|---|---|---|---|
| checklist, built-in layer | revali | Reviewer | [checklists/default.md](../checklists/default.md) in revali | `[review] checklist_builtin` |
| checklist, user layer | you | Reviewer | none | `checklist` in `~/.revali/config.toml` |
| checklist, project layer | the project (`revali init` writes the template's when the file is missing) | Developer (via `AGENTS.md` and, where the tool has one, its entry file), Reviewer | `CONVENTIONS.md` | `[review] checklist` |
| Reviewer prompt and schema | revali | Reviewer | [prompts/review.md](../prompts/review.md), [schemas/review.schema.json](../schemas/review.schema.json) in revali | `[review] prompt`, `schema` |
| documentation graph: the roots and every file reachable from them by relative Markdown links; the Markdown documents that concern the diff, and a map of all of them, go into the Reviewer prompt | the project | revali, while building the Reviewer prompt | the project root; roots by default `["README.md", "CONVENTIONS.md", "AGENTS.md", "CLAUDE.md"]` | `[review] doc_roots`, `doc_map_max` |
| diagnosis prompt and schema | revali | diagnosis session | [prompts/diagnose.md](../prompts/diagnose.md), [schemas/diagnose.schema.json](../schemas/diagnose.schema.json) in revali | `[validate] prompt`, `schema` |
| how tests are added here | the project | Reviewer | none | `[project] test_guide` |

## Sandbox, history and badges

| Document | Written by | Read by | Default location | Config key |
|---|---|---|---|---|
| sandbox clone | Validator | Validator; deleted when the sandbox session ends | the `repo/` directory in the session's own: `~/.revali/sandbox/<repo>/<branch>-<key>/<label>/` inside WSL; on the ssh host `<label>-<id>/` there, with `<label>-<id>-in/` and `<label>-<id>-logs/` beside it, `<id>` new for each session (`<key>`: [docs/sandbox/wsl.md](sandbox/wsl.md#where-the-clone-is); `<id>`: [docs/sandbox/ssh.md](sandbox/ssh.md#its-directories-on-the-host)); with `runner = "local"` not a clone but a detached git worktree at `revali-<label>-*/wt` in the system temporary directory | `[validate.<platform>] sandbox_dir` (wsl and ssh only) |
| run history | revali | `revali stats` | `~/.revali/history.jsonl` (one row per outcome: a `run` that started and then ended, stopped or failed, but not a finished `run --dry-run` or a `run` refused before it detaches; a `merge` that passed the checks at its start (the branch is ready, no run holds it), whatever happens next, a stop before `gh pr merge` (a dirty tree, HEAD moved, failed or pending CI) included, but not one refused by those checks; a `stop` that killed a live run or closed a dead one, not one that found nothing to stop; an `archive` that recorded the PR as merged or closed, even when the move of the state directory then fails (the `revali archive` that finishes the move writes another), not one that stopped before that; an `archive` row also carries `stage_before`, the stage recorded before it, and, for a PR merged elsewhere, `merged_outside: true` (not when `revali merge` had recorded the merge and stopped before its archive move; the state's own `merged_outside` tells the two apart); every row carries `at`, `revali_version`, `prompt_version` and, once written by a revali that records it, `revali_build`: the version plus `git describe` of the revali checkout that wrote it ([docs/workflow/running.md](workflow/running.md#which-run-a-line-is-about)); rows written by `run`, `merge`, `stop` and `archive` carry `tokens` when the branch's token count is above 0; rows written by `run` carry `stage_s` and `sandbox_s`, the seconds each stage and each sandbox session took, rounded to the millisecond; with `[validate] parallel_baseline` the baseline's sandbox session overlaps the `pr` and `review` stages, so `sandbox_s.baseline` is no longer inside `stage_s.preflight`, and a wait for it after the reviewer answered counts in `review`) | `history_path` or `[paths] history_file` in `~/.revali/config.toml` (user level only) |
| run history lock (empty; an OS lock on it keeps the `run`, `merge`, `archive` and `stop` of different projects and worktrees from writing their history rows at the same moment, which lost rows on Windows; the OS drops the lock with the process, so a leftover file is not a held lock; a writer waits up to `[paths] write_retry_s` as set in `~/.revali/config.toml` (a project's `revali.toml` does not apply to this per-user file) for it, then appends without it; a `run` says so in the branch's `logs/revali.log`, a `merge`, `archive` or `stop` leaves no note) | revali | revali, while appending a row | `history.jsonl.lock` next to the history file | follows the history file |
| README badge differences already named (`shown`: one line per difference) | preflight, with `[badges] check = true` | preflight, so each is named once | `~/.revali/badges/<owner>__<repo>.json` | none |
| the look of the tool badges | revali | `revali badges`, preflight | [templates/badges.toml](../templates/badges.toml) in revali | none |

[Back to top](#files)

## Stages

Branch `feature/x` maps to directory `feature__x`. `~/.revali/` itself moves
with the `REVALI_HOME` environment variable.

`stage` in `state.json`, also the `stage` line of `revali status` and the
history row, is one of:

| Stage | Meaning |
|---|---|
| `preflight` | the checks before anything is pushed, then the baseline; with `[validate] parallel_baseline` (the default) the baseline only starts here and runs on during `pr` and `review`. A finished `run --dry-run` stays here |
| `pr` | pushing the branch and opening or updating the draft PR |
| `review` | a Reviewer round, then the checks on its tests and their commit |
| `validate` | the sandbox run after an APPROVE, and the base rerun and diagnosis on a FAIL |
| `ready_to_merge` | done: APPROVE and PASS, exit 0; `revali merge` may run. It still may after a later run on the same HEAD stopped before its `pr` stage (a dirty tree, a lint failure, `revali stop`): that stop records its own stage and adds "validation <n> still stands for HEAD <sha>" to its message. A run that starts its `pr` stage, or a new commit, ends that |
| `merged` | `revali merge` merged the PR |
| `needs_action` | exit 2: the Developer must fix, answer or rebase, then run again |
| `needs_human` | exit 3: a human must decide |
| `error` | exit 1: the pipeline failed (not a verdict) |
| `stopped` | `revali stop` ended the run, or closed one that had died |
| `closed` | `revali archive` found the PR closed without merging (one merged elsewhere becomes `merged`) |

The first four are a run in progress, the other seven a result.
[docs/workflow/running.md](workflow/running.md#stages) draws how a run moves between them.

[Back to top](#files)

## Editing `state.json` by hand

`state.json` is revali's own file, but a hand edit is read as follows. A
field set to `null` takes its default, mostly an empty list, `0`, `""` or
`false`. Five fields default to something else: `stage` reads as
`preflight`; `last_exit` reads as `-1`, a run that ended without a result,
so `wait` and `status` report it as died; `version` is the current layout
version; `revali_version` and `prompt_version` are those of the running
revali. A key that is not a field is ignored. A file that is not JSON, not an
object, or has a field of the wrong type (a string where a number belongs,
`true` where a counter belongs, a list holding a `null`) stops every command
that reads it with exit 1 and one `ERROR:` line naming the file and the
field; `revali stop` still stops the run first. `revali reset` removes such a
file; when it is a JSON object, `reset` first reads the fields that are well
formed and names every field it skipped. If none of the fields the cleanup
reads (`pending_test_files`, `reviewer_running`, `tests_mode`,
`placed_test_files`, `test_files`) is among them, it runs the cleanup a
readable state gets: the pending files, or after an interrupted round every
untracked file on `test_file_pattern` (see
[docs/side-effects/test-files.md](side-effects/test-files.md#cleaning-up-after-an-unfinished-review)).
Otherwise, or when the file is not JSON or not an object, it says the
reviewer's uncommitted test files are not cleaned up. A file saved with a
UTF-8 byte order mark (some Windows editors add one) reads like one without;
the next save writes it without. Every save writes the current state layout version in
`version`, whatever version the file was read as.

[Back to top](#files)
