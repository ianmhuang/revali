# Checks, labels, badges and document length

What revali does on GitHub around the review: which CI checks the merge waits for, which release
label a PR gets, which badges a README shows, and the reminder about long documents.

## Required CI checks

When the wait for CI is long, [Making CI faster](../faster-ci.md) has what worked in revali's repository.

`revali merge` waits until no check of the PR is pending, and a skipped check does not hold it. That
is too early in a project whose CI skips its tests on a draft PR: just after the PR is marked ready,
the checks of the draft's run are still the newest ones, and its tests are skipped.

`[merge] required_checks`, a list that is empty by default, names the checks that must have passed,
as `gh pr checks <n> --json name` prints them: the whole name, case included, without the
`<workflow>/` and the `(<event>)` that `gh pr checks` adds around it in a terminal.

```toml
[merge]
required_checks = ["ci-ok"]
```

| The case | What happens |
|---|---|
| a named check is pending, skipped or not reported | it is waited for, up to `checks_timeout_min`; then the merge stops with exit 1 and lists each one with its state |
| two checks have the same name | both must have passed |
| an entry is not a non-empty string, or has a space at either end | configuration error |
| a name together with `wait_for_checks = false` | configuration error |

The workflow must run again when the PR is marked ready, or the check stays skipped until the
timeout: put `ready_for_review` in the `types` of its `pull_request` trigger, which are `opened`,
`synchronize` and `reopened` by default.

### A check no machine took

