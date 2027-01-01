# The state file

`.revali/<branch>/state.json` is where revali records how far a branch is. `revali
status` prints the part you usually need. Who reads and writes it is in
[docs/files/branch.md](branch.md#written-in-a-review).

## On this page

- [What it records](#what-it-records)
- [Stages](#stages)
- [Editing state.json by hand](#editing-statejson-by-hand)

## What it records

| Field | What it holds |
|---|---|
| `version` | the layout of the file; every save writes the current one, whatever version the file was read as |
| `revali_version`, `prompt_version` | the revali that last wrote the file, and the version of its Reviewer prompt; the one a round ran with is in its `review-<n>.md` |
| `repo`, `branch`, `base` | `owner/name`, the branch, the branch it merges into |
| `stage`, `message`, `last_exit` | the [stage](#stages), its message, the exit code; `-1` while a run has no result |
| `started_at`, `updated_at` | the first save and the last one |
| `head_sha`, `base_sha` | the commits the last run worked on |
| `pr_number`, `pr_url` | the PR |
| `merged_outside` | true when `revali archive` recorded a PR merged without `revali merge` |

| Field: the review | What it holds |
|---|---|
| `rounds` | one entry per round ([below](#rounds-validations-and-issues)) |
| `last_verdict` | the last verdict of a round, or the last validation's PASS or FAIL |
| `fixes`, `fix_due` | the fix cycles used; whether the last result still waits for a fix |
| `needs_info_used` | true once a round ended with questions to the author |
| `test_commits`, `test_files` | the Reviewer's commits and its test files |
| `tests_mode` | the `[review] tests` its rounds ran with |
| `pending_test_files` | drafts a round with questions left uncommitted |
| `placed_test_files` | with `tests = "archive"`, the copies in `test_dir` |
| `reviewer_running` | true while a session may have left files in `test_dir` |

| Field: validation and cost | What it holds |
|---|---|
| `validations` | one entry per validation ([below](#rounds-validations-and-issues)) |
| `baseline_sha`, `baseline_platforms` | the commit the baseline passed on and the platforms it covered |
| `validated_sha` | the HEAD the validation that made the branch ready passed on, which `merge` reads |
| `issues` | the issues opened for pre-existing bugs, or reused |
| `cost_usd` | the cost of the branch's Reviewer and diagnosis sessions |
| `tokens` | the tokens an engine reported without a price |
| `api_key_sessions`, `api_key_cost_usd` | the sessions that ran on the API key `[engines.claude] api_key_env` names, and their cost (in `cost_usd` too) |
| `models_used` | the models that ran |
| `fallback` | whether a Reviewer round ran on a fallback model; a diagnosis that did is marked in its `validations` entry |
| `force_push` | true when the next push has to replace rewritten history |
| `pending_effect` | the step under way: the commit of the tests, a push, the PR's creation, a comment, an issue or the merge |
| `no_tests` | nothing: no code sets or reads it |

### Rounds, validations and issues

- Each `rounds` entry has the commit reviewed and the base, the verdict, the model, the
  cost, the `tokens` and the Reviewer's answer.
- Each `validations` entry has the result, failed step, cause, base rerun result, issue,
  diagnoser model, fallback, cost and `tokens`, and `platforms`.
- `platforms` has one entry per listed platform with its own name, result, failed step,
  cause, `introduced_by` (branch, base or unknown, from the diagnosis; empty without
  one), base rerun, issue, diagnoser model, fallback and cost.
- The validation's own fields are the first failing platform's; its cost is the sum, and
  its fallback is true when any platform's was.
- `tokens` is 0 for a session with a price.
- An `issues` entry is marked `found` when an open issue already had the title and was
  reused.

[Back to top](#the-state-file)

## Stages

`stage` in `state.json`, also the `stage` line of `revali status` and the history row,
is one of:

| Stage | Meaning |
|---|---|
| `preflight` | the checks before anything is pushed, then the baseline. A finished `run --dry-run` stays here |
| `pr` | pushing the branch and opening or updating the draft PR |
| `review` | a Reviewer round, then the checks on its tests and their commit |
| `validate` | the sandbox run after an APPROVE, and the base rerun and diagnosis on a FAIL |
| `ready_to_merge` | done: APPROVE and PASS, exit 0; `revali merge` may run. Still so after a later run stopped before its `pr` stage, with "validation <n> still stands for HEAD <sha>" in its message |
| `merged` | `revali merge` merged the PR |
| `needs_action` | exit 2: the Developer must fix, answer or rebase, then run again |
| `needs_human` | exit 3: a human must decide |
| `error` | exit 1: the pipeline failed (not a verdict) |
| `stopped` | `revali stop` ended the run, or closed one that had died |
| `closed` | `revali archive` found the PR closed without merging (one merged elsewhere becomes `merged`) |

The first four are a run in progress, the other seven a result.
[docs/workflow/running.md](../workflow/running.md#stages) draws how a run moves between
them.

- With `[validate] parallel_baseline` (the default) the baseline only starts in
  `preflight` and runs on during `pr` and `review`.
- A later run on the same HEAD that stops before its `pr` stage (a dirty tree, a lint
  failure, `revali stop`) records its own stage, and the branch can still be merged.
- A run that starts its `pr` stage, or a new commit, ends that.

[Back to top](#the-state-file)

## Editing `state.json` by hand

`state.json` is revali's own file, but a hand edit is read as follows:

| In the file | Every command that reads it | `revali reset` |
|---|---|---|
| a field set to `null` | takes the field's default | the same |
| a key that is not a field | ignores it | the same |
| a UTF-8 byte order mark (some Windows editors add one) | reads it like a file without; the next save writes none | the same |
| a field of the wrong type | exit 1 and one `ERROR:` line naming the file and the field | reads the fields that are well formed, names every field it skipped, removes the file |
| not JSON, or not an object | exit 1 and one `ERROR:` line naming the file | removes the file, and says the reviewer's uncommitted test files are not cleaned up |

- A wrong type is a string where a number belongs, `true` where a counter belongs, or a
  list holding a `null`.
- `revali stop` still stops the run first, then reports the file.
- Most defaults are an empty list, `0`, `""` or `false`. Five are not:

| Field set to `null` | Reads as |
|---|---|
| `stage` | `preflight` |
| `last_exit` | `-1`, a run that ended without a result, so `wait` and `status` report it as died |
| `version` | the current layout version |
| `revali_version`, `prompt_version` | those of the running revali |

### What `reset` cleans up

With a file it could read only in part, `reset` looks at the fields its cleanup needs:
`pending_test_files`, `reviewer_running`, `tests_mode`, `placed_test_files`,
`test_files`.

| These fields | What `reset` does |
|---|---|
| are all well formed | the cleanup a readable state gets: the pending files, or after an interrupted round every untracked file on `test_file_pattern` |
| have one it skipped | says the reviewer's uncommitted test files are not cleaned up |

More about that cleanup:
[docs/side-effects/test-files.md](../side-effects/test-files.md#cleaning-up-after-an-unfinished-review).

[Back to top](#the-state-file)
