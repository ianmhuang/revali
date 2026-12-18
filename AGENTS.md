# revali

## Changes go through revali

Read [CONVENTIONS.md](CONVENTIONS.md) before any task in this repository: it holds the
project's rules.

Before implementing any change in this repository, write
`.revali/<branch>/change.md` from [templates/change.md](templates/change.md)
(branch `feature/x` maps to directory `feature__x`). Keep `status: draft`,
fill in the front matter (`title`, `kind`, `author_model`) and `Request`
(the user's words, verbatim), `Goal`, numbered `Acceptance criteria`,
`Out of scope`, and `Dependencies`, then show the
acceptance criteria to the user and wait for approval. Delete the
`status: draft` line only after the user approves; revali refuses drafts.
Then implement, write your own tests, run the existing suite, fill in
`What`, and commit. Then run `python <revali dir>/revali.py preflight` (it reviews,
commits and pushes nothing) and update any document it lists that your change has made stale.
Never run revali on your own otherwise; the user asks for the
review (types `/revali`, or says so in other words). Details:
[skill/SKILL.md](skill/SKILL.md).

### Self-check trial (temporary, revali M3.65, started 2026-12-18)

For a `kind: feature` or `kind: fix` change of 300 or more changed lines, by the count on the
`diff:` line of `revali preflight`, run this before the first review:

    python -c "import hashlib,sys; print(int(hashlib.sha256(sys.argv[1].encode()).hexdigest(),16)%2)" <branch>

- `1`: write `.revali/<branch>/selfcheck.md`, one line per AC:
  `- AC-n: <code location>; <test name>` or `- AC-n: not met: <reason>`.
- `0`: do not write it.

`<branch>` is the full name, e.g. `feature/x`. Do not rename a branch to change its group,
and leave `[review] selfcheck` unset in `revali.toml`.
Remove this section when the trial is decided, after about 80 such changes in each group
over all the projects that take part.

## Running the tests

Run the suite with `python tests/run_parallel.py`, and a subset the same way
(`python tests/run_parallel.py tests.test_init`). Never run the whole suite with
`python -m unittest discover`: it is serial and takes over an hour on a Windows host,
against about 8 minutes in parallel.
