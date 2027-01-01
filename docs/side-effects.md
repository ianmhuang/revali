# What revali does to your repository

## In short

| When | What changes |
|---|---|
| `revali run` | pushes your branch, opens a draft PR, commits the Reviewer's tests, comments on the PR |
| the first run | tells git to ignore `.revali/` and commits that, if needed |
| while the Reviewer works | undoes every change outside `test_dir`, yours too |
| an unfinished review | deletes untracked test files in `test_dir` |
| a failed validation | may open one GitHub issue per platform for a bug the base already had |
| `revali merge` | merges the PR, deletes the branch, moves the review files to `~/.revali/archive/` |
| `revali init` | writes missing setup files, adds its block to `AGENTS.md`; commits nothing |
| `revali release` | makes and pushes a tag, publishes a GitHub Release |
| `revali preflight` | fetches the base branch; commits and pushes nothing |

It never merges on its own and refuses to review a repository you do not own.

## On this page

- [What this page covers](#what-this-page-covers)
- [Before the review](#before-the-review)
- [Pushing and the draft PR](#pushing-and-the-draft-pr)
- [Title, labels and format](#title-labels-and-format)
- [The Reviewer's test files](#the-reviewers-test-files)
- [Comments on the PR](#comments-on-the-pr)
- [Issues for bugs the base already had](#issues-for-bugs-the-base-already-had)
- [Merging](#merging)
- [Archiving](#archiving)
- [Badges, setup and releases](#badges-setup-and-releases)
- [Cleaning up after an unfinished review](#cleaning-up-after-an-unfinished-review)
- [What it never does](#what-it-never-does)

## What this page covers

Read this before the first run. All of it is on the feature branch unless
stated. Two parts are on pages of their own:

| Page | What it holds |
|---|---|
| [docs/side-effects/run.md](side-effects/run.md) | what `revali run` does in git and to the PR's text, title and label |
| [docs/side-effects/test-files.md](side-effects/test-files.md) | `test_dir`: what is committed, undone and deleted there |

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

- posts review and validation results as PR comments; on a repository that
  is not private the comments are summaries (verdict, model, with
  `run --reviewer-model` or when `reviewer_top` limited what `auto` picked also the
  reason, which may name the author's model, cost (and the token count, for an engine that reports no price), the number of questions, finding ids with severity, kind and
  location, the previous findings' ids and status, counts of scope notes,
  changed existing test files (and how many are not justified) and
  dependency changes, test files, AC coverage; for a validation the note
  that the existing suite was not rerun, the note naming the `[validate]
  guard_tests` files that ran with the new tests, a skipped validation's reason,
  the step names with their exit codes (marked when timed out) and, on a
  FAIL, the failed step, the base rerun's result, the diagnosis model and
  cause, whether the base introduced it, and the number of failures
  examined, or that the diagnosis is unavailable, and the issue line for a
  bug the base already had); when several platforms are listed and the
  validation is not skipped as a whole, the validation summary has one
  `### <platform>: RESULT` block per platform, with that platform's step
  exit codes and, on a FAIL, the lines above for that platform, or its
  skipped reason. The full text stays in the state
  directory. The PR body is change.md without its `Request` section on every repository,
  private or not (the user's verbatim words stay local). It opens with the
  sections Impact on users, What and Why, those that are filled in; the rest
  of change.md and the status table are in one collapsed block below them.
  A comment that cannot be posted, a `gh` that times out or
  cannot be started included, is a warning in the log and the run goes on

[Back to top](#what-revali-does-to-your-repository)

## Issues for bugs the base already had

- after a failed validation whose diagnosis marks a failure `cause: code`
  and `introduced_by: base` (with `[validate] issue_on`, the default): at
  most one `gh issue create` per failing platform as the author (a validation that fails
  on two platforms with different failing tests opens two issues), title `Pre-existing: <test> fails on
  <base>` (`Pre-existing: <test> and <n> more fail on <base>` when there are
  several, `<test>` the first in sort order), body from [templates/issue.md](../templates/issue.md), `--label bug` only when
  `gh label list` shows that label, `--assignee <author>` unless
  `issue_assignee = ""`; on a repository that is not private the output,
  the diagnosis text and the suggested fix are withheld from the body. The
  body passes the same credential scan as a comment. A second validation
  whose base-introduced failures an issue of this branch already names
  opens nothing. Before `gh issue create`, `gh issue list --state open
  --limit 200 --json number,title,url`: when an open issue has exactly
  that title (another branch or worktree hit the same bug first), it is
  reused and nothing is opened; the log says it was opened outside this
  branch, the branch state records it so later validations and `Fixes #n`
  at merge treat it like one revali opened, and `stats` does not count it
  as opened. Two runs listing before either has opened its issue still
  open two. A `gh` call here that fails, times out or cannot be
  started is a warning in the log (after a failed listing the issue is
  opened as before); the validation result and exit code stand. A `gh issue
  create` that timed out may have opened the issue all the same: the warning
  says so, and another platform of the same validation with the same
  failures reuses that issue when the listing shows it and opens none when
  it does not. A later validation lists the open issues again
- once `revali merge` has merged the PR, for every such issue that a commit
  in `<base sha>..HEAD` references with `Fixes #n`, `Closes #n` or
  `Resolves #n`, or another form of those keywords (`fix`, `fixed`, `close`,
  `closed`, `resolve`, `resolved`, in any case) followed by `#n`: one
  `gh issue comment` naming the merged PR, the commit, and the diagnosis
  cause and suggested fix recorded when the issue was opened (for an issue
  reused because it was open already, the ones recorded when this PR hit
  the failure; the fix text withheld on a repository that is not private).
  A comment that fails, times out or cannot be started is a warning, and the
  rest of the merge goes on. Closing the issue is left
  to GitHub's handling of those keywords

[Back to top](#what-revali-does-to-your-repository)

## Merging

- before `revali merge` waits for CI (next item): `gh pr view <n> --json title`, and
  `gh pr edit <n> --title <title>` when the title differs from change.md's;
  when that edit fails nothing is merged (exit 1). A title that cannot be read,
  or a missing change.md, is a warning and the merge goes on. Then, with
  `[pr] release_labels` not empty, `gh pr view <n> --json labels` and the
  same label edit (and creation) as during a run; here every failure is a
  warning and the merge goes on, since labels never reach the base branch.
  A change.md edited since the run to a `release:` outside the list changes
  no label and is a warning. Last, with `squash`, `gh pr view <n> --json
  author,commits` tells the PR author's commits from those of others, who are
  named in the commit's text; a failure is a warning and the merge goes on
  without their names. gh reports a PR's first 100 commits: an address the
  PR's author uses only after them is named like another author's
- on `revali merge` (human-started, refused unless a run ended READY TO
  MERGE, no run has started its `pr` stage since, and HEAD has not moved; a
  later run that stopped before that stage does not count): with `[merge]
  wait_for_checks` (the default), waits for CI checks if the PR has any, up to
  `[merge] checks_timeout_min` (30); failed or cancelled checks end the merge
  with exit 2, checks still pending with exit 1. The checks `[merge] required_checks` names
  (none by default) must have passed: one that is skipped or not reported is waited for like a
  pending one, also when the PR reports no checks. A `gh pr checks` that fails, for
  another reason than a PR without checks, is tried once more and then ends the merge with
  exit 1. After the wait `gh pr merge --<method> --delete-branch`, with
  `--body-file` for `squash` and `merge` (the commit's text, below), which
  also deletes the local branch and checks out the base branch; then
  `git pull --prune`, tried
  twice (revali checks out the base first when gh did not, and does not pull
  when that checkout fails); a pull or checkout that fails is printed as a
  note with git's error, saying the tree is not up to date, and the merge
  still ends with exit 0; then, when the tree is on the base and gh left the
  local branch behind, `git branch -D <branch>`, its result in the `local:`
  line; then
  the branch's state directory is moved to `[paths] archive_dir`
  (`~/.revali/archive/<owner>__<repo>/<pr>-<branch>/` by default; a name
  already taken gets a timestamp suffix; a move that fails leaves the
  directory where it is and says so; an empty `archive_dir` deletes it
  instead). In a linked worktree whose base
  branch is checked out elsewhere: `gh pr merge --<method>` without
  `--delete-branch`, then `git push origin --delete <branch>`,
  `git fetch --prune origin <base>`, `git checkout --detach FETCH_HEAD`,
  `git branch -D <branch>`, each reported if it fails, and the state
  directory is archived as above; the worktree is left for you to remove.
  git that fails, times out or cannot be started there does not stop the
  merge: each failure in the worktree follow-up is reported, as a note or in
  the `worktree:` line, and the exit code stays 0.
  The commit's text (`logs/merge-body.md`; none with `rebase`) replaces the
  branch's commit messages, which GitHub would string together: Type, What
  and Why (the first paragraph of each in change.md, or the first item of a
  list that comes first with the count of the others, `not stated` without
  either), Breaking when the release label is `major` and no
  commit has a `BREAKING CHANGE:` line, and Checked (each platform, the
  rounds, the last round's findings). Below them stand the lines carried
  over from the branch's commits, equal ones once: closing references
  (`Fixes #1` and GitHub's other forms), `BREAKING CHANGE:`, `Co-Authored-By`
  and `Signed-off-by`, and with `squash` a `Co-Authored-By` for each author of
  the branch's commits who is not the PR's author and is not named yet (GitHub
  adds those only to its own text); and the models, `Revali-Author-Model` and
  one `Revali-Reviewer-Model` per reviewer model with its engine and rounds.
  Nothing else of the commit messages reaches the base branch; they stay on
  the PR's page. The commit's title is the PR's, as before; with `merge` it
  is GitHub's `Merge pull request #n ...`, and the PR's title is the first
  line of the text. A text that looks like it holds a credential ends the
  merge with exit 2 before the wait for CI. When the branch's commits cannot
  be read, a warning says so and the commit keeps GitHub's own text.
  When `gh pr merge` exits non-zero but `gh pr view`
  reports the PR as MERGED, the merge counts as done and the local
  follow-up still runs

[Back to top](#what-revali-does-to-your-repository)

## Archiving

- on `revali archive [--branch <branch>]` (human-started, for a PR merged or
  closed without `revali merge`; refused while a run holds the branch or the
  working tree): `gh auth status` and `gh pr view <n> --json state`, nothing
  that changes the PR. An open PR, or a state gh cannot report, changes
  nothing (exit 1). MERGED: the state's stage becomes `merged`, the local
  branch is deleted with `git branch -D` unless a working tree has it checked
  out or its tip is neither the head revali last saw nor an ancestor of it or
  of `origin/<branch>` (a commit made after the last run, or a new branch of
  that name); a recorded head that is one of the reviewer's test commits does
  not count when `origin/<branch>` is known and does not hold it (its push
  did not go through); a kept branch is named in the output with the reason; a history row with
  `merged_outside: true` and `stage_before` is appended (no `merged_outside`
  when `revali merge` had already recorded the merge and stopped before its
  move), and the branch's
  state directory is moved to `[paths] archive_dir` as `revali merge` moves
  it. CLOSED: stage `closed`, a history row with `stage_before` only (no
  `merged_outside`), the same move of the state directory, and the local
  branch is left alone. The remote branch, the base branch and the issues a commit fixes
  are not touched

[Back to top](#what-revali-does-to-your-repository)

## Badges, setup and releases

- on `revali badges` (human-started) and, with `[badges] check = true`, in
  preflight and in the first `revali release` of a project: the reads
  `gh repo view` (the two commands), `gh api repos/{owner}/{repo}/license` and
  `gh api repos/{owner}/{repo}/releases/latest`. Nothing in the repository or
  on GitHub changes. Preflight, in `revali preflight` and `revali run` alike,
  keeps what it has named in `~/.revali/badges/<owner>__<repo>.json`, outside
  the repository
- on `revali init` (human-started, once per project), in the working tree it runs in:
  writes `revali.toml`, `CONVENTIONS.md`, `.github/release.yml`, `AGENTS.md` and the entry
  file of each author tool (`CLAUDE.md` by default, `GEMINI.md` with `--author agy`, none
  with `--author codex`) at the repository root from revali's templates, each only when it
  does not exist; appends
  the snippet block to an existing `AGENTS.md` or entry file that lacks its heading (not
  to a `CLAUDE.md` that already has an `@AGENTS.md` line); makes the state directory
  ignored the way [a run does](side-effects/run.md#before-the-review),
  without the commit. No
  existing file is overwritten, nothing is committed or pushed, and gh is not called;
  the only git calls find the repository root and ask `git check-ignore`
- on `revali release <version>` (human-started, on the base branch, or on `[project]
  release_branch` when it names another branch): `git fetch origin <base>` (with a
  release branch, `git fetch origin <release branch>` and then `git fetch origin <base>`,
  and the reads `git rev-list --parents`, `git merge-base --is-ancestor`,
  `git rev-parse <commit>^{tree}` and `git diff --name-only` for its merge check),
  `git ls-remote origin` for the tag, and the reads `gh repo view`, `gh api` of HEAD's
  check runs and `gh release view`; when the Release does not exist yet, `gh api -X
  POST repos/{owner}/{repo}/releases/generate-notes` for the notes (GitHub stores nothing
  for it); when every check passes, an annotated tag `v<version>` on HEAD (`git tag -a`),
  `git push origin refs/tags/v<version>`, and a GitHub Release for it (`gh release create
  --verify-tag --title <title> --notes-file <file>`, the file a temporary one written
  before the tag is made and removed afterwards; a file that cannot be removed is named
  in a warning). A tag
  already on HEAD here is not made again, and is pushed when origin lacks it; one
  already on origin on HEAD is neither made nor pushed, and an existing
  Release is left alone. A failed check, or `--dry-run`, creates and pushes nothing; no
  branch, commit or file is touched ([releasing.md](releasing.md))

[Back to top](#what-revali-does-to-your-repository)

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
- what `merge` and `archive` do to branches and the checkout

It never
commits a change to a test file the reviewer did not write,
never merges on its own, and never runs on a repo you do not own.
The owner check is preflight's, so it is `run` and `preflight` that refuse such a
repo; `init`, `archive` and `release` do not check the owner, and `merge` acts
only on a branch a run has recorded.

[Back to top](#what-revali-does-to-your-repository)
