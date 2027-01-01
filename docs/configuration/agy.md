# The agy engine

Reviewing or diagnosing with agy, the Antigravity CLI with Gemini models. Each key with its default is in
[docs/configuration/keys.md](keys.md#enginesname).

`engine = "agy"` in `[review]`, `[validate]` or both turns it on. It needs:

- `agy` on `PATH` (or `REVALI_AGY_CMD`), logged in once
- `budget_tokens` above 0 for the role, since agy reports tokens and no price: `run`, `preflight` and
  `run --dry-run` stop with exit 1 when it is 0, and the session is stopped when its running count
  passes the budget

## When to use agy

Which engine for the Reviewer: keep the default, `engine = "claude"`, whichever tool the
Developer is. agy is the fallback for when Claude is not available: its usage limit is
reached, or there is no Claude login. revali does not switch to it by itself: set `[review]
engine = "agy"` and `[review] budget_tokens`. The diagnosis runs on an engine of its own, so
set `[validate] engine = "agy"` and `[validate] budget_tokens` too, or it stays on Claude.

`budget_tokens = 3000000` is a value to start from: revali's own trials of the agy Reviewer
ran with it, and it has not been tuned. To go back to Claude, set both `budget_tokens` to 0
again along with the engines: a value above 0 is a configuration error there.

Past a usage limit a Claude Reviewer can also go on: with [the API key
switch](api-key.md#the-api-key-switch), after the reset, or with `--reviewer-model`
([docs/workflow/results.md](../workflow/results.md#usage-limits)).

## Its models

`[engines.agy] tiers` (default `["gemini-helium", "gemini-4-carbon", "gemini-4-neon"]`, weakest first) is
its ladder, so `auto` gives the Reviewer of a Claude developer `gemini-4-neon` and the diagnosis
`gemini-4-carbon`.

| Model | Efforts it takes | `auto` runs it at | Why it has its place |
|---|---|---|---|
| `gemini-4-neon` | `low`, `medium`, `high`, `xhigh` | `high` | public coding benchmarks (Artificial Analysis, BenchLM, December 2026) rank it above Carbon, and it needs less than half the time |
| `gemini-4-carbon` | `low`, `medium`, `high` | `medium` | see Neon |
| `gemini-helium` | `low`, `medium`, `high`, `xhigh` | `high` | Google names it the successor of Hydrogen, which had that place until Helium came out (2026-12-18), and its announcement compares it with neither Carbon nor Neon |
| `gemini-4-hydrogen` | `low`, `medium`, `high`, `xhigh` | not picked | retired: in `[engines.agy] retired_tiers`, so `tier_effort` may still name it |

The order was set before revali compared the three; Helium is at the bottom on Google's word. What
revali measured since is below; it has not changed the order. At the efforts `auto` uses Carbon caught
more bugs than Neon, which is why the advice sets Neon's effort by hand.

The levels come from `[engines.agy] effort` (`"high"`) and `[engines.agy] tier_effort` (`"medium"` for
`gemini-4-carbon`). `[engines.agy] helper_prefix` and `[engines.agy] api_key_env` are empty and unused.

## What the advice rests on

The advice rests on a comparison of all the models in every role, made from 2026-12-29 to
2027-01-01: [docs/model-comparison.md](../model-comparison.md) says which model to set for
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

## Developing on agy

With agy for both, develop on `gemini-4-carbon` or `gemini-4-neon`: `auto` then gives a
`gemini-4-neon` Reviewer, the top of the ladder. Carbon solved 18 of 21 changes in the
comparison and Neon 15, at half the time and price. A `gemini-helium` Developer gets
`gemini-4-carbon`, whose longest review in the comparison took 19.9 of the 20 minutes a session
may take (`[review] timeout_min`).

`gemini-4-hydrogen` is not on the ladder: a Developer on it gets what a Claude developer
gets, and a role can still be set to it by name.

## What a session may do

A `PreToolUse` hook ([revali/engines/agy_hook.py](../../revali/engines/agy_hook.py)) decides every tool
call, and the prompt opens with its rules:

| Tool call | Allowed |
|---|---|
| reading files | inside the repository, and not on a directory that holds the session's home |
| a shell command | one of the git commands revali allows, with plain arguments and paths inside the repository |
| a write | inside the writable directory |
| anything else, web search and subagents included | no |

Refusals count as the session's denials, and the session goes on.

### What a command may hold

ASCII letters and digits, a space and `- _ . / : = ~ +` everywhere, and besides them:

| Platform | Characters | Why |
|---|---|---|
| Linux, macOS | `^ @ , %` | |
| Windows | `\ ^ %` | agy runs commands in PowerShell there (pwsh, else Windows PowerShell 5.1), to which `^` and `%` are plain characters but `@` splats a variable and `,` builds an array |

Refused everywhere: a word that starts with `~`, and one that starts with `--%`, PowerShell's
stop-parsing token, after which `%NAME%` is replaced by an environment variable. When the command's
program (`git`) is found on `PATH` as a batch file (`.bat` or `.cmd`), which cmd.exe runs, `%` and `^` are
refused too.

### The checks behind the hook

- agy's own permission check, in the session's settings, allows the same git commands. On Linux and macOS
  it is a prefix rule (`command(git log)`), which agy matches word by word.
- On Windows agy matches a rule against the whole command line, so there it is a `regex:` rule: the
  command's words, then words of ASCII letters, digits and the Windows characters above.
- A refusal by that check, unlike the hook's, ends the turn. A turn that agy itself ends so, with no
  answer, is resumed once in the same conversation; a second such end stops the session. The resumed
  turn gets what is left of the timeout.
- The hook leaves a mark in the home when it runs, cleared before each turn. A turn that shows a tool call
  while the mark is missing (an agy that looks for `hooks.json` elsewhere, or a hook that could not read
  its policy) stops the session with exit 1, and its answer is not used.
- An `AGY_ERROR` line on agy's standard error stops the session, even beside an answer.

## The session's home and login

Each session runs with a home directory of its own (`HOME` and `USERPROFILE`), made under the system
temporary directory and removed however the session ends. It holds the session's settings and the hook.
On Windows it also keeps the user's own PowerShell profile out of the session's commands.

| Where agy's login is | What revali does |
|---|---|
| Windows: the Credential Manager (the generic credential `gemini:antigravity`) | asks only whether that entry exists and copies nothing; the session logs in through it |
| elsewhere, or on Windows without that entry: `~/.gemini/antigravity-cli/antigravity-oauth-token` | puts a copy in the home, readable by the user only |

- A home that cannot be removed (a file still held open) is named in the run log, for you to delete; the
  token copy is removed first.
- Where agy echoes the token, the raw answer and the error message show `<agy login token>` instead. This
  applies to the token-file login only: revali never reads the Credential Manager's secret.

agy's login has been checked on Windows (the Credential Manager) and on Linux (the token
file) only. On macOS agy may keep it in the Keychain, and on a Linux desktop with a keyring
(GNOME Keyring and the like) it may not write the token file; neither is verified. Either
way preflight finds no login and stops with exit 1 before anything is pushed, so no session
runs without the hook.

## What it reads, and what preflight checks

`user_context = false` keeps the user's own `~/.gemini/GEMINI.md` out; `true` copies it into the home.
agy still reads the project's `AGENTS.md` and `GEMINI.md`. In a project set up by `revali init`,
`AGENTS.md` holds the author's rules and points to the skill; the review and diagnosis prompts tell the
session that those files are the author's, not its own (a claude session reads the same text through
`CLAUDE.md`).

The prompt goes to agy on standard input, so the command line does not bound its length.

`preflight`, `run --dry-run` and `run` stop with exit 1 before anything is pushed when:

- `agy` cannot be found
- its login is missing (the token file, and on Windows also the Credential Manager entry)
- `agy models` (asked once per preflight) fails or does not list the session's model at its effort
  (`gemini-4-carbon` at `medium` is `gemini-4-carbon-medium`); the message names the efforts agy lists
  for that model
- a model is written with its effort in the id (`gemini-4-neon-xhigh`): write `gemini-4-neon` and set the
  role's `effort`, which revali passes as `--effort`
- a model agy lists without effort levels (`gemini-pro-orchestrator`) has a level set: set the role's
  `effort = ""`, which passes no `--effort`

Preflight notes that `cache_ttl = "5m"` has no effect, and that agy has no fallback model: a diagnosis
whose `fallback_model` resolves to tiers below runs once on its own model. The run log notes agy's version.
