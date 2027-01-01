# One worktree for each agent

How several agent sessions work on one repository at the same time, how each merges, and what to do with a PR
that was merged or closed without `revali merge`.

## Several agents on one repository

One working tree has one checked-out branch, so give every agent session its own worktree:

1. From the primary tree: `git worktree add ../<name> -b <branch>`.
2. Work, run and merge in that worktree.
3. After the merge, from the primary tree: `git worktree remove <path>`.

| What | In different worktrees |
|---|---|
| state and locks | each has its own `.revali/`, so runs in different worktrees are independent |
| sandbox clones, on the WSL distro | `<repo>/<branch>-<key>/<label>` |
| sandbox clones, on the ssh host | `<repo>/<branch>-<key>/<label>-<id>`, a new `<id>` for each session ([docs/sandbox/ssh.md](../sandbox/ssh.md#its-directories-on-the-host)) |

`<key>` comes from the checkout's path and the exact branch name (earlier revali versions used
`<repo>/<branch>/<label>`). So validations of different branches, and of different repositories whose
directories share a name, never share a directory.

A second `run` in the same checkout, whatever branch it is on, is refused by `tree.lock` with the running branch
and pid. `wait --branch <b>` waits for that run and `stop` stops it, from any branch or a detached HEAD.

Two clones with the same branch checked out are not a supported layout: they would share the PR.

### Merging from a worktree

| You run `revali merge` in | What happens |
|---|---|
| a linked worktree, the base branch checked out in another worktree (worktree mode) | it merges the PR, deletes the remote branch, detaches the worktree at the merged base and drops the local branch |
| a linked worktree, the base checked out nowhere else | it merges like the primary tree, with `--delete-branch`, and gh checks out the base there |
| the primary tree | it merges the PR with `--delete-branch`, and gh checks out the base and deletes both branches |
| the primary tree, while a linked worktree holds the base branch | it is refused |

Worktree mode in `merge` (no `--delete-branch`, detach, drop the local branch by hand) applies only when the
base branch is checked out in another worktree. The worktree itself stays until you remove it, and `git pull`
in the tree that holds the base (the merge output's `worktree:` line names it) brings in the merge.

After a merge outside worktree mode, revali checks out the base if gh did not and runs `git pull --prune`, once
more after a short pause when it fails. The commands of both are in
[docs/side-effects/merge.md](../side-effects/merge.md#the-merge-and-the-local-tree).

### When git fails after the merge

The PR is merged, so the exit code stays 0, and the output says what was left undone.

Outside worktree mode:

| Line | When |
|---|---|
| `note:` with git's error and what to run | the checkout of the base fails, or the pull fails the second time too |
| `note:` saying updating the tree stopped | any other git failure while updating the tree |
| `local:` saying the branch was kept, with git's error | `git branch -D` runs and fails |
| `local:` saying the branch was kept, without an error | the tree is not on the base, since its checkout failed or updating the tree stopped before it (the `note:` line says why), so the deletion is not tried |
| `local:` saying it could not tell whether the branch was removed | git cannot be run while deleting the local branch, or cannot say which branch is checked out |

A pull that fails twice has both errors when the two attempts differ, since a first attempt that stopped in a
conflict makes the second fail for that reason.

In worktree mode:

| Line | When |
|---|---|
| `note: could not delete origin/<branch>`, with git's error | the push that deletes the remote branch fails |
| `note: git fetch failed`, with git's error | the base cannot be fetched, so the worktree is not detached |
| `note: git checkout --detach failed`, with git's error | the worktree cannot be detached at the merged base |
| `worktree:` saying the local branch was kept | with git's error when `git branch -D` fails; without one when the worktree is still on the branch, as after a failed fetch or `git checkout --detach` |
| `worktree:` saying it could not tell | git cannot be run, or cannot say where the worktree is or whether the branch was removed |

## A PR merged or closed elsewhere

`revali archive` records a PR merged without `revali merge` (the web UI, a plain `gh pr merge`, a `revali merge`
interrupted after its merge) or closed without merging. From another branch or a detached HEAD it is
`revali archive --branch <branch>`. It asks gh how the PR ended and never merges it.

| The PR was | The stage becomes | The local branch |
|---|---|---|
| merged | `merged` | goes, unless it is checked out or holds commits the PR did not show |
| closed | `closed` | stays |

Either way the history row says so and the review files move to the archive as at `revali merge`, so
`revali stats` stops counting the branch as ready to merge. `revali clean <branch>` deletes the review files
instead. The details are in [docs/side-effects/merge.md](../side-effects/merge.md#archiving).
