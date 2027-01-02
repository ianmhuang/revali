# Commands

Every command and option, the exit codes, and what a run does step by step. Where Python 3 is
only `python3`, type `python3` for `python`.

## Usage

```
python <revali dir>/revali.py init [--author <tool>]   # once per project: write the missing revali.toml, CONVENTIONS.md, .github/release.yml, add the AGENTS.md block and each author tool's entry block (--author agy: GEMINI.md; codex needs none; the CLAUDE.md block for claude, which is the default when not run in a terminal; without --author init asks in a terminal), ignore the state directory in .gitignore
python <revali dir>/revali.py preflight [--base <b>]   # checks only (no lint, no sandbox probe, no baseline); fetches the base, commits and pushes nothing
python <revali dir>/revali.py run [--base <b>] [--reviewer-model <m>]   # detached (<m>: this run's reviewer); then:
python <revali dir>/revali.py wait --timeout 9m        # repeat until it returns other than 4; --timeout takes 30s, 9m, 1h or a number of seconds; --branch <b> for another branch's run
python <revali dir>/revali.py merge                    # after READY TO MERGE (docs/files.md, stages); waits for CI
python <revali dir>/revali.py run --dry-run | --foreground   # what a run would do, sending nothing | run in this process
python <revali dir>/revali.py status [--branch <b>]    # stage, last message, rounds, fix cycles, cost (per round, on the API key), PR
python <revali dir>/revali.py stop                     # kill this working tree's run, or record a run that died as stopped
python <revali dir>/revali.py reset                    # drop the branch's state.json, keep its review files; removes the reviewer's uncommitted test files a NEEDS_INFO or interrupted round left
python <revali dir>/revali.py clean <branch>           # delete a branch's state directory
python <revali dir>/revali.py archive [--branch <b>]   # record a PR merged or closed without revali merge, delete the merged local branch, archive its files
python <revali dir>/revali.py release <v> [--notes <line>] [--dry-run]   # on the pushed tip of the base branch (or of [project] release_branch), no check run failed or running (none: released with a note): tag v<v>, push it, publish the GitHub Release
python <revali dir>/revali.py badges                   # the README badges that fit the project and are missing, each a line to paste, and those that contradict it; changes no file
python <revali dir>/revali.py stats [--by month|version|model|kind] [--quality] [--since YYYY-MM-DD] [--repo <owner/name>]   # the run history per repository: first-try pass rate, rounds, cost; --by: per month, version, first Reviewer model or kind of change instead, with how the first rounds ended; --quality: one-round passes, causes of failed validations, tests, escaped bugs
python <revali dir>/revali.py version                  # the version; --version prints the same line
python <revali dir>/revali.py --verbose <command>      # echo every command revali runs (to the terminal; for a detached run, to logs/run.log)
```

## Exit codes

`0` done / ready to merge, `1` pipeline error (not a verdict), `2` the Developer must act (fix, rebase, answer a
question), `3` a human must decide, `4` (`wait` only) still running.

## The steps of a run

What a run does, in order: preflight (ending with the existing suite in the sandbox
as a baseline, by default running on alongside the next two steps), push + draft PR (its title and release label from change.md),
reviewer round (a headless session on the configured engine with the diff, change.md, the checklist, the documents related to the diff and the earlier reviewer tests it changes; writes tests into `test_dir`; the script
checks AC coverage, runs the project's `format` and `lint` lines over them, smoke-runs them, commits or archives them; a NEEDS_INFO round neither smoke-runs nor commits them), validation
(the new tests in the sandbox, plus the existing suite unless nothing but
the reviewer's test commits changed since the baseline ran it; failing new tests rerun on the base tip;
any failure gets a diagnosis (code, test or environment; the branch or the base), a base bug an issue), then
READY TO MERGE. Each stage's and each sandbox session's seconds go to the log and the history row. Every result lands in
`.revali/<branch>/` (`review-<n>.md`, `tests.md`, `diagnose-<n>.json` on a FAIL, or `diagnose-<n>-<platform>.json` per
failing platform when several are listed, `<n>` there being the validation's number, not the round's; `logs/`) and as PR comments (summaries when the repository is not private).
