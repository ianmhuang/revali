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

## On this page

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

## The three files

Three layers, the most specific wins. A key may appear in any of them,
except the user-level ones: `checklist` and `history_path` at the top level
and `[paths] history_file` belong in `~/.revali/config.toml`, and revali.toml
setting one of them is a configuration error; and `api_key_env`, which neither of the two
files may hold under any `[engines.<name>]`: `[engines.claude] api_key_env` goes in a file of
its own, `.git/revali.toml` ("The API key switch" below).

1. `defaults.toml` in the revali checkout: every key with its default,
   except `[project] config_version`, which must match this revali's config
   version (1). Edit
   it only when a new model generation arrives (the model ladders live
   here, under `[engines.<name>]`).
2. `~/.revali/config.toml`: your machine, every project. `checklist`,
   `history_path`, and any `[section]` from the project file (a WSL distro
   name, a budget, a pinned model). `REVALI_HOME` moves the directory.
3. `revali.toml` in the project root: the commands to build and test, the
   platforms, anything project-specific. [templates/revali.toml](../templates/revali.toml) is a
   starting point; a key left out inherits from the layers above.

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

The preflight of `revali run` probes
the runner of every listed platform in list order (`revali preflight` and
`run --dry-run` probe none) and stops at
the first that cannot start, naming it (`validate.<name>: ...`) when more
than one platform is listed. The baseline and every validation
run on every listed platform, one after another in list order: the
baseline stops at the first platform that fails, validation runs them all
and FAILs when any of them does, each failing platform with its own base
rerun and diagnosis. A `setup` or `build` step that fails on any platform
stops validation at once with exit 1 (an environment problem, not a
verdict): no diagnosis, and the platforms after it are not run. The diagnosis prompt names the platform and runner
that failed, with one platform listed too, and with more than one lists
how the other platforms of the same validation went (PASS, FAIL at a
step, or not run and why); the issue body for a pre-existing bug names
the platform and runner as well. Their times add up, and so do their
costs: each diagnosis has its own `[validate] budget_usd`, so one
validation can spend up to that budget times the number of failing
platforms. The reviewer's smoke run uses the first platform only. A
project's own `[validate] prompt` gets the diagnosis prompt's placeholders
(`$branch`, `$base`, `$kind`, `$platform`, `$runner`, `$other_platforms`,
`$failed_step`, `$failed_cmd`, `$failed_exit`, `$timed_out_note`,
`$change_md`, `$tests_md`, `$test_files`, `$guard_tests`, `$log_lines`, `$log_tail`,
`$base_sha`, `$base_rerun`); one written before a placeholder existed
leaves that text out. With more than one platform listed, the sandbox
labels, logs and diagnosis files carry the platform's name
([docs/files.md](files.md)).

