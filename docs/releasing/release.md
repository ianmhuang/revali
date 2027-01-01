# Making a release

When a release is made, which number it gets, and what `revali release` checks and does.
The steps are revali's own; a project that uses revali picks its number by step 3, sets
its own version and runs step 5.

## The steps

1. When: the maintainer decides; there is no fixed schedule. A release is made when a
   milestone is done or about five changes a user can notice have been merged, not after
   every merge.
   - Changes to documents, tests or CI alone make no release.
   - A bug that can cause a wrong merge, lose data or keep revali from running does not
     wait: it is released as soon as its fix is merged, as a patch unless step 3 gives a
     larger number for what else was merged since the last tag. The audit rule of step 2
     applies to such a release too.
2. At every third release, audit main with
   [tools/doc_audit.py](../../tools/doc_audit.py) ([docs/releasing/audit.md](audit.md)):
   a release is audited when neither of the two releases before it was, and the
   maintainer may audit any other release too.
   - A high or medium finding blocks the release until a change fixes it; low findings
     do not block and go into the release's changelog section as known issues.
   - CHANGELOG.md is audited too, but a released section records what that release did
     and is not rewritten: a finding that only says a past section no longer matches the
     code does not block.
   - An audited release's changelog section records the audit with its own version, in
     one of two forms: "From the <version> audit: ..." before what it found (the
     findings fixed before the release, the low ones left as known issues), or "The
     <version> audit found nothing." when it found nothing at all.
   - A release that was not audited uses neither;
     [tests/test_changelog.py](../../tests/test_changelog.py) fails when none of the
     three newest sections has one.

### The number

3. Pick the version, `MAJOR.MINOR.PATCH`. From 1.0.0 on, the largest of the changes
   merged since the last tag decides (the interfaces are those
   [CONVENTIONS.md](../../CONVENTIONS.md) lists under Interfaces):
   - major: a user who only moves to the new version has to change something to keep
     working:
     - A command, a flag or a `revali.toml` key is removed or renamed
     - a key's value is no longer accepted
     - an exit code changes its meaning
     - a file under `.revali/<branch>/` is removed, renamed or changed in its documented
       format
     - the lowest supported Python version goes up
   - minor: something is added, or behaviour or a default changes and an existing setup
     still works. The reviewer's prompt, the checklists and the default models count
     here: a verdict is not an interface.
   - patch: fixes only.

   Each number counts on its own: `1.0.9` is followed by `1.0.10`.

### The release change

4. One change, through revali like any other, that:
   - sets `VERSION` in [revali/__init__.py](../../revali/__init__.py)
   - adds the section `## <version> - <YYYY-MM-DD>` at the top of
     [CHANGELOG.md](../../CHANGELOG.md), dated the day the tag is planned: what the
     changes merged since the previous tag added or changed, with their PR numbers (`git
     log --oneline v<previous>..main`), and, when the release is audited, the audit's
     low findings as known issues
   - updates the version in README's Status paragraph
   - updates the tests that pin the version:
     [tests/test_docs_split.py](../../tests/test_docs_split.py) and
     [tests/test_review_docssplit.py](../../tests/test_review_docssplit.py)
   - adds the new version and its date to `RELEASED` in tests/test_changelog.py, and the
     PR numbers its section must name to that test's list; nothing forces this, as the
     test checks only the tail of the list
   - carries `release: skip-changelog` in its change.md, also when it fixes the audit's
     findings in the documents: the release's changelog section records those fixes, so
     the generated notes need no line for the change itself

   What [tests/test_changelog.py](../../tests/test_changelog.py) sees:
   - It fails when the newest changelog section is not `VERSION`, and when a test that
     pins the version is not named here.
   - It sees a pin written as a string literal inside an `assert...()` call or an
     `assert` statement; a version held in a variable and compared later is not seen.
   - A test that checks a changelog section looks its heading up instead of taking it by
     position, so the next release's section does not break it; the pin detector does
     not see a heading.

### The tag and the Release

