# What revali does to your repository

Read this before the first run. Every git and GitHub side effect is in one of the three tables below, with the
command that does it; the last column leads to the details. All of it is on the feature branch unless stated.

It never merges on its own and refuses to review a repository you do not own.

## Every side effect

`-` means that nothing turns it off. `revali run --dry-run` and `revali preflight` commit, push and delete
nothing; of the first table they do only the fetch and the try of Codex's sandbox.

### `revali run`

| When | What it does | To turn it off | Details |
|---|---|---|---|
| the first run | adds `.revali/` to `.gitignore` and commits that (`git commit`) | ignore it in `.git/info/exclude` first | [Before the review](side-effects/run.md#before-the-review) |
| preflight | fetches the base branch (`git fetch origin <base>`) | - | [Before the review](side-effects/run.md#before-the-review) |
| preflight, with a role on codex | writes and removes probe files, one of them in `test_dir` | use another engine | [The try of Codex's sandbox](side-effects/run.md#the-try-of-codexs-sandbox) |
| after preflight | pushes the branch (`git push -u origin <branch>`), by force with lease after a rebase | - | [Pushing](side-effects/run.md#pushing-and-the-draft-pr) |
| after the push | opens a draft PR (`gh pr create --draft`) | - | [Pushing](side-effects/run.md#pushing-and-the-draft-pr) |
| an open PR is used again | sets its title from change.md (`gh pr edit --title`) | - | [The PR's title](side-effects/run.md#the-prs-title) |
| after the PR is opened or found | sets one release label (`gh pr edit --add-label`), creates a missing one (`gh label create`) | `[pr] release_labels = []` | [Its release label](side-effects/run.md#its-release-label) |
| during the run | keeps the PR body up to date (`gh pr edit --body-file`), without the `Request` section; `revali stop` does it too | - | [The text of the PR](side-effects/comments-issues.md#the-text-of-the-pr) |
| each round and validation | posts a PR comment (`gh pr comment`); a summary when the repository is not private | - | [Comments on the PR](side-effects/comments-issues.md#comments-on-the-pr) |
| while the Reviewer works | moves `selfcheck.md` out of the repository | - | [The self-check file](side-effects/run.md#the-self-check-file) |
| after the Reviewer's answer | undoes every change outside `test_dir`, yours too, and any to a test file that is not its own (`git checkout HEAD`); deletes new files outside `test_dir` | - | [Files the Reviewer may not change](side-effects/test-files.md#files-the-reviewer-may-not-change) |
| after the Reviewer's answer | formats its test files | an empty `[project] format` | [The formatter](side-effects/run.md#the-formatter) |
| while lint runs | marks its new files in the index (`git add -N`, `git reset`) | an empty `[project] lint` | [The lint line](side-effects/run.md#the-lint-line) |
| a round with a verdict | commits its test files to `test_dir` (`git commit`) and pushes them | `[review] tests = "archive"` | [The Reviewer's test files](side-effects/test-files.md#the-reviewers-test-files) |
| a round that did not finish | deletes untracked test files in `test_dir`, restores the Reviewer's own | - | [Cleaning up](side-effects/test-files.md#cleaning-up-after-an-unfinished-review) |
| with `runner = "local"` | adds and removes temporary worktrees (`git worktree add`) | another `runner` | [The worktrees](side-effects/run.md#the-worktrees-of-the-local-runner) |
| a validation passed | takes the PR out of draft (`gh pr ready`) | - | [Pushing](side-effects/run.md#pushing-and-the-draft-pr) |
| a validation failed on a bug the base already had | opens one issue per platform (`gh issue create`) | `[validate] issue_on = false` | [Issues](side-effects/comments-issues.md#issues-for-bugs-the-base-already-had) |

### `revali merge` and `revali archive`

| When | What it does | To turn it off | Details |
|---|---|---|---|
| before the merge | sets the PR's title and release label once more (`gh pr edit`) | the label: `[pr] release_labels = []` | [Before the wait for CI](side-effects/merge.md#before-the-wait-for-ci) |
| while it waits for CI | starts the CI jobs that got no machine again (`gh run rerun <id> --failed`) | `[merge] wait_for_checks = false`, which does not wait at all | [The wait for CI](side-effects/merge.md#the-wait-for-ci) |
| `revali merge` | merges the PR and deletes the branch (`gh pr merge --<method> --delete-branch`; in some worktrees `git push origin --delete <branch>`) | - | [Merging](side-effects/merge.md#merging) |
| after the merge | updates the local tree (`git pull --prune`; in some worktrees `git fetch`, `git checkout --detach`), deletes the local branch (`git branch -D`) | - | [The local tree](side-effects/merge.md#the-merge-and-the-local-tree) |
| after the merge | comments on the issues of its validations that a commit says it fixes (`gh issue comment`) | `[validate] issue_on = false`, so that there are none | [The comment after the merge](side-effects/comments-issues.md#the-comment-after-the-merge) |
| after the merge | moves the review files to `~/.revali/archive/` | an empty `[paths] archive_dir` deletes them | [The review files](side-effects/merge.md#the-review-files) |
| `revali archive`, for a PR merged or closed elsewhere | moves the review files; deletes a merged local branch (`git branch -D`) | an empty `[paths] archive_dir` deletes the files | [Archiving](side-effects/merge.md#archiving) |

### Other commands

| When | What it does | To turn it off | Details |
|---|---|---|---|
| most commands, when revali runs from a git checkout | may refresh the index of that checkout (`git describe --dirty`) | - | [In revali's own checkout](side-effects/run.md#in-revalis-own-checkout) |
| `revali init` | writes missing setup files, adds its block to `AGENTS.md`; commits nothing | - | [Setup](side-effects/setup-release.md#revali-init) |
| `revali badges` | only reads (`gh repo view`, `gh api`) | - | [Badges](side-effects/setup-release.md#revali-badges) |
| `revali release` | fetches the base branch, makes and pushes a tag (`git tag -a`, `git push`), publishes a Release (`gh release create`) | `--dry-run` | [Releases](side-effects/setup-release.md#revali-release) |
| `revali reset` | deletes the Reviewer's uncommitted test files | - | [Cleaning up](side-effects/test-files.md#cleaning-up-after-an-unfinished-review) |

## The pages

| Page | What it has |
|---|---|
| [docs/side-effects/run.md](side-effects/run.md) | git and the PR's text, title and label during `revali run` |
| [docs/side-effects/test-files.md](side-effects/test-files.md) | `test_dir`: what is committed, undone and deleted |
| [docs/side-effects/comments-issues.md](side-effects/comments-issues.md) | comments on the PR, issues |
| [docs/side-effects/merge.md](side-effects/merge.md) | `revali merge`, `revali archive`, the merge commit's text |
| [docs/side-effects/setup-release.md](side-effects/setup-release.md) | `revali init`, `revali badges`, `revali release` |

## Before the review

The line in `.gitignore`, the fetch of the base branch, the lock on the working tree:
[docs/side-effects/run.md](side-effects/run.md#before-the-review).

## Pushing and the draft PR

When the branch is pushed, when a push is forced, and what is edited on the PR:
[docs/side-effects/run.md](side-effects/run.md#pushing-and-the-draft-pr).

## Title, labels and format

What follows change.md on the PR, and the `format` and `lint` lines over the Reviewer's files:
[docs/side-effects/run.md](side-effects/run.md#title-labels-and-format).

## The Reviewer's test files

Which files revali commits, whose a file is, and which changes it undoes, yours too:
[docs/side-effects/test-files.md](side-effects/test-files.md#the-reviewers-test-files).

## Comments on the PR

What is posted after each round and validation, and what a repository that is not private does not get:
[docs/side-effects/comments-issues.md](side-effects/comments-issues.md#comments-on-the-pr).

## Issues for bugs the base already had

When an issue is opened or reused, and the comment on it after the merge:
[docs/side-effects/comments-issues.md](side-effects/comments-issues.md#issues-for-bugs-the-base-already-had).

## Merging

What `revali merge` does, where it stops, and the merge commit's text:
[docs/side-effects/merge.md](side-effects/merge.md#merging).

## Archiving

What `revali archive` does with a PR that was merged or closed another way:
[docs/side-effects/merge.md](side-effects/merge.md#archiving).

## Badges, setup and releases

Which files `revali init` writes, and what `revali release` makes and pushes:
[docs/side-effects/setup-release.md](side-effects/setup-release.md#what-setup-badges-and-releases-do).

## Cleaning up after an unfinished review

Which files in `test_dir` revali deletes or restores, and when:
[docs/side-effects/test-files.md](side-effects/test-files.md#cleaning-up-after-an-unfinished-review).

## What it never does

Outside `test_dir` and the state directory it changes only what this page
and its parts list, among them:

- the [ignore line](side-effects/run.md#before-the-review)
- the [revert of a reviewer's change](side-effects/test-files.md#files-the-reviewer-may-not-change)
- the index marks of [the lint line](side-effects/run.md#the-lint-line)
- the [local runner's worktrees](side-effects/run.md#the-worktrees-of-the-local-runner)
- what `merge` and `archive` do to [branches and the checkout](side-effects/merge.md#the-merge-and-the-local-tree)

It never
commits a change to a test file the reviewer did not write,
never merges on its own, and never runs on a repo you do not own.
The owner check is preflight's, so it is `run` and `preflight` that refuse such a
repo; `init`, `archive` and `release` do not check the owner, and `merge` acts
only on a branch a run has recorded.
