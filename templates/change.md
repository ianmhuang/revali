---
title: <one main thing in at most 72 characters; becomes the PR title>
kind: feature
author_model: <model id of the session that writes the code>
status: draft
---

<!-- Before implementation: fill in Request, Goal, Acceptance criteria,
     Out of scope, Dependencies; show the acceptance criteria to the user.
     Impact on users is optional: what someone who uses the project notices,
     and what they have to do, if anything.
     Delete the "status: draft" line only after the user approves; revali
     refuses a draft. After implementation: fill in What, Why and How it
     was checked. The PR description shows Impact on users, What, Why and
     Related; the rest is in collapsed blocks there, one per topic, How it
     was checked too unless it contains the word "unverified". What is
     unverified and what users have to do is never only in How it was checked.
     The first paragraph of What and of Why goes into the merge commit
     without the rest: write one that can be read on its own, and put a
     list below it (of a list that comes first, only its first item goes
     there). What has at most 5 items and names no AC, except one marked
     "(real)" with its result. A first paragraph of Why
       bad:  Each of the three hid or lost a result.
       good: A wait with a bad timeout, a base rerun without ssh and a
             round of another version each hid or lost a result.
     Related is optional, one item for each pull request or issue a reader
     has to know about (this change completes, corrects, replaces or
     depends on it): "- #207: fixes the low finding of its round 2", or
     "- owner/repo#207: ...". They go into the merge commit.
     An AC holds one behaviour that can be checked; a second behaviour gets
     an AC of its own.
     Each AC is "- AC-n: text", optionally with a note before the colon
     ("- AC-2 (PR #30 F1): text"); its continuation lines, indented or
     not, join its text up to a blank line, a "## " section heading, a
     list item indented no deeper than the AC, or another AC line at any
     indent, which starts a new AC. Under "Acceptance criteria",
     any other line that starts like an AC stops preflight (inside an AC's
     text only a list item or an "AC-n:" line does, so "-AC-2 text" right
     under an AC joins it); other sections are not checked. A
     paragraph that merely begins with an AC id, without a bullet or a
     colon, is prose.
     When the changed behaviour depends on something outside the repository
     that the tests replace with a fake or a hand-made sample (real files,
     hardware, another program or service), add an AC for trying it on the
     real thing and mark it "(real)", such as "AC-3 (real): the section list
     of two real PDFs from different publishers matches their printed
     contents"; the Reviewer judges only a marked AC this way. Record the result
     in What; when you cannot try it, write "unverified" and what is missing
     there and tell the user before the review. The AC and What go
     into the PR description: no confidential or personal data. When tests
     in the repository show the behaviour in full, write nothing about this.
     Optional front matter: "release: <label>" gives the PR that release
     label instead of the one [pr] kind_labels maps the kind to (a fix that
     adds a flag is "minor", say); it must be one of [pr] release_labels,
     in any case. "release: internal" is for a change no user of the
     project can notice (tests, CI, internal tooling): it is listed under
     Internal Changes, which `revali release` publishes collapsed.
     "release: skip-changelog" leaves the PR out of the notes; keep it for
     what needs no line at all, such as a release's own version bump.
     Optional front matter of a fix for a bug an earlier pull request brought
     in, counted by `revali stats --quality`: "escaped_from: #<number>",
     "found_by: user" (or author, ci, review, audit, other), and "ac_gap: yes"
     when a criterion of that pull request was wrong or missing, else "no". -->

## Request
<the user's instruction to the author session, verbatim, in its original language>

## Goal
<what must be true when this is merged>

## Acceptance criteria
- AC-1: <one observable behaviour a test can check>
- AC-2: <another one; the reviewer maps every AC to a test, or records why it cannot be tested>

## Out of scope
<what this change deliberately does not do>

## Dependencies
<new or changed dependencies and why; "none" if none>

## Impact on users
<optional: what a user of the project notices and has to do; delete the section when it adds nothing to What>

## What
<what changed: one paragraph that can be read on its own, then at most 5 items>

## Why
<the problem this solves, when the request does not already say; the first paragraph can be read on its own>

## Related
<optional: "- #n: what this change has to do with it"; delete the section when there is none>

## How it was checked
<what was compared, which tests changed and why, which commands ran with what result>
