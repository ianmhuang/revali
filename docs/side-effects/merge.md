# What a merge does

`revali merge` merges the PR, comments on the issues it fixes, updates your local tree and archives the review
files. `revali archive` only records a PR that was merged or closed another way. You start both; no run does.

## Merging

What happens on `revali merge`, and where it stops:

```mermaid
flowchart TB
    start([revali merge]) --> ready{Has a run validated<br>this HEAD?}
    ready -- "no" --> one[exit 1:<br>nothing is merged]
    ready -- "HEAD has moved since" --> two[exit 2:<br>nothing is merged]
    ready -- "yes" --> title[Set the PR's title and<br>label from change.md]
    title -- "the title edit fails" --> one
    title --> text[Write the commit's text]
    text -- "it may hold<br>a credential" --> two
    text --> ci{The CI checks}
    ci -- "failed or cancelled,<br>but not for want of a machine" --> two
    ci -- "a check that must pass has<br>no result at the time limit" --> one
    ci -- "passed, none, or only checks<br>that need not pass are left" --> merge[gh pr merge]
    merge -- "the PR is not merged" --> one
    merge -- "merged" --> after[Comment on fixed issues,<br>update the local tree,<br>archive the review files]
    after --> zero[exit 0, also when a step<br>after the merge failed]
```

It is refused unless a run ended READY TO MERGE, no run has started its `pr` stage since, and HEAD has not
moved. A later run that stopped before that stage does not count.

It also ends with exit 1, and nothing is merged, when a run is in progress, gh is not logged in, another branch
is checked out, the working tree is not clean, or this is the main tree and a worktree has the base branch
checked out.

### Before the wait for CI

1. The title: `gh pr view <n> --json title`, and `gh pr edit <n> --title <title>` when it differs from
   change.md's. When that edit fails nothing is merged (exit 1). A title that cannot be read, or a missing
   change.md, is a warning and the merge goes on.
