# Releasing

## In short

1. Decide that a release is due: a milestone is done, or about five changes
   a user can notice.
2. At every third release, check the documents first with
   [tools/doc_audit.py](../tools/doc_audit.py).
3. Pick the number: major when users have to change something, minor for
   something new, patch for fixes only.
4. Merge one change that sets the version and writes the changelog section.
5. Run `revali release <version>`: it checks, tags and publishes the GitHub
   Release.

A project that uses revali:

- picks its number (step 3) and sets its own version;
- has `.github/release.yml` committed, then runs step 5;
- gets notes sorted by [release
  labels](#release-notes-for-a-project-that-uses-revali).

## On this page

- [The pages](#the-pages)
- [When the documents are checked](#when-the-documents-are-checked)
- [The documentation audit](#the-documentation-audit)
- [Making a release](#making-a-release)
- [Releasing from another branch](#releasing-from-another-branch)
- [Release notes for a project that uses
  revali](#release-notes-for-a-project-that-uses-revali)

## The pages

| Page | What it answers |
|---|---|
| [docs/releasing/release.md](releasing/release.md) | When to release, which number, what `revali release` checks and does, and a release that stopped half-way |
| [docs/releasing/branches.md](releasing/branches.md) | Reviewing on one branch and releasing from another |
| [docs/releasing/audit.md](releasing/audit.md) | Checking the documents against the code at every third release |

## When the documents are checked

At every third release, and why not before each one:
[docs/releasing/audit.md](releasing/audit.md#when-the-documents-are-checked).

## The documentation audit

Its flags, what it leaves and its exit codes:
[docs/releasing/audit.md](releasing/audit.md#running-the-audit).

## Making a release

The five steps, from the decision to the published Release:
[docs/releasing/release.md](releasing/release.md#the-steps).

## Releasing from another branch

The two keys, the way to the tag and what is refused:
[docs/releasing/branches.md](releasing/branches.md#from-a-change-to-the-tag).

## Release notes for a project that uses revali

Every PR revali opens carries one release label (`major`, `minor`, `patch`, `docs`,
`internal` or `skip-changelog` by default) taken from its change.md
([docs/configuration/pull-requests.md](configuration/pull-requests.md#release-labels)):

- the `release:` field when it has one, else the label `[pr] kind_labels` gives its kind
  (`minor`, `patch` or `docs`); `major`, `internal` and `skip-changelog` come from
  `release:` only
- `internal` is for a change no user of the project can notice (tests, CI, internal
  tooling): it is still listed, under Internal Changes, which `revali release` publishes
  collapsed (`[pr] collapse_headings`), so a label put on the wrong change hides nothing
- `skip-changelog` leaves a PR out of the notes; keep it for what needs no line at all,
  such as a release's own version bump

The Reviewer checks the label against the diff
([checklists/default.md](../checklists/default.md)). A project that labels PRs another
way sets `[pr] release_labels = []`, and revali leaves its labels alone.

### A project's own release.yml

`revali init` writes `.github/release.yml` from
[templates/release.yml](../templates/release.yml) when the project has none; a project
set up without `init` copies it there by hand. With it, this command after each tag
gives the same grouped notes:

```
gh release create v<version> --verify-tag --generate-notes --notes "<lead line>"
```

- The groups are Major, Minor, Patch and Docs changes, the rest under Other, then
  Internal Changes; a PR labelled `skip-changelog` (`release: skip-changelog` in
  change.md) is left out.
- A project whose `.github/release.yml` was copied from an earlier template has no
  Internal Changes category until it takes the current one: an `internal` PR then falls
  under Other Changes, still listed, and is not collapsed.
- GitHub reads `.github/release.yml` from the tagged commit, so commit the file before
  the tag: a release whose tag predates the file lists its PRs ungrouped under "What's
  Changed", and `--generate-notes` cannot be pointed at a newer copy.

[Back to top](#releasing)
