# Files

Every file revali reads or writes: what it is for, who writes it and
where it is. The details are on three pages below.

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

The first five are in `.revali/<branch>/` of the project. revali writes
them; `change.md` and `response-<n>.md` are the author's.

## On this page

- [The pages](#the-pages)
- [Every file](#every-file)
- [The files of a branch](#the-files-of-a-branch)
- [Issues, the archive and locks](#issues-the-archive-and-locks)
- [Setup files](#setup-files)
- [Logs and tests](#logs-and-tests)
- [Checklists, prompts and documents](#checklists-prompts-and-documents)
- [Sandbox, history and badges](#sandbox-history-and-badges)
- [Stages](#stages)
- [Editing state.json by hand](#editing-statejson-by-hand)

## The pages

| Page | What it answers |
|---|---|
| [docs/files/branch.md](files/branch.md) | What is in `.revali/<branch>/`: reviews, self-check, issue texts, logs, acceptance tests, locks |
| [docs/files/state.md](files/state.md) | What `state.json` records, what each stage means, and what a hand edit does |
| [docs/files/user.md](files/user.md) | What is outside the project: history, archive, held self-checks, badges, the sandbox clone |

## Every file

| File | What it is for | Written by | Where |
|---|---|---|---|
| `change.md` | the request, the goal and the ACs | Developer | `.revali/<branch>/` |
| `response-<n>.md` | the answers to a round's findings | Developer | same |
| `selfcheck.md` | the Developer's check of each AC ([its format](files/branch.md#the-self-check)) | Developer | same; `~/.revali/held/<key>/` during a review |
| `review-<n>.md`, `.json` | a round's verdict and findings | revali | `.revali/<branch>/` |
| `tests.md` | the test plan and every validation result | revali | same |
| `diagnose-<n>.json` | why a validation failed | revali | same |
| `state.json` | where the branch stands | revali | same |
| `lock` | one command at a time on a branch's state | revali | same |
| `tree.lock` | one run at a time in a working tree | revali | `.revali/` |
| logs, prompts, raw answers | what happened in a run | revali | `.revali/<branch>/logs/` |
| acceptance tests | the Reviewer's tests | Reviewer | `test_dir`, or `.revali/<branch>/tests/` |
| `.gitignore`, `revali.toml`, `CONVENTIONS.md` and others | [the setup](#setup-files) | `revali init`, you | the repository root |
| `revali.toml` in the git directory | the API key switch | you | `.git/` |
| checklists, prompts, schemas | [what the sessions are told](#checklists-prompts-and-documents) | revali, you, the project | revali, `~/.revali/`, the project |
| `config.toml` | your settings for every project | you | `~/.revali/` |
| `history.jsonl` | one row per outcome, for `revali stats` | revali | `~/.revali/` |
| `history.jsonl.lock` | one writer of `history.jsonl` at a time | revali | beside it |
| the archive | a branch's files after its merge | revali | `~/.revali/archive/` |
| badge differences | so each is named once | preflight | `~/.revali/badges/` |
| `codex/` | revali's own codex login | you, with `codex login` | `~/.revali/` |
| sandbox clone | where the tests run | Validator | `sandbox_dir` |

Branch `feature/x` maps to directory `feature__x`. `~/.revali/` itself
moves with the `REVALI_HOME` environment variable.

[Back to top](#files)

## The files of a branch

Who writes and reads each, and the key that moves it:
[docs/files/branch.md](files/branch.md#written-in-a-review).

## Issues, the archive and locks

- The texts sent to an issue:
  [docs/files/branch.md](files/branch.md#issue-texts).
- The archive: [docs/files/user.md](files/user.md#the-archive).
- The two locks: [docs/files/branch.md](files/branch.md#locks).

## Setup files

| Document | Written by | Read by | Default location | Config key |
|---|---|---|---|---|
| `.gitignore` (the state directory appended, unless git already ignores it) | revali, committed on the branch; `revali init`, not committed | git | the repository root | follows `[paths] state_dir` |
| `revali.toml` | `revali init`, from [templates/revali.toml](../templates/revali.toml); then you | revali | the repository root | none |
| `CONVENTIONS.md` | `revali init`, from [templates/CONVENTIONS.md](../templates/CONVENTIONS.md); then you | revali, as the checklist | the repository root | none |
| `.github/release.yml` | `revali init`, from [templates/release.yml](../templates/release.yml); then you | GitHub releases | the repository root | none |
| `AGENTS.md` | `revali init`, the block of [templates/AGENTS-snippet.md](../templates/AGENTS-snippet.md); then you | the authoring session, through its tool's entry file where it has one | the repository root | none |
| the entry file of each author tool | `revali init`, one block each; then you | that tool | the repository root | none |
| `revali.toml` in the git directory: the API key switch of this repository, `api_key_env` ([docs/configuration/api-key.md](configuration/api-key.md#the-api-key-switch)) | you | `preflight`, `run`, `reset`, `merge`, `release`; the documentation audit and, in the revali checkout, the benchmark | `.git/revali.toml` of the main working tree, shared by its worktrees | none |

`revali init` writes `revali.toml`, `CONVENTIONS.md` and
`.github/release.yml` only when they are missing. You edit and commit
what it wrote.

| Author tool | Entry file |
|---|---|
| claude, the default | `CLAUDE.md`, the block of [templates/CLAUDE-snippet.md](../templates/CLAUDE-snippet.md) |
| agy | `GEMINI.md`, the block of [templates/GEMINI-snippet.md](../templates/GEMINI-snippet.md) |
| codex | none |

- You choose the tools with `init --author` or, in a terminal without
  it, at init's question.
- In `AGENTS.md` and the entry files a block is appended whole, heading
  included, to an existing file that does not have the block's heading,
  in that file's line ending.
- A `CLAUDE.md` that already has an `@AGENTS.md` line is kept as it is.

[Back to top](#files)

## Logs and tests

- What is in `logs/` and when:
  [docs/files/branch.md](files/branch.md#logs).
- Where the Reviewer's tests are kept:
  [docs/files/branch.md](files/branch.md#acceptance-tests).

## Checklists, prompts and documents

| Document | Written by | Read by | Default location | Config key |
|---|---|---|---|---|
| checklist, built-in layer | revali | Reviewer | [checklists/default.md](../checklists/default.md) in revali | `[review] checklist_builtin` |
| checklist, user layer | you | Reviewer | none | `checklist` in `~/.revali/config.toml` |
| checklist, project layer | the project (`revali init` writes the template's when the file is missing) | Developer (via `AGENTS.md` and, where the tool has one, its entry file), Reviewer | `CONVENTIONS.md` | `[review] checklist` |
| Reviewer prompt and schema | revali | Reviewer | [prompts/review.md](../prompts/review.md), [schemas/review.schema.json](../schemas/review.schema.json) in revali | `[review] prompt`, `schema` |
| documentation graph | the project | revali, while building the Reviewer prompt | the project root; roots by default `["README.md", "CONVENTIONS.md", "AGENTS.md", "CLAUDE.md"]` | `[review] doc_roots`, `doc_map_max` |
| diagnosis prompt and schema | revali | diagnosis session | [prompts/diagnose.md](../prompts/diagnose.md), [schemas/diagnose.schema.json](../schemas/diagnose.schema.json) in revali | `[validate] prompt`, `schema` |
| how tests are added here | the project | Reviewer | none | `[project] test_guide` |
| the look of the tool badges | revali | `revali badges`, preflight | [templates/badges.toml](../templates/badges.toml) in revali | none |

The documentation graph is the roots and every file reachable from them
by relative Markdown links. The Markdown documents that concern the
diff, and a map of all of them, go into the Reviewer prompt.

## Sandbox, history and badges

- The run history, its rows and its lock:
  [docs/files/user.md](files/user.md#the-run-history).
- The sandbox clone:
  [docs/files/user.md](files/user.md#the-sandbox-clone).
- The badge differences already named:
  [docs/files/user.md](files/user.md#where-everything-is).

## Stages

What each `stage` in `state.json` means:
[docs/files/state.md](files/state.md#stages).

## Editing `state.json` by hand

What a hand edit does, and what `revali reset` does with a broken file:
[docs/files/state.md](files/state.md#editing-statejson-by-hand).

[Back to top](#files)