2. The release label, with `[pr] release_labels` not empty: `gh pr view <n> --json labels` and the same label
   edit (and creation) as [during a run](run.md#its-release-label). Here every failure is a warning, since
   labels never reach the base branch. A change.md edited since the run to a `release:` outside the list
   changes no label and is a warning.
3. The other authors, with `squash`: `gh pr view <n> --json author,commits` tells the PR author's commits from
   those of others, who are named in the commit's text. A failure is a warning and the merge goes on without
   their names.

gh reports a PR's first 100 commits: an address the PR's author uses only after them is named like another
author's.

### The wait for CI

revali, with `[merge] wait_for_checks` (the default), waits for CI checks if the PR has any, up to `[merge]
checks_timeout_min` (30); failed or cancelled checks end the merge with exit 2, checks still pending with
exit 1.

The checks `[merge] required_checks` names (none by default) must have passed: one that is skipped or not
reported is waited for like a pending one, also when the PR reports no checks. A `gh pr checks` that fails,
for another reason than a PR without checks, is tried once more and then ends the merge with exit 1.

A GitHub Actions job that ended without running a step got no machine: it has no result and is not a failure.

revali reads the job and its workflow run (`gh api`). Once the run has ended, and when nothing else in the CI
failed, it starts the jobs that did not pass again: `gh run rerun <id> --failed`, once per attempt. The first rerun
comes at once, each later one no sooner than 1, 2, 4, 8 and at last 15 minutes after the one before.

What the merge does with such a check at the time limit is in
[docs/configuration/pull-requests.md](../configuration/pull-requests.md#a-check-no-machine-took).

### The merge and the local tree

Both kinds of tree pass `--body-file` for `squash` and `merge`, with [the commit's text](#the-commits-text).

| Step | In most trees | In a linked worktree whose base branch is checked out elsewhere |
|---|---|---|
| merge the PR | `gh pr merge --<method> --delete-branch`, which also deletes the branch on GitHub and here, and checks out the base branch | `gh pr merge --<method>` without `--delete-branch`, then `git push origin --delete <branch>` |
| move to the new base | then `git pull --prune`, tried twice (revali checks out the base first when gh did not, and does not pull when that checkout fails) | `git fetch --prune origin <base>`, `git checkout --detach FETCH_HEAD` |
| delete the local branch | when the tree is on the base and gh left the branch behind: `git branch -D <branch>`, its result in the `local:` line | `git branch -D <branch>` |
| when a step fails | a note with git's error, saying the tree is not up to date | each failure in the worktree follow-up is reported, as a note or in the `worktree:` line |
| left for you | nothing | remove the worktree |

A git that fails, times out or cannot be started after the merge does not change the exit code: it stays 0.
When `gh pr merge` exits non-zero but `gh pr view` reports the PR as MERGED, the merge counts as done and the
local follow-up still runs.

The issues of this branch's validations that a commit says it fixes get
[a comment](comments-issues.md#the-comment-after-the-merge) right after the merge, before the local follow-up.

### The review files

Last, the branch's state directory is moved to `[paths] archive_dir`
(`~/.revali/archive/<owner>__<repo>/<pr>-<branch>/` by default).

- A name already taken gets a timestamp suffix.
- A move that fails leaves the directory where it is and says so.
- An empty `archive_dir` deletes it instead.

### The commit's text

The text (`logs/merge-body.md`; none with `rebase`) replaces the branch's commit messages, which GitHub would
string together:

| Part | What it holds |
|---|---|
| Type, What and Why | of What and Why the first paragraph in change.md, or the first item of a list that comes first with the count of the others; `not stated` without either |
| Breaking | when the release label is `major` and no commit has a `BREAKING CHANGE:` line |
| Related | the items of change.md's section `Related`; left out without one |
| Checked | each platform, the rounds, the last round's findings |
| carried over from the branch's commits, equal lines once | closing references (`Fixes #1` and GitHub's other forms), `BREAKING CHANGE:`, `Co-Authored-By` and `Signed-off-by` |
| `Co-Authored-By`, with `squash` | one for each author of the branch's commits who is not the PR's author and is not named yet (GitHub adds those only to its own text) |
| the models | `Revali-Author-Model`, and one `Revali-Reviewer-Model` per reviewer model with its engine and rounds |

- Nothing else of the commit messages reaches the base branch; they stay on the PR's page.
- The commit's title is the PR's. With `merge` it is GitHub's `Merge pull request #n ...`, and the PR's title
  is the first line of the text.
- A text that looks like it holds a credential ends the merge with exit 2 before the wait for CI.
- When the branch's commits cannot be read, a warning says so and the commit keeps GitHub's own text.

## Archiving

`revali archive [--branch <branch>]` is for a PR merged or closed without `revali merge`. It is refused while a
run holds the branch or the working tree. It reads `gh auth status` and `gh pr view <n> --json state`, and
changes nothing on the PR.

| The PR | The state's stage | The history row it appends | The local branch |
|---|---|---|---|
| is open, or gh cannot report its state (exit 1) | as it was | none | left alone |
| is MERGED | `merged` | with `merged_outside: true` and `stage_before`; no `merged_outside` when `revali merge` had already recorded the merge and stopped before its move | deleted with `git branch -D`, unless one of the cases below holds |
| is CLOSED | `closed` | with `stage_before` only | left alone |

For a MERGED or CLOSED PR the branch's state directory is moved to `[paths] archive_dir` as `revali merge`
moves it. The remote branch, the base branch and the issues a commit fixes are not touched.

The local branch of a merged PR is kept, and named in the output with the reason, when:

- a working tree has it checked out
- its tip is neither the head revali last saw nor an ancestor of it or of `origin/<branch>`: a commit made
  after the last run, or a new branch of that name

A recorded head that is one of the reviewer's test commits does not count as the head revali last saw when
`origin/<branch>` is known and does not hold it (its push did not go through). The branch is then kept unless its
tip is in `origin/<branch>`.
