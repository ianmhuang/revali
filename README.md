# revali

Review, validate, merge: a headless pipeline for feature branches on your own
GitHub repositories. An independent AI session reviews the branch against its
acceptance criteria and writes the acceptance tests, a sandbox runs them with
the existing suite, and the merge waits for the result. Three roles take part.

- **Developer**: the authoring session (Claude Code, agy, Codex, or you). Writes the acceptance criteria
  before the code, gets them approved and implements; the user then asks for the review (`/revali`).
- **Reviewer**: an independent headless session revali spawns. Reviews the diff against the acceptance
  criteria and writes the acceptance tests. It does not run them.
- **Validator**: a sandbox run of the existing suite plus the Reviewer's
  tests. When the Reviewer's tests fail, they run again on the base tip
  (`[validate] rerun_on_base`), and on any failure a diagnosis session reads the output and says whether the code, the
  test, or the environment is at fault, and whether the branch or the base
  introduced it; a bug the base already had gets a GitHub issue.

**Claude Code, agy and Codex.** Claude Code and agy (the Antigravity CLI, Gemini models) are supported in either role; Codex (the Codex CLI, GPT models) as the Reviewer and the diagnosis, and tried as the Developer on Windows.

| | Claude Code | agy | Codex |
|---|---|---|---|
| Developer: writes the code, starts `/revali` | yes; `revali init --author claude` | yes; `revali init --author agy`; it runs `revali run --foreground`, as agy on Windows ends the detached run ([docs/workflow.md](docs/workflow.md#installing-revali)) | tried on Windows only: three small changes reached READY TO MERGE, two headless and one interactive; `revali init --author codex`; it asks you before a command that has to leave its sandbox ([docs/workflow.md](docs/workflow.md#installing-revali)) |
| Reviewer and diagnosis (`[review]` and `[validate] engine`) | yes; `"claude"`, the default | yes, as the fallback when Claude is not available: it caught fewer known bugs ([the comparison](docs/configuration.md)); `"agy"`, logged in once (checked on Windows and Linux, not on macOS) and with `budget_tokens` set ([docs/configuration.md](docs/configuration.md)) | yes, not yet compared with a Claude Reviewer; `"codex"`, logged in once with a ChatGPT account (sessions run on Windows only so far; its sandbox also checked in WSL, not on macOS) and with `budget_tokens` set ([docs/configuration.md](docs/configuration.md)) |
| An API key when the usage limit is hit | yes, off by default; a project switches it on in its own `.git/revali.toml` (`[engines.claude] api_key_env`) | no | no; a session never gets one |

**What it does.**

| Capability | Described in |
|---|---|
| Acceptance criteria before the code: change.md's `AC-n` lines are approved first, and preflight refuses a draft | [docs/workflow.md](docs/workflow.md#workflow-1) |
| Checks before anything is pushed: a clean tree, your own repository, an up-to-date base, the diff size, secrets, the project's lint line | [docs/workflow.md](docs/workflow.md#running) |
| An independent review of the diff, the documents related to it and the earlier reviewer tests it changes, with acceptance tests written from the criteria | [docs/workflow.md](docs/workflow.md#why-separate-sessions) |
| Sandbox validation of the new tests and the existing suite through WSL, ssh or a local worktree, on each listed platform (`linux`, `windows`) | [docs/sandbox.md](docs/sandbox.md) |
| A diagnosis of each failure (code, test or environment, from the branch or the base) and a GitHub issue for a bug the base already had | [docs/configuration.md](docs/configuration.md) |
| A draft PR whose title and release label follow change.md, with each round's review as a comment (a summary when the repository is not private) | [docs/side-effects.md](docs/side-effects.md) |
| A merge only after READY TO MERGE: it waits for CI, merges by `[merge] method`, comments on the issues its validations opened or reused that a branch commit says it fixes, and archives the review files | [docs/side-effects.md](docs/side-effects.md) |
| Release notes grouped by the PRs' release labels | [docs/releasing.md](docs/releasing.md#release-notes-for-a-project-that-uses-revali) |
| Several agent sessions on one repository, one worktree each | [docs/workflow.md](docs/workflow.md#several-agents-on-one-repository) |
| Every round, validation and cost on record: `review-<n>.md`, `tests.md`, logs, a history row, `revali stats` | [docs/files.md](docs/files.md) |
| Configuration in three layers: revali's defaults, your user file, the project's `revali.toml` | [docs/configuration.md](docs/configuration.md) |
| Other engines: the Reviewer and the diagnosis can run on agy (Gemini models) or Codex (GPT models) instead of Claude, with a token budget and counted in tokens | [docs/configuration.md](docs/configuration.md) |
| An API key fallback, claude engine only and off by default, switched on per project in its `.git/revali.toml` (`[engines.claude] api_key_env`): a session that hits the subscription's usage limit runs again on the key, which bills the Console organization it belongs to | [docs/configuration.md](docs/configuration.md) |
| A benchmark of how often the reviewer finds known bugs, replaying archived rounds | [bench/README.md](bench/README.md) |
| An audit of every document against the code every third release | [docs/releasing.md](docs/releasing.md#the-documentation-audit) |

**Why separate sessions.** Each role runs in its own session with its own inputs, so nobody grades their own work: the Reviewer gets change.md (the
request, the acceptance criteria and the Developer's What and Why), the diff and the documents the diff concerns, not the Developer's session; in a
re-review it also gets the Developer's response to the previous round; the Validator is a test run, not an opinion; and the diagnosis session gets
change.md, tests.md, the Reviewer's test files, the `[validate] guard_tests` files that ran with them, the failing step's output, the base rerun and
the other platforms' outcomes, with read-only access to the repository, but neither the Developer's session nor the Reviewer's. The models can differ
by tier (`auto` puts the Reviewer one tier above the Developer) and, at the engine seam, by vendor (`claude`, `agy` and `codex` exist today). Fresh context
removes the author's bias toward its own change, not the blind spots the models share, which is why `revali stats` tracks the first-try pass rate. The
full argument is in [docs/workflow.md](docs/workflow.md).

```mermaid
sequenceDiagram
    actor U as User
    participant D as Developer
    participant R as revali
    participant B as Reviewer (claude, agy or codex)
    participant V as Validator
    participant G as GitHub

    D->>U: change.md (Request, Goal, AC-n), status: draft
    U-->>D: approves the AC
    D->>D: implements, writes own tests, commits
    U->>D: /revali
    loop until APPROVE + PASS (max 2 fix cycles)
        D->>R: revali run
        R->>R: preflight: clean tree, own repo, base, diff size, secrets, lint, baseline start
        R->>G: push, draft PR, title and release label from change.md
        R->>B: diff, change.md, related docs, changed earlier reviewer tests, checklist, previous round
        B-->>R: verdict, findings, acceptance tests
        R->>R: AC coverage, the project's format and lint lines, smoke run of the tests (feature and fix, not on NEEDS_INFO)
        R->>G: commit tests, PR comment (a summary unless the repo is private), NEEDS_INFO leaves the tests uncommitted for the next round
        alt APPROVE
            R->>V: sandbox: new tests, plus the existing suite unless the baseline still covers it
            alt PASS
                R->>G: PR marked ready
                R-->>D: READY TO MERGE, exit 0
            else FAIL
                R->>V: new tests failed: the new tests again, on the base tip
                V->>V: diagnosis session on the [validate] engine (code / test / env, introduced by branch or base)
                opt bug the base already had
                    R->>G: issue
                end
                R-->>D: exit 2
            end
        else CHANGES_REQUESTED / NEEDS_INFO
            R-->>D: exit 2
        end
        opt exit 2
            D->>D: fixes or answers (response-n.md), commits
            U->>D: /revali
        end
    end
    U->>D: merge
    D->>R: revali merge
    R->>G: release label check, wait for CI, squash merge (or another [merge] method), delete branch
    R->>G: comment on the issues revali opened or reused for the branch that a branch commit says it fixes
```

The preflight baseline (the existing suite in the sandbox) runs on every `revali run`
until the first review round is recorded, and not for `kind: docs` or `run --dry-run`.
A sandbox `setup` or `build` failure is exit 1 (environment), not a FAIL verdict.

| Role | Started by | Reads | Writes | Model |
|---|---|---|---|---|
| Developer | the user | the request, the repo | `change.md`, code, its own tests | whatever the user's session runs; recorded as `author_model` |
| Reviewer | revali, on `/revali` | diff, `change.md`, the documents related to the diff, the earlier reviewer tests the change modifies, three-layer checklist, the previous round and `response-n.md` | tests in `test_dir` (formatted by the project's `format` line, committed once they pass the project's `lint` line and a smoke run; with `[review] tests = "archive"` kept under `.revali/<branch>/tests/` instead and never committed), and its answer, which revali turns into `review-n.md`, `tests.md`, and a PR comment (a summary when the repository is not private); does not run the tests | `auto`: one tier above the Developer |
| Validator | revali, after APPROVE | a sandbox clone of the branch; when the Reviewer's tests fail, one of the base tip with them copied in | logs; revali appends the result to `tests.md`; on FAIL only, the diagnosis session answers (with `introduced_by`: branch or base) and revali writes `diagnose-n.json` (`diagnose-n-<platform>.json` for each failing platform when several are listed; n is the validation's number, `Validation <n>` in tests.md, not the review round's), and opens a GitHub issue for a bug the base already had | the runner needs none; diagnosis `auto`: one tier below the Developer |

Three user actions (approve the AC, `/revali`, `revali merge`) are the gates; everything between them is automatic. The user can give all three at once for a named item ([docs/workflow.md](docs/workflow.md#workflow-1)).
Exit codes: `0` done / ready to merge, `1` pipeline error (not a verdict), `2` the Developer must act (fix, rebase, answer a
question), `3` a human must decide, `4` (`wait` only) still running.

Status: package version 2.1.0; [CHANGELOG.md](CHANGELOG.md) lists what each release contains. Verified end to end on a
private GitHub repository with real Reviewer sessions and real WSL and ssh sandboxes ([docs/sandbox.md](docs/sandbox.md)
has the record); revali reviews its own changes on this public one.

## Requirements

- CI runs the suite on Linux, Windows and macOS hosts; no real review has run on macOS yet
- Python 3.11+ (stdlib only; where Python 3 is only `python3`, type `python3` for `python` in the commands below), git, GitHub CLI (`gh auth login` done)
- For the reviewer / diagnoser sessions, the CLI for the engine the project configures, on PATH: Claude Code (`claude`, the default), the Antigravity CLI (`agy`) or the Codex CLI (`codex`); the last two are logged in once, and a role on them needs `budget_tokens`
- A place to run the sandbox, one of three runners (`[validate.<platform>] runner`); a
  project validates on `linux`, `windows` or both (`[project] platforms`):

| Runner | Where the sandbox runs | Isolation | Platforms | Verified end to end |
|---|---|---|---|---|
| `runner = "wsl"` (default) | a clone inside a WSL distro (Ubuntu) on a Windows host | its own Linux system | `linux` | yes, 2026-08-30 and 2026-09-04 |
| `runner = "ssh"` | a clone on a machine reached by key-based ssh, with git, bash and coreutils installed (a Mac: Homebrew's coreutils, its `gnubin` on the PATH of the non-interactive ssh shell; not verified end to end) | another machine | `linux`; `windows` when bash is its ssh shell | `linux` yes, 2026-08-30; `windows` not yet |
| `runner = "local"` | a git worktree on the host itself: a host that is its own sandbox, or a first look before setting one up | no isolation | `linux`; `windows` on a Windows host | no record |

## Usage

```
python <revali dir>/revali.py init [--author <tool>]   # once per project: write the missing revali.toml, CONVENTIONS.md, .github/release.yml, add the AGENTS.md block and each author tool's entry block (--author agy: GEMINI.md; codex needs none; the CLAUDE.md block for claude, which is the default when not run in a terminal; without --author init asks in a terminal), ignore the state directory in .gitignore
python <revali dir>/revali.py preflight [--base <b>]   # checks only (no lint, no sandbox probe, no baseline); fetches the base, commits and pushes nothing
python <revali dir>/revali.py run [--base <b>] [--reviewer-model <m>]   # detached (<m>: this run's reviewer); then:
python <revali dir>/revali.py wait --timeout 9m        # repeat until it returns other than 4; --branch <b> for another branch's run
python <revali dir>/revali.py merge                    # after READY TO MERGE (docs/files.md, stages); waits for CI
python <revali dir>/revali.py run --dry-run | --foreground   # what a run would do, sending nothing | run in this process
python <revali dir>/revali.py status [--branch <b>]    # stage, last message, rounds, fix cycles, cost (per round, on the API key), PR
python <revali dir>/revali.py stop                     # kill this working tree's run, or record a run that died as stopped
python <revali dir>/revali.py reset                    # drop the branch's state.json, keep its review files; removes the reviewer's uncommitted test files a NEEDS_INFO or interrupted round left
python <revali dir>/revali.py clean <branch>           # delete a branch's state directory
python <revali dir>/revali.py archive [--branch <b>]   # record a PR merged or closed without revali merge, delete the merged local branch, archive its files
python <revali dir>/revali.py release <v> [--notes <line>] [--dry-run]   # on the pushed tip of the base branch (or of [project] release_branch), no check run failed or running (none: released with a note): tag v<v>, push it, publish the GitHub Release
python <revali dir>/revali.py stats [--by month|version] [--since YYYY-MM-DD] [--repo <owner/name>]   # the run history per repository: first-try pass rate, rounds, cost; --by: per month or version instead, with how the first rounds ended
python <revali dir>/revali.py version                  # the version; --version prints the same line
python <revali dir>/revali.py --verbose <command>      # echo every command revali runs (to the terminal; for a detached run, to logs/run.log)
```

What a run does, in order: preflight (ending with the existing suite in the sandbox
as a baseline, by default running on alongside the next two steps), push + draft PR (its title and release label from change.md),
reviewer round (a headless session on the configured engine with the diff, change.md, the checklist, the documents related to the diff and the earlier reviewer tests it changes; writes tests into `test_dir`; the script
checks AC coverage, runs the project's `format` and `lint` lines over them, smoke-runs them, commits or archives them; a NEEDS_INFO round neither smoke-runs nor commits them), validation
(the new tests in the sandbox, plus the existing suite unless nothing but
the reviewer's test commits changed since the baseline ran it; failing new tests rerun on the base tip;
any failure gets a diagnosis (code, test or environment; the branch or the base), a base bug an issue), then
READY TO MERGE. Each stage's and each sandbox session's seconds go to the log and the history row. Every result lands in
`.revali/<branch>/` (`review-<n>.md`, `tests.md`, `diagnose-<n>.json` on a FAIL, or `diagnose-<n>-<platform>.json` per
failing platform when several are listed, `<n>` there being the validation's number, not the round's; `logs/`) and as PR comments (summaries when the repository is not private).

## Documentation

- [docs/workflow.md](docs/workflow.md): installing revali at a release tag, why the sessions are separate, the acceptance criteria before the code and
  how an AC line is written, project setup, what `run` prints and checks, the stages of a run, what
  happens after exit 2 or a dead run, several agents on one repository
- [docs/configuration.md](docs/configuration.md): the three layers, models, `REVALI_DISABLE`, platforms, related documents, `format` and `lint`, issues, the archive, release labels
- [docs/files.md](docs/files.md): every file revali reads or writes and the key that moves it
- [docs/sandbox.md](docs/sandbox.md): the `wsl`, `ssh` and `local` runners, several platforms, retries and limits, the verification record
- [docs/side-effects.md](docs/side-effects.md): every git and GitHub action revali takes, read before the first run
- [docs/releasing.md](docs/releasing.md): the release steps and `revali release`, the documentation audit, release notes for a project that uses revali
- [bench/README.md](bench/README.md): the reviewer benchmark, and building a case from an archived round
- [skill/SKILL.md](skill/SKILL.md): the skill behind `/revali`, the Developer's side of the
  workflow; [templates/AGENTS-snippet.md](templates/AGENTS-snippet.md) goes into a project's
  `AGENTS.md` so an authoring session follows it unasked, and an entry block such as
  [templates/CLAUDE-snippet.md](templates/CLAUDE-snippet.md) makes its tool read it

## Development

```
python tests/run_parallel.py                        # the suite, one worker per CPU (-j N, or RUN_PARALLEL_JOBS=N); --shard K/N runs one of N parts; --durations-out tests/durations.json refreshes the class times that balance them
python tests/run_parallel.py tests.test_pipeline    # a module, a class or a test, as for unittest
python -m unittest discover -s tests -t .           # the same tests, serially
python tests/fixtures/make_sample_repo.py "<dir>"   # throwaway sample project
python tools/backfill_archive.py owner/name         # rebuild the archive of PRs merged before archive_dir existed
python tools/review_bench.py --dry-run              # the reviewer benchmark over bench/cases/; without --dry-run it spends and needs --budget-usd (or --budget-tokens, bench/README.md)
python tools/bench_case.py --list <repo archive>    # the rounds a benchmark case can be built from (bench/README.md)
python tools/doc_audit.py --dry-run                 # the documentation audit; without --dry-run it spends and needs --budget-usd (docs/releasing.md)
```

Tests use a fake `gh` (via `REVALI_GH_CMD`) and real `git`, each test in its own copy of a fixture
repository (built once per process), which is why the parallel runner exists.

## License

MIT, see [LICENSE](LICENSE).
