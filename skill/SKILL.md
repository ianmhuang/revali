---
name: revali
description: Send the current branch through revali (independent review, acceptance tests, sandbox validation, manual merge). Use only when the user types /revali, asks for the revali review in other words, or has authorized a named item up to the merge.
---

# revali

A change goes through three phases. The user opens two of them:
approval of the acceptance criteria, and asking for the review (`/revali`, or
the same request in other words). Never run revali on your
own; that request is the user's authorization for the git and GitHub
actions it performs (push, draft PR and its comments, test commits (none with
`[review] tests = "archive"`), marking the PR ready, an issue for a failure the base
already had; docs/side-effects.md lists them all). The user can also authorize a named
item in advance, up to and including the merge: see "One authorization up to the merge"
below.

The commands below start with `python`. On a system where Python 3 is only `python3`, type
`python3` instead.

## Setting a project up

When the user asks you to set a repository up for revali, first ask the user which author
tools they use (`revali.py init --help` lists the known ones), then run
`python <revali dir>/revali.py init` with one `--author <tool>` for each. init asks for
them only in a terminal, so a run of yours without `--author` sets up the default tool
alone, whatever the user uses.
Show the user the `next:` text it prints. docs/getting-started.md, Project setup, has the rest.

## Phase 1: acceptance criteria, before any code

