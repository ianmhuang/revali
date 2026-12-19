<!-- Paste the block below into the project's AGENTS.md, which every author tool reads
     (some natively, Claude Code through the import in CLAUDE.md). The checklist named in
     its first paragraph must be the file set as review.checklist in revali.toml
     (CONVENTIONS.md by default). -->

## Changes go through revali

Read `CONVENTIONS.md` before any task in this repository: it holds the project's rules.

Before implementing any change in this repository, write
`.revali/<branch>/change.md` from `<revali dir>/templates/change.md`
(branch `feature/x` maps to directory `feature__x`). Keep `status: draft`,
fill in the front matter (`title`, `kind`, `author_model`) and `Request`
(the user's words, verbatim), `Goal`, numbered `Acceptance criteria`,
`Out of scope`, and `Dependencies`, then show the
acceptance criteria to the user and wait for approval. Delete the
`status: draft` line only after the user approves; revali refuses drafts.
Then implement, write your own tests, run the existing suite, fill in
`What`, and commit. When `revali.toml` sets `[review] selfcheck = true`, write
`.revali/<branch>/selfcheck.md` before the first review of a change that is not
`kind: docs` and has at least `[review] selfcheck_min_lines` changed lines (300 by
default): one line per AC, `- AC-n: <code location>; <test name>` or
`- AC-n: not met: <reason>`. revali moves it out of the repository when the
review starts, so the Reviewer does not find it in the working tree.
Then run `python <revali dir>/revali.py preflight` (it reviews, commits and pushes
nothing) and update
any document it lists that your change has made stale, and rewrap the long lines it names.
Never run revali on your own otherwise; the user asks for the
review (types `/revali`, or says so in other words). Details:
`<revali dir>/skill/SKILL.md`.
