# revali project conventions

Read by the author session (via [AGENTS.md](AGENTS.md)) and by the revali reviewer.
Things a linter cannot check; formatting is not listed.

## Structure
- `revali/` is standard-library only (Python 3.11+: `tomllib`, `subprocess`,
  `json`, `re`). No third-party imports anywhere in the package.
- One stage per module (`preflight`, `pr`, `review`, `validate`, `merge`),
  orchestrated by `pipeline.py`; runners sit behind the `Runner` interface in
  `runners.py`; every Reviewer / diagnosis session goes through an `Engine`
  in `revali/engines/` ([revali/engines/claude.py](revali/engines/claude.py) is the only place that
  knows a `claude` flag, [revali/engines/agy.py](revali/engines/agy.py) the only one that knows
  an `agy` flag; no code outside `agy.py`, `agy_hook.py`, the two lines of
  [revali/engines/__init__.py](revali/engines/__init__.py) that register it, the
  `[engines.agy]` table, the agy stub and their tests names agy, so removing them leaves the
  rest running; `codex.py` beside them stands in the same way for
  `codex`, with its two lines, its table, its stub and its test file; what more than one engine
  does the same way is in [revali/engines/base.py](revali/engines/base.py), and no engine module
  imports another's); author tools are one table, `AUTHOR_TOOLS` in
  [revali/project_init.py](revali/project_init.py): the `agy` row there, its template
  [templates/GEMINI-snippet.md](templates/GEMINI-snippet.md) and their tests are the other
  places that name agy, and
  removing them leaves `revali init` running for the other tools, as removing the `codex` row
  (it has no template) and its tests does; every
  external executable revali starts on the host (git, gh, claude, agy, codex, wsl, ssh, scp) is
  resolved by `procs.resolve` so tests can replace it with
  `REVALI_<NAME>_CMD`. The exceptions are `taskkill` on Windows, the platform
  shell that runs the configured command lines, and the Python interpreter
  that starts the detached run. Programs run inside a wsl or ssh sandbox
  (`bash`, `git`, `timeout`, `wslpath`) are named as written; tests replace
  `wsl` or `ssh` instead.
- Exit codes are fixed: 0 ok / ready, 1 pipeline error, 2 the author must
  act, 3 a human must decide, 4 (`wait` only) still running. A new failure
  must map onto one of these, not add a code.

## Style
- Formatting is black's, lint is ruff's ([pyproject.toml](pyproject.toml)); revali's own
  `[project] lint` line runs both. The preflight of `revali run` runs that line and stops
  with exit 2 on a failure (`revali preflight` and `run --dry-run` print the line and do
  not run it), and the reviewer's test files must pass it before they are committed, so neither the
  author nor the reviewer spends a round on style. The reviewer does not comment on what
  they check.

## Behaviour changes
- Every behaviour change ships with a test in `tests/` built on
  `tests/helpers.RepoCase` (fake `gh` / `claude` / runner, real `git`).
- A change to the reviewer's prompt as revali renders it, its schema or a checklist (a file
  under `prompts/`, `schemas/` or `checklists/`, or the code that fills the prompt) bumps
  `PROMPT_VERSION` in [revali/__init__.py](revali/__init__.py); changing the state file layout
  bumps `STATE_VERSION`.
- Existing tests are not weakened to make a change pass; if an assertion
  must change, the change description says why.

## Test time
CI runs the whole suite on three systems for every push, and most of that time goes into
starting git, the fakes and revali itself. So, for the author's and the reviewer's tests alike:
- Call the function when the process itself is not what is tested. Start revali or a fake as
  a process only for what shows in a real one: exit codes, output, locks, detaching.
- Do not sleep through a wait. Patch its window to a fraction of a second, or wait for the
  condition.
- Build a fixture that no test of a class changes once, in `setUpClass`.
- [tests/test_time_budget.py](tests/test_time_budget.py) fails when the recorded time of the
  suite's tests is over `BUDGET_S`, and its message says what to do. Raising `BUDGET_S` needs
  the user's approval. The recorded time leaves out class and module fixtures, so keep
  `setUpClass` cheap yourself: the budget does not notice it.

## Interfaces
- CLI flags, `revali.toml` keys, exit codes, and the files under
  `.revali/<branch>/` are public interface: a change updates the page
  under `docs/` that describes it ([docs/commands.md](docs/commands.md) for the command
  list), or [README.md](README.md) for the status line and the everyday commands (and
  `templates/` when a key is involved), in the same change. Which changes to them make a
  release major is in [docs/releasing.md](docs/releasing.md#making-a-release), step 3.
- Every git or GitHub side effect the tool performs is listed in
  [docs/side-effects.md](docs/side-effects.md).

## Portability
- Runs on the Windows host (PowerShell / Git Bash) and inside WSL or Linux:
  no absolute paths, no user names, and a platform-only tool in `revali/` only
  behind a platform check (`taskkill`, `msvcrt` / `fcntl`, `windll`) or a
  configuration choice that preflight checks (the wsl runner).
  CI ([.github/workflows/test.yml](.github/workflows/test.yml)) runs the suite on Linux,
  Windows and macOS on every push, and lint on one Linux job, and `revali merge` waits for
  it.
- What a user may want to change lives in [defaults.toml](defaults.toml), not in code:
  models, budgets, the stage and platform timeouts, paths. Internal timeouts and
  margins (the `gh` and `git` calls, the runner's session margins, the cancel margins of
  `procs.run`), the default of
  `wait --timeout` and the fixed file names (`state.json`, `change.md`, `tests.md`,
  `config.toml`, ...) stay in code.
- Files revali writes are read with `newline=""` and written with `newline="\n"` (LF);
  the exceptions are `logs/run.log`, the detached run's standard output, which takes the
  platform's line ending (CRLF on Windows), the block `revali init` appends to an existing
  AGENTS.md or author tool's entry file, which takes that file's line ending (CRLF when
  the file has it), the agy hook's read of the policy file revali wrote for it (JSON), and the
  reads of the wsl retries record, of what the sandbox writes to `logs/` (step logs,
  `<label>.results`, `<label>-script.log`) and of the project's Markdown documents for
  the documentation graph ([revali/docgraph.py](revali/docgraph.py)), which run in text
  mode, so a CRLF the sandbox wrote reads as LF, and strip line endings where they split
  lines.
  Subprocesses use UTF-8 with `errors="replace"`.
- Prompts, schemas, comments, commit messages, and docs are in English.
