# Configuration

## In short

Three files hold the settings; the most specific one wins:

1. `revali.toml` in the project: how to build and test it. Most projects change only this one.
2. `~/.revali/config.toml`: your machine, for every project.
3. revali's own `defaults.toml`: every key with its default.

| To | Set |
|---|---|
| tell revali how to test | `[validate.linux]`, `[validate.windows]` |
| choose the Reviewer's model or engine | `[review] model`, `engine` |
| cap what a review may cost | `[review] budget_usd` |
| keep a large change out of the review | `[review] max_diff_lines` |
| leave files out of the review | `[review] exclude` |
| go on with an API key at the usage limit | `[engines.claude] api_key_env`, in `.git/revali.toml` |
| merge only after a certain CI check | `[merge] required_checks` |
| change the release labels of a PR | `[pr] release_labels`, `kind_labels` |

The details are on [pages of their own](#the-pages).

## On this page

- [The pages](#the-pages)
- [The three files](#the-three-files)
- [Keys for the whole project](#keys-for-the-whole-project)
- [Validation](#validation)
- [Lint and format](#lint-and-format)
- [Where the review files go](#where-the-review-files-go)
- [What the Reviewer sees](#what-the-reviewer-sees)
- [Models](#models)
- [Credentials in the environment](#credentials-in-the-environment)
- [The API key switch](#the-api-key-switch)
- [The agy engine](#the-agy-engine)
- [The codex engine](#the-codex-engine)
- [What revali's sessions load](#what-revalis-sessions-load)
- [Required CI checks](#required-ci-checks)
- [Release labels](#release-labels)
- [README badges](#readme-badges)
- [Document length](#document-length)
- [Reserved keys](#reserved-keys)
- [Switching revali off](#switching-revali-off)

## The pages

| Page | What it has |
|---|---|
| [docs/configuration/keys.md](configuration/keys.md) | every key with its default |
| [docs/configuration/validation.md](configuration/validation.md) | platforms, the tests, lint and format |
| [docs/configuration/review.md](configuration/review.md) | what the Reviewer sees, where its files go |
| [docs/configuration/models.md](configuration/models.md) | models, effort, budgets, what a session loads |
| [docs/configuration/api-key.md](configuration/api-key.md) | credentials, the API key switch |
| [docs/configuration/agy.md](configuration/agy.md) | Gemini models through agy |
| [docs/configuration/codex.md](configuration/codex.md) | GPT models through Codex |
| [docs/configuration/pull-requests.md](configuration/pull-requests.md) | CI checks, labels, badges, document length |

## The three files

Where revali takes the value of a key from:

```mermaid
flowchart TB
    K["a key revali needs"] --> P{"Is it in the project's revali.toml?"}
    P -->|yes| PV["that value"]
    P -->|no| U{"Is it in ~/.revali/config.toml?"}
    U -->|yes| UV["that value"]
    U -->|no| D["the default in revali's defaults.toml"]
```

Three layers, the most specific wins:

1. `defaults.toml` in the revali checkout: every key with its default, except `[project]
   config_version`, which must match this revali's config version (1). Edit it only when a new model
   generation arrives (the model ladders live here, under `[engines.<name>]`).
2. `~/.revali/config.toml`: your machine, every project. `checklist`, `history_path`, and any
   `[section]` from the project file (a WSL distro name, a budget, a pinned model). `REVALI_HOME`
   moves the directory.
3. `revali.toml` in the project root: the commands to build and test, the platforms, anything
   project-specific. [templates/revali.toml](../templates/revali.toml) is a starting point; a key left
   out inherits from the layers above.

A key may appear in any of them, except:

- `checklist` and `history_path` at the top level and `[paths] history_file` belong in
  `~/.revali/config.toml`; revali.toml setting one of them is a configuration error.
- `api_key_env` may be in neither of the two under any `[engines.<name>]`: `[engines.claude]
  api_key_env` goes in a file of its own, `.git/revali.toml` ([The API key
  switch](configuration/api-key.md#the-api-key-switch)).

A platform's own table, `[validate.linux]` say, wins over `[validate.platform]`, whichever
of the files the two are in.

### A file that cannot be read

The three files are read as UTF-8; a BOM at the start, which some Windows editors write, is ignored.

- One that is not UTF-8, or is not valid TOML, is a configuration error naming the file (for a file that
  is not UTF-8, also the line of the first bad byte): `preflight`, `run` and `init` list it and stop.
- `status`, `wait` and `merge` ignore that file's `[paths]` to find the state directory (the other file's
  `[paths]` and the defaults still apply), and `merge` of a ready branch then stops on it.
- A file that parses but holds a key revali does not know stops `preflight` and `run`; `init` still
  completes, taking `[paths]` from it.
- A `defaults.toml` that does not load stops every command that reads it (all but `version`, and `stats`
  when the user's file sets `history_path`) with an ERROR line naming the file.

[Back to top](#configuration)

## Keys for the whole project

Unknown keys are errors in every layer. `[review] engine` and
`[validate] engine` name the CLI that runs the session (`claude`, `agy` or `codex`; the old
`prompt | hybrid` meaning moved to `strategy`). Keys that name a file
(`prompt`, `schema`, `checklist_builtin`) are relative to the project
root; empty means the file revali ships with. `[validate.platform]` in
any layer sets the defaults for every `[validate.<name>]` table.

### `release_branch`

`[project] release_branch` names the branch `revali release` tags; empty, the default, means
the base branch. A project that reviews on one branch and releases from another through a
merge-commit release pull request sets it, and `revali release` then checks that the tagged
merge commit merged a side already on `origin/<base>` and has that side's tree
([releasing.md](releasing.md#releasing-from-another-branch)). Nothing but `revali release`
reads it.

### `platforms` and `test_dir`

`[project] platforms` lists `linux`, `windows` or both, each with its own `[validate.<name>]` table; any
other name, or a name listed twice, is a configuration error.

| Platform | The runner its table may name |
|---|---|
| `linux` | any, `local` on a Windows host included |
| `windows` | `runner = "local"` on a Windows host, or `runner = "ssh"`; `runner = "wsl"` (the default) is refused, since WSL runs Linux, and so is `local` on a host that is not Windows |

The ssh runner hands its commands to the remote login shell, so a Windows machine over ssh needs bash as
sshd's default shell (Git Bash, say) with git and coreutils `timeout` on its PATH, which is what
preflight's probe checks; revali does not check the remote system itself, and has not been run against
such a host.

`[project] test_dir` is a directory inside the repository, relative to its root, read in its plain form
(`./tests`, `tests/` and `tests\` are `tests`). An empty value, `.`, an absolute path, one with a `..`
component or one with a blank at either end of a component is a configuration error.

### Several platforms in one run

What each step does when more than one is listed:
[Several platforms in one run](configuration/validation.md#several-platforms-in-one-run).

[Back to top](#configuration)

## Validation

When the existing suite runs and when it is skipped, your own tests beside the Reviewer's, the issue for
a bug the base already had, and the limits in the sandbox:
[docs/configuration/validation.md](configuration/validation.md#validation).

## Lint and format

The line your diff and the Reviewer's tests have to pass, and the formatter for those tests:
[Lint and format](configuration/validation.md#lint-and-format).

## Where the review files go

The archive after the merge, and how to keep the Reviewer's tests out of the repository:
[Where the review files go](configuration/review.md#where-the-review-files-go).

## What the Reviewer sees

Files left out of the review, the self-check, the documents a change concerns, and a prompt of your
own: [What the Reviewer sees](configuration/review.md#what-the-reviewer-sees).

## Models

Models: `model = "auto"` (the default) picks the Reviewer one tier above the Developer's model and the
diagnosis one tier below. A flowchart of it, fallback models, effort and budgets in tokens:
[Which model runs](configuration/models.md#which-model-runs).

## Credentials in the environment

Which of your environment variables a session does not get, and `keep_env` for one it needs:
[Credentials in the environment](configuration/api-key.md#credentials-in-the-environment).

## The API key switch

`[engines.claude] api_key_env`, in `.git/revali.toml`, lets a run go on with an API key at the usage
limit: [The API key switch](configuration/api-key.md#the-api-key-switch).

## The agy engine

Gemini models as the Reviewer or for the diagnosis: when to use them, and what a session may do:
[The agy engine](configuration/agy.md#the-agy-engine).

## The codex engine

GPT models as the Reviewer or for the diagnosis: the login, and what a session may do:
[The codex engine](configuration/codex.md#the-codex-engine).

## What revali's sessions load

`[review] user_context`, whether a session loads your own Claude settings, and `cache_ttl`:
[What revali's sessions load](configuration/models.md#what-revalis-sessions-load).

## Required CI checks

Which CI checks have to pass before `revali merge`, and what it does about skipped ones:
[Required CI checks](configuration/pull-requests.md#required-ci-checks).

## Release labels

The label a PR gets, labels of your own, and the sections of the release notes:
[Release labels](configuration/pull-requests.md#release-labels).

## README badges

What `revali badges` suggests and the keys under `[badges]`:
[README badges](configuration/pull-requests.md#readme-badges).

## Document length

`[docs] check` and the reminder about long text:
[Document length](configuration/pull-requests.md#document-length).

## Reserved keys

defaults.toml carries a few keys this version accepts but
does not act on. `[project] change_source` only accepts `manual` and
`[review] strategy` only `prompt` (any other value is a configuration
error); `[merge] auto_merge = true` is ignored with a warning, merges stay
manual; `[project] context_files`, `[review] small_max_lines`,
`[review] security_paths`, `[validate.platform] network` and
`[validate.platform] check_name` are read and not used, so a configuration
that sets them stays valid.

## Switching revali off

`REVALI_DISABLE=1` in the environment (any value but empty, `0` or `false`)
stops `run` (the detached run ends at once with exit 1, which `wait`
reports), `run --dry-run` and `preflight` with exit 1, "REVALI_DISABLE is
set; revali is switched off on this machine", and makes `reset` leave the
reviewer's leftover test files for you to delete. `wait`, `status`, `stop`,
`clean`, `merge` and `archive` do not read it.

[Back to top](#configuration)
