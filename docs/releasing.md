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

- [When the documents are checked](#when-the-documents-are-checked)
- [The documentation audit](#the-documentation-audit)
- [Making a release](#making-a-release)
- [Releasing from another branch](#releasing-from-another-branch)
- [Release notes for a project that uses revali](#release-notes-for-a-project-that-uses-revali)

## When the documents are checked

At every third release, every document a reader can reach is checked against the code.
Review covers the documents a change touches, those that link to a file it changes, and those
whose code spans name a file it changes or a word on a line it adds or removes (see
`doc_roots` in [docs/configuration/review.md](configuration/review.md#doc_roots)); a statement
elsewhere that has gone stale is only
caught by reading each document against the code, which is what the audit does. Such
statements pile up slowly, so the audit, one session per document, waits for the third
release instead of running before each one.

## The documentation audit

[tools/doc_audit.py](../tools/doc_audit.py) runs one session per document. A document is
every Markdown page in the documentation graph built from `[review] doc_roots` (the pages
reachable by links from README.md, CONVENTIONS.md, AGENTS.md and CLAUDE.md), plus the `.toml` files
under `templates/` that the graph reaches. Code, schemas and other configuration files
are not audited.

Each session goes through revali's engine for the review role, read-only: it reads the
repository with its file tools, cannot edit and cannot run commands. It answers in
[tools/doc_audit.schema.json](../tools/doc_audit.schema.json); the prompt is
[tools/doc_audit_prompt.txt](../tools/doc_audit_prompt.txt). They are not the Reviewer's
prompt or schema, so changing them does not change `PROMPT_VERSION`. A finding has a
severity:

- high: following the document fails or misleads about a public interface (a flag, a key,
  an exit code, a file or a side effect that does not exist or behaves otherwise)
- medium: a statement about behaviour that is wrong or stale
- low: wording, a missing detail, or a statement that is stale but harmless

### Running the audit

Run it from the repository root:

```
python tools/doc_audit.py --dry-run                                  # list the documents, write the prompts
python tools/doc_audit.py --budget-usd 40 --doc-usd 2                # audit every document
python tools/doc_audit.py --budget-usd 3 --doc-usd 1.5 --only README.md docs/files.md
python tools/doc_audit.py --resume <dir> --budget-usd 50
```

A document starts only while the spending so far plus its cap stays within the budget, so
the total has to leave room for one cap after the documents before it. With no
`--doc-usd` the cap is `[review] budget_usd`, which is set per project (8 in revali's own
revali.toml), so give `--doc-usd` whenever the budget is small.

| flag | meaning |
|---|---|
| `--budget-usd TOTAL` | required unless `--dry-run`, above 0; a document whose cap would take the spending past it is not started, nor is any later one |
| `--doc-usd N` | cap per document, above 0; default `[review] budget_usd` |
| `--model M` | default `[review] model` (`auto` = the top tier, as there is no author); effort and timeout are `[review]`'s |
| `--only DOC ...` | just these documents (paths as `--dry-run` lists them), audited once each in the order `--dry-run` lists them, not the order given; an unknown name stops the command |
| `--out DIR` | output directory; default a new temporary directory, printed at the start; a DIR that already holds a run is refused (continue it with `--resume`), one written by `--dry-run` is not |
| `--resume DIR` | run again the documents in DIR that are not done, with DIR's selection, model and cap; DIR's earlier spending counts against `--budget-usd`; a `--doc-usd` given here replaces the recorded cap, a `--model` other than the recorded one is refused; refused for a DIR a dry run wrote, another repository, or when the document list has changed; cannot be combined with `--dry-run`, `--out` or `--only` |
| `--dry-run` | write the prompts, start no session; the settings check below still runs |

### What the audit leaves

The output directory holds `results.json` (per document: status `done`, `error`,
`not-run` or `started`, or `ready` after a dry run; the model, cost, duration and
findings), `<document>.md` (one report per document whose session ran, `/` in the path
written as `__`), `<document>.prompt.txt` and `<document>.raw.json` (the session's raw
output), and, except after a `--dry-run`, `summary.md`: the counts per severity per
document, every high and medium finding with its evidence, and the documents not audited. `results.json` and `summary.md`
are the latest run's; a run after a dry run in the same directory rewrites the prompt of
each document it selects, and the dry run's other prompt files stay.

Exit codes: `0` no high or medium finding and every document audited, or a `--dry-run`
that wrote its prompts; `2` at least one
high or medium finding; `1` otherwise (a document failed or was not run, or the command
could not start, for instance with the engine's executable missing, or, with
`[review] user_context = false`, the user's Claude Code settings setting a login key a
session would lose: the check of `revali run`
([docs/configuration/models.md](configuration/models.md#what-is-checked-first)),
which stops a `--dry-run` and a `--resume` too, before anything is written). A session that fails,
or answers outside the schema, marks its document `error` and the audit goes on with the
next one; a failed session that reported no cost (a timeout) is charged its cap. A session
stopped by its model's usage limit or by an overloaded model ends its document as `error`,
charged what it reported, and leaves the documents after it `not-run`; `--resume` after the
reset, or later, runs them. With `[engines.claude] api_key_env` in the audited repository's
`.git/revali.toml` naming a variable that holds an API key, a usage limit does not stop the
audit: the session runs again on the key, a line says so, and the later documents start on
the key ([docs/configuration/api-key.md](configuration/api-key.md#the-api-key-switch)). The auditor has no
auto fallback, like the Reviewer ([docs/configuration/models.md](configuration/models.md#fallback-models)): with the default `[review]
fallback_model = "auto"` it runs on its model only; a fallback model named there is used as
written.

[Back to top](#releasing)

## Making a release

1. When: the maintainer decides; there is no fixed schedule. A release is made when a
   milestone is done or about five changes a user can notice have been merged, not after
   every merge. Changes to documents, tests or CI alone make no release. A bug that can
   cause a wrong merge, lose data or keep revali from running does not wait: it is released
   as soon as its fix is merged, as a patch unless step 3 gives a larger number for what
   else was merged since the last tag. The audit rule of step 2 applies to such a release
   too.
2. At every third release, audit main with [tools/doc_audit.py](../tools/doc_audit.py), as
   above: a release is audited when neither of the two releases before it was, and the
   maintainer may audit any other release too. A high or medium
   finding blocks the release until a change fixes it; low findings do not block and go
   into the release's changelog section as known issues. CHANGELOG.md is audited too, but
   a released section records what that release did and is not rewritten: a finding that
   only says a past section no longer matches the code does not block. An audited
   release's changelog section records the audit with its own version, in one of two
   forms: "From the <version> audit: ..." before what it found (the findings fixed before
   the release, the low ones left as known issues), or "The <version> audit found
   nothing." when it found nothing at all. A release that was not audited uses neither;
   [tests/test_changelog.py](../tests/test_changelog.py) fails when none of the three
   newest sections has one.
3. Pick the version, `MAJOR.MINOR.PATCH`. From 1.0.0 on, the largest of the changes merged
   since the last tag decides (the interfaces are those [CONVENTIONS.md](../CONVENTIONS.md)
   lists under Interfaces):
   - major: a user who only moves to the new version has to change something to keep
     working. A command, a flag or a `revali.toml` key is removed or renamed, a key's value
     is no longer accepted, an exit code changes its meaning, a file under
     `.revali/<branch>/` is removed, renamed or changed in its documented format, or the
     lowest supported Python version goes up.
   - minor: something is added, or behaviour or a default changes and an existing setup
     still works. The reviewer's prompt, the checklists and the default models count here:
     a verdict is not an interface.
   - patch: fixes only.

   Each number counts on its own: `1.0.9` is followed by `1.0.10`.

### The release change

4. One change, through revali like any other, that:
   - sets `VERSION` in [revali/__init__.py](../revali/__init__.py)
   - adds the section `## <version> - <YYYY-MM-DD>` at the top of
     [CHANGELOG.md](../CHANGELOG.md), dated the day the tag is planned: what the changes
     merged since the previous tag added or changed, with their PR numbers
     (`git log --oneline v<previous>..main`), and, when the release is audited, the audit's
     low findings as known issues
   - updates the version in README's Status paragraph
   - updates the tests that pin the version:
     [tests/test_docs_split.py](../tests/test_docs_split.py) and
     [tests/test_review_docssplit.py](../tests/test_review_docssplit.py).
     [tests/test_changelog.py](../tests/test_changelog.py) fails when the newest changelog
     section is not `VERSION`, and when a test that pins the version is not named here. It
     sees a pin written as a string literal inside an `assert...()` call or an `assert`
     statement; a version held in a variable and compared later is not seen. A test that
     checks a changelog section looks its heading up instead of taking it by position, so
     the next release's section does not break it; the pin detector does not see a heading.
   - adds the new version and its date to `RELEASED` in tests/test_changelog.py, and the
     PR numbers its section must name to that test's list; nothing forces this, as the
     test checks only the tail of the list.
   - carries `release: skip-changelog` in its change.md, also when it fixes the audit's
     findings in the documents: the release's changelog section records those fixes, so
     the generated notes need no line for the change itself.

### The tag and the Release

5. After the merge, and only on the maintainer's word: an annotated tag on the merge commit,
   pushed to origin, and the GitHub Release for it. The section's heading carries the tag's
   date; when the tag is made on another day than step 4 planned, a change that corrects the
   heading comes first, and the tag goes on that change's merge commit. With the base branch
   checked out and pulled to that commit, `revali release` does all three:

   ```
   python <revali dir>/revali.py release <version> --notes "<lead line>"
   ```

   It first checks, and on a failed check exits 2 having created nothing: the version is
   `X.Y.Z` (a leading `v` is accepted; the tag is `v<version>`); HEAD is on the base branch
   (`[project] base_branch`, else the repository's default branch; `[project]
   release_branch` when it is set, see Releasing from another branch below),
   the working tree is clean, and HEAD is `origin/<that branch>` after a fetch;
   `.github/release.yml` is in HEAD; the
   tag does not exist here or on origin on another commit; and every GitHub check run on
   HEAD has passed (one still running is a refusal, not a wait). Only check runs are read
   (GitHub Actions and other apps; the older commit statuses are not), every page of them;
   a commit with none passes with a note, which is also what GitHub reports in the first
   seconds after a push, before a workflow has registered its runs. Then it asks GitHub for
   the notes it generates for the tag on HEAD (`gh api -X POST
   repos/{owner}/{repo}/releases/generate-notes`, which stores nothing): the merged PRs
   since the previous tag, grouped by their release labels through
   [.github/release.yml](../.github/release.yml). `--notes` puts one lead line above them,
   saying why the version exists (the first sentence of its changelog section will do), and
   each section whose heading `[pr] collapse_headings` lists (by default `Internal
   Changes`) is folded into a `<details>` block: the Release shows it closed, with its
   number of entries, and a click opens it. Then it makes the tag, its message
   `<repository name> <version>: <lead line>`, pushes it, and publishes the Release with
   those notes
   (`gh release create v<version> --verify-tag --title <title> --notes-file <file>`).
   `--notes` may be left out: the tag message is then `<repository name> <version>` and the
   Release carries the generated notes alone. When a step fails (exit 1), run the same command again: a tag already on HEAD
   is kept, and only the steps still missing run; with the Release already there it prints
   its URL and exits 0. Once the tag is on origin on HEAD the rerun does not check CI again:
   when `revali release` pushed it, the check ran before the push, and a workflow that runs
   on every push runs for the tag too, on the same commit; a tag pushed by hand is taken as
   it is, with no CI check. `--dry-run` runs the checks and prints a line naming the
   release branch and the base it checked against, then the commands it would run and the
   notes it would publish. By hand, the same three steps are below; GitHub's
   `--generate-notes` lists the Internal Changes section open, as release.yml has no way to
   fold a section:

   ```
   git tag -a v<version> -m "revali <version>: <what it brings>" <merge commit>
   git push origin v<version>
   gh release create v<version> --verify-tag --generate-notes --notes "<lead line>"
   ```

   Last, once the release is published, move the checkout other projects run from to the
   new tag while no run from that checkout is in progress
   (`git -C <revali dir> fetch --tags`, then `git -C <revali dir> checkout v<version>`;
   see Updating in [getting-started.md](getting-started.md#updating)).

[Back to top](#releasing)

## Releasing from another branch

A project that reviews its changes on one branch (`develop`) and releases from another
(`main`) sets both in revali.toml:

```toml
[project]
base_branch = "develop"     # every revali run reviews and merges here
release_branch = "main"     # revali release tags here
```

A release then reaches `main` through a release pull request from `develop`, merged with a
merge commit. `revali release` runs on `main` with the checks above, with `main` in place of
the base branch: HEAD on `main`, the tree clean, HEAD equal to `origin/main` after a fetch,
`.github/release.yml` in HEAD, every check run on HEAD passed. It also fetches `develop` and
requires HEAD to be a merge commit of exactly two parents whose second parent, the side the
release pull request merged, is in `origin/develop`, and whose tree is that second parent's
tree. What the tag carries is then exactly a commit already reviewed on `develop`, whatever
else `main`'s history holds. A squashed or rebased release pull request leaves one parent and
is refused with a message saying to merge it with a merge commit. A merge of a branch that
never reached `develop`, such as a hotfix branch merged straight into `main`, is refused too;
so is a release merge whose tree differs from `develop`'s, which happens when a commit was
made straight on `main` below it or the merge commit itself changed something (a conflict
resolution), and the message names the paths that differ (the first five, then a count of
the rest). The fix goes to `develop` first,
by a cherry-pick or a merge of `main` into `develop`, and comes back in the next release
pull request. The tag, the
generated notes and the GitHub Release all use that merge commit, and a rerun finishes a
release that stopped half-way as it does on one branch. `--dry-run` prints the release branch
and the base it checked against.

### A checkout of one branch

A checkout cloned with a single branch (`git clone --single-branch`, or a CI checkout of
`main` only) fetches only that branch, so `origin/develop` never appears and `revali
release` refuses with a message saying so. Run
`git remote set-branches --add origin develop` once in that checkout; from then on the
fetch brings `develop` too.

revali does not make the release itself: the version bump, the release pull request and its
merge are the project's, and no branch is created or deleted. With `release_branch` empty
(the default), or naming the base branch, `revali release` tags the base branch and checks no
merge commit.

[Back to top](#releasing)

## Release notes for a project that uses revali

Every PR revali opens carries one release label (`major`, `minor`, `patch`, `docs`,
`internal` or `skip-changelog` by default) taken from its change.md: the `release:` field
when it has one, else the label `[pr] kind_labels` gives its kind (`minor`, `patch` or
`docs`); `major`, `internal` and `skip-changelog` come from `release:` only
([docs/configuration/pull-requests.md](configuration/pull-requests.md#release-labels)). `internal` is for a change no user of the
project can notice (tests, CI, internal tooling): it is still listed, under Internal
Changes, which `revali release` publishes collapsed, so a label put on the wrong change
hides nothing. `skip-changelog` leaves a PR out of the notes; keep it for what needs no line
at all, such as a release's own version bump. The Reviewer checks the label against the
diff ([checklists/default.md](../checklists/default.md)).

### A project's own release.yml

`revali init` writes `.github/release.yml` from [templates/release.yml](../templates/release.yml)
when the project has none; a project set up without `init` copies it there by hand. With
it, `gh release create v<version> --verify-tag --generate-notes --notes "<lead line>"` after
each tag gives the same grouped notes: Major, Minor, Patch and Docs changes, the rest under
Other, then Internal Changes, a PR labelled `skip-changelog` (`release: skip-changelog` in change.md) left out. A project that labels PRs another way sets
`[pr] release_labels = []`, and revali leaves its labels alone. A project whose
`.github/release.yml` was copied from an earlier template has no Internal Changes category
until it takes the current one: an `internal` PR then falls under Other Changes, still
listed, and is not collapsed.

GitHub reads `.github/release.yml` from the tagged commit, so commit the file before the
tag: a release whose tag predates the file lists its PRs ungrouped under "What's Changed",
and `--generate-notes` cannot be pointed at a newer copy.

[Back to top](#releasing)
