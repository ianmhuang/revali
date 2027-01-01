# Every key

Each key of [defaults.toml](../../defaults.toml) with its default, one table per section. Set a key in
`revali.toml` for a project or in `~/.revali/config.toml` for your machine
([which file wins](../configuration.md#the-three-files)). An empty value (`""`, `[]`, `{}`) means
none, or what the row says. Three keys that file does not hold are in [the last
table](#keys-that-are-not-in-defaultstoml).

## `[project]`

More in [Keys for the whole project](../configuration.md#keys-for-the-whole-project) and
[Lint and format](../configuration.md#lint-and-format).

| Key | Default | What it does |
|---|---|---|
| `base_branch` | `""` | the branch a change is reviewed against and merged into; empty: the repository's default branch |
| `release_branch` | `""` | the branch `revali release` tags; empty: the base branch |
| `platforms` | `["linux"]` | where the tests run: `linux`, `windows` or both, each with a `[validate.<name>]` table |
| `lint` | `""` | a shell line that has to pass before the review, also over the Reviewer's tests |
| `format` | `""` | a shell line with `{files}` that formats the Reviewer's tests |
| `test_dir` | `"tests"` | where the Reviewer writes its tests |
| `test_file_pattern` | `"test_review_{topic}.py"` | the names of its test files |
| `test_guide` | `""` | a document that tells the Reviewer how tests are added |
| `change_source` | `"manual"` | reserved |
| `context_files` | `[]` | reserved |

## `[review]`

More in [What the Reviewer sees](../configuration.md#what-the-reviewer-sees),
[Where the review files go](../configuration.md#where-the-review-files-go) and
[Models](../configuration.md#models).

| Key | Default | What it does |
|---|---|---|
| `engine` | `"claude"` | the CLI that runs the Reviewer: `claude`, `agy` or `codex` |
| `model` | `"auto"` | the Reviewer's model; `auto`: one tier above the Developer's, up to `reviewer_top` |
| `fallback_model` | `"auto"` | the model when that one is busy; `auto`: none, the run stops |
| `effort` | `"auto"` | the effort level; `auto`: the engine's level for the model |
| `max_fixes` | `2` | fix cycles before a human decides |
| `max_diff_lines` | `800` | a larger change is refused before the review |
| `budget_usd` | `2.0` | what one session may cost |
| `budget_tokens` | `0` | tokens one session may use; above 0 on agy and codex, 0 on claude |
| `timeout_min` | `20` | minutes one session may take |
| `checklist` | `"CONVENTIONS.md"` | the project's rules for the Reviewer |
| `checklist_builtin` | `""` | a file in place of revali's own checklist |
| `prompt` | `""` | a file in place of revali's review prompt |
| `schema` | `""` | a file in place of revali's schema for the answer |
| `exclude` | `[]` | files the review leaves out |
| `doc_roots` | `["README.md", "CONVENTIONS.md", "AGENTS.md", "CLAUDE.md"]` | where the search for documents that concern the change starts; empty: off |
| `doc_map_max` | `100` | documents the map in the prompt lists at most |
| `tests` | `"commit"` | `commit` the Reviewer's tests, or `archive` them outside the repository |
| `user_context` | `false` | whether sessions load your own agent settings and instructions too |
| `cache_ttl` | `"5m"` | the prompt cache sessions write; `default`: the engine's own choice |
| `selfcheck` | `false` | whether the Developer has to write a self-check before round 1 |
| `selfcheck_min_lines` | `300` | smaller changes need none |
| `strategy` | `"prompt"` | reserved |
| `small_max_lines` | `50` | reserved |
| `security_paths` | `[]` | reserved |

## `[validate]`

More in [Validation](../configuration.md#validation). `engine`, `model`, `effort`, `budget_usd`,
`budget_tokens`, `prompt` and `schema` are for the session that diagnoses a failure.

| Key | Default | What it does |
|---|---|---|
| `engine` | `"claude"` | the CLI that runs the diagnosis |
| `model` | `"auto"` | its model; `auto`: one tier below the Developer's |
| `fallback_model` | `"auto"` | the model when that one is busy; `auto`: the tiers below it |
| `effort` | `"auto"` | as in `[review]` |
| `budget_usd` | `1.0` | what one diagnosis may cost |
| `budget_tokens` | `0` | as in `[review]` |
| `prompt` | `""` | a file in place of revali's diagnosis prompt |
| `schema` | `""` | a file in place of revali's schema for its answer |
| `reuse_baseline` | `true` | skip the existing suite when only the Reviewer's tests were added since it ran |
| `guard_tests` | `[]` | your tests that check the test files; they run beside the Reviewer's |
| `parallel_baseline` | `true` | run the existing suite during the review, not before it |
| `rerun_on_base` | `true` | run the Reviewer's tests on the base too when they fail |
| `issue_on` | `true` | open a GitHub issue for a bug the base already had |
| `issue_assignee` | `"author"` | who gets that issue: `author`, the PR's author, or empty, nobody |
| `issue_template` | `""` | a file in place of revali's text for it |

## `[validate.platform]`

The defaults for every platform; a platform's own table is `[validate.linux]` or
`[validate.windows]`. More in [docs/sandbox.md](../sandbox.md).

| Key | Default | What it does |
|---|---|---|
| `runner` | `"wsl"` | where the tests run: `wsl`, `ssh` or `local` |
| `setup` | `""` | the command that prepares the sandbox |
| `build` | `""` | the command that builds the project |
| `test` | `""` | the command that runs the existing suite |
| `new_test` | `""` | the command that runs the Reviewer's tests, usually with `{files}`; required for each platform |
| `command_timeout_min` | `15` | minutes each of these commands may take |
| `distro` | `"Ubuntu"` | wsl: the distribution |
| `wsl_retries` | `2` | wsl: how often a call is repeated that failed for a passing reason |
| `wsl_retry_wait_s` | `30` | wsl: seconds before each repeat |
| `wsl_transient_errors` | `["Wsl/Service/WSAETIMEDOUT"]` | wsl: the texts that mark such a failure |
| `host` | `""` | ssh: the machine; required there |
| `transfer_timeout_min` | `10` | ssh: minutes one copy of files may take |
| `connect_timeout_s` | `15` | ssh: seconds to connect; wsl: each check before the run gets 60 more |
| `max_procs` | `4096` | wsl and ssh: processes and threads the user may have; 0: no limit |
| `sandbox_dir` | `"~/.revali/sandbox"` | wsl and ssh: where the sandbox is, on that system |
| `network` | `false` | reserved |
| `check_name` | `""` | reserved |

## `[merge]`

More in [Required CI checks](pull-requests.md#required-ci-checks).

| Key | Default | What it does |
|---|---|---|
| `method` | `"squash"` | how the PR is merged: `squash`, `merge` or `rebase` |
| `wait_for_checks` | `true` | wait for CI before the merge |
| `checks_timeout_min` | `30` | minutes to wait for it |
| `required_checks` | `[]` | CI checks that must have passed, by name |
| `auto_merge` | `false` | reserved |

## `[pr]`, `[docs]` and `[badges]`

More in [Checks, labels, badges and document length](pull-requests.md).

| Key | Default | What it does |
|---|---|---|
| `[pr] release_labels` | `["major", "minor", "patch", "docs", "internal", "skip-changelog"]` | the labels revali keeps in step on a PR; empty: off |
| `[pr] kind_labels` | `{ feature = "minor", fix = "patch", docs = "docs" }` | the label each `kind` of change gets |
| `[pr] collapse_headings` | `["Internal Changes"]` | sections of the release notes that are published folded |
| `[docs] check` | `true` | name new text in Markdown files that is too long to read |
| `[badges] check` | `false` | name README badges that do not match the project |
| `[badges] skip` | `[]` | badges never to name |
| `[badges] tools` | `[]` | AI tools to suggest a badge for |

## `[paths]`

| Key | Default | What it does |
|---|---|---|
| `state_dir` | `".revali"` | where a branch's review files are, in the repository |
| `logs_dir` | `"logs"` | where its logs are, in the branch's directory |
| `archive_dir` | `"archive"` | where they go after the merge, under `~/.revali/`; empty: they are deleted |
| `history_file` | `"history.jsonl"` | the record of all runs, under `~/.revali/`; only in `~/.revali/config.toml` |
| `write_retry_s` | `2.0` | seconds to wait for a file another command has open |

## `[engines.<name>]`

One table per engine. More in [Models](../configuration.md#models),
[The agy engine](../configuration.md#the-agy-engine) and
[The codex engine](../configuration.md#the-codex-engine).

| Key | claude | agy | codex | What it does |
|---|---|---|---|---|
| `tiers` | `["haiku", "sonnet", "opus", "fable"]` | `["gemini-helium", "gemini-4-carbon", "gemini-4-neon"]` | `["gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.3-astra"]` | the models `auto` picks from, weakest first |
| `reviewer_top` | `"opus"` | `""` | `""` | the highest one `auto` gives the Reviewer; empty: the last |
| `retired_tiers` | `[]` | `["gemini-4-hydrogen"]` | `[]` | models that left `tiers` |
| `effort` | `"high"` | `"high"` | `"high"` | the level `auto` stands for |
| `tier_effort` | `{}` | `{ "gemini-4-carbon" = "medium" }` | `{}` | models with another level |
| `keep_env` | `[]` | `[]` | `[]` | environment variables sessions get although their names say they hold a credential |
| `helper_prefix` | `"claude-haiku"` | `""` | `""` | the start of the names of helper models, which do not count as the session's model |
| `api_key_env` | `""` | `""` | `""` | the variable with an API key for when the usage limit is hit; only in `.git/revali.toml`, and only for claude |

## Keys that are not in defaults.toml

| Key | File | What it does |
|---|---|---|
| `checklist` | `~/.revali/config.toml`, above every section | your own review rules, a file the Reviewer reads in every project, after revali's checklist and before the project's CONVENTIONS.md |
| `history_path` | `~/.revali/config.toml`, above every section | the record of all runs, as a full path; wins over `[paths] history_file` |
| `[project] config_version` | `revali.toml` | the version of the configuration the file was written for; has to be `1`, which is also what a file without it gets |
