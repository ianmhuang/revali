# Workflow

## In short

1. You and the author session agree on the acceptance criteria, in
   `change.md`.
2. The author writes the code and its tests, and commits.
3. You ask for the review. revali pushes, opens a draft PR and starts a
   Reviewer in a session of its own, which judges the change and writes
   acceptance tests.
4. revali runs the existing suite and the new tests in a sandbox.
5. Something to fix: the author fixes it and runs again, at most two fix
   cycles, then you decide.
6. READY TO MERGE: you run `revali merge`.

New here? Start with [docs/getting-started.md](getting-started.md).

## On this page

- [What this page covers](#what-this-page-covers)
- [Why separate sessions](#why-separate-sessions)
- [Workflow](#workflow-1)
- [Several agents on one repository](#several-agents-on-one-repository)
- [Running](#running)
- [Installing revali](#installing-revali)
- [Project setup](#project-setup)

## What this page covers

How a change moves from a request to a merged PR, what the three sessions
see, and how several agent sessions share one repository. The commands
are in [docs/commands.md](commands.md), the configuration keys in
[docs/configuration.md](configuration.md).
To install revali first, see Installing revali below.

| Page | Holds |
|---|---|
| this page | why the sessions are separate, and a run from its start to its result |
| [docs/workflow/change.md](workflow/change.md) | from the request to the commit: the steps, writing acceptance criteria, preflight's reminders |
| [docs/workflow/worktrees.md](workflow/worktrees.md) | several agents on one repository, merging from a worktree, a PR merged or closed elsewhere |

## Why separate sessions

Each role runs in its own session with its own inputs, so nobody grades
their own work: the Developer never reviews the change it wrote; the
Reviewer gets change.md (the request, the acceptance criteria and the
Developer's What and Why), the diff and the documents the diff concerns, not
the Developer's session (in a re-review it also gets the Developer's response to the
previous round), and derives its tests from the criteria; the Validator is a test
run, not an opinion; the diagnosis session gets change.md, tests.md, the
Reviewer's test files, the `[validate] guard_tests` files that ran with them, the failing
step's command and output, the rerun on the base
tip and the other platforms' outcomes, and reads the repository read-only, but gets
neither the Developer's session nor the Reviewer's. None of these sessions loads the
user's own settings or instructions (Claude Code's, agy's `~/.gemini/GEMINI.md`,
or Codex's `~/.codex/AGENTS.md`) unless
`[review] user_context` says so
([docs/configuration/models.md](configuration/models.md#what-revalis-sessions-load)); the user's review
rules reach the Reviewer as the user checklist. The
models can differ by tier (`auto` puts the Reviewer one tier above the
Developer, but on Claude none above Opus, so an Opus Developer gets an Opus Reviewer;
`[engines.claude] reviewer_top` changes that) and by vendor: the engine seam lets the
Reviewer and the diagnosis run on another vendor's models (`claude`, `agy` and `codex`
exist today). Fresh context
removes the author's bias toward its own change; it does not remove blind spots the
models share, which is why `revali stats` tracks the first-try pass rate (branches that
reached `ready_to_merge` with no fix cycle). A branch counts once per PR, by its last
recorded stop: `ready_to_merge` or `merged`.

### The first-try pass rate

`revali stats --by month` (or `--by version`, the revali version) shows whether that rate
moves: one row per group, oldest first, with a branch in the group of its first history row.
Two more columns say how the first rounds ended, each as a count out of the branches whose
round 1 has a result: `first round changes requested` (the Reviewer sent the change back)
and `first round failed validation` (it approved, and the sandbox run failed). What is left
passed, or ended in NEEDS_INFO. `--since YYYY-MM-DD` keeps the branches whose first history
row is on or after that date and `--repo <owner/name>` keeps one repository; with or without
`--by`, every number then covers only what is kept. A branch whose first row has no readable
date or version is in the group `(unknown)`, printed last; `--since` leaves one without a
readable date out and says how many there were. Compare one repository with itself when
the mix of projects has changed.

[Back to top](#workflow)

## Workflow

From the request to the commit: the acceptance criteria, what preflight reminds of, what the author session
reads: [docs/workflow/change.md](workflow/change.md#the-steps).

## Several agents on one repository

One worktree for each, merging from it, and a PR that was merged or closed elsewhere:
[docs/workflow/worktrees.md](workflow/worktrees.md#several-agents-on-one-repository).

## Running

`run`, `wait`, `status`, `reset`, `merge`, `stop`, `archive` and `clean`
print one identity line first,
`repo: <working tree root>  branch: <branch>` (`preflight` prints it only
before a state file it cannot use; its own first line names the repo and
branch otherwise), so several sessions running
revali in different checkouts can tell their output apart; the messages that
name a live run carry its pid: `started revali run`, `run`'s refusal while
another run holds the branch or the tree, `wait`'s still-running line,
`status`'s `running: yes` and the pid `stop` stopped. Which revali ran is in the
run's own records: preflight's first line, `repo <root>, branch <branch>,
revali <build>` (in `logs/revali.log`, and in `logs/run.log` for a detached
run), the `started revali run` line, and the history row's `revali_build`.
The build is the version plus `git describe --tags --always --dirty` of the
checkout revali was loaded from, e.g. `0.3.0 (v0.3.0-27-g4fbdb4e)`; a
checkout at a release tag shows the tag alone, e.g. `0.4.0 (v0.4.0)`. It is the
version alone when that directory is not the root of a git checkout or git
cannot describe it (git missing, timed out or failed). On Windows the detached
run starts every subprocess (git, gh, claude, wsl, the `lint` line and the
`local` runner's steps) with `CREATE_NO_WINDOW`, so no console windows
appear while it works. `run` checks the working tree before it detaches:
when preflight would refuse it (an uncommitted change outside `.revali/`,
other than a NEEDS_INFO round's pending files) it prints the same `working
tree is not clean` message with the paths and returns 1 without starting
anything; the refusal is recorded as stage `error` with exit 1, so `wait`
and `status` report it rather than the previous run's result. After an
interrupted review round it leaves the check to the run itself, which
first cleans up what that round left. `status` then prints the stage, the last message,
the round / fix-cycle / cost counters, the PR, and, once the branch has a
review round, the cost of each round (`cost per round: r1 $4.10, r2 $2.30`, then
`; diagnosis $x` for the validation diagnoses and `; other $y` for reviewer sessions that
ended without a round, when there are any; READY TO MERGE and the `merge` summary print
the same line) and `tests: commit` or `tests: archive`: the mode its rounds run
in, fixed for the branch (`[review] tests` in
[docs/configuration/review.md](configuration/review.md#changing-the-mode)). When any of the branch's sessions ran on the API
key `[engines.claude] api_key_env` names, `status` and READY TO MERGE also print
`API key: <n> session(s), $<cost>`, and so does the `run:` line before the timing line that
ends each run's log. When any of them ran on an engine that reports tokens but no price,
`status`, READY TO MERGE, the `merge` summary and a `run:` line before the timing line
also print `tokens without a price: <n>`.

### When the author tool ends the run

Some author tools end every process a command started once the command returns ([agy on
Windows](author-tools.md#agy-on-windows) does), the detached run with them. `run` has
returned by then and cannot tell. The branch lock it reserved names a pid that is gone,
and the state file is missing or was last written before that lock was taken, so `wait`
prints `error: the run (pid <n>) ended before it recorded anything` with a `hint:` line,
removes the stale locks and returns 1, instead of `no revali run recorded for this
branch` or the earlier run's result as this run's; `status` prints the same as a
`running: no` line. With such a tool, run `revali run --foreground` (as a background
command where the tool has them) and read its output in place of `wait`'s.

### Stages

The stage in `state.json` moves like this; `wait` returns the exit code of the
stage a run ended in, `status` prints the stage, and [docs/files.md](files.md) says
what each one means:

```mermaid
stateDiagram-v2
    [*] --> preflight: revali run, preflight passes
    [*] --> needs_action: preflight refuses, exit 2
    [*] --> needs_human: fix cycles used up, exit 3
    preflight --> pr
    pr --> review
    pr --> validate: an APPROVE round not yet validated
    review --> validate: APPROVE
    validate --> ready_to_merge: PASS, exit 0
    review --> needs_action: CHANGES_REQUESTED or NEEDS_INFO, exit 2
    validate --> needs_action: FAIL, exit 2
    needs_action --> preflight: a fix or an answer, revali run
    ready_to_merge --> merged: revali merge, exit 0
    ready_to_merge --> closed: PR closed elsewhere, revali archive, exit 0
    error : error, exit 1, from any stage of a run
    stopped : stopped, exit 1, after revali stop
```

A pipeline error at any stage of a run (a red baseline, a change.md problem, the
tree moved, an unexpected exception) ends in `error`, and `revali stop` ends a run
in `stopped`. `preflight` is recorded once preflight has passed, so a run it
refuses goes from the previous run's stage straight to `needs_action`,
`needs_human` or `error`. It refuses with exit 2 when the branch needs a
rebase, `[project] format` does not name `{files}`, the lint line fails, the
diff is too large, git tracks files in the state directory, nothing changed
since a review or validation that asked for a fix, `[review] tests`
differs from the mode the branch's rounds ran in, or the author's
`selfcheck.md` is missing an AC, cannot be read or is not UTF-8 (or is missing
while `[review] selfcheck` requires it;
[docs/configuration/review.md](configuration/review.md#selfcheck)).
`run --dry-run` ends at `preflight` with exit 0. A run that dies
without recording a result keeps its last stage, and `wait` and `status` report
it as died (below). `revali archive` records `merged` or `closed` from any stage
once the branch has a PR. `revali merge` also merges from the stage a later run
stopped in before its `pr` stage (`error`, `stopped`, `needs_action`, or
`preflight` after `run --dry-run`) while HEAD is still the commit the last
validation passed on ([docs/files.md](files.md)).

### The order of a run

A run goes preflight, PR, review, validate. Preflight runs `git fetch
origin <base>` and compares the branch against `origin/<base>`; a fetch
that fails is tried once more after a short pause, since worktrees of one
repository share `refs/remotes/` and of two fetches of the same ref at the
same moment one fails after the other has moved the ref (`revali merge`
from a linked worktree retries its fetch of the base the same way, and from
the primary tree its `git pull --prune`). When both attempts fail,
preflight prints a note with git's error and compares against the local
`<base>`, which may be behind the remote. Before that, right after the
clean-tree check, preflight stops with exit 2 while git tracks any file under
the state directory (`.revali/`, or `[paths] state_dir`) in the index or in
HEAD, whether the branch committed it, the base already had it, or it is only
staged: it lists the files (twenty, then a count) and says to run `git rm -r
--cached .revali` and commit (a removal staged but not committed is refused
too, since the push would still carry the files). Nothing is fetched, pushed
or sent to GitHub before that check. When the files came from the base, that
commit removes them from the base at merge, and the next `git pull` in other
checkouts deletes the tracked files of those old state directories (untracked
files beside them stay).

### The baseline

On the first pass of a branch
(no review round yet, not a dry run, not `kind: docs`) preflight ends with
the baseline: the existing suite on the commit preflight checked, in the
sandbox. With `[validate] parallel_baseline` (the default) the baseline only
starts there and runs on while the PR stage and the round 1 reviewer run;
revali acts on the reviewer's answer (smoke run, test commit, push, PR
comment) only once the baseline has passed, and `logs/revali.log` says when
it is waiting for it. A baseline that fails stops the reviewer session, or
discards its answer when it came first, and the run ends with exit 1 and
"branch is broken before review" as it always did, with a line saying what
became of the reviewer. A run that ends for any other reason while the
baseline runs waits for it before exiting, so no sandbox session is left
behind. `parallel_baseline = false` runs the baseline inside preflight,
before anything is pushed or paid for.

### One run per working tree

A working tree runs one pipeline at a time: `run` takes `.revali/tree.lock`
next to the branch lock, and a second `run` in the same checkout, on any
branch, is refused with the running branch and pid. `wait --branch <b>`
waits for another branch's run from wherever you are; `stop` stops the run
of this working tree whatever branch is checked out. Two worktrees of one
repository (`git worktree add`) have separate state directories and locks.
While it works, a run checks before spawning the reviewer, before committing
its tests, before every push and before validation that the checked-out
branch and HEAD are still its own; when another session moved them it stops
with exit 1 (stage `error`) and commits and pushes nothing from that point.

### Fix cycles

After exit code 2 the author fixes or answers in
`.revali/<branch>/response-<n>.md` (`- F1: fixed` / `- F1: wontfix: <reason>`),
commits, and runs again; a cycle after a CHANGES_REQUESTED round or a failed
validation counts against `review.max_fixes`, and answering a NEEDS_INFO round
or fixing a preflight refusal does not.
After the round that used the last cycle (`fixes` equal to `max_fixes`) the sentence of the
exit 2 message that tells the author what to do ends with "fix cycles used up (<fixes> of
<max_fixes>): the next run on a new commit stops for a human to decide" instead of
"commit, run again" (what blocks, the other findings and a hint still follow it), and the
stage message, which `wait` and `status` print, ends with "last fix cycle: the next run
stops for a human": the next run that passes preflight on a new commit counts one more
cycle and stops with exit 3 without a review (a run that preflight refuses first still
exits 2).
The cycle is owed from the moment a CHANGES_REQUESTED round is saved (from
the exit 2 of a failed validation) until a run passes preflight on a new
commit and counts it. A run that stops before the review (preflight, the
refusal before detaching, `revali stop`, an unexpected error) or after a
CHANGES_REQUESTED verdict is saved (the push of the test commit fails, the
tree moved) neither loses nor repeats a fix cycle: the next run on the HEAD
the reviewer left (its test commit, when it made one) is still refused with
"nothing changed", naming the round and its `review-<n>.md`, and the next run
on a new commit counts the cycle once. A test commit that was not pushed goes
out with the next run that gets past preflight.
The exit 2 message lists what blocks and also the findings that did not
block, with the path of `review-<n>.md` (a detached run writes it to the end
of `logs/run.log`); the `revali wait` line carries the blocking /
non-blocking counts and that path, and the findings are read there: a `low` or `medium convention` finding left
unanswered comes back as unresolved in the next round. READY TO MERGE lists the
approving round's non-blocking findings too.

### Low findings in the last fix

From round 2 on, a round whose findings are all `low`, with none of the previous round's
findings left `unresolved`, and every one of them at a line inside, or within 3 lines of,
what the author changed since the previous round (from the reviewer's test commit of that
round, when it made one, to the head this round reviewed) gets a `hint:` line on READY TO
MERGE and on the exit 2 message of a CHANGES_REQUESTED verdict that only the reviewer's own
verdict asks for: those findings sit in the last fix. On READY TO MERGE the hint says that
answering them in `response-<n>.md` (`wontfix` or a follow-up) costs less than another
round; after CHANGES_REQUESTED, where merging needs another round anyway, it suggests
answering them there rather than changing those lines again, and says that the next round
still runs or, when that round used the last fix cycle (`review.max_fixes`), that the next
run stops for a human to decide. The stage message, which `wait` and
`status` print, carries a short form of it, followed by `; last fix cycle: the
next run stops for a human` when that round used the last fix cycle. The hint changes
nothing else: the exit code, the stage, `max_fixes` and `merge` are as without it. A
NEEDS_INFO round, a round that revali blocks for another reason (an unjustified test or
dependency change, an AC without a test, a question asked a second time), a failed
validation, a finding at line 0 or in a file the fix did not touch, and a previous tip that
is no longer an ancestor of the head give no hint; the last case, which revali.log names,
comes from a rebase in archive mode or after a round that committed no tests (in commit
mode a rebase that drops the reviewer's test commit starts the review over at round 1).

### Usage limits

A Reviewer session that stops because its model's usage limit is reached ends
the run with exit 1 (stage `error`) and one line: `reviewer model <m> hit its
usage limit: <the engine's text, with the reset time>; nothing is lost: run
`revali run` again after the reset, or `revali run --reviewer-model <model>`
for this run only; raw output saved to <path>`. What the session spent is counted, and the stop itself
uses no fix cycle. A Reviewer model that is overloaded (status 529) ends the run
the same way: `reviewer model <m> is overloaded: ...; nothing is lost: run
`revali run` again later, or ...; raw output saved to <path>`; with the default `fallback_model = "auto"` the
Reviewer has no fallback, so it never runs on another model unasked. revali does not switch to a lower tier by itself, since the
review would then run on a weaker model than the one configured without the user having
chosen it; `--reviewer-model` is that choice,
made by the user for one run ([docs/configuration/models.md](configuration/models.md#--reviewer-model)).
For agy as the Reviewer when Claude is not available, see [docs/configuration/agy.md](configuration/agy.md). A
diagnosis session that hits the limit, or whose model is overloaded, leaves the
validation result as it is, and its "diagnosis unavailable" line names the limit
or the overload and `[validate] model`.
The claude and codex engines recognise a limit and an overload; a codex session that Codex
moves to another model is stopped too, with the same advice. A Reviewer session on agy that
fails for one of them ends the run with exit 1 and the line of any failed agy session,
`reviewer session failed (exit <n>): <agy's error>; raw output saved to <path>`, without
that advice. An agy diagnosis that fails so leaves the validation result as it is, and its
"diagnosis unavailable" line carries the same general message.

With `[engines.claude] api_key_env` in the project's `.git/revali.toml` naming a variable
that holds an API key, a session that hits the subscription's usage limit does not stop the
run: it runs again on the API key, `run.log` says so (`reviewer: model <m> hit the
subscription's usage limit; running the session again on the API key from <NAME>`), and the
rest of the run starts on the key. What both attempts spent is counted; the login attempt's
raw output is kept as `<name>-subscription.raw.json` beside the other. A session on the key
that fails stops as described above, and its line adds `(the session ran on the API key from
<NAME>)`. An overloaded model, or any other failure, never switches to the key
([docs/configuration/api-key.md](configuration/api-key.md#the-api-key-switch)).

### A run that stops without a result

A run that stops without a result (the process was killed, the machine went
down, an unexpected error) is reported as such: an unexpected error is
recorded as stage `error` with exit 1 and the traceback in `logs/run.log`;
when nothing could record anything, `wait` prints `died at stage '<stage>'
without a result` and returns 1, and `status` prints `running: no; the last
run stopped at stage '<stage>' without a result (see <path to logs/run.log>)`
after its `stage:` line. A detached run ended before it recorded anything at all is
reported as `ended before it recorded anything` instead (see Running).
`revali stop` acknowledges such a run: with no live process
and no result recorded it sets stage `stopped` (exit 1) and removes the
stale lock, after which `wait` and `status` report a stopped run; a state
that already holds a result is left alone (`no run in progress`). Every
`stop` that records a run as stopped, killed or found dead, also appends a
history row (stage `stopped`, exit 1) so `stats` counts the episode; when
the state file cannot be written (a reader holding it on Windows past the
retry window) `stop` says so on one `ERROR:` line and returns 1, the process
is still killed, and the run keeps reading as dead until `stop` is run
again. The next
`run` continues where the last one stopped when it
can: if the last reviewer round was APPROVE, no validation is recorded for it,
and HEAD is still the commit that round left (the reviewer's test commit),
the run skips the reviewer and goes to validation, so the review is not paid
twice. The rule keys on that commit: amend or rebase it and the next run is a
normal new round.

[Back to top](#workflow)

## Installing revali

The steps are in [docs/getting-started.md](getting-started.md), the details under
[Installing revali](getting-started.md#installing-revali) there. What agy and Codex need is in
[docs/author-tools.md](author-tools.md).

## Project setup

`revali init` writes the files a project needs: see
[Project setup](getting-started.md#project-setup) in docs/getting-started.md.
User-level options live in `~/.revali/config.toml` (see
`templates/user-config.toml`); `REVALI_HOME` overrides the directory.

[Back to top](#workflow)
