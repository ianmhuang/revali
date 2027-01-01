# The codex engine

Reviewing or diagnosing with the Codex CLI and a GPT model, on a ChatGPT login. Each key with its default
is in [docs/configuration/keys.md](keys.md#enginesname).

`engine = "codex"` in `[review]`, `[validate]` or both turns it on. It needs:

- `codex` on `PATH` (or `REVALI_CODEX_CMD`)
- `budget_tokens` above 0 for the role (3000000 is a value to start from, as on agy)
- one login of its own:

```powershell
$env:CODEX_HOME = "$HOME\.revali\codex"      # PowerShell
New-Item -ItemType Directory -Force $env:CODEX_HOME
codex login
Remove-Item Env:CODEX_HOME
```

```bash
mkdir -p ~/.revali/codex && CODEX_HOME=~/.revali/codex codex login      # Linux, macOS
```

## Its models

`[engines.codex] tiers` (default `["gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.3-astra"]`, weakest
first) follows OpenAI's own order, and every tier runs at effort `high`. `auto` gives a Claude developer a
`gpt-6.3-astra` Reviewer and a `gpt-6.2-sol` diagnosis.

In revali's comparison ([docs/model-measurements.md](../model-measurements.md#reviewer)):

| Reviewer | Known bugs caught, of 54 | Findings graded too high, per review |
|---|---|---|
| `gpt-6.3-astra` | 49 | 2.0 |
| `gpt-6.2-sol` | 47 | 2.6 |
| `claude-opus-5-6` | 50 | 0.11 |
| `claude-fable-5-2` | 46 | 0.22 |

`[engines.codex] helper_prefix` and `[engines.codex] api_key_env` are empty and unused.

## The session's home and login

| `user_context` | The home directory | The `AGENTS.md` in it |
|---|---|---|
| `false` | one of revali's own, `codex` under revali's user directory (`~/.revali/codex`) | preflight stops when there is an `AGENTS.md` or `AGENTS.override.md` with content, since Codex reads it into every session and has no switch for it |
| `true` | yours (`CODEX_HOME`, else `~/.codex`) | is read |

- The project's `AGENTS.md` is read either way. A `.codex/` directory in the repository is not loaded.
- A session does not load the home's `config.toml`, but for `cli_auth_credentials_store`: write
  `cli_auth_credentials_store = "keyring"` there before the login to keep the login out of a plain file.
- Preflight's own questions to Codex, the try of the sandbox included, do load it, since those commands
  have no switch for it. So with `user_context = true` a setting of yours can make them answer differently
  from what a session gets.
- `OPENAI_API_KEY` and `CODEX_API_KEY` are taken out of a session's environment, and a home logged in with
  an API key counts as not logged in: a session never bills one. Preflight stops when `[engines.codex]
  keep_env` names one of them.

## What a session may do

Codex reads files by running shell commands, so its sandbox is what limits a session, not a list of
commands:

| | Allowed |
|---|---|
| reading | the repository (from a worktree also the main repository's `.git`), and what the system needs to run a program |
| writing | only `[project] test_dir`; the diagnosis nothing |
| network, web search | no |

git runs without the user's own configuration, which is outside. On Windows the sandbox needs
Codex's `prefer_mxc` feature, which 0.179.0 calls under development.

### What is turned off

The sandbox holds Codex's shell and file edits, not its other tools, and with a ChatGPT login those include
over a hundred that act on the account (a web site can be published with them). So a session runs with
these turned off: the account's connectors (`apps`), plugins, hooks, image generation, browser and computer
use, goals and sub-agents.

- Preflight stops when Codex leaves one of them on or no longer knows its switch.
- A session that all the same calls an MCP tool, a web search or a sub-agent is stopped and its answer is
  not used.
- The model can still run JavaScript inside Codex; it has no files, network or modules there.

### What preflight tries

`preflight`, `run --dry-run` and `run` try the sandbox first, without a model, and stop with exit 1 when it
does not hold:

| What is tried | It has to |
|---|---|
| git and a file of the repository | be readable |
| a file in the system's temporary directory, in revali's user directory and in the Codex home | not be readable |
| writing a file | work in `test_dir` and not beside it |

The network is not tried. While a run is working in the same tree, `revali preflight` leaves the try out and
says so. The three commands stop too when `codex` or the login is missing, or when Codex does not list the
session's model at its effort. The run log notes Codex's version.

## Its limits

- Where `codex` is a batch file, as npm installs it on Windows, preflight stops on a repository, `test_dir`,
  temporary directory, revali user directory or Codex home whose path holds one of `& | < > ^ %`, which
  cmd.exe would act on.
- Codex tells a session's tokens at its end only, so nothing stops a session that passes `budget_tokens`: its
  answer is kept and the run log says by how much it went over. `[review] timeout_min` is what ends a session
  that runs on.
- A usage limit and a model at capacity are recognised by Codex's words, read in the source of 0.179.0 and
  not yet met in a real session.
- A session that Codex moves to another model is stopped and its answer is not used.
- `cache_ttl` has no effect (preflight notes `"5m"`), and there is no fallback model.
- Checked with codex 0.179.0 on Windows and, the sandbox only, in WSL. Not checked: macOS, and a Codex
  installed on Linux by other means than npm.
