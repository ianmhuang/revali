# Releasing from another branch

For a project that reviews its changes on one branch and releases from another: the two
keys, what a release goes through, and what `revali release` refuses. The release itself
is in [docs/releasing/release.md](release.md).

## The two keys

A project that reviews its changes on one branch (`develop`) and releases from another
(`main`) sets both in revali.toml:

```toml
[project]
base_branch = "develop"     # every revali run reviews and merges here
release_branch = "main"     # revali release tags here
```

With `release_branch` empty (the default), or naming the base branch, `revali release`
tags the base branch and checks no merge commit.

## From a change to the tag

How a reviewed change gets from `develop` to the tag on `main`:

```mermaid
flowchart TB
    change["a change, reviewed by revali"] -->|revali merge| develop["develop: base_branch"]
    develop -->|release pull request| merge["a merge commit on main: release_branch"]
    merge -->|revali release| check{"is its second parent on origin/develop, with the same tree?"}
    check -->|yes| tag["the tag and the GitHub Release, on the merge commit"]
    check -->|no| refused["refused, exit 2: nothing is tagged"]
    refused -->|bring it to develop first| develop
```

- The release pull request is merged with a merge commit. Its second parent is the side
  it merged.
- What the tag carries is then exactly a commit already reviewed on `develop`, whatever
  else `main`'s history holds.
- `revali release` runs on `main` with [the checks it always
  makes](release.md#what-it-checks-first), with `main` in place of the base branch (HEAD
  is `origin/main`, for one), and fetches `develop` too.
- The tag, the generated notes and the GitHub Release all use that merge commit, and a
  rerun finishes a release that stopped half-way as it does on one branch.
- `--dry-run` prints the release branch and the base it checked against.

revali does not make the release itself: the version bump, the release pull request and
its merge are the project's, and no branch is created or deleted.

## What it refuses

HEAD has to be a merge commit of exactly two parents whose second parent is in
`origin/develop` and has the same tree as HEAD. Otherwise it exits 2:

| What happened | The message says | What to do |
|---|---|---|
| the release pull request was squashed or rebased, which leaves one parent | `is not a merge commit of two parents` | merge a release pull request with a merge commit |
| a branch that never reached `develop` was merged, such as a hotfix branch merged straight into `main` | `is not on origin/develop` | bring it to `develop` first |
| a commit was made straight on `main` below the merge, or the merge commit itself changed something (a conflict resolution) | `differs from the side it merged`; the message names the paths that differ (the first five, then a count of the rest) | bring it to `develop` first |
| the checkout does not fetch `develop` | `origin/develop is missing` | [set the branch](#a-checkout-of-one-branch) |

The fix goes to `develop` by a cherry-pick or a merge of `main` into `develop`, and
comes back in the next release pull request.

## A checkout of one branch

A checkout cloned with a single branch (`git clone --single-branch`, or a CI checkout of
`main` only) fetches only that branch, so `origin/develop` never appears and `revali
release` refuses with a message saying so. Run `git remote set-branches --add origin
develop` once in that checkout; from then on the fetch brings `develop` too.
