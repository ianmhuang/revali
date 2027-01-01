# What a run does in the test directory

The Reviewer's test files: when revali commits them, whose a file is, which changes it undoes, and what it
deletes after a review that did not finish. Read this if you keep files of your own in `test_dir`.

## The Reviewer's test files

A round that ends with APPROVE or CHANGES_REQUESTED commits the reviewer's test files into `test_dir`, only
new files and the files the reviewer wrote in an earlier round, and pushes the commit. The exceptions are
[a NEEDS_INFO round](#after-a-needs_info-round) and [archive mode](#in-archive-mode). The commit has these
trailers:

| Trailer | Value |
|---|---|
| `Co-Authored-By: Claude <noreply@anthropic.com>` | the claude engine's; the codex engine's is `Codex <noreply@openai.com>`, and an engine that names no co-author writes none |
| `Revali-Round: <n>` | the review round |
| `Revali-Engine: <engine>` | the engine |
| `Revali-Model: <model>` | the model the engine reported, else the one requested |

### Whose a file is

The `Revali-Round` trailer is what marks a file under `test_dir` as the reviewer's own. On every run the
commits between the base and HEAD that carry it, and the files they added or modified, are read back into the
state. The newest commit in that range that added a path decides:

| What you do | Whose the file is then |
|---|---|
| rebase or amend, so those commits get new SHAs | still the reviewer's; the review starts over from round 1 |
| delete it in one commit and re-create it under the same name in a later one without the trailer | yours from then on; the state drops it and `run.log` says so |
| edit it, or replace its content in a single commit, which git records as a modification | still the reviewer's |
| squash the reviewer's commit into your own, or drop the trailer in another way | an existing file the reviewer must not modify |

To hand a file back, delete it in a commit of its own and let the reviewer re-create it.

### Files the Reviewer may not change

Two checks follow a reviewer attempt:

| What the reviewer changed | What revali does |
|---|---|
| a tracked file under `test_dir` that is not the reviewer's own, modified or deleted | restores it from HEAD (`git checkout HEAD -- <path>`, index and working tree) before the commit and sends the reviewer back with the names already taken |
| anything outside `test_dir` | undoes it and stops the run with exit 1, "the reviewer modified files outside <test_dir> (reverted)" |

The reviewer is sent back once per round, whatever the reason. When a protected test file is changed on
the attempt after that, the run ends with exit 1 and no test commit.

The check outside `test_dir` comes first, after every attempt that gave a usable answer, and covers any change outside `test_dir`
and the state directory that `git status` reports:

1. A tracked file is restored with `git checkout HEAD -- <path>`.
2. A new file or directory is deleted (a staged one is unstaged first with `git rm --cached`).
3. Ignored files are not touched.

revali cannot tell who made the change, so an edit or new file of yours outside `test_dir` made while the
reviewer session runs is lost.

A round that stops before this check (the session failed, timed out or gave unusable output, or the baseline
running alongside it failed) cleans up under `test_dir` only: a change the session made elsewhere stays in the
working tree, and the next `run` refuses the tree until you commit or remove it.

### After a NEEDS_INFO round

A NEEDS_INFO round keeps its test files
uncommitted in `test_dir`: the state file lists them, the clean-tree check
tolerates exactly those paths, and the
next round commits or removes them. Do not commit them by hand; a file you commit becomes one the reviewer
did not write and is protected like any other.

### In archive mode

With `[review] tests = "archive"` none of this commits anything:

1. The reviewer writes into `test_dir` as before, and the `lint` line and the smoke run see the files there.
2. At the end of every round (a NEEDS_INFO round too) they are moved to
   `.revali/<branch>/tests/<their repository path>`. The tree is clean again, HEAD is unchanged and no push
   follows.
3. The next round starts by copying them back into `test_dir` (untracked) for the reviewer to update or
   delete; a file the reviewer deletes leaves the archive and the state.
4. Validation and the base rerun copy the archived files into the sandbox clone at the same paths.

The state's list of the reviewer's files is rebuilt from that directory on every run (`revali reset` loses
none of them); an archived path that HEAD tracks is yours and is removed from the archive, and the log says
which. A rebase or amend does not restart the review in this mode (there is no reviewer commit to lose); the
next push is forced with lease.

The mode is fixed once a branch has review rounds: a run with the other value stops with exit 2 before it
pushes anything.

## Cleaning up after an unfinished review

This is the only deletion inside `test_dir` revali performs, so keep
your own files off `test_file_pattern`.

| When | What is deleted |
|---|---|
| a round stops before its tests are committed: a failed or timed-out Reviewer session, unusable output, a smoke run that fails twice | the untracked files matching `test_file_pattern` under `test_dir` that the session left behind |
| the next `run`, when a reviewer session was started and its round never finished (`revali stop`, Ctrl-C, a killed process) | the same |
| `revali reset` after an interrupted round | the same, since the drafts would otherwise outlive the list that tolerates them |
| `revali reset` otherwise | only the files a NEEDS_INFO round left pending; your own untracked draft on the pattern survives. With none pending nothing under `test_dir` is touched |
| `revali preflight`, `run --dry-run` | nothing, and a finished dry run is not an interrupted run |

The log names every deleted file. A draft the lint gate had marked intent-to-add when the run was killed is
unmarked and deleted like any other leftover, and so is any file on the pattern there that is in the index but
in no commit.

The state file remembers an interrupted round until the cleanup has run, so a dry run or a failed preflight in
between does not lose it.

A run that ended with a verdict never triggers the cleanup: a NEEDS_INFO round's
uncommitted files are pending, not leftovers. They go when the round after it stops before its test commit or
is interrupted, or on `revali reset`; a pending file that is a tracked file of the reviewer's own is then
restored from HEAD instead.

### Files that are restored

In the first three cases of the table (`reset` also from a state file with fields of the wrong type, when
the fields this cleanup reads are intact:
[docs/files/state.md](../files/state.md#editing-statejson-by-hand)), a tracked file of the reviewer's own
from an earlier round that the session modified or deleted is restored from HEAD as well, and the log names
it.

revali cannot tell who changed such a file: after an interrupted round, until the next `run` or `reset` has
cleaned up, an uncommitted change to one of the reviewer's files is restored whoever made it, so commit or
stash your own edit first. With no round interrupted, preflight refuses such a change as before.

### Files that cannot be deleted

A leftover that cannot be deleted (a file another program holds open) stays in the
tolerated list: the next run accepts it in the tree and lists it for the reviewer to update or delete, and the
log names it for you. When `revali reset` cannot delete a file, or the project does not load, it prints the
paths for you to delete by hand.

### The copies of archive mode

With `[review] tests = "archive"` the same cleanups also delete:

- the copies of the archived files the round had placed in `test_dir` (by the state's list, whatever their
  names)
- when the move into the archive failed, the files the reviewer left that were not moved yet, and the
  directories that deletion leaves empty (up to `test_dir`, which stays)

The archive under `.revali/<branch>/tests/` keeps the previous round's content and is never touched by a
cleanup. A move that fails part way (a file held open on Windows) is not rolled back: the files moved before it
hold the new content, the rest the previous one, and the next round places that mix back for the reviewer.