GitHub ends a job for which it finds no machine after about 15 minutes, as cancelled and without a step. `revali
merge` starts such a job again ([how](../side-effects/merge.md#the-wait-for-ci)) and goes on waiting. Still without
a result after `checks_timeout_min`:

| `required_checks` | What happens |
|---|---|
| empty | the merge stops with exit 1 |
| names the check | the merge stops with exit 1 |
| names other checks, and all of them passed | the merge goes on; its output names the check after `not verified, no machine:` |

- A check that runs at the time limit holds the merge like any pending one.
- Two checks of one name in different workflows are judged each for itself.
- When gh cannot say whether the job ran a step, or cannot start it again, the check counts as failed (exit 2) and
  the output says why.
- A job that ran and failed because another got no machine, such as one that stands for the others, is a failure.
- A job cancelled by hand before it started looks the same to revali and is started again.
- Another CI than GitHub Actions is judged by what `gh pr checks` reports.

### A job that stands for the others

Do not name a job the workflow also skips on a ready PR (tests that do not run for a change of
documents only, say): the merge would wait for it until the timeout. Add a last job that depends
on the others and name that one. It has to:

- run when a job it needs was skipped (`always()`)
- fail when one failed
- be skipped itself on a draft, or it would pass there

```yaml
  ci-ok:
    needs: [changes, test]
    if: ${{ always() && !github.event.pull_request.draft }}
    runs-on: ubuntu-latest
    steps:
      - if: ${{ contains(needs.*.result, 'failure') || contains(needs.*.result, 'cancelled') }}
        run: exit 1
```

## Release labels

A PR carries one of the labels in `[pr] release_labels`: the one change.md's optional
`release:` field names, else the one `[pr] kind_labels` maps its `kind` to, else none of
them. With the defaults:

| change.md says | The PR's label | Its heading in the release notes |
|---|---|---|
| `kind: feature` | `minor` | Minor Changes |
| `kind: fix` | `patch` | Patch Changes |
| `kind: docs` | `docs` | Docs |
| `release: major` (any kind) | `major` | Major Changes |
| `release: internal` | `internal` | Internal Changes, after Other Changes; collapsed by `revali release` |
| `release: skip-changelog` | `skip-changelog` | left out of the notes |
| (a PR revali did not open) | none of these | Other Changes |

- Each run that opens or reuses the PR and `revali merge` add that label (creating it first when the
  repository lacks it) and remove the list's others
  ([docs/side-effects/run.md](../side-effects/run.md#its-release-label)).
- Preflight's `ok:` line names the label inside its parentheses,
  `ok: <title> (<kind>, <n> AC: <ids>; label <name>)`.
- A `release:` value outside the list stops preflight. If change.md is edited after the run to such a
  value, `revali merge` warns and leaves the PR's labels as they are.
- `release_labels = []` turns it off: no label is added or removed, and `kind_labels` is not
  checked.

### Labels of your own

`release_labels` is by default
`["major", "minor", "patch", "docs", "internal", "skip-changelog"]`, and `kind_labels`
`{ feature = "minor", fix = "patch", docs = "docs" }`.

- A file that sets `kind_labels` replaces the whole table. A file whose `release_labels` drops a label
  the table maps to (by default `minor`, `patch`, `docs`) sets `kind_labels` too; adding a label
  needs no more.
- Label names compare in any case, as GitHub's do, and the PR gets the list's spelling.
- Configuration errors: a name listed twice, a label with a comma or surrounding spaces, a
  `kind_labels` value outside `release_labels`, and a key outside `feature`, `fix`, `docs`, `refactor`,
  `hotfix` and `small`.
- `refactor`, `hotfix` and `small` are kinds this version refuses in change.md, so those keys are
  accepted and never apply.

### Sections of the release notes

[templates/release.yml](../../templates/release.yml) groups the release notes GitHub generates by
these labels ([docs/releasing.md](../releasing.md)). `[pr] collapse_headings`, by default
`["Internal Changes"]`, names the sections of those notes that `revali release` publishes folded into
a `<details>` block, closed until a reader opens it (`[]` folds none).

A heading is the exact title of a release.yml category, case included, written without its `###` and
without surrounding spaces; anything else is a configuration error, and a title that is not in the
notes folds nothing.

## README badges

`revali badges` compares the project with its README and prints what to add and what to correct, each
with the reason and a line of Markdown to paste. It changes no file. What it suggests:

| Badge | Suggested when | Called wrong when |
|---|---|---|
| `test` | a workflow under `.github/workflows/` runs on a push to the default branch | the badge's workflow file does not exist |
| `release` | the public repository has a published Release; shields.io cannot read those of a private or internal one, and the output says so | never |
| `license` | GitHub recognises the license file | a badge with fixed words names another license |
| `python` | `requires-python` is set in the pyproject.toml at the root | a badge with fixed words starts at another version |
| a tool | `[badges] tools` names it | never |

- A badge the README already has counts by what it shows, whatever its service or style; an image in a
  code block or a comment does not count.
- The README is the one GitHub shows, in `.github/`, the root or `docs/`; one that is not Markdown is
  not checked.
- What cannot be read or asked is left out with a note, and so is a license file that differs from the
  one on the default branch.
- It also works without a `revali.toml`.

### The keys

- `[badges] check` (default `false`): with `true`, every preflight that passes its checks names the
  differences it has not named before, and the first `revali release` of a project the release badge.
  Preflight names one again when the branch changes the README or a Markdown page the README links to.
  What could not be checked goes to the log only.
- `[badges] skip` (default `[]`): badges no command names, neither to add nor to correct: `license`,
  `test`, `release`, `python`, or a name from `tools`. Any other name skips nothing, and a note says so.
- `[badges] tools` (default `[]`): the AI tools a project wants a badge for, named as the badge shows
  them, such as `["Claude Code", "Codex", "Antigravity"]`. The look of these three is in
  [templates/badges.toml](../../templates/badges.toml); any other name gets a plain grey badge without
  a link.

## Document length

`[docs] check` (default `true`): preflight names the text a change puts over the lengths in
[skill/writing-documents.md](../../skill/writing-documents.md), with the form to use in its place. Old
text that did not grow is left alone. It also names what makes
[the PR's text](../workflow/change.md#the-text-others-read) hard to read. `false` switches both off.
