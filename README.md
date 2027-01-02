<div align="center">

# revali

[![test](https://github.com/ianmhuang/revali/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/ianmhuang/revali/actions/workflows/test.yml)
[![release](https://img.shields.io/github/v/release/ianmhuang/revali)](https://github.com/ianmhuang/revali/releases/latest)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue?logo=python&logoColor=white)](#requirements)
[![dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)](#requirements)
[![platform: Linux, Windows, macOS](https://img.shields.io/badge/platform-Linux%20%7C%20Windows%20%7C%20macOS-lightgrey)](.github/workflows/test.yml)

[![Claude Code](https://img.shields.io/badge/Claude%20Code-D97757?logo=claude&logoColor=white)](https://code.claude.com/docs/en/overview)
[![Codex](https://img.shields.io/badge/Codex-412991)](https://developers.openai.com/codex/cli)
[![Antigravity](https://img.shields.io/badge/Antigravity-4285F4?logo=googlegemini&logoColor=white)](https://antigravity.google)

[Requirements](#requirements) · [Getting started](#getting-started) · [Commands](#commands) ·
[Documentation](#documentation) · [License](#license)

</div>

Review, validate, merge: a headless pipeline for feature branches on your own GitHub
repositories. An independent AI session reviews the branch against its acceptance criteria and
writes the acceptance tests, a sandbox runs them with the existing suite, and the merge waits
for the result.

- **Developer**: your authoring session (Claude Code, agy, Codex, or you). Writes the acceptance
  criteria, implements once you approve them.
- **Reviewer**: a separate headless session. Sees the diff and the criteria, not the
  Developer's session, so nobody grades their own work.
- **Validator**: a sandbox run of the tests. On a failure, a diagnosis session says whether the
  code, the test or the environment is at fault.

```mermaid
sequenceDiagram
    actor U as You
    participant D as Developer
    participant R as revali
    participant B as Reviewer
    participant V as Validator

    D->>U: acceptance criteria
    U-->>D: approve
    D->>D: implements, commits
    U->>D: /revali
    loop until approved and passing (max 2 fix cycles, then you decide)
        D->>R: revali run
        R->>R: checks, push, draft PR
        R->>B: diff and criteria
        B-->>R: findings, acceptance tests
        opt approved
            R->>V: new tests and existing suite
            V-->>R: pass, or a diagnosis of the failure
        end
        R-->>D: READY TO MERGE, or what to fix
    end
    U->>D: merge
    D->>R: revali merge (waits for CI)
```

You make three decisions: approve the acceptance criteria, ask for the review (`/revali`), and
merge. The rest is automatic; [docs/overview.md](docs/overview.md) has it in detail, role by role.

Status: package version 2.1.0 ([CHANGELOG.md](CHANGELOG.md)). Verified end to end on a private
GitHub repository with real Reviewer sessions and real WSL and ssh sandboxes (the record is in
[docs/sandbox.md](docs/sandbox.md)); revali reviews its own changes on this public one.

## Requirements

- Python 3.11+ (standard library only; where Python 3 is only `python3`, type `python3` for
  `python` in the commands below), git, and the GitHub CLI after `gh auth login`
- The command line tool of the Developer, and the CLI for the engine the project configures for
  the review and the diagnosis, both on PATH and logged in:

  | | As the Developer | As the Reviewer and diagnosis |
  |---|---|---|
  | Claude Code (`claude`) | yes | yes, the default |
  | Antigravity CLI (`agy`, Gemini models) | yes | yes, as the fallback when Claude is not available |
  | Codex CLI (`codex`, GPT models) | tried on Windows only | yes; it grades more findings too high than Claude does |

  As the Reviewer, agy and Codex also need `budget_tokens`
  ([docs/configuration/models.md](docs/configuration/models.md#budget_tokens)). The Reviewer is Opus by default: it caught as many
  known bugs as Fable at a third of the price ([docs/model-comparison.md](docs/model-comparison.md)).

- A place to run the tests: WSL on a Windows host (`runner = "wsl"`, the default), another
  machine over ssh (`runner = "ssh"`), or a local git worktree (`runner = "local"`), which gives
  no isolation ([docs/sandbox.md](docs/sandbox.md))
- CI runs the suite on Linux, Windows and macOS hosts; no real review has run on macOS yet

## Getting started

Read [what revali does to your repository](docs/side-effects.md) before the first run: it
pushes your branch, opens a PR and comments on it.

1. Install revali once, at the newest release tag, and link its skill ([every step, for each
   system](docs/getting-started.md); [agy and Codex](docs/author-tools.md)):

   ```
   git clone https://github.com/ianmhuang/revali <revali dir>
   git -C <revali dir> checkout v<version>
   ```

2. Set up each project once, in its repository. Then edit the test commands in `revali.toml`
   and commit ([project setup](docs/getting-started.md#project-setup)):

   ```
   python <revali dir>/revali.py init
   ```

3. Ask your agent for a change. Approve the acceptance criteria it writes; then it implements.
4. Type `/revali`. The agent runs the review, and fixes or answers what it finds.
5. At READY TO MERGE, tell the agent to merge.

[Back to top](#revali)

## Commands

The agent runs these for you. By hand, each starts with `python <revali dir>/revali.py`.

| Command | What it does |
|---|---|
| `preflight` | the checks only; commits and pushes nothing |
| `run` | starts the review and validation in the background |
| `wait` | waits for the run and returns its exit code |
| `status` | stage, rounds, cost and PR of the branch |
| `stop` | ends the run |
| `merge` | after READY TO MERGE: waits for CI and merges |

Exit codes: `0` done / ready to merge, `1` pipeline error (not a verdict), `2` the Developer
must act, `3` a human must decide, `4` (`wait` only) still running.
[docs/commands.md](docs/commands.md) has every option, and what a run does step by step.

[Back to top](#revali)

## Documentation

- [docs/overview.md](docs/overview.md): what revali does, the roles, the detailed diagram
- [docs/getting-started.md](docs/getting-started.md): installing revali at a release tag, setup
- [docs/author-tools.md](docs/author-tools.md): agy and Codex as the author
- [docs/workflow.md](docs/workflow.md): acceptance criteria, the stages of a run, several agents
- [docs/commands.md](docs/commands.md): every command and option
- [docs/configuration.md](docs/configuration.md): every key, models, platforms, release labels
- [docs/faster-ci.md](docs/faster-ci.md): what to do when merges wait long for your CI
- [docs/model-comparison.md](docs/model-comparison.md): which model suits which role; the numbers:
  [docs/model-measurements.md](docs/model-measurements.md), [docs/model-measurements-more.md](docs/model-measurements-more.md)
- [docs/sandbox.md](docs/sandbox.md): where the tests run
- [docs/files.md](docs/files.md): every file revali reads or writes
- [docs/side-effects.md](docs/side-effects.md): every git and GitHub action revali takes
- [docs/releasing.md](docs/releasing.md): making a release, and release notes for your project
- [docs/development.md](docs/development.md): the tests and tools for working on revali itself
- [bench/README.md](bench/README.md): how often the Reviewer finds known bugs
- [skill/SKILL.md](skill/SKILL.md): the skill behind `/revali`;
  [templates/AGENTS-snippet.md](templates/AGENTS-snippet.md) and an entry block such as
  [templates/CLAUDE-snippet.md](templates/CLAUDE-snippet.md) make an agent follow it unasked

## License

MIT, see [LICENSE](LICENSE).

[Back to top](#revali)
