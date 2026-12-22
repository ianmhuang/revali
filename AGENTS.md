# revali

## Changes go through revali

Before any change in this repository, read [CONVENTIONS.md](CONVENTIONS.md) (the project's
rules) and [skill/SKILL.md](skill/SKILL.md) (the whole flow), and follow both.
Three rules hold even before you have read them:

- Write `.revali/<branch>/change.md` from [templates/change.md](templates/change.md) before
  any code (branch `feature/x` maps to directory `feature__x`).
- Write no code until the user has approved the acceptance criteria in it.
- Never run revali on your own (`preflight` aside: it reviews, commits and pushes nothing) and
  never merge. The user asks for the review (types `/revali`, or says so in other words), or
  authorizes a named item up to the merge, as the skill describes.

### Self-check trial (temporary, revali M3.65, started 2026-12-18)

For a `kind: feature` or `kind: fix` change, commit it, then run `revali preflight` before the
first review. When the count on its `diff:` line is 300 or more, run:

    python -c "import hashlib,sys; print(int(hashlib.sha256(sys.argv[1].encode()).hexdigest(),16)%2)" <branch>

- `1`: write `selfcheck.md` in the directory that holds the branch's `change.md`
  (`.revali/feature__x/` for branch `feature/x`), one line per AC:
  `- AC-n: <code location>; <test name>` or `- AC-n: not met: <reason>`.
  Then run `revali preflight` again: it prints a `selfcheck:` line when it found the file and
  every AC has a line.
- `0`: do not write it.

In the command, `<branch>` is the full name, e.g. `feature/x`. Do not rename a branch to change
its group, and leave `[review] selfcheck` unset in `revali.toml`.
Remove this section when the trial is decided, after about 80 such changes in each group
over all the projects that take part.

## Running the tests

Run the suite with `python tests/run_parallel.py`, and a subset the same way
(`python tests/run_parallel.py tests.test_init`). Never run the whole suite with
`python -m unittest discover`: it is serial and takes over an hour on a Windows host,
against about 8 minutes in parallel.
