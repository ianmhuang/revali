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
| this page | the six steps, and why the sessions are separate |
| [docs/workflow/change.md](workflow/change.md) | from the request to the commit: the steps, writing acceptance criteria, preflight's reminders |
| [docs/workflow/running.md](workflow/running.md) | starting a run, what the commands print, the stages, the order of a run, one run per working tree |
| [docs/workflow/results.md](workflow/results.md) | every result with its exit code and what to do, usage limits, a run that stops without a result |
| [docs/workflow/fix-cycles.md](workflow/fix-cycles.md) | what counts as a fix cycle, the last one, low findings in the last fix or about conventions |
| [docs/workflow/test-edits.md](workflow/test-edits.md) | which edits to an earlier Reviewer's tests need the user's approval |
| [docs/workflow/ready.md](workflow/ready.md) | what READY TO MERGE says the tests and checks did not cover |
| [docs/workflow/worktrees.md](workflow/worktrees.md) | several agents on one repository, merging from a worktree, a PR merged or closed elsewhere |

## Why separate sessions

Each role runs in its own session with its own inputs, so nobody grades their own work:

- the Developer never reviews the change it wrote
- the Reviewer gets change.md (the request, the acceptance criteria and the Developer's What and Why), the diff
  and the documents the diff concerns, not the Developer's session (in a re-review it also gets the Developer's
  response to the previous round), and derives its tests from the criteria
- the Validator is a test run, not an opinion
- the diagnosis session gets change.md, tests.md, the Reviewer's test files, the `[validate] guard_tests` files
  that ran with them, the failing step's command and output, the rerun on the base tip and the other platforms'
  outcomes; it reads the repository read-only, but gets neither the Developer's session nor the Reviewer's

None of these sessions loads the user's own settings or instructions (Claude Code's, agy's
`~/.gemini/GEMINI.md`, or Codex's `~/.codex/AGENTS.md`) unless `[review] user_context` says so
([docs/configuration/models.md](configuration/models.md#what-revalis-sessions-load)). The user's review rules
reach the Reviewer as the user checklist.

The models can differ:

- by tier: `auto` puts the Reviewer one tier above the Developer, but on Claude none above Opus, so an Opus
  Developer gets an Opus Reviewer; `[engines.claude] reviewer_top` changes that
- by vendor: the engine seam lets the Reviewer and the diagnosis run on another vendor's models (`claude`, `agy`
  and `codex` exist today)

Fresh context removes the author's bias toward its own change; it does not remove blind spots the models share,
which is why `revali stats` tracks the first-try pass rate (branches that reached `ready_to_merge` with no fix
cycle). A branch counts once per PR, by its last recorded stop: `ready_to_merge` or `merged`.

### The first-try pass rate

`revali stats --by month` (or `--by version`, the revali version) shows whether that rate moves: one row per
group, oldest first, with a branch in the group of its first history row. Two more columns say how the first
rounds ended, each as a count out of the branches whose round 1 has a result:

| Column | The first round |
|---|---|
| `first round changes requested` | the Reviewer sent the change back |
| `first round failed validation` | it approved, and the sandbox run failed |

What is left passed, or ended in NEEDS_INFO.

| Option | What it keeps |
|---|---|
| `--since YYYY-MM-DD` | the branches whose first history row is on or after that date |
| `--repo <owner/name>` | one repository |

`--by` also takes `model`, the model of the first review round, and `kind`, the `kind:` of `change.md`.

With or without `--by`, every number then covers only what is kept. A branch whose first row has no readable date
or version is in the group `(unknown)`, printed last; `--since` leaves one without a readable date out and says
how many there were. Compare one repository with itself when the mix of projects has changed.

### How good the changes are

`revali stats --quality` prints another table, for the same groups and with the same options:

| Column | What it counts |
|---|---|
| `passed in one round` | branches with one review round in all, out of those that reached `ready_to_merge`; one approved and run again for a low finding has two, and rounds before a rebase or `revali reset` count too |
| `failed validations by cause` | failed platforms by the cause the diagnosis gave, and the review rounds they came from |
| `criteria without a test` | acceptance criteria the last round listed as not testable, out of all |
| `test lines per code line` | added lines of tests, the Reviewer's among them, for each added line of code |
| `reviewer test lines per criterion` | added lines of the Reviewer's tests for each acceptance criterion |
| `escaped bugs` | merged fixes that name a pull request of the group in `escaped_from`, out of its merged changes |

- `-` means that nothing is recorded: all but the first column need rows of a revali that writes these fields.
- A file is a test by its path: in `test_dir` or a directory `test` or `tests`, or named like `test_x.py`,
  `x_test.go` or `x.spec.ts`. Markdown files and `[review] exclude` are neither code nor tests.
- Lines below the table say how the escaped bugs were found, and how many name a pull request outside it.

A fix tells where its bug came from in the front matter of `change.md`, with `kind: fix` only; each field is
optional. Preflight stops with exit 2 on another value or kind, and with exit 1 when `change.md` or the
configuration has another fault too:

| Field | Value |
|---|---|
| `escaped_from` | `#<number>`, the pull request that brought the bug in |
| `found_by` | `user`, `author`, `ci`, `review`, `audit` or `other` |
| `ac_gap` | `yes` when a criterion of that pull request was wrong or missing, else `no` |

[Back to top](#workflow)

## Workflow

From the request to the commit: the acceptance criteria, what preflight
reminds of, what the author session reads:
[docs/workflow/change.md](workflow/change.md#the-steps).

## Several agents on one repository

One worktree for each, merging from it, and a PR that was merged or
closed elsewhere:
[docs/workflow/worktrees.md](workflow/worktrees.md#several-agents-on-one-repository).

## Running

- start a run and follow it: [docs/workflow/running.md](workflow/running.md#starting-a-run)
- what it ends with, and what to do then: [docs/workflow/results.md](workflow/results.md#every-result)
- how many fixes there are: [docs/workflow/fix-cycles.md](workflow/fix-cycles.md#what-counts)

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
