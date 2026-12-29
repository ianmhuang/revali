# Changelog

One section per release, newest first, dated by its tag. A section is written when the
release is made ([docs/releasing.md](docs/releasing.md)); changes merged since the newest
section are not listed until then.

## 2.1.0 - 2026-12-29

Codex, OpenAI's CLI with GPT models, can be the Developer, the Reviewer and the diagnosis,
and a session no longer gets the credentials in revali's environment that its engine does not
need (PR #180 to #184).

Added:
- `engine = "codex"` for `[review]`, `[validate]` or both (#181), with its table
  `[engines.codex]`. It runs on a ChatGPT login, by default one of revali's own, never on an
  API key, needs `budget_tokens`, and Codex's own sandbox limits what a session reads and
  writes: preflight tries that sandbox before anything is pushed. Claude stays the default.
- `revali init --author codex` (#183). Codex reads `AGENTS.md` itself, so init writes no entry
  file for it; docs/workflow.md says how to link the skill and which commands ask for the
  user's approval.
- `[engines.<name>] keep_env` (#182), a list that is empty by default: variables that engine's
  sessions get although their names say they hold a credential.

Changed:
- Reviewer and diagnosis sessions do not get a variable whose name has a part such as TOKEN,
  KEY, SECRET or PASSWORD, `GH_TOKEN` for example (#182). Claude keeps the ones that start with
  `ANTHROPIC_`, `CLAUDE_CODE_` or `AWS_`, and `GOOGLE_APPLICATION_CREDENTIALS`. Preflight names
  what it takes out, never a value. revali's own `git` and `gh` and the sandbox keep theirs.
- skill/SKILL.md: a branch that passed with low findings and no `hint:` line has each of them
  named to the user, and fixed first when the user has authorized fixing (#183).

Upgrading from 2.0.0:
- Most setups have nothing to change. Who signs Claude Code in through a variable the rule
  takes out, such as Azure's `AZURE_CLIENT_SECRET`, lists it in `[engines.claude] keep_env`.
- PROMPT_VERSION (30) and STATE_VERSION (13) are the same.

Inside revali only: #180 (what the engines share is written once) and #184 (revali's validation
of its own changes always runs the whole suite).

Known issues:
- Codex as the Reviewer has not been compared with Claude yet. Its sessions have run on Windows
  only; its sandbox was also checked in WSL, not on macOS. As the Developer it was tried on
  Windows only, with one model and three small changes.
- Codex's messages for a used-up limit and a model at capacity are recognised by the words in
  the source of Codex 0.179.0 and have not been met in a real session.
- The rule on credentials goes by the variable's name: one under another name, or inside a value
  such as a URL with a password, still reaches a session.
- The line an agy Reviewer's finding names can be one off (see 2.0.0).
- agy's login has been checked on Windows and Linux only. On macOS preflight may find no
  login and then stops before anything is pushed.
- Moving `selfcheck.md` out of the repository keeps it only from tools that read the working
  tree: a Reviewer session that reads a file outside the repository could still read it.

## 2.0.0 - 2026-12-27

Not compatible with 1.2.0: `api_key_env` is refused in `~/.revali/config.toml` and in a
project's `revali.toml`, whatever its value; a project switches the API key fallback on in its
own `.git/revali.toml` (#171). Who has the key in neither file has nothing to change. Also new:
`revali merge` can wait for named CI checks, preflight names long lines, and the author's flow
has one original, the skill (PR #167 to #178).

Upgrading from 1.2.0, in this order:
1. Delete every `api_key_env` line from `~/.revali/config.toml` and from the `revali.toml` of
   each project, also one that is `""` or under `[engines.agy]`. One left in
   `~/.revali/config.toml` stops every project with a configuration error (exit 1), one in a
   `revali.toml` stops that project.
2. In each project that should use the key after a usage limit, create `.git/revali.toml` with
   the two lines `[engines.claude]` and `api_key_env = "<NAME>"`, the name of the variable that
   holds the key. In a linked worktree the file belongs in the directory that
   `git rev-parse --git-common-dir` prints. Without the file the fallback is off and a usage
   limit stops the run; `revali preflight` prints `API key fallback:` and which way it stands.
   1.2.0 and older ignore this file, so do both steps when you update.
3. Replace the revali block of a project set up before 2.0.0 by hand; `revali init` leaves it
   as it is. In `AGENTS.md`, or in `CLAUDE.md` when an init before 1.0.0 wrote the block there,
   replace the text from the heading `## Changes go through revali` up to the next heading of
   the project's own with the block of templates/AGENTS-snippet.md, with `<revali dir>` written
   out. A block in `CLAUDE.md` moves to `AGENTS.md`, and `CLAUDE.md` gets the block of
   templates/CLAUDE-snippet.md. The old block goes on working, but does not know the
   authorization up to the merge.
4. A project with a reviewer prompt of its own (`[review] prompt`) adds `$real_step_section` and
   `$real_tests_section` to it when it wants the rules for a criterion marked `(real)` (#176).

STATE_VERSION (13) is the same; PROMPT_VERSION goes from 29 to 30 (#176).

Added:
- `[merge] required_checks` (#167), a list that is empty by default: `revali merge` waits until
  each CI check it names has passed, also one that is skipped or not reported yet, for projects
  whose CI skips its tests on a draft.
- `[engines.<name>] retired_tiers` (#169): models that left the ladder. `auto` picks none of
  them; `tier_effort` and a role set by name may still use one. Who takes a model out of
  `tiers` in a file of their own lists it here to keep its `tier_effort` entry valid.
- Preflight names the lines of prose a change left longer than the text around them, at most
  10, and never stops for them (#170).
- An acceptance criterion marked `(real)` asks for a try on the real thing, for behaviour the
  tests only see through a fake or a sample (#175). The author records the result in `What`, and
  the Reviewer compares it with the criterion: a missing or contradicting result blocks the
  merge (#176).
- The user can authorize a named item up to and including the merge while approving its
  acceptance criteria; the skill lists what that covers and when the author stops to ask (#178).

Changed:
- agy's ladder is `gemini-helium`, `gemini-4-carbon`, `gemini-4-neon` (#169), and
  `gemini-4-hydrogen` is in `retired_tiers`. With `auto`, a Hydrogen Developer now gets a Neon
  Reviewer (it was Carbon) and a Carbon diagnosis (it was Hydrogen), and the diagnosis for a
  Carbon Developer is Helium (it was Hydrogen).
- templates/AGENTS-snippet.md is a short block that sends the author to skill/SKILL.md, the one
  place that holds the flow (#178).

Fixed:
- A `gh pr checks` that fails, without a network for example, is tried once more and then stops
  the merge with exit 1. It was read as a PR without checks, and the PR was merged (#167).

From the 2.0.0 audit: one medium finding, on when docs/side-effects.md says a change outside
`test_dir` is undone, and 12 low ones, all fixed: the last low one, on skipped CI checks in
skill/SKILL.md, with this release, the others in #177. Two more low ones are about released
sections of this file, which are not rewritten; this section says what changed.

Tests and CI only: #168, #172, #173 and #174.

Known issues:
- The line an agy Reviewer's finding names can be one off: of 6 findings checked on agy 1.6.4,
  two were one line off and none further. The likely cause is that agy's file tool stopped
  numbering the lines it returns by default in 1.6.1, by agy's release notes.
- agy's login has been checked on Windows and Linux only. On macOS preflight may find no
  login and then stops before anything is pushed.
- Moving `selfcheck.md` out of the repository keeps it only from tools that read the working
  tree: a Reviewer session that reads a file outside the repository could still read it.

## 1.2.0 - 2026-12-18

The author can check each acceptance criterion before the first review round, preflight
lists the related documents a change leaves untouched, and `revali stats` shows the trend by
month or by version (PR #159 to #163).

Added:
- `revali stats --by month|version`, `--since YYYY-MM-DD` and `--repo <owner/name>` (#160):
  one row per month or per revali version, with how the first rounds ended (changes
  requested, or approved and then failed validation), for one repository or from a date on.
- The AC self-check (#161): `.revali/<branch>/selfcheck.md`, one line per AC of `change.md`
  (where the code and the test are, or `not met` with the reason). Preflight checks it before
  the first round of a change that is not `kind: docs` and has at least
  `[review] selfcheck_min_lines` lines (default 300): an AC without a line stops it with
  exit 2, a `not met` line is noted. `[review] selfcheck = true` makes the file required; with
  the default `false` only a file that is there is checked.
- When every other check has passed, preflight lists the related documents the change leaves
  untouched, at most 10, and never stops for them (#163). templates/AGENTS-snippet.md and the
  skill tell the author to run `revali preflight` before asking for the review and to update
  what it lists.

Changed:
- `selfcheck.md` is not in the Reviewer's prompt, and before every Reviewer session revali
  moves it out of the repository to `~/.revali/held/<key>/`, so the Reviewer's tools do not
  find it in the working tree; `merge` and `archive` put it back to archive it, `clean`
  deletes it (#162).
- Documents: agy is described as the fallback Reviewer, with the measured comparison of agy
  and Claude (#159).

Upgrading from 1.1.0:
- Nothing has to change: with the new keys at their defaults no file is required, no flag or
  exit code changes its meaning, and PROMPT_VERSION (29) and STATE_VERSION (13) are the same.
- A project set up with `revali init` before 1.2.0 keeps its AGENTS.md block as it is; copy
  the new lines of templates/AGENTS-snippet.md (the self-check, running preflight) by hand
  when you want them.

Known issues:
- agy's login has been checked on Windows and Linux only. On macOS preflight may find no
  login and then stops before anything is pushed.
- Moving `selfcheck.md` out of the repository keeps it only from tools that read the working
  tree: a Reviewer session that reads a file outside the repository could still read it.

## 1.1.0 - 2026-12-16

A large prompt reaches the Reviewer whole on every Python revali supports, and the Reviewer is
told every rule that blocks a merge (PR #155 to #157).

Fixed (#157): on Linux and macOS with Python 3.11, 3.12, 3.13.0 to 3.13.9 or 3.14.0, a claude
Reviewer that ran beside the baseline (`[validate] parallel_baseline`, on by default) did not
get the rest of a prompt larger than the pipe holds, about 64 KB, when it had not read it
within 0.25 s. It waited until `[review] timeout_min` and the run ended with exit 1. Windows,
the agy engine and runs with `parallel_baseline = false` were not affected.

Upgrading from 1.0.0:
- Nothing has to change: no new keys, flags or exit codes, and the same STATE_VERSION.
- PROMPT_VERSION goes from 28 to 29 (#156): the prompt says that a test change or a dependency
  change marked as not justified, and an acceptance criterion with neither a test nor a reason,
  block the merge too. revali has always blocked on them; this was a known issue of 1.0.0.

Tools: `tools/review_bench.py` gives each case a second, wider score beside the first one,
which is unchanged, and `--rescore DIR` scores the answers of an earlier run again without
starting a session (#155).

Known issues:
- As in 1.0.0, no measured comparison of agy and Claude as Reviewers is published beyond two
  benchmark cases run once each.
- agy's login has been checked on Windows and Linux only. On macOS preflight may find no
  login and then stops before anything is pushed.

## 1.0.0 - 2026-12-16

Claude Code and agy (the Antigravity CLI, Gemini models) are both supported, as the
Developer's tool and as the engine of the Reviewer and the diagnosis (PR #139 to #153). From
this release on the version numbers follow the rules of docs/releasing.md, step 3: a release
that makes a user change something to keep working is a major one (#152).

agy as the engine of the Reviewer and the diagnosis:
- `[review] engine = "agy"`, `[validate] engine = "agy"` or both run the session with the
  Antigravity CLI (#143), on Linux and on Windows (#148, #149). agy has to be logged in once.
  It reports tokens and no price, so the role needs `budget_tokens` above 0, the session
  stops past it, and the summaries show tokens for it (#139, #140).
- A hook of revali's decides every tool call of an agy session and keeps its reads inside
  the repository (#141, #142). Preflight checks agy, its login and its models before anything
  is pushed, and a session that the hook never saw is not trusted (#144).
- The ladder is `gemini-4-hydrogen`, `gemini-4-carbon`, `gemini-4-neon`, so `auto` gives a
  Claude Developer a Neon Reviewer (#150). A model name written as a display name
  (`Gemini 4 Neon`) is matched too (#147).

agy as the Developer's tool:
- `revali init` writes the instructions to `AGENTS.md`, which both tools read, and a thin
  entry file for each tool: `GEMINI.md` with `--author agy`, `CLAUDE.md` with
  `--author claude` (#145). Without `--author`, init asks in a terminal (#146).
- agy on Windows ends a detached run when the command that started it returns. `wait` and
  `status` then say that the run ended before it recorded anything and name
  `revali run --foreground` (#151).

Upgrading from 0.9.0:
- Nothing has to change in a project that runs on 0.9.0 with Claude.
- New keys: `[review] budget_tokens` and `[validate] budget_tokens` (#139), default 0, which
  the claude engine needs; `[engines.<name>] effort` and `tier_effort` (#140), the level an
  effort of `"auto"` stands for; the table `[engines.agy]` (#143). 0.9.0 refuses
  `budget_tokens`, and `effort` and `tier_effort` in an `[engines.<name>]` table, as unknown
  keys and `engine = "agy"` as an unknown engine, so a `~/.revali/config.toml` shared by
  several checkouts takes them once all of them run 1.0.0.
- Changed defaults: `[review] effort` and `[validate] effort` are `"auto"` (#140), which is
  `high` on claude, the level of 0.9.0; `[review] doc_roots` adds `AGENTS.md` (#145).
- `revali init` writes `AGENTS.md` and one thin entry file per author tool (#145). A
  `CLAUDE.md` an earlier init wrote goes on working and is left as it is; init reports it as
  `kept CLAUDE.md (old block)` and prints the lines to replace the block with.
- `state.json` goes from STATE_VERSION 12 to 13 (#139): `tokens` for the branch, each round
  and each validation, and the unused `round` is gone; a `state.json` written by 0.9.0 is
  read, with the tokens at zero. The reviewer's test commits gain the trailers
  `Revali-Engine` and `Revali-Model`, and review.md's header an `engine:` line.
- PROMPT_VERSION goes from 23 to 28: the prompts name no engine's tools (#139) and tell the
  session that the project's instruction files describe the author's workflow (#145); the
  other steps are the agy engine's tool policy (#143, #148, #149).
- A `gh` that hangs until its timeout, or cannot be started, while revali updates the PR,
  comments or opens an issue is a warning; it used to end the run with exit 1 (#153).
- Unchanged: the exit codes.

Documentation: docs/releasing.md says when a release is made (#152). From the 1.0.0 audit:
the `gh` timeouts above (#153); bench/README.md says where agy's notes go;
docs/workflow.md says that the messages about a usage limit and an overloaded model are the
claude engine's; docs/side-effects.md says that a failed validation opens at most one issue
per failing platform; templates/revali.toml and defaults.toml say when `budget_tokens` has to
be above 0; and 13 smaller corrections in README, CONVENTIONS.md, docs/sandbox.md,
docs/configuration.md, docs/side-effects.md, docs/files.md and templates/revali.toml.

Known issues:
- From the 1.0.0 audit: prompts/review.md does not tell the Reviewer that a test change or a
  dependency change marked as not justified, and an acceptance criterion with neither a test
  nor a reason, block the merge too. revali blocks on them whatever the verdict says.
- How well agy reviews compared with Claude has not been measured beyond two benchmark cases
  run once each.
- agy's login has been checked on Windows and Linux only. On macOS preflight may find no
  login and then stops before anything is pushed.

## 0.9.0 - 2026-12-07

A claude session that hits the subscription's usage limit can run again on an API key, and
the tests clean up their temporary directories on Windows (PR #136 and #137).

Upgrading from 0.8.0:
- New key `[engines.claude] api_key_env` (#137), default `""` (off): the name of an
  environment variable that holds an Anthropic API key, not the key itself. A session whose
  result is the subscription's usage limit runs again, once, with the key as
  `ANTHROPIC_API_KEY` in that session's environment only, and every later session of the
  same process starts on the key; the next run starts on the login again. A session on the
  key that fails is not retried. A value that is not a variable's name is a configuration
  error whose message does not repeat it; a name whose variable is unset or empty gives a
  preflight note, and a usage limit then stops the run as on 0.8.0. revali logs the name,
  never the value. The login attempt's raw output is kept beside the session's as
  `<name>-subscription.raw.json` in `.revali/<branch>/logs/`. 0.8.0 refuses the key as
  unknown, so a `~/.revali/config.toml` shared by several checkouts sets it only once all
  of them run 0.9.0.
- `state.json` goes from STATE_VERSION 11 to 12 (#137): `api_key_sessions` and
  `api_key_cost_usd` count the sessions that ran on the key and what they cost; a
  `state.json` written by 0.8.0 is read as it is, with both at zero. `READY TO MERGE`,
  `revali status` and a `run: API key` line before the `run: timing` line that ends
  run.log show them when the count is not zero, and `tools/review_bench.py` and
  `tools/doc_audit.py` print their own run's count and cost at the end.
- A session rerun on the key whose cost is unknown keeps the login session's known cost
  and reports the total as unknown; the tools then charge the cap on top of it (#137).
- Unchanged: the exit codes, PROMPT_VERSION (23), and `defaults.toml` apart from that key.

Tests:
- `tests/helpers.rmtree_force` removes a temporary directory that Windows still holds or
  marks read-only, retries only the removal calls, and when it cannot remove the directory
  raises an error that names it and the first failure of the last attempt instead of
  leaving it behind silently (#136).

Documentation: 0.7.3 was audited and 0.8.0 was not audited, so this release is not either;
the next release is.

Known issues:
- None.

## 0.8.0 - 2026-12-06

The Reviewer and the diagnosis session load the project's Claude Code settings without the
user's own and write the 5-minute prompt cache, and a project can name guard tests that
every validation runs next to the Reviewer's tests (PR #130 to #134).

Upgrading from 0.7.3:
- New key `[review] user_context` (#131), default `false`: every session revali starts
  through the claude engine (the Reviewer, the diagnosis session and the auditor of
  `tools/doc_audit.py`) runs with `--setting-sources project,local`, so it loads the
  project's CLAUDE.md and `.claude/settings*.json` but not `~/.claude/CLAUDE.md` or
  `~/.claude/settings.json`, whose permissions, hooks and sandbox settings stop applying to
  it too. `true` keeps the 0.7.3 behaviour. The user's own review rules reach the Reviewer
  through the user checklist (`checklist` in `~/.revali/config.toml`).
- New key `[review] cache_ttl` (#131), default `"5m"`: the same sessions run with
  `FORCE_PROMPT_CACHING_5M=1` and pay the 5-minute cache-write price; the prompt and the
  answer are the same. `"default"` leaves the choice to the engine.
- Two new preflight checks (#131) stop `revali run`, `revali preflight` and `run --dry-run`
  with exit 1 before anything is pushed: with `user_context = false`, a user
  `settings.json` that sets a login, provider or endpoint key a session would lose (the
  message names the keys, not their values, and says to set `user_context = true`); and a
  `checklist` in `~/.revali/config.toml` that names no file. A machine whose
  `~/.claude/settings.json` holds how claude logs in sets `[review] user_context = true`
  before its first run on 0.8.0.
- New key `[validate] guard_tests` (#130), default `[]`: test files of the project's own
  suite that check the test files themselves (a test that fails when a test file is not
  registered). When a validation's `new_test` names at least one Reviewer test file, the
  guards are added to its `{files}` after the Reviewer's, also when the baseline is reused;
  the base rerun and the review stage's smoke run leave them out. The validation's log
  line, its `tests.md` section and its PR comment name them. `revali run`, `revali
  preflight` and `run --dry-run` stop with exit 1 when an entry leaves the repository or
  names no file at HEAD, or when the key is not empty and a listed platform's `new_test`
  has no `{files}`.
- PROMPT_VERSION goes from 22 to 23 (#132): the Reviewer's prompt says the Reviewer has not
  seen the author's session and gets the author's account only through change.md and, in
  a re-review, the author's response to the previous round; the diagnosis prompt names the
  guard files that ran in the failed `new_test` step and says the base rerun ran without
  them. A project's own `[validate] prompt` can take that text from the new `$guard_tests`
  placeholder.
- Unchanged: `defaults.toml` apart from those three keys, the exit codes, and the layout
  of `state.json`.

Review:
- Measured on the 18-case bench at effort high, the new defaults caught 16 cases strictly
  and 16 loosely, the 0.7.3 behaviour 16 and 17; the three cases that differed were run
  twice more with each setting and, judged by reading the answers, none dropped. On the 15
  cases both runs completed the new defaults cost $52.15 against $55.07 (#131).

Tools:
- `tools/review_bench.py` takes `--user-context` / `--no-user-context` and `--cache-ttl`
  and records them (#131). A bench started with case names records its selection, and a
  `--resume` without names runs only those cases (#133).
- Before each case's session `tools/review_bench.py` runs the checks `revali run` runs on
  the sessions' scope, and `tools/doc_audit.py` runs the settings check before it starts;
  a problem stops them with exit 1 before a session is paid for (#133).

Documentation: docs/releasing.md runs the full documentation audit at every third release,
when neither of the two releases before it was audited, and tests/test_changelog.py fails
when none of the three newest sections records its own audit (#134). 0.7.3 was audited, so
this release is not.

Known issues:
- None.

## 0.7.3 - 2026-12-03

The Reviewer's prompt lists a dependency manifest the branch renames under both of its
names, which closes the 0.7.2 known issue (PR #128).

Upgrading from 0.7.2:
- PROMPT_VERSION goes from 21 to 22 (#128): the prompt line "Dependency manifests in the
  diff above" lists a changed file when its name, or either name of a rename, matches a
  manifest pattern, and writes a rename `<old> (renamed to <new>)`, so a manifest renamed to
  a name no pattern matches (`setup.cfg` to `setup.cfg.bak`) is on the list; a manifest the
  review's diff leaves out is still not. Checklist item 9 lets the change that releases a
  version carry `skip-changelog` also when it fixes the audit's findings, as the release's
  changelog section records them.
- Unchanged: the `revali.toml` keys, the `defaults.toml` values, the exit codes, and the
  layout of `state.json`.

Documentation: docs/side-effects.md says that, when several platforms are listed and the
validation is not skipped as a whole, the validation summary comment has one
`### <platform>: RESULT` block per platform (#128). From the 0.7.3 audit: README and
docs/workflow.md say the Reviewer gets change.md, the Developer's What and Why included,
and not the Developer's session, and that the diagnosis session gets neither session;
docs/sandbox.md and docs/configuration.md say only the preflight of `revali run` probes
the runners, `revali preflight` and `run --dry-run` none; templates/change.md,
skill/SKILL.md and docs/workflow.md say that inside an AC's text only a list item or an
`AC-n:` line that starts like an AC stops preflight, so `-AC-2 text` right under an AC
joins its text.

Known issues:
- None new. The 0.7.2 section still lists the manifest gap this release closes: released
  sections are not rewritten.

## 0.7.2 - 2026-12-01

The diagnosis session reads the end of a `local` runner step's output in the order the step
wrote it, and a refusal of a diff as too large names the files it counted and the ones it
left out (PR #125 and #126).

Upgrading from 0.7.1:
- PROMPT_VERSION goes from 20 to 21 (#126): on the `local` runner a step's standard error
  goes into its standard output in the order written, as in the wsl and ssh logs, so the
  diagnosis prompt's "(last $log_lines lines)" is what the step printed last and a long
  standard error no longer pushes out the test runner's summary; this closes the 0.7.1
  known issue. The local runner's step logs hold the same single stream.
- #125: when preflight refuses a diff over `[review] max_diff_lines`, the lines under the
  unchanged first line list the largest counted files with their line counts and the files
  the count left out with the reason (`reviewer test` or `[review] exclude`). What is
  counted is unchanged.
- Unchanged: the `revali.toml` keys, the `defaults.toml` values, the exit codes, and the
  layout of `state.json`.

Documentation: docs/sandbox.md says the local runner records one stream (#126) and that its
order is that of the writes reaching the pipe, so a stream a program buffers shows when its
buffer is written (this release). From the 0.7.2 audit: README's `reset` line says it
removes the reviewer's uncommitted test files a NEEDS_INFO or interrupted round left, its
`archive` line that it deletes the merged local branch, and its `--verbose` line that a
detached run echoes to logs/run.log (and so does the `--verbose` help); CONVENTIONS.md names
the runner's session margins and the cancel margins of `procs.run` apart;
docs/side-effects.md lists everything the summary comments on a repository that is not
private carry; docs/files.md says `wsl-retries.log` has one line per retry of a wsl call;
skill/SKILL.md says to wait for the run, not the stage, before ending the day;
templates/CLAUDE-snippet.md (and revali's own CLAUDE.md) name the front matter fields
`title`, `kind` and `author_model` among those to fill in; the `rerun_on_base` comment in
templates/revali.toml says the same files run once more on the base tip when the reviewer's
tests fail, as defaults.toml has it. docs/releasing.md says a release change keeps `release:
skip-changelog` when it also fixes the audit's findings, as its changelog section records
them (this release).

Known issues:
- prompts/review.md lists "Dependency manifests in the diff above" by each changed file's
  current name, so a manifest the branch renames to a name no manifest pattern matches
  (`setup.cfg` to `setup.cfg.bak`) is in the diff but not on the list. Fixing it changes the
  prompt, which a release change does not do.
- The two inexact sentences of the released 0.7.0 and 0.6.0 sections the 0.7.1 section
  names stay as they are: released sections are not rewritten.

## 0.7.1 - 2026-11-24

An existing test file that `[review] exclude` leaves out of the Reviewer's diff stays on
the prompt's list of existing test files, marked as omitted and, when renamed, with its new
path (PR #122 and #123).

Upgrading from 0.7.0:
- PROMPT_VERSION goes from 18 to 20. #122 (19): the prompt line "Existing test files this
  diff modifies" keeps a test file the diff leaves out by `[review] exclude` and marks it
  "(omitted from the diff above; `git diff` shows its change)", so the list and the line
  after it no longer disagree; this closes the 0.7.0 known issue. #123 (20): for a renamed
  test file the mark names the new path and says to give `git diff` both names, as
  `git diff` on the old name alone shows a deletion.
- Unchanged: the `revali.toml` keys, the `defaults.toml` values, the exit codes, and the
  layout of `state.json`.

Documentation: docs/configuration.md gives `[review] exclude` a paragraph of its own, and
CONVENTIONS.md says a change to the reviewer's prompt as revali renders it, including the
code that fills it, bumps `PROMPT_VERSION` (#123). From the 0.7.1 audit: README says
`tools/review_bench.py` and `tools/doc_audit.py` need `--budget-usd` without `--dry-run`;
docs/sandbox.md says the branch part of the sandbox directory's name has `/` written as
`__` and any other character outside `[A-Za-z0-9._-]` as `_`; docs/releasing.md says the
tree-differs refusal names the first five paths and a count of the rest, and that the
audit's prompt and schema leave `PROMPT_VERSION` alone because they are not the Reviewer's
prompt or schema;
bench/README.md says a $15 budget is only sure to reach a third case with a lower
`--session-budget-usd`, and that the expected description is cut to 200 characters; the
`connect_timeout_s` comment in templates/revali.toml and defaults.toml says that for wsl it
bounds each preflight probe call (at it + 60 s) (this release).

Known issues:
- prompts/diagnose.md heads the failed step's output "(last $log_lines lines)", but on the
  `local` runner that text is the end of standard output followed by standard error, so a
  standard error of 200 lines or more pushes out what the test runner printed on standard
  output; the wsl and ssh runners write one interleaved log, where the heading holds.
  Fixing it changes the prompt or the local runner, which a release change does not do.
- Two sentences of released sections are inexact, and released sections are not
  rewritten: 0.7.0's "`revali release --dry-run` prints a first line" names a line that
  comes after the `repo:` line and the check lines (docs/releasing.md has it right), and
  0.6.0's hint sentence says both hints suggest an answer "instead of another round",
  which only the READY TO MERGE hint does; after CHANGES_REQUESTED the next round still
  runs (docs/workflow.md has it right).

## 0.7.0 - 2026-11-23

`revali release` for a project that reviews on one branch and releases from another, and a
Reviewer that looks for existing tests a change makes wrong without touching them (PR #119
and #120).

Upgrading from 0.6.0:
- PROMPT_VERSION goes from 17 to 18 (#120): step 5 of prompts/review.md asks the Reviewer
  to search the test directory for existing tests the diff does not modify that exercise
  what it changes, and to report one that now fails, or still passes for a reason that no
  longer holds, as a `correctness` finding naming the test and the assertion. The manifest
  line now says it lists the dependency manifests in the diff shown, so a file left out
  by `[review] exclude` is not listed; this closes the 0.6.0 known issue.
- New key `[project] release_branch` (#119), default `""`: the branch `revali release`
  tags, empty for the base branch. `revali release --dry-run` prints a first line naming
  the release branch and the base it checked against.
- Unchanged: `defaults.toml` apart from that key, the exit codes, and the layout of
  `state.json`.

Releases:
- With `release_branch` set to another branch than the base, `revali release` requires HEAD
  to be a merge commit of two parents whose second parent is on `origin/<base>` and has
  HEAD's tree, so the tag carries a commit reviewed on the base; a squashed or rebased
  release pull request, a branch that never reached the base, or a tree that differs (the
  message names the paths) is refused with exit 2 (#119). When git cannot read a commit's
  tree during that check, the message carries git's own error (this release).

Review:
- Measured on the 18-case bench at effort high, the Reviewer with prompt 18 caught 16
  cases strictly and 17 loosely, against 10 and 12 for prompt 17; only the case the new
  instruction was written from (pr55) can be put down to it, the rest is the spread of one
  sample per version (#120).

Documentation (the 0.7.0 audit): README says `revali run --dry-run` does not start the
preflight baseline; docs/releasing.md says `--notes` may be left out, what the tag and the
Release then carry, gives the `gh release create` line with its tag, and says a checkout
cloned with a single branch needs `git remote set-branches --add origin <base>` once before
releasing from another branch; templates/revali.toml words `archive_dir` as defaults.toml
does (this release).

Known issues:
- prompts/review.md lists "Existing test files this diff modifies" from the whole
  `base...HEAD`, so a test file left out of the diff by `[review] exclude` is listed,
  although the next line says a file omitted from the diff is not; the next change to the
  prompt corrects one or the other.

## 0.6.0 - 2026-11-23

A hint to stop when a round's only findings are lows in the last fix, the cost of each
round, and internal changes listed in a collapsed part of the release notes (PR #114 to
#117).

Upgrading from 0.5.0:
- PROMPT_VERSION goes from 16 to 17: the checklist has the Reviewer check the PR's release
  label against the diff (#114). A project that sets `[review] checklist_builtin` compares
  its file with checklists/default.md.
- New interface (#114): the label `internal` in the default `[pr] release_labels`, for a
  change no user can notice, and the key `[pr] collapse_headings` (default `["Internal
  Changes"]`), the release notes sections `revali release` publishes folded. A project
  whose `.github/release.yml` came from the 0.5.0 template has no Internal Changes
  category until it copies the current templates/release.yml; an `internal` PR is still
  listed, under Other Changes.
- After a round from the second on whose findings are all low and sit in lines the last
  fix changed, READY TO MERGE and CHANGES_REQUESTED carry a `hint:` line suggesting an
  answer in `response-<n>.md` instead of another round (#116); exit codes, stages and the
  fix counter are as before.
- Unchanged: `defaults.toml` apart from the `[pr]` keys above, and the layout of
  `state.json`.

Review and merge:
- READY TO MERGE lists the round's non-blocking findings, and READY TO MERGE, `status` and
  the merge summary print the cost of each round (#116).
- After a round or a failed validation that used the last fix cycle, the exit 2 message
  and the stage message say that the next run on a new commit stops for a human to decide
  (#117).

Releases and measurement:
- `revali release` builds the notes from GitHub's generated ones and folds the
  `collapse_headings` sections into a closed `<details>` block (#114).
- tools/review_bench.py `--effort` runs every case at one `[review] effort` (#115).

Documentation (the 0.6.0 audit): README says `merge` comments on the issues revali opened
or reused for the branch, not on every issue it fixes, that a NEEDS_INFO round neither
smoke-runs nor commits the tests, and that `diagnose-<n>` counts validations; and the
wording of the stop hint, the usage-limit line, `run --dry-run` in archive mode, the
release tag's push, the owner check, the audit's `--only` and fallback, and what
`/revali` authorizes is corrected (this release).

Known issues:
- prompts/review.md calls its manifest list "Dependency manifests this diff touches", but
  a manifest left out by `[review] exclude` is not in it; the next change to the prompt
  corrects it.

## 0.5.0 - 2026-11-21

Two commands, `revali init` to set a project up and `revali release` to tag and publish a
version, and config files that are not UTF-8 reported in one line instead of a traceback
(PR #101 to #112).

Upgrading from 0.4.0:
- New commands: `revali init` (#103) writes the missing `revali.toml`, `CONVENTIONS.md`
  and `.github/release.yml`, appends the CLAUDE.md block and has git ignore the state
  directory; `revali release` (#112) checks that HEAD is the pushed tip of the base branch
  with green CI, then tags it, pushes the tag and publishes the GitHub Release, and a rerun
  finishes a release that stopped half-way.
- A config file that is not UTF-8 stops the command with one ERROR line naming the file and
  the line of the bad byte, instead of a traceback (#109); a leading BOM is read (#110);
  `init` stops on a config file that is not valid TOML instead of going on with the default
  state directory (#111).
- Unchanged: PROMPT_VERSION (16), `defaults.toml`, `templates/` and the layout of
  `state.json`.

Setup and releases:
- Installing revali at a release tag, and moving it at each release, is documented (#101).
- `revali init` (#103), the config file reads of every command (#109, #110), `init` on a
  config file that is not valid TOML (#111) and `revali release` (#112), as above.

CI and the suite:
- The Windows CI leg runs as six shards (#104), balanced by the recorded time of each test
  class; the suite also runs on macOS (#106), in three shards (#107), and each Ubuntu leg
  in two (#108).
- Tests copy a fixture repository built once per process instead of building it for every
  test (#105), and concurrent writers of the test call log no longer tear its lines on
  Windows (#102).

Known issues:
- The released 0.2.0 section's "every command names its repository and branch" is broader
  than the code: `version` and `stats` name neither, and `init` and `release` name only the
  repository. Released sections are not rewritten.

## 0.4.0 - 2026-11-19

Validation on Windows as well as Linux, a Reviewer that is shown the documents a change
concerns and runs only on the model it is given, and a benchmark and a documentation audit
to measure revali itself. It holds PR #44 to #99.

Upgrading from 0.3.0:
- The Reviewer no longer falls back to a lower model by itself: `[review] fallback_model =
  "auto"` now means no fallback. A usage limit or an overloaded model stops the run with
  exit 1 and a message saying how to go on; `revali run --reviewer-model <model>` picks
  another model for one run (#99).
- PROMPT_VERSION goes from 8 to 16. A project with its own `[review] prompt` should compare
  it with prompts/review.md: the diff now holds the changes to test files that are on the
  base, earlier reviewer tests among them (#95), and the line on modified reviewer tests
  changed (#95, #98).
- New interface: `revali archive` (#81); `[project] format` (#44); `[review] doc_roots` and
  `doc_map_max` (#80); `[validate] parallel_baseline` (#55); the platform keys
  `wsl_retries`, `wsl_retry_wait_s`, `wsl_transient_errors` (#50) and `max_procs` (#59);
  `windows` as a platform (#76); the `[pr]` section and change.md's `release:` (#96).
- A branch's `state.json` written by 0.3.0 is still read.

Validation and the sandbox:
- The baseline runs alongside the push, the draft PR and review round 1 (#55).
- `windows` is a platform (#76); the baseline and validation run on every listed platform
  (#77), and the diagnosis prompt and the issue name the platform (#78).
- A transient WSL service failure is retried (#50); `wait` shows the retries, and a
  failed diagnosis session's cost counts (#89).
- A sandbox session that ends early is a sandbox error, never a pass (#57); a failed
  cleanup no longer replaces a session's result (#65).
- Every checkout and branch gets its own sandbox directory (#58), and every ssh session its
  own remote directories (#63); the sandbox process limit is configurable (#59).
- A passed validation stays mergeable when a later run stops before pushing (#87).
- In `[review] tests = "archive"` mode the diagnosis prompt says where each archived test
  file can be read (this release).

Review:
- change.md AC lines with a note or on several lines are parsed, malformed ones stop
  preflight (#46), and a prose paragraph that opens with an AC id is not one (#47).
- The reviewer's tests are formatted before lint, and every reviewer attempt's cost
  counts (#44); a stopped round restores the reviewer's files it modified, and lint sees
  its new files (#49); the log says when the files are formatted without lint, and which
  (#90), and the format call skips deleted paths (#91).
- The Reviewer is shown the documents related to the change (#80), without counting the
  changed lines of test files (#83, #85), and the earlier reviewer tests a change modifies
  (#95); the diff leaves out exactly what preflight lists (#82).
- A CHANGES_REQUESTED round owes its fix as soon as it is saved (#86).
- A usage limit or an overloaded model is named, and the Reviewer runs only on its model
  (#99).

Runs, state and merge:
- `revali run` refuses a dirty working tree before it detaches (#51), and a run while git
  tracks files in the state directory (#69); `[project] test_dir` is read once as a plain
  path (#84).
- A fix cycle is counted when the next run stops in preflight (#52).
- State files: null fields are normalized and wrong types refused with a clear error
  (#53); a BOM is read, a state error names the branch, and `reset` salvages the file
  (#88).
- The PR title follows change.md's title (#56), and each PR carries a release label (#96).
- A fetch that lost a ref race is retried, and an open issue with the same title is reused
  (#60); the history file is locked while a row is appended (#61); the log and the history
  row say which revali build ran (#62), and the row stores stage and sandbox seconds to the
  millisecond (#45).
- After a merge, the primary tree's pull is retried and reported (#64); a PR merged or
  closed outside `revali merge` is recorded with `revali archive` (#81).
- On Windows a process counts as alive until its handle is signalled (#75).

CI and the suite:
- GitHub Actions runs lint and the suite on Linux (#48) and on a Windows leg that `revali
  merge` waits for (#67), split into four shards (#74); the stray change.md left the
  tree and CI prints the runner's CPU (#68).
- The suite passes when the temp directory is an 8.3 short path (#66), and test stubs run
  scripts with Git Bash on Windows (#54).

Tools and documents:
- tools/review_bench.py measures how often the Reviewer catches known bugs (#70), with
  cases built from the review archive (#71) and resumable runs (#72).
- The documentation graph and the names the documents use are checked mechanically (#73).
- tools/doc_audit.py audits every document against the code (#92); the release steps and
  this changelog (#93); the audit's findings fixed (#94, #97, #98, this release).

Known issues:
- No audit finding is open except one in the released 0.2.0 section below: "every command
  names its repository and branch" is broader than the code (`version` and `stats` do
  not). Released sections are not rewritten.

## 0.3.0 - 2026-09-07

Validation work (PR #28 to #33):
- Stage and sandbox timings in the log and in history; `new_test` runs only the new files
  (#28).
- revali's own suite runs across worker processes (#29).
- Validation reuses the baseline when only the reviewer's test commits changed (#30).
- Before a diagnosis, the reviewer's tests are rerun on the base tip (#31).
- The reviewer's test files must pass the project's `lint` line before they are committed
  (#32).
- A GitHub issue is opened when validation finds a bug the base already had (#33), with
  follow-ups: the evidence line, docs/files.md, a state read retry, issue de-duplication
  and closing keywords (#34, #36).

Archive work (PR #38 to #43):
- `revali merge` moves the branch's review files to `[paths] archive_dir` instead of
  deleting them (#38); tools/backfill_archive.py rebuilds the archive of PRs merged before
  it existed (#39).
- `[review] tests = "archive"` keeps the reviewer's tests in the archive only (#41), with
  follow-ups: pruned cleanup, the mode in `status`, a note on a stale archive (#42).
- The PR body carries no Request section (#43).

Other changes:
- .gitignore is left alone when git already ignores the state directory (#26).
- `--version` is accepted as well as the `version` subcommand (#27).
- README renders on GitHub again, and the pages link to the files they name (#35, #40).
- Leftover lows: re-created test files are the author's, emptied trailer commits are
  logged, `stop` restores the whole state, a Windows write race (#37).

## 0.2.0 - 2026-09-05

Multi-session work (PR #21 to #24):
- No console windows from a detached run; every command names its repository and branch
  (#21).
- One run per working tree, and a run stops when the tree moves under it (#22).
- Sandbox directories per branch, so worktrees of one repository validate in parallel
  (#23).
- Several agents on one repository: the worktree rule, and merging from a worktree (#24).

Other changes:
- Reviewer rounds protect existing test files and list non-blocking findings on exit 2
  (#12).
- Guards restore from HEAD, read NUL-separated status and clean up after an interrupted
  round (#13); a NEEDS_INFO round's test files carry into the next round (#14) and are
  cleaned up on reset (#17).
- A state.json write race is survived, a crashed run is reported, and an approved round
  resumes at validation (#15); the reviewer's test file ownership is recovered from
  Revali-Round trailers after a history rewrite (#16).
- `revali stop` acknowledges a dead run and records it as stopped (#18, #19); every
  `revali <cmd> -h` describes its command (#20).
- The README is split into docs/, with the PR #24 follow-ups (#25).
- Code is formatted with black and linted with ruff, both run from preflight.

## 0.1.0 - 2026-08-30

The first public state: review, validate and merge in one pipeline.
- The pipeline (preflight, review, validate on WSL, merge), history records and the CLI.
- Acceptance criteria approved before implementation (#1); the built-in checklist covers
  confidential data and documentation claims (#2).
- The test suite runs on a stock Linux where only python3 exists (#3).
- Configuration in three layers with every default in defaults.toml (#4, #5).
- The engine interface between revali and the CLI that runs a session (#6, #8).
- README opens with the three roles, the loop as a diagram, and a role table (#7, #9).
- An ssh runner validates on a Linux host reached over ssh (#10).
- Public repositories are allowed, with summaries only on the PR (#11).
