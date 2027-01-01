# Models

Which model reviews and which one diagnoses, how hard they work, what a session may cost, and what a
session loads. Each key with its default is in [docs/configuration/keys.md](keys.md#review); how well
the models do is in [docs/model-comparison.md](../model-comparison.md).

## Which model runs

The Reviewer's model, and what happens when it cannot serve:

```mermaid
flowchart TB
    Q{"Do you name a model?"}
    Q -->|yes| N["that model"]
    Q -->|no, auto| A["one tier above the Developer's, at most reviewer_top"]
    N --> S["the session starts"]
    A --> S
    S -->|it answers| V["the review"]
    S -->|busy| F{"Is a fallback_model named? (claude only)"}
    F -->|yes| G["the review, by that model"]
    F -->|no| X["the run stops and you decide"]
    S -->|usage limit| K{"Is the API key switch on, with a key? (claude only)"}
    K -->|yes| R["the session again, on the key"]
    K -->|no| X
```

You name one in `[review] model`, or for a single run with [--reviewer-model](#--reviewer-model).
`model = "auto"`, the default, goes by the ladder of the configured engine (`[engines.claude] tiers =
["haiku", "sonnet", "opus", "fable"]`) and the Developer's model (`author_model` in `change.md`):

| Session | `auto` picks | When `author_model` is missing or unknown |
|---|---|---|
| Reviewer | one tier above the Developer's model, not above `reviewer_top` | `reviewer_top` when it is set, else the top tier |
| diagnosis | one tier below it | one below the top |

A model is on the tier whose name it contains, with case ignored and spaces and underscores read as
hyphens, so a display name an author tool writes (`Gemini 4 Neon (Medium)`) matches the tier
`gemini-4-neon` as its id does. Any explicit model name passes through unchanged. The chosen model and
the reason are printed at spawn time and recorded in the review and diagnosis headers.

### `reviewer_top`

`[engines.<name>] reviewer_top` is the highest tier `auto` gives the Reviewer.

- For claude it is `"opus"`, so an Opus or a Fable Developer gets an Opus Reviewer
  ([docs/model-comparison.md](../model-comparison.md) says why). `reviewer_top = "fable"` brings back the
  rule without a limit.
- For agy and codex it is empty, which stands for the top of the ladder.
- It must be one of the engine's `tiers`. When a project or user file replaces `tiers` by a ladder
  without `opus` and names no `reviewer_top`, there is no limit.
- A model named in `[review] model` or `--reviewer-model` is not limited, and neither is the
  documentation audit ([docs/releasing/audit.md](../releasing/audit.md)).

### Fallback models

`fallback_model = "auto"` is the tiers below the chosen one, strongest first. For the
Reviewer `auto` means no fallback: it runs on the model `[review] model` or `--reviewer-model` gives,
and when that model is at its usage limit or busy the run stops so the user decides; an explicit
`fallback_model` (a model the user named) is used as written. The claude engine falls back when the
model is busy or unavailable.

### `--reviewer-model`

`revali run --reviewer-model <model>` puts `<model>` in place of `[review] model` for that run only
(`fallback_model` is unaffected: none with `auto`, or the model the user named). The reason then reads
`--reviewer-model, ` and where the model stands against the author's tier
(above, the same tier as, below; or `<model> is not on the ladder`, `author model not given`, or
`author <model> is not on the ladder`).

A non-private repository's PR comment carries that reason too, as it does when `reviewer_top` limited
what `auto` picked.

revali never lowers the Reviewer's tier on its own: a session that hits its model's usage limit, or
whose model is overloaded, stops the run instead
([docs/workflow/results.md](../workflow/results.md#usage-limits)).

## `effort`

`[review] effort` and `[validate] effort` (default `auto` for both) are the effort level the Reviewer
and the diagnosis session run at: `low`, `medium`, `high`, `xhigh` or `max` with the claude engine
(`claude --effort`; revali passes the value on as written and does not check it). `auto` stands for the
engine's own level for the model the session runs on:

| Key under `[engines.<name>]` | What it gives |
|---|---|
| `tier_effort` | the level for the tiers that differ |
| `effort` | the level for the rest; `"high"` for claude, with no exceptions, the level every claude session ran at before `auto` |
| `retired_tiers` | the models that left the ladder, none of which `auto` picks (empty for claude) |

- A configuration written while a retired model was a tier stays valid, and a role set to it by name
  still runs at the level `tier_effort` gives.
- Configuration errors: a role left at `auto` on an engine table that names no `effort`; `auto` as an
  engine's level; a name in `tier_effort` that is neither a tier nor in `retired_tiers`.
- The run log and the benchmark record the resolved level, never `auto`.

## `budget_tokens`

`[review] budget_tokens` and `[validate] budget_tokens` (default `0`: none) cap a session in tokens, for
an engine that reports tokens but no price. Such an engine stops the session past the cap, as
`budget_usd` does for a priced one (codex, which tells the tokens at the end only, says that it went over
instead).

| Value | On claude | On agy or codex |
|---|---|---|
| above 0 | configuration error: claude prices its sessions and holds them to `budget_usd` | the cap |
| `0` | no cap in tokens | error, since nothing else would hold the sessions |
| negative | error | error |

`run`, `preflight` and `run --dry-run` stop with exit 1 on such an error, naming the key
(`review.budget_tokens`, say) and, unless the value is negative, the engine.

The tools: [tools/review_bench.py](../../tools/review_bench.py) holds such cases to `--budget-tokens`
([bench/README.md](../../bench/README.md)). [tools/doc_audit.py](../../tools/doc_audit.py) has a dollar
budget only and stops before its first session when the review engine reports no price (a `--dry-run`,
which starts none, still lists the documents, after the engine's own preflight checks: on agy or codex
those need the CLI installed and logged in); it also stops, as `run` does, on a configuration that
`preflight` refuses for its engines.

### Where the tokens show

A round or session on such an engine shows its tokens where a priced one shows dollars: `cost per
round: r1 12,345 tokens`, the PR body's rounds table, the note on a reviewer answer the failed baseline
discarded. They are counted per round and validation and for the branch. When the count is above 0,
these show it as tokens without a price, and at 0 none of them mentions tokens:

- `READY TO MERGE`, `revali status`, the merge summary and `revali stats`
- the PR's round comment and the history row
- a `run: tokens without a price` line before `run.log`'s `run: timing` line

## `helper_prefix`

`[engines.claude] helper_prefix` (default `claude-haiku`) tells which rows of a session's model usage are
the CLI's own helper calls: the model that did the work, recorded as `model_actual` and checked for a
fallback, is picked among the other rows.

## What revali's sessions load

`[review] user_context` and `[review] cache_ttl` apply to every session revali starts, the Reviewer, the
diagnosis session and [tools/doc_audit.py](../../tools/doc_audit.py)'s auditor alike.

| A claude session loads | `user_context = false` (default) | `user_context = true` |
|---|---|---|
| the project's `CLAUDE.md`, `.claude/settings.json` and `.claude/settings.local.json` | yes | yes |
| your `~/.claude/CLAUDE.md` and `~/.claude/settings.json`, or the same files under `CLAUDE_CONFIG_DIR` | no: `claude` runs with `--setting-sources project,local` | yes, as an interactive `claude` would |

Your own files are instructions for your own sessions. Your review rules reach the Reviewer, and only it, in
another way: revali puts the `checklist` of `~/.revali/config.toml` in its prompt, whatever the key says.

Skipping the settings file also drops what else it holds: user-level `permissions` rules (a `deny` such
as `Read(~/.ssh/**)`), `hooks` and `sandbox` settings do not apply to revali's sessions. Put a rule a
session must keep in the project's settings, or set `user_context = true`. A subscription login made with
`claude /login` is not a setting and keeps working.

### What is checked first

`run`, `preflight` and `run --dry-run` stop with exit 1 before anything is pushed when:

- `checklist` names a path that is not a file. An empty or absent `checklist` is not checked.
- A role runs on the claude engine with `user_context = false`, and the user's Claude Code
  `settings.json` sets something a session would lose by skipping it: how it logs in, or which provider
  and endpoint it talks to. The message names the file and the keys, not their values.

| Where in `settings.json` | What counts |
|---|---|
| top level | `apiKeyHelper`, `awsAuthRefresh`, `awsCredentialExport`, `gcpAuthRefresh`, `forceLoginGatewayUrl`, `modelOverrides` |
| an `env` entry | `ANTHROPIC_*`, `CLAUDE_CODE_USE_*`, `CLAUDE_CODE_OAUTH_TOKEN`, `CLAUDE_CODE_CLIENT_*`, `AWS_BEARER_TOKEN_BEDROCK` |

Set `user_context = true` to keep such settings; the file is then not checked.

A settings file that cannot be read or parsed, or whose content is not a JSON object, is not checked,
and the run says so in a `note:` line.

The tools in `tools/` start their sessions with the same defaults and run the same checks before their
first session: [tools/review_bench.py](../../tools/review_bench.py) both, before each case's session with
that case's configuration, and [tools/doc_audit.py](../../tools/doc_audit.py) the settings check only,
since its prompt has no checklist.

### `cache_ttl`

`cache_ttl = "5m"`, the default, makes those sessions write the 5-minute prompt cache instead of the
1-hour one a subscription uses otherwise (`FORCE_PROMPT_CACHING_5M=1` in the session's environment). A
cache write at 5 minutes costs less than one at an hour; the prompt and the answer are the same, and a
session's calls are seconds apart, so they still read what they wrote. `cache_ttl = "default"` adds
nothing: the engine's own default, or the user's environment, decides.
