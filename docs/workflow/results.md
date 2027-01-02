# What a run ends with

Every result of `revali run` and `revali wait`, its exit code, and what to do then. How many fixes there are, and
what a `hint:` line means, is in [docs/workflow/fix-cycles.md](fix-cycles.md).

`wait` ends with `<stage>: <message>` and returns the exit code. The full message, which begins with READY TO
MERGE, ACTION NEEDED, NEEDS A HUMAN or ERROR, is at the end of `.revali/<branch>/logs/run.log`; with
`run --foreground` it is in the output. A run that `run` refuses before it detaches (the working tree is not clean)
is not in that log: `run` prints the message itself, and `wait` repeats it.

## Every result

| Result | Exit | The line of `wait` | What to do |
|---|---|---|---|
| ready to merge | 0 | `ready_to_merge: validation <n> passed` | the user reads the findings the full message lists and runs `revali merge` |
| the Reviewer asks for changes | 2 | `needs_action: changes requested in round <n> (...)` | the author fixes or answers each finding in `response-<n>.md`, commits, runs again: one [fix cycle](fix-cycles.md#what-counts) |
| the Reviewer has questions (NEEDS_INFO) | 2 | `needs_action: reviewer needs information (...)` | the author answers in `response-<n>.md`, adjusts change.md if a criterion was unclear, runs again; the next run needs no commit |
| the validation fails | 2 | `needs_action: validation <n> failed at ...` | the author fixes it, or corrects the test when the diagnosis says the test is wrong, and says so in `response-<n>.md`; commits, runs again: one fix cycle |
| preflight asks for a change | 2 | `needs_action:` and what it asks for | [what it can ask for](#when-preflight-asks-for-a-change) |
| the fix cycles are used up | 3 | `needs_human: <n> fix cycles used (limit <max>)...` | the user decides: allow more with `[review] max_fixes`, start the review over with `revali reset`, or take the PR on by hand |
| the [baseline](running.md#the-baseline) fails | 1 | `error: branch is broken before review: ...` | repair the suite, commit, run again |
| a usage limit, or an overloaded model | 1 | `error: reviewer model <m> hit its usage limit: ...`, or `is overloaded` | [wait, or name another model](#usage-limits) |
| something else stops it: the working tree, change.md, the configuration, a login, the Reviewer's session, the sandbox, git or GitHub, an unexpected error | 1 | `error:` and the reason | do what the message says, run again |
| `revali stop` stopped it, or closed a run that had died | 1 | `stopped: stopped by user at stage '<stage>'`, or `stopped: found dead at stage '<stage>' ...` | run again |
| a dry run (`run --dry-run`) | 0 | `preflight: dry run: would push ...` | nothing was pushed |

### Without a result

What `run` and `wait` can also print:

| What is printed | By | Exit | What to do |
|---|---|---|---|
| `started revali run (pid <n>); ...` | `run` | 0 | `revali wait`: the run is only started |
| `ERROR: a revali run is already in progress ...`, or with `--foreground` `ERROR: another revali run holds the lock ...` | `run` | 1 | wait for that run or stop it |
| `ERROR: --reviewer-model needs a model name ...` | `run` | 1 | name a model |
| `still running (pid <n>), stage <stage>; call ... again` | `wait` | 4 | call it again: its `--timeout` ran out |
| `merged: ...` or `closed: ...` | `wait` | 0 | the PR is merged or closed, but its review files could not be moved: `revali archive` finishes that |
| `error: the run (pid <n>) died at stage '<stage>' without a result` | `wait` | 1 | [run again](#a-run-that-stops-without-a-result) |
| `error: the run (pid <n>) ended before it recorded anything` | `wait` | 1 | use `--foreground` ([docs/workflow/running.md](running.md#when-the-author-tool-ends-the-run)) |
| `no revali run recorded for this branch` | `wait` | 1 | no run was started here: start one. After `revali merge` or `revali archive`: nothing, the review files are no longer here |
| `interrupted` | both | 1 | you pressed Ctrl-C. In `wait`: the run goes on, call `wait` again. In `run --foreground`: the run has ended [without a result](#a-run-that-stops-without-a-result) |
| `usage: ...`, then `revali: error: ...` or `revali <command>: error: ...` | both | 2 | the command line is wrong; no run was started |
| ``ERROR: ...; fix the file or run `revali reset` to clear it`` | both | 1 | do one of the two |
| `ERROR:` that it is not in a git repository, or that HEAD is detached | both | 1 | go to a checkout of the branch; `wait` also takes `--branch <b>` |
| `ERROR:` and a problem in revali's own [defaults.toml](../../defaults.toml) | both | 1 | restore that file |

## When preflight asks for a change

It stops with exit 2, before anything is pushed, and uses no fix cycle.

| It refuses with exit 2 when | Then |
|---|---|
| the branch needs a rebase | rebase onto the base; when the Reviewer has committed tests, the review starts over from round 1 |
| `[project] format` does not name `{files}` | write the line with `{files}`, e.g. `black {files}` |
| the lint line fails | fix what its output shows |
| the diff is too large | split the change ([docs/configuration/review.md](../configuration/review.md)) |
| git tracks files in the state directory | [docs/workflow/running.md](running.md#when-git-tracks-the-state-directory) |
| nothing changed since a review or validation that asked for a fix | fix, commit |
| `[review] tests` differs from the mode the branch's rounds ran in | set it back, or start a new branch for the other mode |
| the author's `selfcheck.md` is missing an AC, cannot be read or is not UTF-8 (or is missing while `[review] selfcheck` requires it) | [docs/configuration/review.md](../configuration/review.md#selfcheck) |
| `escaped_from`, `found_by` or `ac_gap` is wrong | [correct it](../workflow.md#how-good-the-changes-are) |

## Usage limits

A Reviewer session that stops because its model's usage limit is reached, or because the model is overloaded
(status 529), ends the run with exit 1 (stage `error`) and one line:

- at a limit: ``reviewer model <m> hit its usage limit: <the engine's text, with the reset time>; nothing is lost:
  run `revali run` again after the reset, or `revali run --reviewer-model <model>` for this run only; raw output
  saved to <path>``
- overloaded: ``reviewer model <m> is overloaded: ...; nothing is lost: run `revali run` again later, or ...; raw
  output saved to <path>``

What the session spent is counted, and the stop itself uses no fix cycle.

revali does not switch to a weaker model by itself: `--reviewer-model` is that choice, made by the user for one run
([docs/configuration/models.md](../configuration/models.md#--reviewer-model)). With the default
`fallback_model = "auto"` the Reviewer has no fallback, so it never runs on another model unasked.

### Other engines, and the diagnosis

- The claude and codex engines recognise a limit and an overload. A codex session that Codex
  moves to another model is stopped too, with the same advice.
- agy: a Reviewer session that fails for one of them ends the run with exit 1 and the line of any failed agy
  session, without that advice: `reviewer session failed (exit <n>): <agy's error>; raw output saved to <path>`.
- The diagnosis: a session that hits the limit, or whose model is overloaded, leaves the validation result as it
  is, and its "diagnosis unavailable" line names the limit or the overload and `[validate] model`. On agy that
  line carries the general message.

For agy as the Reviewer when Claude is not available, see
[docs/configuration/agy.md](../configuration/agy.md).

### With an API key

With `[engines.claude] api_key_env` in the project's `.git/revali.toml` naming a variable that holds an API key, a
session that hits the subscription's usage limit does not stop the run:

- It runs again on the API key, and the rest of the run starts on the key. `run.log` says so: `reviewer: model <m>
  hit the subscription's usage limit; running the session again on the API key from <NAME>`.
- What both attempts spent is counted; the login attempt's raw output is kept as `<name>-subscription.raw.json`
  beside the other.
- A session on the key that fails stops as described above, and its line adds `(the session ran on the API key
  from <NAME>)`.
- An overloaded model, or any other failure, never switches to the key
  ([docs/configuration/api-key.md](../configuration/api-key.md#the-api-key-switch)).

## A run that stops without a result

A run that stops without a result: the process was killed, the machine went down, or an unexpected error.

| What happened | What shows it |
|---|---|
| an unexpected error | it is recorded as stage `error` with exit 1, with the traceback in `logs/run.log` |
| nothing could record anything | `wait` prints `died at stage '<stage>' without a result` and returns 1; `status` prints `running: no; the last run stopped at stage '<stage>' without a result (see <path to logs/run.log>)` after its `stage:` line |
| a detached run ended before it recorded anything at all | `ended before it recorded anything` instead ([docs/workflow/running.md](running.md#when-the-author-tool-ends-the-run)) |

### Closing it with `revali stop`

`revali stop` acknowledges such a run: with no live process and no result recorded it sets stage `stopped` (exit
1) and removes the stale lock, after which `wait` and `status` report a stopped run. A state that already holds a
result is left alone (`no run in progress`).

- Every `stop` that records a run as stopped, killed or found dead, also appends a history row (stage `stopped`,
  exit 1) so `stats` counts the episode.
- When the state file cannot be written (a reader holding it on Windows past the retry window) `stop` says so on
  one `ERROR:` line and returns 1. The process is still killed, and the run keeps reading as dead until `stop`
  is run again.

### The next run

The next `run` continues where the last one stopped when it can. It skips the reviewer and goes to validation, so
the review is not paid twice, when all of this holds:

- the last reviewer round was APPROVE
- no validation is recorded for it
- HEAD is still the commit that round left (the reviewer's test commit)

The rule keys on that commit: amend or rebase it and the next run is a normal new round.
