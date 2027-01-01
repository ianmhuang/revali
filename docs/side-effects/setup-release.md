# What setup, badges and releases do

Three commands you start by hand: `revali init`, `revali badges` and `revali release`. Of the three only
`revali release` changes anything on GitHub.

## `revali init`

Once per project, in the working tree it runs in, from revali's templates:

| File | What happens |
|---|---|
| `revali.toml`, `CONVENTIONS.md`, `.github/release.yml` | written when it does not exist |
| `AGENTS.md` | written when it does not exist; an existing one that lacks the snippet block's heading gets the block appended |
| the entry file of each author tool: `CLAUDE.md` by default, `GEMINI.md` with `--author agy`, none with `--author codex` | the same, but nothing is appended to a `CLAUDE.md` that already has an `@AGENTS.md` line |
| the state directory | ignored the way [a run does](run.md#before-the-review), without the commit |

No existing file is overwritten, nothing is committed or pushed, and gh is not called. The only git calls find
the repository root and ask `git check-ignore`.

## `revali badges`

It only reads: `gh repo view` (preflight has that answer already), `gh api repos/{owner}/{repo}/license` and
`gh api repos/{owner}/{repo}/releases/latest`. Nothing in the repository or on GitHub changes.

With `[badges] check = true` it is also done:

- in the first `revali release` of a project
- in preflight, in `revali preflight` and `revali run` alike, which keeps what it has named in
  `~/.revali/badges/<owner>__<repo>.json`, outside the repository

## `revali release`

`revali release <version>` runs on the base branch, or on `[project] release_branch` when it names another
branch. A failed check, or `--dry-run`, creates and pushes nothing; no branch, commit or file is touched
([docs/releasing/release.md](../releasing/release.md)).

1. It fetches: `git fetch origin <base>`; with a release branch `git fetch origin <release branch>` and then
   `git fetch origin <base>`.
2. It checks. With a release branch its merge check reads `git rev-list --parents`,
   `git merge-base --is-ancestor`, `git rev-parse <commit>^{tree}` and `git diff --name-only`. The tag is
   looked up with `git ls-remote origin`, and GitHub with `gh repo view`, `gh api` of HEAD's check runs and
   `gh release view`.
3. When the Release does not exist yet, it asks for the notes:
   `gh api -X POST repos/{owner}/{repo}/releases/generate-notes`. GitHub stores nothing for it.
4. When every check passes, it makes an annotated tag `v<version>` on HEAD (`git tag -a`) and pushes it:
   `git push origin refs/tags/v<version>`.
5. It publishes a GitHub Release for the tag:
   `gh release create --verify-tag --title <title> --notes-file <file>`.

The file of step 5 is a temporary one, written before the tag is made and removed afterwards; a file that
cannot be removed is named in a warning.

A tag already on HEAD here is not made again, and is pushed when origin lacks it; one already on origin on HEAD
is neither made nor pushed, and an existing Release is left alone.