Do this when a task starts in a repository that has `revali.toml` (the
project's AGENTS.md says so; see `templates/AGENTS-snippet.md`).

1. Create the feature branch (not the base branch). When another session
   is active in this repository, create it in a worktree of your own
   (`git worktree add ../<name> -b <branch>` from the primary tree) and work
   there: a checkout runs one revali pipeline at a time, and one working
   tree has one checked-out branch.
2. Write `.revali/<branch>/change.md` from `templates/change.md` in the
   revali repo. Branch `feature/x` maps to directory `feature__x`. Keep
   `status: draft`. Fill in:
   - `title`: becomes the PR title and the merge commit's: one main thing, at most
     72 characters. Put the rest in `What`.
   - `kind`: feature | fix | docs.
   - `author_model`: your model id.
   - `release` (optional): the PR's release label when the kind's label
     (`[pr] kind_labels`: feature minor, fix patch, docs docs) is wrong for
     it, e.g. `release: minor` for a fix that adds a flag, `release: major`
     for a change users must prepare for, `release: internal` for one no
     user of the project can notice (tests, CI, internal tooling; listed
     collapsed), `release: skip-changelog` only for what needs no line at
     all, such as a release's own version bump. The Reviewer checks it.
   - `escaped_from: #<number>`, `found_by: user|author|ci|review|audit|other` and
     `ac_gap: yes|no` (each optional, `kind: fix` only): when the bug came in with an
     earlier pull request that was merged, which one, how it was found, and whether one
     of its criteria was wrong or missing. Leave out what you cannot tell from the
     history; do not guess.
   - `Request`: the user's instruction to you, verbatim, original language.
   - `Goal`: what must be true when this is merged.
   - `Acceptance criteria` as `- AC-n: ...`, each an observable behaviour
     one test can check, except one marked `(real)` (below), which no test has to
     check. Derive them from the request and from what you
     know of the code; list edge and failure cases, not only the happy path.
     Write each as `- AC-n: text`; a note in parentheses before the colon
     (`- AC-2 (PR #30 F1): text`) is fine, and continuation lines, indented
     or not, join the AC's text up to a blank line, a `## ` section heading, a
     list item indented no deeper than it, or another AC line at any indent,
     which starts a new AC. In that section, any other line that starts like an
     AC stops preflight (inside an AC's text only a list item or an `AC-n:` line
     does, so `-AC-2 text` right under an AC joins it); other sections are not
     checked. A paragraph that merely begins with an AC id, without a bullet or
     a colon, is prose.
     When the changed behaviour depends on something outside the repository that
     the tests replace with a fake or a hand-made sample (real files or data,
     hardware, an operating system, another program or service, a live model),
     add an AC for trying it on the real thing: what will be tried, which and
     how many, and the result expected. Mark it `(real)`, as in
     `- AC-3 (real): the section list of two real PDFs matches their printed
     contents`; the Reviewer treats an unmarked one as an ordinary AC. No test
     in the repository has to check
     this AC; Phase 2 says how to record it. When tests in the repository can
     show the changed behaviour in full, write nothing about this, not even
     "not applicable".
   - One AC holds one behaviour that can be checked; a second one gets an AC of its
     own.
   - `Out of scope`, `Dependencies`.
   Leave `What` and `Why` for phase 2.
3. Show the acceptance criteria to the user and wait. When you are writing
   a plan for approval, they are part of the plan; otherwise ask plainly. If the user changes an AC,
   rewrite it as they said. Acceptance criteria cannot be waived: revali
   refuses a change.md without at least one `- AC-n:` line (or with one
   shorter than 8 characters), `kind: docs` included. For a small change
   one AC that states the request's observable outcome is enough.
4. When the user approves, delete the `status: draft` line. revali refuses
   a draft, so nothing downstream can run on unapproved criteria.

## Phase 2: implement

Write the code and your own tests (the project's rules on tests apply as
usual; the reviewer's acceptance tests come on top, they do not replace
yours). Run the existing suite plus your tests locally before committing.
On a branch's first run (no review round yet, not `kind: docs`) revali runs
the existing suite in the sandbox as a baseline and stops with exit 1 if it
is red; by default (`[validate] parallel_baseline`) it runs alongside the
push, the draft PR and review round 1, so a red suite can leave the branch
pushed with its draft PR open. Later runs do not repeat it before review.
Commit everything on the feature branch (with the user's go-ahead when their rules
require one for commits).

Fill in the sections of `change.md` that people read on the PR:

- `What`: one paragraph that can be read on its own, then at most 5 items. No AC ids:
  who reads the merge commit does not have the criteria. Only an AC marked `(real)` is
  named, with its result.
- `Why`, if the request does not already say: the problem. The first paragraph of `What`
  and of `Why` goes into the merge commit without the rest, so it may not lean on a list or
  on another section.
  - Bad: "Each of the three hid or lost a result."
  - Good: "A `wait` with a bad timeout, a base rerun without `ssh` and a round of another
    version each hid or lost a result."
- `Impact on users`, when a user of the project notices the change or has to do something.
- `Related`, when a reader has to know about another pull request or issue: one that this
  change completes, corrects, replaces or depends on. One item each:
  `- #207: fixes the low finding of its round 2` (or `owner/repo#207`). They go into the
  merge commit.
- `How it was checked`: what you compared, which tests changed and why, which commands ran
  with what result. The PR shows it in a collapsed block.

What is unverified and what users have to do is never only in `How it was checked`: it goes
into `What` or `Impact on users` too.

Before you write or change a document people read, read `writing-documents.md` beside this
file (skill/writing-documents.md): which content becomes a table, a list or a diagram, and
how long text may get. The project's own rules win.

When an AC asks for a try on the real thing, do it before the user asks for the
review, and record in `What` what you used and what came out, compared with the
result the AC expects: that it ran without an error is not enough. Try it again
when a later fix changes the code it covers. The AC and `What` both go into the
PR description, so keep confidential and personal data out of them. When you
cannot try it, write "unverified" and what is missing in `What`, and tell the
user before the review; the user decides whether to go on.

Then, when the project sets `[review] selfcheck = true` or its instructions ask
for it, check every AC against what you wrote before the first review, and write
`.revali/<branch>/selfcheck.md`: one line per AC of `change.md`,
`- AC-n: <file and function>; <test name>` where it is done, or
`- AC-n: not met: <reason>` where it is not, and say why in `change.md` too. Read
the code to write each line; an AC you cannot point at is one the review would
send back. Preflight stops with exit 2 when an AC has no line. The file is for you
and the record, not for the Reviewer: revali moves it out of the repository
before the review starts, so it is gone from `.revali/<branch>/` once the first
round begins and comes back there for the archive (docs/files/branch.md). Changes under
`[review] selfcheck_min_lines` lines (300 by default) and `kind: docs` need none.

Last, run `python "<revali dir>/revali.py" preflight`. It starts no review and
commits and pushes nothing, so it is not running revali in the sense of the rule
that the user asks for the review. When it passes it may print reminders, at most 10 of
each kind except the first:

- `edits to an earlier Reviewer's test files`, every such file with `no approval needed` or
  `ask the user`. "Acting on the result" below says what to do with each.
- Documents of `[review] doc_roots` that link to a file you changed or name something you
  added or removed, and that you left as they were. Read each one, and update (and commit)
  a statement your change has made stale. The Reviewer gets the full list, with any past the
  10 and the related documents you did change.
- A title, or a `What`, that makes the PR hard to read (`[docs] check`): shorten it. An item
  of `Related` in another form: correct it, or the merge commit leaves it out.
- New text in Markdown files that is too long to read (`[docs] check`). Give it the form the
  line suggests.
- Lines of prose you left longer than the text around them. Rewrap those paragraphs and
  commit.
- With `[badges] check = true`, README badges that do not match the project. Each is named
  once, so pass it on to the user, and change the README only when they want it.

Run preflight again after you fix a round's findings, before the next `run`.

## Phase 3: the review, when the user asks for it or has authorized it

Say "invoking revali", then:

```
python "<revali dir>/revali.py" run
python "<revali dir>/revali.py" wait --timeout 9m
```

`run` detaches and returns at once. Call `wait` repeatedly until it returns
something other than 4. Run it in the background if your shell tool can.
When `run` itself returns 1 (a dirty working tree, another run in progress),
nothing was started: report its message and fix the cause before running
again (but see the note below).
Some tools end every process a command started once the command returns, the
detached run with them; `wait` then says the run
"ended before it recorded anything". With such a tool, run
`python "<revali dir>/revali.py" run --foreground` instead, as a background command if
the tool has them, and read its output in place of `wait`'s: it prints the result and
exits with the codes below.

Acting on the result:

- Any result from `run` or `wait`, exit 1 or 2, whose last line says
  "validation <n> still stands for HEAD <sha>": the branch is still ready.
  Tell the user `revali merge` may still merge it once the cause (a dirty
  tree, a changed environment) is gone, instead of committing and running
  again, which pays for a new review.

- `2` (ACTION NEEDED): the `wait` line gives the stage, the finding counts
  and the path of `review-<n>.md`; read the findings or the question there
  (for a failed validation, in `tests.md`; a rebase request or a lint
  failure is in the line itself; the full ACTION NEEDED text is at the end
  of `.revali/<branch>/logs/run.log`). Do what it says, commit what you
  changed, run again. If a question needs the user, ask them. A question from the
  reviewer is answered in `response-<n>.md` and needs no commit before the next run;
  do not commit the reviewer's draft test files that the message lists.
  An answer that changes an AC goes back to the user before the rerun.
  Answer each finding you do not fix in
  `.revali/<branch>/response-<n>.md` (`- F1: wontfix: <reason>`).
  When the message has a `hint:` line (low findings only, all in the lines your last fix
  changed), answer those findings there as wontfix or follow-up rather than changing the
  lines again, then commit and run again as usual: the branch needs another round to merge,
  and a run needs a new commit, so when the answers are all you changed, commit with
  `git commit --allow-empty`.
  When the message says the fix cycles are used up (`last fix cycle` in the `wait` line),
  with or without a hint, the next run on a new commit stops with exit 3 and reviews
  nothing: fix or answer the findings (after a failed validation: fix the failure, or
  correct the test when the diagnosis says the test is wrong), commit, and tell the user
  before running again.
- `1` (ERROR): report the message to the user and stop; do not retry blindly
  (for an authorized item, stop 7 of the next section says when to go on).
  When the message says a model "hit its usage limit" or "is overloaded", tell
  the user what it quotes (the reset time for a limit) and the ways on (run
  again later, or `revali run --reviewer-model <model>` for this run; after a
  usage limit also an API key, which is billed: `api_key_env` in the
  project's `.git/revali.toml`, see docs/configuration/api-key.md), and ask which;
  run with `--reviewer-model` only when the user names the model, and switch
  the API key on only when the user chooses it.
- `3` (NEEDS A HUMAN): summarise both sides' reasons to the user and stop.
- `0`: report "ready to merge" with the summary (tests landing or archived, rounds, cost)
  from the end of `.revali/<branch>/logs/run.log`, or from `revali status`.
  Pass on what only run.log has: the acceptance criteria no test covers, the skips and lint
  suppressions the branch adds, and the CI and lint configuration files it changes.
  With a `hint:` line about conventions, see "Convention findings that stay" below.
  With one about the last fix (for an authorized item, stop 5 of the next section comes first),
  answer the low findings it counts in `response-<n>.md` as wontfix
  or follow-up, tell the user the branch can be merged as it is, and leave another round
  to the user.
  With low findings and no `hint:` line, name each one to the user; when the user has
  authorized fixing what the review finds, fix them in the same PR and run again before you
  report the branch ready.
  Do not merge, unless the user has authorized this item up to the merge (next section).
  Otherwise the user runs `python "<revali dir>/revali.py" merge` when they
  decide to; if they ask you to run it, run it in the foreground and relay the
  result (it waits for CI checks, so allow up to the configured timeout).
  After a merge from a worktree while another tree (normally the primary one)
  has the base branch checked out, revali leaves the worktree detached at the
  merged base; when the user asks, run `git worktree remove <path>` and
  `git pull` in the tree the merge output's `worktree:` line names. When no
  other tree has the base, the worktree ends on the updated base branch.

Do not edit files under `test_dir` that the reviewer wrote unless a finding or
the change itself asks for it, and say so in `response-<n>.md`. Commit the edit and run
`revali preflight`, which names each such file:

- `no approval needed`: the edit leaves what the test checks alone. Go on without asking.
- `ask the user`: get the user's approval before the next review, and give them the reason
  preflight printed.

### Convention findings that stay

A `hint:` line about conventions says that round 1 passed and left only low findings about
conventions, so the branch can be merged as it is:

- Answer each finding in `response-1.md`, as wontfix with the reason or as follow-up.
- After the merge, and not on the reviewed branch, write every finding you did not fix, a
  wontfix with its reason included, into the project's progress file as something the next
  item must do. When there is no such file, name them all to the user.
- Before a release, do what is on that list or give each entry a reason not to.
- When one of them is a real fault after all, fix it. A branch changed after its review
  needs another round.

## One authorization up to the merge

When the user approves the acceptance criteria, they may also authorize the
rest of the item, in words that name the item and the actions, for example
"M4.2: I authorize commit, push, running revali and the merge". Approving the
acceptance criteria alone, with "OK" say, authorizes nothing more. Several
items can be authorized at once: do them in the order given, one merged before
the next starts, except when one is stopped (the end of this section). For an
authorized item this section replaces the user's request for the review and "Do
not merge" above. Every other rule stays, the project's own included; a project
can add stops of its own.

The authorization covers, for the named items only: commits and pushes on the
item's branch, every revali run with the draft PR, comments and test commits it
makes, fixing findings and running again, and the merge. It does not cover tags
or releases, deleting or overwriting anything outside the branch's own changes,
installing tools, or any other item.

Merge without asking only when all of these hold:

- revali says READY TO MERGE for the current head.
- Every CI check on the current head shows `pass` in `gh pr checks <n>`, read
  right before the merge. revali lets a skipped check through, unless
  `[merge] required_checks` names it (`revali merge` then waits for it and
  exits 1 at the timeout), so look yourself: a skipped check is fine only when
  the project's workflow skips it on purpose for this kind of change.
  Otherwise it is stop 6.
- No finding is left unanswered.
- No acceptance criterion is marked unverified.

One kind of check may be without `pass`: a job that never got a machine (cancelled,
without a step). `revali merge` starts it again and waits. When the merge goes on
without that check, name the check in your report.

Fix low findings in the same PR and run again, unless revali printed a `hint:`
line. At the one about the last fix, stop (5). At the one about conventions, answer
the findings as "Convention findings that stay" says and merge without asking, when the
conditions above hold.

When the work leads to a test file that the reviewer wrote and the user has not
approved for editing, `revali preflight` decides: make an edit it marks `no approval
needed` without asking, and name it in the report after the merge. One it marks `ask
the user` needs the user's approval first.

Stop and ask the user when:

1. An acceptance criterion has to change or cannot be met, or the scope grows.
2. You disagree with a blocking finding, or revali exits 3 (NEEDS A HUMAN).
3. Two rounds in a row did not pass (changes requested, or a failed
   validation).
4. The change adds or upgrades a dependency, touches CI permissions or
   credentials, deletes user data, or loosens a test or a check.
5. revali passed with a `hint:` line about the last fix: give your verdict on each
   low finding.
6. CI failed, or skipped a check it should have run. A job that never got a
   machine is neither (see above).
7. A model hit its usage limit, or revali stopped with an error (exit 1) whose
   message names no fix. When it names a cause you can remove within the
   authorization (a dirty tree, a red baseline), remove it and run again once;
   stop when the same error comes back.
8. An acceptance criterion needs hardware or real data that is not at hand.
9. The merge publishes by itself and people who use the result would see the
   change: stop before the merge and show it to the user. Changes to tests,
   tools and documents alone go on.

Every question to the user, at these stops or anywhere else in the item, comes
with what you recommend and why.

Before asking, write the state and the options into the project's progress
file, if it has one. Then go on with the next authorized item that does not
depend on the stopped one, in a git worktree of its own if the stopped one
leaves uncommitted work. Commit on the branch after each finished step and keep
the progress file current, so that a session that ends without warning can be
picked up.

## Ending the day

Run `revali status`; if a run is in progress, either wait for the run to
finish (`revali wait` until it returns something other than 4) or
`revali stop`. State resumes on the next `run`.