5. After the merge, and only on the maintainer's word: an annotated tag on the merge
   commit, pushed to origin, and the GitHub Release for it. With the base branch checked
   out and pulled to that commit, `revali release` does all three:

   ```
   python <revali dir>/revali.py release <version> --notes "<lead line>"
   ```

   - The section's heading carries the tag's date. When the tag is made on another day
     than step 4 planned, a change that corrects the heading comes first, and the tag
     goes on that change's merge commit.
   - By hand, the same three steps are below; GitHub's `--generate-notes` lists the
     Internal Changes section open, as release.yml has no way to fold a section:

   ```
   git tag -a v<version> -m "revali <version>: <what it brings>" <merge commit>
   git push origin v<version>
   gh release create v<version> --verify-tag --generate-notes --notes "<lead line>"
   ```

   Last, once the release is published, move the checkout other projects run from to the
   new tag while no run from that checkout is in progress (`git -C <revali dir> fetch
   --tags`, then `git -C <revali dir> checkout v<version>`; see Updating in
   [docs/getting-started.md](../getting-started.md#updating)).

## What it checks first

`revali release` makes these checks in order. The first that does not hold ends it, with
nothing created.

| It requires | Exit if not | What to do |
|---|---|---|
| it runs inside a git working tree | 1 | run it in the project's repository |
| the version is `X.Y.Z`, without leading zeros; a leading `v` is accepted, and the tag is `v<version>` | 2 | correct the number |
| `gh` is installed, the configuration is valid, and GitHub answers for this repository | 1 | do what the message says |
| the base branch is known: `[project] base_branch`, else the repository's default branch | 1 | set `[project] base_branch` |
| HEAD is on the base branch, or on `[project] release_branch` when it is set ([docs/releasing/branches.md](branches.md)) | 2 | check that branch out |
| the working tree is clean; the state directory does not count | 2 | commit or remove the changes |
| HEAD is `origin/<that branch>` after a fetch | 2; 1 when the fetch fails | pull or push |
| `.github/release.yml` is in HEAD | 2 | commit it; `revali init` writes it |
| with a `release_branch` of its own, HEAD is a [release merge](branches.md#what-it-refuses) | 2 | see that page |
| the tag does not exist, here or on origin, on another commit | 2 | take another number; a tag that is only here and wrong can be deleted |
| every GitHub check run on HEAD has passed | 2 | failed: fix it, and release the fix's merge commit; still running: run the command again later |
| GitHub says whether the Release exists, and generates its notes | 1 | run the same command again |

- Any other git or gh call that fails or times out ends it with exit 1.
- Only check runs are read (GitHub Actions and other apps; the older commit statuses are
  not), every page of them.
- A commit with no check run passes with a note, which is also what GitHub reports in
  the first seconds after a push, before a workflow has registered its runs.

## What it does

1. It asks GitHub for the notes it generates for the tag on HEAD (`gh api -X POST
   repos/{owner}/{repo}/releases/generate-notes`, which stores nothing): the merged PRs
   since the previous tag, grouped by their release labels through
   [.github/release.yml](../../.github/release.yml).
2. It makes the tag, its message `<repository name> <version>: <lead line>`.
3. It pushes the tag.
4. It publishes the Release with those notes (`gh release create v<version> --verify-tag
   --title <title> --notes-file <file>`).

| Option | What it does |
|---|---|
| `--notes "<lead line>"` | one line above the notes, saying why the version exists; the first sentence of its changelog section will do |
| `--dry-run` | runs the checks, then prints the release branch and the base it checked against, the commands it would run and the notes it would publish |

- `--notes` may be left out: the tag message is then `<repository name> <version>` and
  the Release carries the generated notes alone.
- Each section of the notes whose heading `[pr] collapse_headings` lists (by default
  `Internal Changes`) is folded into a `<details>` block: the Release shows it closed,
  with its number of entries, and a click opens it.

## When it stops half-way

A step that fails ends it with exit 1. A tag already on HEAD is kept, and only the steps
still missing run:

| What failed | What exists by then | The same command again |
|---|---|---|
| a check, the notes, or writing them to a temporary file | nothing | starts over |
| `git tag` | nothing | starts over |
| `git push origin` | the tag, here | makes the checks again, CI included, then pushes and publishes |
| `gh release create` | the tag, here and on origin | makes the checks again without CI, then publishes |
| nothing, or only GitHub's answer was lost | the tag and the Release | prints the Release's URL and exits 0 |

- Once the tag is on origin on HEAD the rerun does not check CI again: when `revali
  release` pushed it, the check ran before the push, and a workflow that runs on every
  push runs for the tag too, on the same commit.
- A tag pushed by hand is taken as it is, with no CI check.
- Run it again before anything else is merged. Once the branch has moved on, the tag is
  on another commit and the command refuses; finish by hand then, as in step 5.
