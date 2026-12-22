<!-- Paste the block below into the project's AGENTS.md, which every author tool reads
     (some natively, Claude Code through the import in CLAUDE.md). The checklist named in
     its first paragraph must be the file set as review.checklist in revali.toml
     (CONVENTIONS.md by default). -->

## Changes go through revali

Before any change in this repository, read `CONVENTIONS.md` (the project's
rules) and `<revali dir>/skill/SKILL.md` (the whole flow), and follow both.
Three rules hold even before you have read them:

- Write `.revali/<branch>/change.md` from `<revali dir>/templates/change.md` before
  any code (branch `feature/x` maps to directory `feature__x`).
- Write no code until the user has approved the acceptance criteria in it.
- Never run revali on your own (`preflight` aside: it reviews, commits and pushes nothing) and
  never merge. The user asks for the review (types `/revali`, or says so in other words), or
  authorizes a named item up to the merge, as the skill describes.