[Back to top](#configuration)

## Validation

For `runner = "wsl"`, a `wsl.exe` call whose output carries one of
`wsl_transient_errors` (default `["Wsl/Service/WSAETIMEDOUT"]`, matched after
the NUL bytes of wsl.exe's UTF-16 messages are removed) is tried again after
`wsl_retry_wait_s` seconds (default 30), up to `wsl_retries` times (default 2;
0 turns it off); see [docs/sandbox.md](sandbox.md).
For `runner = "wsl"` and `runner = "ssh"`, `max_procs` (default 4096) is the
`ulimit -u` the sandbox sets, 0 for none. It is a total for every process
and thread of the user in that WSL distro or on that ssh host, other
sandboxes and the user's own programs included, not an allowance per
sandbox; see [docs/sandbox.md](sandbox.md).

### `reuse_baseline`

`[validate] reuse_baseline` (default true) lets validation skip the
existing suite (`test`) when the baseline already ran it on the same tree:
every commit since the baseline carries the reviewer's `Revali-Round`
trailer and touches only `test_dir`, and the baseline ran on every platform
listed now (a state file that does not record the platforms, written
before validation covered every platform, counts as the first platform
only). A fix round, an author commit or a
rebase brings the full suite back; `revali reset` makes the next run redo
the baseline, after which validation may reuse it again. Set the key to
false to run the suite every time.

### `guard_tests`

`[validate] guard_tests` (default `[]`) lists repository-relative test files of the
project's own suite that check the test files themselves, such as a test that fails when a
test file is not registered. Every validation, on every listed platform, adds them to
`new_test`'s `{files}` after the reviewer's files (a guard that is one of them is not named
twice), whether it runs `test` or reuses the baseline, so a reviewer test file that breaks
a guard fails validation in the round that added it. When no reviewer file is named
`new_test` is skipped and the guards with it. The validation's log line, its `tests.md`
section and the PR comment name the guards added to `new_test` (also when an earlier step
failed and `new_test` did not run), and so does the diagnosis prompt when
the failed step is `new_test`, saying that the guards belong to the project's suite and that
the base rerun leaves them out. The base rerun and the review stage's smoke run do not add
them. The preflight of `revali run`, `revali preflight` and
`run --dry-run` stop with exit 1 when an entry is not a path inside the repository, names
no file in HEAD, or when a listed platform's `new_test` has no `{files}` to add them to.

### `parallel_baseline`

`[validate] parallel_baseline` (default true) starts the baseline when the
other preflight checks have passed and lets it run while the PR stage and
the round 1 reviewer run, instead of before them. When it fails, the
reviewer session is stopped (its cost is then not known) or its answer is
discarded, and the run ends as a failed baseline always did (exit 1, "branch
is broken before review"), except that the branch may already be pushed with
its draft PR open. Set it to false for the old order: nothing is pushed and
no reviewer is paid for a branch whose suite fails.

### `rerun_on_base`

`[validate] rerun_on_base` (default true) makes a validation that fails
in the reviewer's tests (`new_test`) run the same test files once more on
the base tip, so the diagnosis session can tell whether the branch
introduced the failure or inherited it (`introduced_by` in its answer);
see [docs/sandbox.md](sandbox.md). False skips that rerun.

### `issue_on`

`[validate] issue_on` (default true) opens one GitHub issue when the
diagnosis of a failed validation marks a failure `cause: code` and
`introduced_by: base`: the reviewer's test fails on the base tip for the
same reason as on the branch, so the code was wrong before the branch. The
issue is created with `gh issue create` as the author, titled
`Pre-existing: <test id> fails on <base>` (`Pre-existing: <test id> and <n>
more fail on <base>` when there are several, `<test id>` the first in sort
order), labelled `bug` when the
repository has that label (revali does not create `bug`), and assigned to the
author's gh login when `issue_assignee = "author"` (the default; `""`
leaves it unassigned). Its body is [templates/issue.md](../templates/issue.md) in revali, a
`$placeholder` template (`$pr`, `$pr_url`, `$round`, `$validation`,
`$platform`, the platform the failure was seen on, `$version`, `$branch`,
`$base`, `$base_sha`, `$tests`, `$evidence`,
`$diagnosis`, `$acceptance`, `$fix`); `issue_template` names a project file
to use instead. On a repository that is not private the output, the
diagnosis text and the suggested fix are withheld, as in PR comments. Each
failing platform is diagnosed on its own, and each diagnosis opens at most
one issue for its base-introduced failures, so a validation that fails on two
platforms with different failing tests opens two. When the branch's earlier
issues already name every failing test, revali links them instead of opening
one, and an open issue in the repository with exactly the same title (opened
from another branch or worktree) is reused: it is recorded as found, not
opened. The issue numbers are in `state.json` (`issues`), `tests.md`, the
PR comment and the `ACTION NEEDED` summary; `revali merge` comments on
every one a branch commit references with `Fixes #n` or another closing keyword (see
[docs/side-effects.md](side-effects.md)). False opens nothing.

[Back to top](#configuration)

## Lint and format

`[project] lint` is one shell line (`ruff check . && black --check .`, say)
that the preflight of `revali run` runs on the working tree and stops on with
exit 2 (`revali preflight` and `run --dry-run` print it and do not run it); the
same line gates the reviewer's tests: after the reviewer writes them the line
runs again and a failure sends the reviewer back, once per round whatever the
reason, so a failure on the attempt after that bounce ends the run (see
[docs/side-effects.md](side-effects.md)). Whenever the line runs over the reviewer's tests, the reviewer's
new files are intent-to-add (`git add -N`), so `git ls-files` lists them and a line that checks only
tracked files sees them; they are untracked again afterwards (see
[docs/side-effects.md](side-effects.md)). Leave it empty and nothing checks formatting or style, for your
diff or for the reviewer's files; preflight prints a note when that is so.

### `format`

`[project] format` (default empty) is the formatter for the reviewer's
tests, one shell line with `{files}` (`black {files}`, say). The reviewer
has no shell to run a formatter, so after each reviewer attempt revali runs
this line on the host, then the `lint` line: a file that only needed
formatting passes without sending the reviewer back. It runs over the files
under `test_dir` that differ from HEAD after the attempt: those the reviewer
wrote or changed in it, and with `[review] tests = "archive"` also the
earlier rounds' files placed back for the round. `{files}` is required, so
the line touches nothing else; preflight stops with exit 2 without it. The line's exit code is logged,
not judged; lint decides. With `lint` empty the format line still runs and
nothing checks its result; preflight's empty-lint note says so.

[Back to top](#configuration)

## Where the review files go

`[paths] archive_dir` (default `archive`) is where `revali merge` moves the
branch's `.revali/<branch>/` once the PR is merged (and `revali archive` once
the PR was merged or closed elsewhere), as
`<owner>__<repo>/<pr>-<branch>/` under it: the review record outlives the
branch as a local or shared knowledge base. A relative value sits under
`~/.revali/` (`REVALI_HOME`), `~` is expanded, an absolute path is used as
written; the user file and the project file may both set it. Empty deletes
the directory, as before the key existed.

### The Reviewer's tests

`[review] tests` (default `commit`) says where the reviewer's acceptance
tests go. `commit` is the behaviour described everywhere else in these
docs: each round's files are committed on the branch with the
`Revali-Round` trailer and merge with it. `tests = "archive"` keeps them out
of the repository: the reviewer still writes into `test_dir`, the `lint` line and
the smoke run still see the files there, but at the end of the round they
move to `.revali/<branch>/tests/<their repository path>` and nothing is
committed or pushed; the working tree is clean between rounds. Before
each later round they are copied back into `test_dir` (untracked) for the
reviewer to update or delete, validation and the base rerun send them into
the sandbox as extra files at the same paths, and at `revali merge` they
move to `archive_dir` with the rest of `.revali/<branch>/` (so `archive`
needs a non-empty `archive_dir`; the pair is refused otherwise). What
archive mode does not do: it never commits a test file; a rebase or amend
does not restart the review, since there is no reviewer commit to lose
(the next push is forced with lease); the mode cannot change while a
branch has review rounds (a run with the other value stops with exit 2
before it pushes anything; start a new branch for the other mode). On
every run the state's list of the reviewer's files is rebuilt from the
archive directory, so `revali reset` loses none of them; an archived path
that HEAD tracks is yours and is removed from the archive (`run --dry-run`
only says so and deletes nothing). `revali status`
prints the recorded mode (`tests: archive`) once the branch has a round.
A commit-mode run that finds that directory non-empty (rounds in archive
mode, then a `reset` and the key switched) logs the files it will never
use, on `run --dry-run` too; delete the directory yourself, or they move
to `archive_dir` with the rest at merge.

[Back to top](#configuration)

## What the Reviewer sees

`[review] exclude` (default `[]`) lists the changed files the review leaves out. A
pattern matches a file's whole path, its file name, or a `dir/**` prefix; a renamed
file is judged by its new name. The reviewer's test pattern (`test_file_pattern`)
leaves files out the same way, but only the files the branch adds; a file already on
the base, an earlier change's reviewer test included, is reviewed and counted like any
other change. So is a file git reports as renamed from a base file the branch deletes
(renames are found at 50% similarity), even when the reviewer wrote it on this branch.
The files left out are missing from the reviewer's diff (the prompt names them), from
preflight's diff size and list of long lines ([workflow.md](workflow.md#workflow-1)), and from
the related documents below. A test file already on the
base that `exclude` leaves out stays on the prompt's list of existing test files the
change modifies, deletes or renames, marked as omitted from the diff (with its new path
when it was renamed), so the reviewer still judges its change. When the diff size is over
`[review] max_diff_lines`, preflight's refusal lists below its first line the counted files
with the most lines and then the files left out, each with its line count, a file left out
with its reason (`reviewer test` or `[review] exclude`).

### `selfcheck`

`[review] selfcheck` (default `false`) and `[review] selfcheck_min_lines` (default 300)
are about the Developer's AC self-check, `.revali/<branch>/selfcheck.md` (its format is in
[files.md](files.md)). Preflight checks the file before the first review round only, for a
change that is not `kind: docs` and has at least `selfcheck_min_lines` lines by preflight's
own count (the `diff:` line); `revali preflight` and `run --dry-run` check it the same way.
With `selfcheck = true` a missing file stops preflight with exit 2. With either value a file
that is there must have a line for every AC of `change.md`: preflight names each AC without
one and stops with exit 2, before lint, the secrets scan and the baseline; a file that
cannot be read or is not UTF-8 stops the same way (a BOM is ignored). A line marked
`not met` does not stop; preflight notes it and asks for the reason in `change.md`. When the
check passes, preflight prints `selfcheck: <n> AC, <m> not met`. The file is not in the
Reviewer prompt, and revali moves it out of the repository before every Reviewer session,
whatever `selfcheck` is set to, so the Reviewer's tools do not find it in the working tree
([files.md](files.md) says where it goes and how it comes back for the archive).

### `doc_roots`

`[review] doc_roots` (default `["README.md", "CONVENTIONS.md",
"AGENTS.md", "CLAUDE.md"]`) are the roots of the project's documentation graph: every
file reachable from them through relative Markdown links, at any depth. The
reviewer prompt lists the Markdown documents of that graph that link to a
file the diff changes, or that name in a code span something the diff adds
or removes: a word with a `_`, `-`, `.`, `/` or camelCase hump (`max_procs`,
`--branch`; not `run`) found as a whole word on a changed line of another
file, or a changed file's whole path. The changed lines of files under `test_dir` do not
count (a test's identifiers would list documents the change does not concern); a link to a
test file, or its whole path, does. Files the review leaves out (`[review] exclude` and
the test pattern, above) do not count. Documents
outside the graph are not searched, and a document the diff changes itself
is marked so. The list ends with a map of the graph's documents and their
depth, at most `doc_map_max` of them (default 100; 0 leaves the map out).
The checklist's documentation item then asks the reviewer to compare those
documents with the new behaviour. A project's own `[review] prompt` gets
the section through `$related_docs_section`; one written before the
placeholder existed leaves it out. `doc_roots = []` turns all of it off; a
root that does not exist is skipped, and a graph that cannot be read is
logged and noted in the prompt without stopping the review. When every other
check has passed, preflight (`revali preflight`, `run --dry-run` and the
preflight of `run`, in the run's log) prints the same list without the
documents the diff changes, at most 10 of them in the prompt's order, then how
many more there are; it prints nothing when none is left, one line when the
graph cannot be read, a git call for it fails or none of the roots exists, and
never stops for it.

### A prompt of your own

A project's own `[review] prompt` also needs `$real_step_section` and
`$real_tests_section`, which carry the rules for an AC marked `(real)`
([workflow.md](workflow.md)) whatever `doc_roots` says; without them such an
AC is reviewed like any other.

[Back to top](#configuration)

## Models

Models: `model = "auto"` (the default) picks the Reviewer one tier above the Developer's
model (`author_model` in `change.md`) and the diagnosis session one tier below, on the
ladder of the configured engine (`[engines.claude] tiers = ["haiku", "sonnet", "opus",
"fable"]`). `[engines.<name>] reviewer_top` is the highest tier `auto` gives the Reviewer.
It is `"opus"` for claude, so an Opus or a Fable Developer gets an Opus Reviewer
([docs/model-comparison.md](model-comparison.md) says why), and empty for agy and codex,
which stands for the top of the ladder. `reviewer_top = "fable"` brings back the rule
without a limit. It must be one of the engine's `tiers`; when a project or user file
replaces `tiers` by a ladder without `opus` and names no `reviewer_top`, there is no
limit. A model named in `[review] model` or `--reviewer-model` is not limited, and neither
is the documentation audit ([docs/releasing.md](releasing.md)). A model is on the tier
whose name it contains, with case ignored and spaces and underscores read as hyphens, so a
display name an author tool writes (`Gemini 4 Neon (Medium)`) matches the tier
`gemini-4-neon` as its id does. An unknown or missing `author_model` means the top tier
for the Reviewer (`reviewer_top` when it is set) and one below the top for diagnosis.

### Fallback models

`fallback_model = "auto"` is the tiers below the chosen one, strongest first. For the
Reviewer `auto` means no fallback: it runs on the model `[review] model` or
`--reviewer-model` gives, and when that model is at its usage limit or busy the run stops
so the user decides; an explicit `fallback_model` (a model the user named) is used as
written. The claude engine falls back when the model is busy or unavailable. Any explicit
model name passes through unchanged. The chosen model and the reason are printed at spawn
time and recorded in the review and diagnosis headers.

### `--reviewer-model`

`revali run --reviewer-model <model>` puts `<model>` in place of `[review] model`
for that run only (`fallback_model` is unaffected: none with `auto`, or the
model the user named);
the reason then reads `--reviewer-model, ` and where the model stands against
the author's tier (above, the same tier as, below; or `<model> is not on the ladder`,
`author model not given`, or `author <model> is not on the ladder`), and a non-private
repository's PR comment carries it too, as it does the reason when `reviewer_top` limited
what `auto` picked. revali never lowers the Reviewer's tier
on its own: a session that hits its model's usage limit, or whose model is
overloaded, stops the run instead
([docs/workflow.md](workflow.md)).

### `effort`

`[review] effort` and `[validate] effort` (default `auto` for both) are the
effort level the Reviewer and the diagnosis session run at: `low`, `medium`, `high`,
`xhigh` or `max` with the claude engine (`claude --effort`; revali passes the value on
as written and does not check it). `auto` stands for the engine's own level for the model
the session runs on: `[engines.<name>] tier_effort` names the level for the tiers that
differ, and `[engines.<name>] effort` the level for the rest (`[engines.claude] effort =
"high"` with no exceptions, the level every claude session ran at before `auto`). A role
left at `auto` on an engine table that names no `effort` is a configuration error, and so
is `auto` as an engine's level. The run log and the benchmark record the resolved level,
never `auto`. A name in `tier_effort` that is not a tier is a configuration error too, unless
it is in the engine's `retired_tiers` (`[engines.claude] retired_tiers` is empty): the models
that left the ladder, none of which `auto` picks. A configuration written while such a model
was a tier stays valid, and a role set to it by name still runs at the level it gives.

### `budget_tokens`

`[review] budget_tokens` and `[validate] budget_tokens` (default `0`: none) cap a
session in tokens, for an engine that reports tokens but no price; such an engine
stops the session past the cap, as `budget_usd` does for a priced one (codex, which tells
the tokens at the end only, says that it went over instead). The claude
engine prices its sessions and holds them to `budget_usd`, so a value above 0 for a
role on the claude engine is a configuration error that `preflight` and `run` report
with the role and the engine. A negative value is an error too, and so is `0` for a role
whose engine reports no price, since nothing else would hold its sessions; `run`,
`preflight` and `run --dry-run` stop with exit 1 naming the key.
[tools/review_bench.py](../tools/review_bench.py) holds such cases to `--budget-tokens`
([bench/README.md](../bench/README.md)); [tools/doc_audit.py](../tools/doc_audit.py) has
a dollar budget only and stops before its first session when the review engine reports no
price (a `--dry-run`, which starts none, still lists the documents, after the engine's own
preflight checks: on agy or codex those need the CLI installed and logged in); it also stops, as
`run` does, on a configuration that `preflight` refuses for its engines. In a run's summaries a round or session on such an engine shows its tokens where a
priced one shows dollars (`cost per round: r1 12,345 tokens`, the PR body's rounds
table, the note on a reviewer answer the failed baseline discarded). The tokens such
sessions report are counted per round and validation and for the branch; when the
count is above 0, `READY TO MERGE`, `revali status`, the merge summary, the PR's round
comment, a `run: tokens without a price` line before `run.log`'s `run: timing` line, the history
row and `revali stats` show it as tokens without a price. At 0 none of them mentions
tokens.

### `helper_prefix`

`[engines.claude] helper_prefix` (default `claude-haiku`) tells which rows
of a session's model usage are the CLI's own helper calls: the model that
did the work, recorded as `model_actual` and checked for a fallback, is
picked among the other rows.

[Back to top](#configuration)

## Credentials in the environment

**Credentials in the environment.** A session, and every question preflight asks an engine's
CLI, runs without the variables whose names say they hold a credential: a name that has
`TOKEN`, `KEY`, `APIKEY`, `SECRET`, `PASSWORD`, `PASSWD`, `PASSPHRASE`, `CREDENTIAL`,
`CREDENTIALS` or `PAT` between its underscores, in any case (`GH_TOKEN`, `NPM_TOKEN`; not
`MONKEY`). So the Reviewer cannot repeat your GitHub token in an answer or a test file. When
that takes a `GIT_CONFIG_KEY_<n>` out, `GIT_CONFIG_COUNT` and every `GIT_CONFIG_VALUE_<n>` go
with it, since git stops on an incomplete set. The claude engine keeps what Claude Code logs in
with: names that start with `ANTHROPIC_`, `CLAUDE_CODE_` or `AWS_`, and
`GOOGLE_APPLICATION_CREDENTIALS`. The agy and codex engines keep none. `[engines.<name>]
keep_env` (default empty) lists names that engine's sessions get all the same (on Windows in
any case, as the system reads them). Claude Code on Microsoft Foundry needs it when it logs in
through Azure's own variables, such as `AZURE_CLIENT_SECRET`:

```toml
[engines.claude]
keep_env = ["AZURE_CLIENT_SECRET"]
```

An entry that is not a variable's name is a configuration error whose message does not repeat
it. Preflight names what each engine in use goes without, never a value: `claude sessions do
not get these environment variables: GH_TOKEN ([engines.claude] keep_env)`; the tools in
`tools/` print the same line. The variable that `api_key_env` names (next section) is on the
`API key fallback:` line instead, and codex has a note of its own for the two OpenAI keys, which
it never gets. revali's own `git`,
`gh` and lint commands and the sandbox runs get your whole environment, as they need it. The
rule goes by names only: a credential in a variable of another name, or inside a value (a proxy
URL with a password), reaches the sessions, and so does what the claude engine keeps.

[Back to top](#configuration)

## The API key switch

**The API key switch.** `[engines.claude] api_key_env` (default empty: off) is the name of
an environment variable, not the key: the variable holds an Anthropic API key. Sessions
start on the user's own login; a session whose result is the subscription's usage limit runs
again, once, with the key as `ANTHROPIC_API_KEY` in that session's environment only (`claude
-p` uses that variable over a login whenever it is set), and every later session of the same
process, the rest of the `revali run` or of a tool's items, starts on the key. The next run
starts on the login again. The key bills the Console organization it belongs to; the monthly
API credits a Max or Ultra plan gives its linked Console organization cover such sessions,
by the plan's support pages. A session on the key that fails is not retried. When the
variable is unset or empty, preflight logs a note and a usage limit stops the run as without
the setting. revali writes the variable's name in its logs and never its value. A value that
is not a variable's name (a letter or underscore, then letters, digits or underscores, at
most 64), such as the key itself pasted in, is a configuration error whose message does not
repeat it. No session gets the variable under its own name, `keep_env` or not, unless it is
one the claude engine keeps (`ANTHROPIC_API_KEY`).

### Turning it on for a project

Each project switches it on for itself, in `revali.toml` inside its git directory. Git never
tracks that file, so there is nothing to commit and the working tree stays clean; revali reads
it and never writes it. On:

```toml
# <project>/.git/revali.toml
[engines.claude]
api_key_env = "REVALI_ANTHROPIC_API_KEY"
```

Off again: delete the file, or leave the name empty:

```toml
[engines.claude]
api_key_env = ""
```

All worktrees of a repository share the file. In a linked worktree `.git` is a file, not a
directory: the one to edit is in the main working tree, and `git rev-parse --git-common-dir`
prints its directory. A new clone starts without the file, so with the fallback off.
[tools/doc_audit.py](../tools/doc_audit.py) follows the file of the repository it audits;
[tools/review_bench.py](../tools/review_bench.py), whose cases run in temporary clones,
follows that of the revali checkout it is in.

### What the file may hold

The file holds that one key: anything else in it, a file that is not UTF-8 and one that is
not valid TOML are configuration errors that stop this project's `preflight`, `run`, `merge`
and `release`; `init`, `status` and `wait` do not read it. `reset` goes on with a broken
one, but leaves the reviewer's uncommitted test files, if there are any, for you to delete
by hand, and says so. `preflight` and `run` say which way the switch stands when the
Reviewer or the diagnosis runs on the claude engine: `API key fallback: on, from <NAME>
(.git/revali.toml)`, or `off` with the reason.

`api_key_env` is refused in `~/.revali/config.toml` and in the project's `revali.toml`,
whatever its value and under any `[engines.<name>]`. revali 1.2.0 and older read it from
those two and ignore `.git/revali.toml`. To move from them, when you update revali: delete
`api_key_env` from both files, then create `.git/revali.toml` as above in each project that
should use the key. Left in `~/.revali/config.toml`, it stops every project on that
configuration error.

The runs' summaries (`READY TO MERGE`, `revali status`, and a `run: API key` line before the
`run: timing` line that ends `run.log`; a `run:` line with the tokens without a price, when
there are any, comes between the two) count the branch's sessions on the key and what they
cost. When the session on the key reports no cost (a timeout), the login attempt's cost is
still counted, and the tools charge the key session its cap on top of it.

[Back to top](#configuration)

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
the project's `.git/revali.toml` (above), and waiting for the reset or `--reviewer-model`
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

`[review] user_context` and `[review] cache_ttl` apply to every
session revali starts, the Reviewer, the diagnosis session and
[tools/doc_audit.py](../tools/doc_audit.py)'s auditor alike. With `user_context = false`, the default, a claude session loads the
project's settings and instructions (its `CLAUDE.md`, `.claude/settings.json` and
`.claude/settings.local.json`) and not the user's own (`~/.claude/CLAUDE.md`,
`~/.claude/settings.json`, or the same files under `CLAUDE_CONFIG_DIR`): `claude` runs with
`--setting-sources project,local`. Those are instructions for the user's own sessions; the
user's review rules reach the Reviewer through the user checklist (`checklist` in
`~/.revali/config.toml`), which revali puts in the prompt. Because of that, `run`,
`preflight` and `run --dry-run` stop with exit 1 before anything is pushed when `checklist`
names a path that is not a file; an empty or absent `checklist` is not checked. When a role
runs on the claude engine, they also stop when the user's Claude Code `settings.json` sets something a session would lose by
skipping it: a top-level `apiKeyHelper`, `awsAuthRefresh`, `awsCredentialExport`,
`gcpAuthRefresh`, `forceLoginGatewayUrl` or `modelOverrides`, or an `env` entry named
`ANTHROPIC_*`, `CLAUDE_CODE_USE_*`, `CLAUDE_CODE_OAUTH_TOKEN`, `CLAUDE_CODE_CLIENT_*` or
`AWS_BEARER_TOKEN_BEDROCK` (how it logs in, or which provider and endpoint it talks to).
The message names the file and the keys, not their values; set `user_context = true` to
keep the user's settings. A settings file that cannot be read or parsed, or whose content is
not a JSON object, is not checked, and the run says so in a `note:` line. A subscription
login made with `claude /login` is not a setting and keeps working. The tools in `tools/`
start their sessions with the same defaults and run the same checks before their first
session: [tools/review_bench.py](../tools/review_bench.py) both, before each case's session
with that case's configuration, and [tools/doc_audit.py](../tools/doc_audit.py) the settings
check only, since its prompt has no checklist. Skipping the user's settings file also drops what else it holds:
user-level `permissions` rules (a `deny` such as `Read(~/.ssh/**)`), `hooks` and `sandbox`
settings do not apply to revali's sessions, while the project's `.claude/settings.json` and
`.claude/settings.local.json` still do. Put a rule a session must keep there, or set
`user_context = true`. With `user_context = true` the sessions load what an interactive
`claude` would, and the settings file is not checked; the user checklist still is.

### `cache_ttl`

`cache_ttl = "5m"`, the default, makes those sessions write the 5-minute prompt cache
instead of the 1-hour one a subscription uses otherwise (`FORCE_PROMPT_CACHING_5M=1` in the
session's environment). A cache write at 5 minutes costs less than one at an hour; the
prompt and the answer are the same, and a session's calls are seconds apart, so they still
read what they wrote. `cache_ttl = "default"` adds nothing: the engine's own default, or the
user's environment, decides.

[Back to top](#configuration)

## Required CI checks

`revali merge` waits until no check of the PR is pending, and a skipped
check does not hold it. That is too early in a project whose CI skips its tests on a draft PR:
just after the PR is marked ready, the checks of the draft's run are still the newest ones, and
its tests are skipped. `[merge] required_checks`, a list that is empty by default, names the
checks that must have passed, as `gh pr checks <n> --json name` prints them: the whole name, case
included, without the `<workflow>/` and the `(<event>)` that `gh pr checks` adds around it in a
terminal.

```toml
[merge]
required_checks = ["ci-ok"]
```

A named check that is pending, skipped or not reported is waited for, up to
`checks_timeout_min`; then the merge stops with exit 1 and lists each one with its state. When
two checks have the same name, both must have passed. An entry that is not a non-empty string or
has a space at either end, or a name together with `wait_for_checks = false`, is a configuration
error. The workflow must run again when the PR is marked ready (`ready_for_review` in the `types`
of its `pull_request` trigger, which are `opened`, `synchronize` and `reopened` by default), or
the check stays skipped until the timeout.

### A job that stands for the others

Do not name a job the workflow also skips on a ready PR (tests that do not run for a change of
documents only, say): the merge would wait for it until the timeout. Add a last job that depends
on the others and name that one. It has to run when a job it needs was skipped (`always()`),
to fail when one failed, and to be skipped itself on a draft, or it would pass there:

```yaml
  ci-ok:
    needs: [changes, test]
    if: ${{ always() && !github.event.pull_request.draft }}
    runs-on: ubuntu-latest
    steps:
      - if: ${{ contains(needs.*.result, 'failure') || contains(needs.*.result, 'cancelled') }}
        run: exit 1
```

[Back to top](#configuration)

## Release labels

`[pr] release_labels`, by default
`["major", "minor", "patch", "docs", "internal", "skip-changelog"]`, are the PR labels
revali keeps in step, and `[pr] kind_labels`, by default
`{ feature = "minor", fix = "patch", docs = "docs" }`, maps a change.md
kind (`feature`, `fix`, `docs`) to one of them. A PR carries the label
change.md's optional `release:` field names, else the one its kind maps to,
else none of them; each run that opens or reuses the PR and `revali merge`
add that label (creating it first when the repository lacks it) and remove the
list's others ([docs/side-effects.md](side-effects.md)). A
layer that sets `kind_labels` replaces the whole table, and a layer whose
`release_labels` drops a label the table maps to (by default `minor`,
`patch`, `docs`) sets `kind_labels` too; adding a label needs no more.
Label names compare in any case, as GitHub's do, the PR gets the list's
spelling, and a name listed twice is an error. A `kind_labels` key
outside `feature`, `fix`, `docs`, `refactor`, `hotfix` and `small` or a value
outside `release_labels`, or a label with a comma or surrounding spaces, is a
configuration error; `refactor`, `hotfix` and `small` are kinds this version
refuses in change.md, so those keys are accepted and never apply. A
`release:` value outside the list stops preflight; preflight's `ok:` line
names the label inside its parentheses, `ok: <title> (<kind>, <n> AC: <ids>;
label <name>)`. If change.md is edited after the run to such a
value, `revali merge` warns and leaves the PR's labels as they are.
`release_labels = []` turns it off: no label is
added or removed, and `kind_labels` is not checked.

### Sections of the release notes

[templates/release.yml](../templates/release.yml) groups the release
notes GitHub generates by these labels ([docs/releasing.md](releasing.md)), and `[pr]
collapse_headings`, by default `["Internal Changes"]`, names the sections of those notes
that `revali release` publishes folded into a `<details>` block, closed until a reader
opens it (`[]` folds none). A heading is the exact title of a release.yml category,
case included, written without its `###` and without surrounding spaces; anything else is
a configuration error, and a title that is not in the notes folds nothing. With the
defaults:

| change.md says | The PR's label | Its heading in the release notes |
|---|---|---|
| `kind: feature` | `minor` | Minor Changes |
| `kind: fix` | `patch` | Patch Changes |
| `kind: docs` | `docs` | Docs |
| `release: major` (any kind) | `major` | Major Changes |
| `release: internal` | `internal` | Internal Changes, after Other Changes; collapsed by `revali release` |
| `release: skip-changelog` | `skip-changelog` | left out of the notes |
| (a PR revali did not open) | none of these | Other Changes |

[Back to top](#configuration)

## README badges

`revali badges` compares the project with its README and prints what to add
and what to correct, each with the reason and a line of Markdown to paste. It changes no
file. What it suggests:

| Badge | Suggested when | Called wrong when |
|---|---|---|
| `test` | a workflow under `.github/workflows/` runs on a push to the default branch | the badge's workflow file does not exist |
| `release` | the public repository has a published Release; shields.io cannot read those of a private or internal one, and the output says so | never |
| `license` | GitHub recognises the license file | a badge with fixed words names another license |
| `python` | `requires-python` is set in the pyproject.toml at the root | a badge with fixed words starts at another version |
| a tool | `[badges] tools` names it | never |

A badge the README already has counts by what it shows, whatever its service or style; an
image in a code block or a comment does not count. The README is the one GitHub shows, in
`.github/`, the root or `docs/`; one that is not Markdown is not checked. What cannot be read
or asked is left out with a note, and so is a license file that differs from the one on
the default branch. It also works without a `revali.toml`.

- `[badges] check` (default `false`): with `true`, every preflight that passes its checks
  names the differences it has not named before, and the first `revali release` of a project
  the release badge. Preflight names one again when the branch changes the README or a
  Markdown page the README links to. What could not be checked
  goes to the log only.
- `[badges] skip` (default `[]`): badges no command names, neither to add nor to correct:
  `license`, `test`, `release`, `python`, or a name from `tools`. Any other name skips
  nothing, and a note says so.
- `[badges] tools` (default `[]`): the AI tools a project wants a badge for, named as the badge
  shows them, such as `["Claude Code", "Codex", "Antigravity"]`. The look of these
  three is in [templates/badges.toml](../templates/badges.toml); any other name gets a plain
  grey badge without a link.

[Back to top](#configuration)

## Document length

`[docs] check` (default `true`): preflight names the text a change puts over the lengths in
[skill/writing-documents.md](../skill/writing-documents.md), with the form to use in its
place. Old text that did not grow is left alone. `false` switches it off.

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
