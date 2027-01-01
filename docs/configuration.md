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

The three files are read as UTF-8; a BOM at the start, which some Windows editors write, is
ignored. One that is not UTF-8, or is not valid TOML, is a configuration error naming the
file (for a file that is not UTF-8, also the line of the first bad byte): `preflight`,
`run` and `init` list it and stop. `status`, `wait` and `merge` ignore that file's `[paths]`
to find the state directory (the other file's `[paths]` and the defaults still apply), and
`merge` of a ready branch then stops on it. A file that parses but holds a key revali does
not know stops `preflight` and `run`; `init` still completes, taking `[paths]` from it. A
`defaults.toml` that does not load stops every command that reads it (all but `version`,
and `stats` when the user's file sets `history_path`) with an ERROR line naming the file.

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

`[project] platforms` lists `linux`, `windows` or both, each with its own
`[validate.<name>]` table; any other name, or a name listed twice, is a
configuration error. `[project] test_dir` is a directory inside the
repository, relative to its root, read in its plain form (`./tests`, `tests/` and `tests\`
are `tests`); an empty value, `.`, an absolute path, one with a `..` component or one with
a blank at either end of a component is a configuration error. A `windows` table needs `runner = "local"` on a
Windows host or `runner = "ssh"`: `runner = "wsl"` (the default) is
refused there, since WSL runs Linux, and so is `local` on a host that is
not Windows. The ssh runner hands its commands to the remote login shell,
so a Windows machine over ssh needs bash as sshd's default shell (Git Bash,
say) with git and coreutils `timeout` on its PATH, which is what
preflight's probe checks; revali does not check the remote system itself,
and has not been run against such a host. A `linux` table takes any
runner, `local` on a Windows host included.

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

The agy engine (`engine = "agy"` in `[review]`, `[validate]` or both) runs a session with the
Antigravity CLI and a Gemini model. It needs `agy` on `PATH` (or `REVALI_AGY_CMD`) and logged
in once. `[engines.agy] tiers` (default `["gemini-helium", "gemini-4-carbon",
"gemini-4-neon"]`, weakest first) is its ladder, so `auto` gives the Reviewer of a Claude
developer `gemini-4-neon` and the diagnosis `gemini-4-carbon`. The order was set before revali
compared the three: Neon is on top because the public coding benchmarks read for this
(Artificial Analysis, BenchLM, December 2026) rank it above Carbon and it needs less than half
the time, and Helium is at the bottom on Google's word: Google names it the successor of
Hydrogen, which had that place until Helium came out (2026-12-18), and its announcement
compares it with neither Carbon nor Neon. What revali measured since is below; it has not
changed the order. At the efforts `auto` uses Carbon caught more bugs than Neon, which is why
the advice below sets Neon's effort by hand. `[engines.agy] effort` is `"high"` and
`[engines.agy] tier_effort` makes `gemini-4-carbon` `"medium"`; Carbon takes `low`, `medium`
and `high`, Neon, Helium and Hydrogen also `xhigh`. `[engines.agy] helper_prefix` and
`[engines.agy] api_key_env` are empty and unused.
agy reports tokens and no price, so a role on it needs `budget_tokens` above 0: `run`,
`preflight` and `run --dry-run` stop with exit 1 when it is 0, and the session is stopped
when its running count passes the budget.

### When to use agy

Which engine for the Reviewer: keep the default, `engine = "claude"`, whichever tool the
Developer is. agy is the fallback for when Claude is not available: its usage limit is
reached, or there is no Claude login. revali does not switch to it by itself: set `[review]
engine = "agy"` and `[review] budget_tokens`. The diagnosis runs on an engine of its own, so
set `[validate] engine = "agy"` and `[validate] budget_tokens` too, or it stays on Claude.
`budget_tokens = 3000000` is a value to start from: revali's own trials of the agy Reviewer
ran with it, and it has not been tuned. To go back to Claude, set both `budget_tokens` to 0
again along with the engines: a value above 0 is a configuration error there. Past a usage
limit there are other ways on that keep a Claude Reviewer: `[engines.claude] api_key_env` in
the project's `.git/revali.toml` ([The API key
switch](configuration/api-key.md#the-api-key-switch)), and waiting for the reset or `--reviewer-model`
([docs/workflow.md](workflow.md)).

The advice rests on a comparison of all the models in every role, made from 2026-12-29 to
2027-01-01: [docs/model-comparison.md](model-comparison.md) says which model to set for
which role and links the measurements. For the Reviewer it comes to this, with revali's prompts of
today and 18 known bugs, three runs each:

| Reviewer | Effort | Known bugs caught, of 54 | Overrated or wrong findings, per review |
|---|---|---|---|
| `claude-opus-5-6` | `high` | 50 | 0.11 |
| `claude-fable-5-2` | `high` | 46 | 0.22 |
| `gemini-4-neon` | `xhigh` | 45 | 0.19 |
| `gemini-4-carbon` | `medium` | 38 | 0.15 |
| `gemini-4-neon` | `high` | 34 | 0.09 |
| `gemini-helium` | `high` | 34 | 0.11 |

- The default Reviewer of an Opus or Fable Developer is Opus. When this was measured it was
  Fable, so the mark for a stand-in comes from Fable's row.
- For the Reviewer set `[review] model = "gemini-4-neon"` and `[review] effort = "xhigh"`:
  `auto` runs Neon at `high`. A review then takes about 9 minutes. It caught one bug fewer than
  the mark set for a stand-in, 46.
- For the diagnosis set `[validate] model = "gemini-helium"`: the three Gemini models all had
  every one of the 94 deep tests right in three runs, and Helium was the fastest and cheapest.
- Ten of the 18 bugs were first found by a Claude Reviewer, which favours Claude, and the
  prompts were tuned on Claude only.

### Developing on agy

With agy for both, develop on `gemini-4-carbon` or `gemini-4-neon`: `auto` then gives a
`gemini-4-neon` Reviewer, the top of the ladder. Carbon solved 18 of 21 changes in the
comparison and Neon 15, at half the time and price. A `gemini-helium` Developer gets
`gemini-4-carbon`, whose longest review in the comparison took 19.9 of the 20 minutes a session
may take (`[review] timeout_min`).
`gemini-4-hydrogen` is not on the ladder: a Developer on it gets what a Claude developer
gets, and a role can still be set to it by name. It is in `[engines.agy] retired_tiers`, so
`tier_effort` may still name it.

### How agy sessions run

On agy:

- The prompt goes to agy on standard input, so its length is not bound by the command line.
- Each session runs with a home directory of its own (`HOME` and `USERPROFILE`), made under
  the system temporary directory and removed when the session ends however it ends. agy's
  login is looked for in two places. On Windows agy keeps it in the Windows Credential
  Manager (the generic credential `gemini:antigravity`); revali asks only whether that entry
  exists, copies nothing, and the session logs in through it. Elsewhere, or on Windows
  without that entry, it is the token file `~/.gemini/antigravity-cli/antigravity-oauth-token`,
  and the home holds a copy of it, readable by the user only. On Windows `USERPROFILE` also
  keeps the user's own PowerShell profile out of the session's commands, which agy runs in
  PowerShell there. The home holds the session's settings, and a
  `PreToolUse` hook ([revali/engines/agy_hook.py](../revali/engines/agy_hook.py)) that decides every tool call: the file
  reading tools only inside the repository (and not on a directory that holds the session's
  home), a shell command only when it is one of the git commands revali allows with plain
  arguments and paths inside the repository, a write only inside the writable directory;
  anything else (web search and subagents included) is refused and the session goes on. The
  prompt opens with these rules, including which characters a command may hold on the
  platform revali runs on: besides ASCII letters and digits, a space and `- _ . / : = ~ +` everywhere,
  `^ @ , %` on Linux and macOS, and `\ ^ %` on Windows, where agy runs commands in PowerShell
  (pwsh, else Windows PowerShell 5.1), to which `^` and `%` are plain characters but `@`
  splats a variable and `,` builds an array. A word that starts with `~` is refused
  everywhere, and so is one that starts with `--%`, PowerShell's stop-parsing token, after
  which `%NAME%` is replaced by an environment variable. When the command's program (`git`)
  is found on `PATH` as a batch file (`.bat` or `.cmd`), which cmd.exe runs, `%` and `^`
  are refused too. The refusals are counted as the session's denials. agy's own permission
  check, in the session's settings, allows the same git commands behind the hook: on Linux
  and macOS as a prefix rule (`command(git log)`), which agy matches word by word; on
  Windows, where agy matches a rule against the whole command line, as a `regex:` rule
  over the whole command line that takes the command's words, then words of ASCII letters,
  digits and the Windows characters above. A refusal by that check, unlike the hook's,
  ends the turn (see below). The hook
  leaves a mark in the home when it runs; the mark is cleared before each turn, and a turn
  whose stream shows a tool call while the mark is missing (an agy that looks for
  `hooks.json` elsewhere, or a hook that could not read its policy) stops the session with
  exit 1, and its answer is not used. A home that
  cannot be removed (a file still held open) is named in the run log, so it can be deleted by
  hand; the token copy is removed first. Where agy echoes the token, the raw answer and the
  error message show `<agy login token>` instead; this applies to the token-file login only,
  since revali never reads the Credential Manager's secret and so cannot recognise it.
- `user_context = false` keeps the user's own `~/.gemini/GEMINI.md` out (the home directory
  does not hold it); `true` copies it in. agy still reads the project's `AGENTS.md` and
  `GEMINI.md`. In a project set up by `revali init`, `AGENTS.md` holds the author's rules
  and points to the skill; the review and diagnosis prompts tell the session that those
  files are the author's, not its own (a claude session reads the same text through
  `CLAUDE.md`).

### agy's login, models and limits

- `cache_ttl` has no effect (preflight notes `"5m"`); agy has no fallback model, so a
  diagnosis whose `fallback_model` resolves to tiers below runs once on its own model (noted
  too).
- `preflight`, `run --dry-run` and `run` stop with exit 1 before anything is pushed when
  `agy` cannot be found, when its login is missing (the token file, and on Windows also the
  Credential Manager entry), or when `agy models` (asked
  once per preflight) fails or does not list the session's model at its effort
  (`gemini-4-carbon` at `medium` is `gemini-4-carbon-medium`); the message names the
  efforts agy lists for that model. A model written with its effort in the id
  (`gemini-4-neon-xhigh`) is refused: write `gemini-4-neon` and set the role's `effort`,
  which revali passes as `--effort`. A model agy lists without effort levels
  (`gemini-pro-orchestrator`) runs with the role's `effort = ""`, which passes no
  `--effort`; with a level set, preflight says so. The run log notes agy's version.
- agy's login has been checked on Windows (the Credential Manager) and on Linux (the token
  file) only. On macOS agy may keep it in the Keychain, and on a Linux desktop with a keyring
  (GNOME Keyring and the like) it may not write the token file; neither is verified. Either
  way preflight finds no login and stops with exit 1 before anything is pushed, so no session
  runs without the hook.
- A turn that agy itself ends on a permission refusal, with no answer, is resumed once in
  the same conversation; a second such end stops the session. The timeout is the session's:
  the resumed turn gets what is left of it.
- An `AGY_ERROR` line on agy's standard error stops the session, even beside an answer.

[Back to top](#configuration)

## The codex engine

The codex engine (`engine = "codex"` in `[review]`, `[validate]` or both) runs a session with
the Codex CLI and a GPT model, on a ChatGPT login. It needs `codex` on `PATH` (or
`REVALI_CODEX_CMD`), `budget_tokens` above 0 for the role (3000000 is a value to start from,
as on agy), and one login of its own:

    $env:CODEX_HOME = "$HOME\.revali\codex"      # PowerShell
    New-Item -ItemType Directory -Force $env:CODEX_HOME
    codex login
    Remove-Item Env:CODEX_HOME

    mkdir -p ~/.revali/codex && CODEX_HOME=~/.revali/codex codex login      # Linux, macOS

### Its models

`[engines.codex] tiers` (default `["gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol",
"gpt-6.3-astra"]`, weakest first) follows OpenAI's own order, and every tier runs at effort
`high`. In revali's comparison ([docs/model-measurements.md](model-measurements.md#reviewer))
`gpt-6.3-astra` caught 49 and `gpt-6.2-sol` 47 of 54 known bugs, as many as the Claude
Reviewers, and graded 2.0 and 2.6 findings per review too high, against 0.1 to 0.2 for Claude.
`auto` gives a Claude developer a `gpt-6.3-astra` Reviewer and a `gpt-6.2-sol` diagnosis.
`[engines.codex] helper_prefix` and `[engines.codex] api_key_env` are empty and unused.

### How Codex sessions run

On codex:

- Codex reads `AGENTS.md` in its home directory into every session and has no switch for it,
  so with `user_context = false` a session gets a home of revali's own, `codex` under revali's
  user directory (`~/.revali/codex`), and preflight stops when that directory holds an
  `AGENTS.md` or `AGENTS.override.md` with content. The project's `AGENTS.md` is read. With
  `user_context = true` the home is the user's (`CODEX_HOME`, else `~/.codex`). Either way
  a session does not load the home's `config.toml`, but for `cli_auth_credentials_store`:
  write `cli_auth_credentials_store = "keyring"` there before the login to keep the login out
  of a plain file. Preflight's own questions to Codex, the try of the sandbox included, do load
  it, since those commands have no switch for it, so with `user_context = true` a setting of
  yours can make them answer differently from what a session gets.
- `OPENAI_API_KEY` and `CODEX_API_KEY` are taken out of a session's environment, and a home
  logged in with an API key counts as not logged in: a session never bills one. Preflight stops
  when `[engines.codex] keep_env` names one of them.
- Codex reads files by running shell commands, so its sandbox is what limits a session, not a
  list of commands: it reads the repository (from a worktree also the main repository's `.git`)
  and what the system needs to run a program, writes only `[project] test_dir` (the diagnosis
  nothing), and has no network and no web search. git runs without the user's own
  configuration, which is outside. On Windows this needs Codex's `prefer_mxc` feature, which
  0.179.0 calls under development.
- The sandbox holds Codex's shell and file edits, not its other tools, and with a ChatGPT login
  those include over a hundred that act on the account (a web site can be published with them).
  So a session runs with the account's connectors (`apps`), plugins, hooks, image generation,
  browser and computer use, goals and sub-agents turned off. Preflight stops when Codex leaves
  one of them on or no longer knows its switch, and a session that all the same calls an MCP
  tool, a web search or a sub-agent is stopped and its answer is not used. The model can still
  run JavaScript inside Codex; it has no files, network or modules there. A `.codex/` directory
  in the repository is not loaded.
- So `preflight`, `run --dry-run` and `run` try that sandbox first, without a model, and stop
  with exit 1 when it does not hold: git and a file of the repository have to be readable; a
  file in the system's temporary directory, in revali's user directory and in the Codex home
  must not be; a file must land in `test_dir` and not beside it. The network is not tried.
  While a run is working in the same tree, `revali preflight` leaves the try out and says so.
  They stop too when `codex` or the login is missing, or when Codex does not list the
  session's model at its effort. The run log notes Codex's version.

### Codex's limits

- Where `codex` is a batch file, as npm installs it on Windows, preflight stops on a
  repository, `test_dir`, temporary directory, revali user directory or Codex home whose path
  holds one of `& | < > ^ %`, which cmd.exe would act on.
- Codex tells a session's tokens at its end only, so nothing stops a session that passes
  `budget_tokens`: its answer is kept and the run log says by how much it went over.
  `[review] timeout_min` is what ends a session that runs on.
- A usage limit and a model at capacity are recognised by Codex's words, read in the source of
  0.179.0 and not yet met in a real session. A session that Codex moves to another model is
  stopped and its answer is not used.
- `cache_ttl` has no effect (preflight notes `"5m"`), and there is no fallback model.
- Checked with codex 0.179.0 on Windows and, the sandbox only, in WSL. Not checked: macOS, and
  a Codex installed on Linux by other means than npm.

[Back to top](#configuration)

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
