# What a run does to the repository and the PR

What `revali run` changes outside the Reviewer's test files, grouped by topic. The test files are in
[docs/side-effects/test-files.md](test-files.md), the comments and issues in
[docs/side-effects/comments-issues.md](comments-issues.md).

## Before the review

- appends the state directory (`.revali/`) to `.gitignore` and commits that, unless `git check-ignore` says
  the directory is already ignored by any rule. To keep the line out of the tracked `.gitignore`, put
  `.revali/` in `.git/info/exclude` (or your global excludes file) before the first run
- in preflight, `git fetch origin <base>` (tried once more when it fails), which updates
  `refs/remotes/origin/<base>`, shared by every worktree of the repository, and `FETCH_HEAD`

### One run per working tree

A run holds the lock `.revali/tree.lock` for its whole length, so a second `run` in the same checkout is
refused whatever branch it is on. `merge` holds the same lock while it checks out the base branch and pulls.

Before it spawns the reviewer, commits its tests, pushes, and validates, the run checks that the checked-out
branch and HEAD are still its own. Otherwise it stops with exit 1 (stage `error`), and commits and pushes
nothing from that point.

### In revali's own checkout

When revali runs from a git checkout, each `run`, `preflight`, `merge`, `archive` or `stop` process calls
`git describe --tags --always --dirty` there once, for the build named in the logs and the history row.

The refresh behind `--dirty` takes that checkout's `.git/index.lock` for a moment and may write its index back
(stat data only, no content changes). A `git add`, `commit` or `pull` you run in that checkout at the same
moment can fail with `index.lock: File exists` and works when repeated.

### The try of Codex's sandbox

With a role on the codex engine, every preflight (`preflight` and `run --dry-run` included) tries Codex's
sandbox. It writes a file named `revali-probe-<id>` to the system's temporary directory, `~/.revali/` and the
Codex home, and one through the sandbox to `test_dir` (made when missing), and removes them, and that
directory, right after. `revali preflight` leaves this out, with a note, while a run is working in the same
tree. Codex itself keeps its login, logs and caches in that home
([docs/configuration/codex.md](../configuration/codex.md)).

## Pushing and the draft PR

| When | Command | If it fails |
|---|---|---|
| preflight has passed | `git push -u origin <branch>` | the run ends with exit 1 |
| after the push, when there is no open PR | `gh pr create --draft` | the run ends with exit 1 |
| a round has committed the Reviewer's test files (not in [archive mode](test-files.md#in-archive-mode)) | `git push -u origin <branch>` again | the run ends with exit 1 |
| when a review on an open PR or a validation starts, after a round that asks something of the author, after a validation, and when the run stops or fails after preflight | `gh pr edit <n> --body-file <file>`, [the result and the status table](comments-issues.md#the-text-of-the-pr) in the PR body | a warning |
| a validation has passed | `gh pr ready <n>`, which takes the PR out of draft | a warning |

The last two only report. A failure of either, a `gh` that times out or cannot be started included, is a
warning in the log and the run goes on. A dry run does none of the five.

With `[validate] parallel_baseline` (the default) the push happens while the baseline is still running. A
branch whose existing suite fails can then be left pushed with its draft PR open; the run still ends with
exit 1, "branch is broken before review", and no review round. With `parallel_baseline = false` a failing
baseline stops the run before anything is pushed.

### When the push is forced

`git push --force-with-lease` instead of a plain push on the first push after the branch's history was
rewritten: in the default commit mode when the reviewer's test commits are no longer in HEAD (a rebase or
reset; the review starts over from round 1), and in [archive mode](test-files.md#in-archive-mode). A rejected
push ends the run with exit 1.

## The self-check file

Before every Reviewer session (not in a dry run) revali moves your `.revali/<branch>/selfcheck.md`, when
there is one, out of the repository to `~/.revali/held/<key>/`, so the Reviewer's tools do not find it in the
working tree ([docs/files/branch.md](../files/branch.md#the-self-check)).

| Then | What happens to it |
|---|---|
| the move fails, or `REVALI_HOME` is inside the repository | the run ends with exit 1 before the session starts |
| `merge`, `archive` | it goes back into `.revali/<branch>/` before that directory is archived or deleted; one that cannot be put back is deleted and named in the output |
| `clean` | it is deleted |

## The worktrees of the local runner

With `runner = "local"` each sandbox session (baseline, the reviewer's smoke run, validation, the base rerun)
runs in a worktree of its own:

1. `git worktree add --detach` of the commit into a temporary directory, registered in your repository's
   `.git`
2. when the session ends, `git worktree remove --force` and `git worktree prune`; a failed cleanup is logged
   and never stops the run

## Title, labels and format

### The PR's title

When a run reuses an open PR whose title differs from change.md's `title`: `gh pr edit <n> --title <title>`,
since a squash merge takes the PR title as the commit subject on the base branch. A failure is a warning in
the log and the run goes on. A title changed on GitHub by hand is overwritten the same way: change.md is the
source.

### Its release label

With `[pr] release_labels` not empty (the default), after the PR is opened or reused: `gh pr edit <n>
--add-label <label> --remove-label <others>`, so that of the labels in `release_labels` the PR carries exactly
the one change.md asks for (`release:`, else `[pr] kind_labels` for its kind), or none of them when it asks
for none.

| The case | What happens |
|---|---|
| other labels | are left alone |
| a label of the list set by hand | is overwritten the same way |
| the repository lacks the label (`gh api repos/{owner}/{repo}/labels/<label>` answers 404) | it is first created with `gh label create <label> --description "Release notes group (set by revali)"` |
| a command fails | a warning in the log, and the run goes on |
| a dry run | only names the label |

### The formatter

After each reviewer attempt, just before the lint line, revali runs `[project] format` on the host, and only
over the files under `test_dir` that differ from HEAD then (`{files}`): those the reviewer wrote or changed in
the attempt, and with `[review] tests = "archive"` also the earlier rounds' files placed back for the round.
The formatter rewrites them in place, uncommitted. An empty `format` line skips this.

### The lint line

revali runs `[project] lint` a second time after the reviewer has written its test files, over the working
tree with those files in it. Preflight ran the same line before the reviewer started, so a failure now is the
reviewer's files.

On a failure the reviewer is sent back with the command and the output tail. The reviewer is sent back once
per round, whatever the reason (lint, the smoke run, a protected test file, an uncovered AC), so a lint
failure on the attempt after that bounce ends the run with exit 1 and no test commit, even when it is the
first lint failure. A NEEDS_INFO round is checked the same way, since its files stay in the tree.

For the length of that command the reviewer's new, untracked files are marked intent-to-add (`git add -N`),
so a lint line that only checks the files `git ls-files` lists sees them too; `git reset -q -- <files>`
unmarks them afterwards, whatever lint returned. An empty `lint` line skips this and preflight prints a note
saying so.
