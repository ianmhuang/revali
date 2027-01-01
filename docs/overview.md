# Overview

What revali does, which tools it works with, what happens in a run, and what each role reads
and writes. Three roles take part.

- **Developer**: the authoring session (Claude Code, agy, Codex, or you). Writes the acceptance criteria
  before the code, gets them approved and implements; the user then asks for the review (`/revali`).
- **Reviewer**: an independent headless session revali spawns. Reviews the diff against the acceptance
  criteria and writes the acceptance tests. It does not run them.
- **Validator**: a sandbox run of the existing suite plus the Reviewer's
  tests. When the Reviewer's tests fail, they run again on the base tip
  (`[validate] rerun_on_base`), and on any failure a diagnosis session reads the output and says whether the code, the
  test, or the environment is at fault, and whether the branch or the base
  introduced it; a bug the base already had gets a GitHub issue.

Why the roles run in separate sessions is in [docs/workflow.md](workflow.md#why-separate-sessions).

## Claude Code, agy and Codex

Claude Code and agy (the Antigravity CLI, Gemini models) are supported in either role; Codex (the Codex CLI, GPT models) as the Reviewer and the diagnosis, and tried as the Developer on Windows.

| | Claude Code | agy | Codex |
|---|---|---|---|
| Developer: writes the code, starts `/revali` | yes; `revali init --author claude` | yes; `revali init --author agy`; it runs `revali run --foreground`, as agy on Windows ends the detached run ([docs/author-tools.md](author-tools.md#agy-on-windows)) | tried on Windows only: three small changes reached READY TO MERGE, two headless and one interactive; `revali init --author codex`; it asks you before a command that has to leave its sandbox ([docs/author-tools.md](author-tools.md#codex-as-the-author)) |
| Reviewer and diagnosis (`[review]` and `[validate] engine`) | yes; `"claude"`, the default | yes, as the fallback when Claude is not available: in revali's own comparison `gemini-4-neon` at `xhigh` caught 45 of 54 known bugs, the default 46 ([docs/model-comparison.md](model-comparison.md)); `"agy"`, logged in once (checked on Windows and Linux, not on macOS) and with `budget_tokens` set ([docs/configuration/agy.md](configuration/agy.md)) | yes; in revali's own comparison it caught as many known bugs as Claude and overrated more findings ([docs/model-comparison.md](model-comparison.md)); `"codex"`, logged in once with a ChatGPT account (sessions run on Windows only so far; its sandbox also checked in WSL, not on macOS) and with `budget_tokens` set ([docs/configuration/codex.md](configuration/codex.md)) |
| An API key when the usage limit is hit | yes, off by default; a project switches it on in its own `.git/revali.toml` (`[engines.claude] api_key_env`) | no | no; a session never gets one |

## What it does

| Capability | Described in |
|---|---|
| Acceptance criteria before the code: change.md's `AC-n` lines are approved first, and preflight refuses a draft | [docs/workflow/change.md](workflow/change.md#the-steps) |
| Checks before anything is pushed: a clean tree, your own repository, an up-to-date base, the diff size, secrets, the project's lint line | [docs/workflow/running.md](workflow/running.md#the-order-of-a-run) |
| An independent review of the diff, the documents related to it and the earlier reviewer tests it changes, with acceptance tests written from the criteria | [docs/workflow.md](workflow.md#why-separate-sessions) |
| Sandbox validation of the new tests and the existing suite through WSL, ssh or a local worktree, on each listed platform (`linux`, `windows`) | [docs/sandbox.md](sandbox.md) |
| A diagnosis of each failure (code, test or environment, from the branch or the base) and a GitHub issue for a bug the base already had | [docs/configuration/validation.md](configuration/validation.md#issue_on) |
| A draft PR whose title and release label follow change.md, with each round's review as a comment (a summary when the repository is not private) | [docs/side-effects/run.md](side-effects/run.md#title-labels-and-format), [docs/side-effects/comments-issues.md](side-effects/comments-issues.md) |
| A merge only after READY TO MERGE: it waits for CI, merges by `[merge] method`, comments on the issues its validations opened or reused that a branch commit says it fixes, and archives the review files | [docs/side-effects/merge.md](side-effects/merge.md) |
| Release notes grouped by the PRs' release labels | [docs/releasing.md](releasing.md#release-notes-for-a-project-that-uses-revali) |
| Several agent sessions on one repository, one worktree each | [docs/workflow/worktrees.md](workflow/worktrees.md#several-agents-on-one-repository) |
| Every round, validation and cost on record: `review-<n>.md`, `tests.md`, logs, a history row, `revali stats` | [docs/files.md](files.md) |
| Configuration in three layers: revali's defaults, your user file, the project's `revali.toml` | [docs/configuration.md](configuration.md) |
| Other engines: the Reviewer and the diagnosis can run on agy (Gemini models) or Codex (GPT models) instead of Claude, with a token budget and counted in tokens | [docs/configuration/agy.md](configuration/agy.md), [docs/configuration/codex.md](configuration/codex.md) |
| An API key fallback, claude engine only and off by default, switched on per project in its `.git/revali.toml` (`[engines.claude] api_key_env`): a session that hits the subscription's usage limit runs again on the key, which bills the Console organization it belongs to | [docs/configuration/api-key.md](configuration/api-key.md#the-api-key-switch) |
| A benchmark of how often the reviewer finds known bugs, replaying archived rounds | [bench/README.md](../bench/README.md) |
| An audit of every document against the code every third release | [docs/releasing.md](releasing.md#the-documentation-audit) |

## A run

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
    loop until APPROVE + PASS (max 2 fix cycles, then a run on a new commit stops for a human, exit 3)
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
                R->>G: PR comment with the validation result (a summary unless the repo is private)
                R->>G: PR marked ready
                R-->>D: READY TO MERGE, exit 0
            else FAIL
                R->>V: new tests failed: the new tests again, on the base tip
                V->>V: diagnosis session on the [validate] engine (code / test / env, introduced by branch or base)
                opt bug the base already had
                    R->>G: issue
                end
                R->>G: PR comment with the validation result (a summary unless the repo is private)
                R-->>D: exit 2
            end
        else CHANGES_REQUESTED / NEEDS_INFO
            R-->>D: exit 2
        end
        opt exit 2
            D->>D: fixes or answers (response-n.md), commits, runs again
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

## Roles

| Role | Started by | Reads | Writes | Model |
|---|---|---|---|---|
| Developer | the user | the request, the repo | `change.md`, code, its own tests | whatever the user's session runs; recorded as `author_model` |
| Reviewer | revali, on `/revali` | diff, `change.md`, the documents related to the diff, the earlier reviewer tests the change modifies, three-layer checklist, the previous round and `response-n.md` | tests in `test_dir` (formatted by the project's `format` line, committed once they pass the project's `lint` line and a smoke run; with `[review] tests = "archive"` kept under `.revali/<branch>/tests/` instead and never committed), and its answer, which revali turns into `review-n.md`, `tests.md`, and a PR comment (a summary when the repository is not private); does not run the tests | `auto`: one tier above the Developer, but none above `[engines.<name>] reviewer_top` (Opus on Claude) |
| Validator | revali, after APPROVE | a sandbox clone of the branch; when the Reviewer's tests fail, one of the base tip with them copied in | logs; revali appends the result to `tests.md`; on FAIL only, the diagnosis session answers (with `introduced_by`: branch or base) and revali writes `diagnose-n.json` (`diagnose-n-<platform>.json` for each failing platform when several are listed; n is the validation's number, `Validation <n>` in tests.md, not the review round's), and opens a GitHub issue for a bug the base already had | the runner needs none; diagnosis `auto`: one tier below the Developer |

Three user actions (approve the AC, `/revali`, `revali merge`) are the gates; everything between them is automatic. The user can give all three at once for a named item ([docs/workflow/change.md](workflow/change.md#leaving-the-rest-to-the-session)).
