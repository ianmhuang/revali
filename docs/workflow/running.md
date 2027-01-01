# Starting and following a run

How to start a run, what the commands print, the stages a run goes through and in which order it works. What a
run can end with is in [docs/workflow/results.md](results.md).

## Starting a run

`revali run` starts the run in a process of its own, prints its pid and returns; `revali wait` waits for the
result.

- `run` checks the working tree before it detaches. When preflight would refuse it (an uncommitted change
  outside `.revali/`, other than a NEEDS_INFO round's pending files), it prints the same `working tree is not
  clean` message with the paths and returns 1 without starting anything.
- That refusal is recorded as stage `error` with exit 1, so `wait` and `status` report it rather than the
  previous run's result.
- After an interrupted review round it leaves the check to the run itself, which first cleans up what that round
  left.
- On Windows the detached run starts every subprocess (git, gh, claude, wsl, the `lint` line and the `local`
  runner's steps) with `CREATE_NO_WINDOW`, so no console windows appear.

## Which run a line is about

Several sessions can run revali in different checkouts, so the output says which run it is about.

| What | Where it is printed |
|---|---|
| the working tree and the branch: `repo: <working tree root>  branch: <branch>` | the first line of `run`, `wait`, `status`, `reset`, `merge`, `stop`, `archive` and `clean`. `preflight` prints it only before a state file it cannot use; its own first line names the repo and branch otherwise |
| the pid of a live run | the `started revali run` line, `run`'s refusal while another run holds the branch or the tree, `wait`'s still-running line, `status`'s `running: yes`, and the line of `stop` |
| the revali that ran | preflight's first line, `repo <root>, branch <branch>, revali <build>` (in `logs/revali.log`, and in `logs/run.log` for a detached run), the `started revali run` line, and the history row's `revali_build` |

The build is the version plus `git describe --tags --always --dirty` of the checkout revali was loaded from:

- between releases, e.g. `0.3.0 (v0.3.0-27-g4fbdb4e)`
- a checkout at a release tag shows the tag alone, e.g. `0.4.0 (v0.4.0)`
- the version alone when that directory is not the root of a git checkout or git cannot describe it (git
  missing, timed out or failed)

## What `revali status` prints

The stage, the last message, the round / fix-cycle / cost counters and the PR, and these lines:

| Line | When | Also printed by |
|---|---|---|
| `cost per round: r1 $4.10, r2 $2.30`, then `; diagnosis $x` for the validation diagnoses and `; other $y` for reviewer sessions that ended without a round, when there are any | once the branch has a review round | READY TO MERGE, the `merge` summary |
| `tests: commit` or `tests: archive`, the mode its rounds run in, fixed for the branch ([docs/configuration/review.md](../configuration/review.md#changing-the-mode)) | once the branch has a review round | |
| `API key: <n> session(s), $<cost>` | any of the branch's sessions ran on the API key `[engines.claude] api_key_env` names | READY TO MERGE, the run's log |
| `tokens without a price: <n>` | any of them ran on an engine that reports tokens but no price | READY TO MERGE, the `merge` summary, the run's log |

In the run's log those two are `run:` lines before the timing line that ends each run.

## When the author tool ends the run

Some author tools end every process a command started once the command returns
([agy on Windows](../author-tools.md#agy-on-windows) does), the detached run with them. `run` has returned by
then and cannot tell.

- What you see: `wait` prints `error: the run (pid <n>) ended before it recorded anything` with a `hint:` line,
  removes the stale locks and returns 1, instead of `no revali run recorded for this branch` or the earlier
  run's result as this run's. `status` prints the same as a `running: no` line.
- How they know: the branch lock the run reserved names a pid that is gone, and the state file is missing or was
  last written before that lock was taken.
- What to do: run `revali run --foreground` (as a background command where the tool has them) and read its
  output in place of `wait`'s.

## Stages

The stage in `state.json` moves like this; `wait` returns the exit code of the stage a run ended in,
`status` prints the stage, and [docs/files/state.md](../files/state.md#stages) says what each one means:

```mermaid
stateDiagram-v2
    [*] --> preflight: revali run, preflight passes
    [*] --> needs_action: preflight refuses, exit 2
    [*] --> needs_human: fix cycles used up, exit 3
    preflight --> pr
    pr --> review
    pr --> validate: an APPROVE round not yet validated
    review --> validate: APPROVE
    validate --> ready_to_merge: PASS, exit 0
    review --> needs_action: CHANGES_REQUESTED or NEEDS_INFO, exit 2
    validate --> needs_action: FAIL, exit 2
    needs_action --> preflight: a fix or an answer, revali run
    ready_to_merge --> merged: revali merge, exit 0
    ready_to_merge --> closed: PR closed elsewhere, revali archive, exit 0
    error : error, exit 1, from any stage of a run
    stopped : stopped, exit 1, after revali stop
```

What the diagram leaves out:

- A pipeline error at any stage of a run (a red baseline, a change.md problem, the tree moved, an unexpected
  exception) ends in `error`, and `revali stop` ends a run in `stopped`.
- `preflight` is recorded once preflight has passed, so a run it refuses goes from the previous run's stage
  straight to `needs_action`, `needs_human` or `error`.
- `run --dry-run` ends at `preflight` with exit 0.
- A run that dies without recording a result keeps its last stage, and `wait` and `status` report it as died
  ([docs/workflow/results.md](results.md#a-run-that-stops-without-a-result)).
- `revali archive` records `merged` or `closed` from any stage once the branch has a PR.
- `revali merge` also merges from the stage a later run stopped in before its `pr` stage (`error`, `stopped`,
  `needs_action`, or `preflight` after `run --dry-run`) while HEAD is still the commit the last validation
  passed on ([docs/files/state.md](../files/state.md#stages)).

## The order of a run

A run goes preflight, PR, review, validate. Before the PR it checks these in order, and the first that refuses ends
the run:

1. the configuration, the engines and change.md
2. the working tree is clean
3. git tracks no file under the state directory
4. GitHub: gh is logged in, and the repository is your own
5. the branch has everything of `origin/<base>`
6. the sandbox of every listed platform can be reached
7. the diff size
8. the author's `selfcheck.md`
9. secrets in the diff
10. the project's `format` and `lint` lines
11. on the first pass of a branch, the baseline
12. on a later run: the mode of the tests, a new commit since
    the last review when a fix is due, the fix cycles

Nothing is fetched, pushed or sent to GitHub before step 4. `revali preflight` and `run --dry-run` leave out the
sandbox and the baseline, and print the `lint` line without running it. `revali preflight` also leaves out step 12;
`run --dry-run` does not.

### When git tracks the state directory

Preflight stops with exit 2 while git tracks any file under the state directory (`.revali/`, or `[paths]
state_dir`). It looks at the index and at HEAD, so it does not matter whether the branch committed the file, the
base already had it, or it is only staged. It lists the files (twenty, then a count) and says to run `git rm -r
--cached .revali` and commit.

- A removal staged but not committed is refused too, since the push would still carry the files.
- When the files came from the base, that commit removes them from the base at merge, and the next `git pull` in
  other checkouts deletes the tracked files of those old state directories (untracked files beside them stay).

### When the fetch fails

Step 5 begins with `git fetch origin <base>`. A fetch that fails is tried once more after a short pause:
worktrees of one repository share `refs/remotes/`, and of two fetches of the same ref at the same moment one
fails after the other has moved the ref. `revali merge` from a linked worktree retries its fetch of the base the
same way, and from the primary tree its `git pull --prune`.

When both attempts fail, preflight prints a note with git's error and compares against the local `<base>`, which
may be behind the remote.

### The baseline

The baseline is the existing suite on the commit preflight checked, in the sandbox. Preflight ends with it on
the first pass of a branch (no review round yet, not a dry run, not `kind: docs`) when the project has a test
command. `[validate] parallel_baseline` says when:

| Setting | When it runs |
|---|---|
| `parallel_baseline = true`, the default | it only starts in preflight and runs on while the PR stage and the round 1 reviewer run |
| `parallel_baseline = false` | inside preflight, before anything is pushed or paid for |

When it runs beside the reviewer:

- revali acts on the reviewer's answer (smoke run, test commit, push, PR comment) only once the baseline has
  passed, and `logs/revali.log` says when it is waiting for it.
- A baseline that fails stops the reviewer session, or discards its answer when it came first. The run ends with
  exit 1 and "branch is broken before review", with a line saying what became of the reviewer.
- A run that ends for any other reason while the baseline runs waits for it before exiting, so no sandbox
  session is left behind.

## One run per working tree

A working tree runs one pipeline at a time: `run` takes `.revali/tree.lock` next to the branch lock, and a second
`run` in the same checkout, on any branch, is refused with the running branch and pid.

- `wait --branch <b>` waits for another branch's run from wherever you are; `stop` stops the run of this working
  tree whatever branch is checked out.
- Two worktrees of one repository (`git worktree add`) have separate state directories and locks
  ([docs/workflow/worktrees.md](worktrees.md)).
- A run checks before spawning the reviewer, before committing its tests, before every push and
  before validation that the checked-out branch and HEAD are still its own. When another session moved them it
  stops with exit 1 (stage `error`) and commits and pushes nothing from that point.
