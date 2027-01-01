# Credentials and the API key switch

Which variables of your environment a session gets, and how to let a review go on with an Anthropic API
key when your subscription is at its usage limit.

## Credentials in the environment

A session, and every question preflight asks an engine's CLI, runs without the variables whose names say
they hold a credential, so the Reviewer cannot repeat your GitHub token in an answer or a test file.

A name counts when it has one of these between its underscores, in any case (`GH_TOKEN`, `NPM_TOKEN`; not
`MONKEY`): `TOKEN`, `KEY`, `APIKEY`, `SECRET`, `PASSWORD`, `PASSWD`, `PASSPHRASE`, `CREDENTIAL`,
`CREDENTIALS` or `PAT`. When that takes a `GIT_CONFIG_KEY_<n>` out, `GIT_CONFIG_COUNT` and every
`GIT_CONFIG_VALUE_<n>` go with it, since git stops on an incomplete set.

| Who | What it still gets |
|---|---|
| claude sessions | what Claude Code logs in with: names that start with `ANTHROPIC_`, `CLAUDE_CODE_` or `AWS_`, and `GOOGLE_APPLICATION_CREDENTIALS` |
| agy and codex sessions | none of them |
| any engine's sessions | the names in its `[engines.<name>] keep_env` (default empty; on Windows in any case, as the system reads them) |
| revali's own `git`, `gh` and lint commands, and the sandbox runs | your whole environment, as they need it |

Claude Code on Microsoft Foundry needs `keep_env` when it logs in through Azure's own variables, such as
`AZURE_CLIENT_SECRET`:

```toml
[engines.claude]
keep_env = ["AZURE_CLIENT_SECRET"]
```

- An entry that is not a variable's name is a configuration error whose message does not repeat it.
- Preflight names what each engine in use goes without, never a value: `claude sessions do not get these
  environment variables: GH_TOKEN ([engines.claude] keep_env)`. The tools in `tools/` print the same
  line.
- The variable that `api_key_env` names (next section) is on the `API key fallback:` line instead, and
  codex has a note of its own for the two OpenAI keys, which it never gets.
- The rule goes by names only: a credential in a variable of another name, or inside a value (a proxy URL
  with a password), reaches the sessions, and so does what the claude engine keeps.

## The API key switch

`[engines.claude] api_key_env` (default empty: off) is the name of an environment variable, not the key:
the variable holds an Anthropic API key. What happens with it:

1. Sessions start on the user's own login.
2. A session whose result is the subscription's usage limit runs again, once, with the key as
   `ANTHROPIC_API_KEY` in that session's environment only (`claude -p` uses that variable over a login
   whenever it is set).
3. Every later session of the same process, the rest of the `revali run` or of a tool's items, starts on
   the key.
4. The next run starts on the login again.

The key bills the Console organization it belongs to; the monthly API credits a Max or Ultra plan gives
its linked Console organization cover such sessions, by the plan's support pages.

| The case | What happens |
|---|---|
| a session on the key fails | it is not retried |
| the variable is unset or empty | preflight logs a note, and a usage limit stops the run as without the setting |
| the value is not a variable's name (a letter or underscore, then letters, digits or underscores, at most 64), such as the key itself pasted in | a configuration error whose message does not repeat it |

revali writes the variable's name in its logs and never its value. No session gets the variable under its
own name, `keep_env` or not, unless it is one the claude engine keeps (`ANTHROPIC_API_KEY`).

### Turning it on for a project

Each project switches it on for itself, in `revali.toml` inside its git directory. Git never tracks that
file, so there is nothing to commit and the working tree stays clean; revali reads it and never writes
it. On:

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

- All worktrees of a repository share the file. In a linked worktree `.git` is a file, not a directory:
  the one to edit is in the main working tree, and `git rev-parse --git-common-dir` prints its directory.
- A new clone starts without the file, so with the fallback off.
- [tools/doc_audit.py](../../tools/doc_audit.py) follows the file of the repository it audits;
  [tools/review_bench.py](../../tools/review_bench.py), whose cases run in temporary clones, follows that
  of the revali checkout it is in.

### What the file may hold

The file holds that one key. Anything else in it, a file that is not UTF-8 and one that is not valid TOML
are configuration errors:

| Command | With a broken file |
|---|---|
| `preflight`, `run`, `merge`, `release` | stop, for this project |
| `init`, `status`, `wait` | do not read it |
| `reset` | goes on, but leaves the reviewer's uncommitted test files, if there are any, for you to delete by hand, and says so |

`preflight` and `run` say which way the switch stands when the Reviewer or the diagnosis runs on the
claude engine: `API key fallback: on, from <NAME> (.git/revali.toml)`, or `off` with the reason.

### Not in the other two files

`api_key_env` is refused in `~/.revali/config.toml` and in the project's `revali.toml`, whatever its value
and under any `[engines.<name>]`. revali 1.2.0 and older read it from those two and ignore
`.git/revali.toml`. To move from them, when you update revali:

1. Delete `api_key_env` from both files. Left in `~/.revali/config.toml`, it stops every project on that
   configuration error.
2. Create `.git/revali.toml` as above in each project that should use the key.

### What it cost

The runs' summaries (`READY TO MERGE`, `revali status`, and a `run: API key` line before the
`run: timing` line that ends `run.log`; a `run:` line with the tokens without a price, when there are any,
comes between the two) count the branch's sessions on the key and what they cost.

When the session on the key reports no cost (a timeout), the login attempt's cost is still counted, and
the tools charge the key session its cap on top of it.
