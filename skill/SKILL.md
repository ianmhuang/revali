---
name: revali
description: Send the current branch through revali (independent review, acceptance tests, sandbox validation, manual merge). Use only when the user types /revali or asks for the revali review in other words.
---

# revali

A change goes through three phases. The user opens two of them:
approval of the acceptance criteria, and asking for the review (`/revali`, or
the same request in other words). Never run revali on your
own; that request is the user's authorization for the git and GitHub
actions it performs (push, draft PR and its comments, test commits (none with
`[review] tests = "archive"`), marking the PR ready, an issue for a failure the base
already had; docs/side-effects.md lists them all).

The commands below start with `python`. On a system where Python 3 is only `python3`, type
`python3` instead.

## Setting a project up

When the user asks you to set a repository up for revali, first ask the user which author
tools they use (`revali.py init --help` lists the known ones), then run
`python <revali dir>/revali.py init` with one `--author <tool>` for each. init asks for
them only in a terminal, so a run of yours without `--author` sets up the default tool
alone, whatever the user uses.
Show the user the `next:` text it prints. docs/workflow.md, Project setup, has the rest.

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
   - `title`: one line, becomes the PR title.
   - `kind`: feature | fix | docs.
   - `author_model`: your model id.
   - `release` (optional): the PR's release label when the kind's label
     (`[pr] kind_labels`: feature minor, fix patch, docs docs) is wrong for
     it, e.g. `release: minor` for a fix that adds a flag, `release: major`
     for a change users must prepare for, `release: internal` for one no
     user of the project can notice (tests, CI, internal tooling; listed
     collapsed), `release: skip-changelog` only for what needs no line at
     all, such as a release's own version bump. The Reviewer checks it.
   - `Request`: the user's instruction to you, verbatim, original language.
   - `Goal`: what must be true when this is merged.
   - `Acceptance criteria` as `- AC-n: ...`, each an observable behaviour
     one test can check. Derive them from the request and from what you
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
Fill in `What` (and `Why` if the request does not already
say) in `change.md`. Commit everything on the feature branch (with the
user's go-ahead when their rules require one for commits).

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
round begins and comes back there for the archive (docs/files.md). Changes under
`[review] selfcheck_min_lines` lines (300 by default) and `kind: docs` need none.

Last, run `python "<revali dir>/revali.py" preflight`. It starts no review and
commits and pushes nothing, so it is not running revali in the sense of the rule
that the user asks for the review. When it passes it lists, at most 10, the
documents of `[review] doc_roots` that link to a file you changed or name
something you added or removed, and that you left as they were. Read each one:
update a statement your change has made stale (and commit), leave the ones it has
not. The Reviewer gets the full list: these, any past the 10, and the related
documents you did change. Preflight also names, at most 10, the lines of
prose you left longer than the text around them: rewrap those paragraphs and
commit. Run preflight again after you fix a round's findings, before the next
`run`.

## Phase 3: the review, when the user asks for it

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
- `1` (ERROR): report the message to the user and stop; do not retry blindly.
  When the message says a model "hit its usage limit" or "is overloaded", tell
  the user what it quotes (the reset time for a limit) and the ways on (run
  again later, or `revali run --reviewer-model <model>` for this run; after a
  usage limit also an API key, which is billed: `api_key_env` in the
  project's `.git/revali.toml`, see docs/configuration.md), and ask which;
  run with `--reviewer-model` only when the user names the model, and switch
  the API key on only when the user chooses it.
- `3` (NEEDS A HUMAN): summarise both sides' reasons to the user and stop.
- `0`: report "ready to merge" with the summary (tests landing or archived, rounds, cost)
  from the end of `.revali/<branch>/logs/run.log`, or from `revali status`.
  With a `hint:` line, answer the low findings it counts in `response-<n>.md` as wontfix
  or follow-up, tell the user the branch can be merged as it is, and leave another round
  to the user.
  Do not merge. The user runs `python "<revali dir>/revali.py" merge` when they
  decide to; if they ask you to run it, run it in the foreground and relay the
  result (it waits for CI checks, so allow up to the configured timeout).
  After a merge from a worktree while another tree (normally the primary one)
  has the base branch checked out, revali leaves the worktree detached at the
  merged base; when the user asks, run `git worktree remove <path>` and
  `git pull` in the tree the merge output's `worktree:` line names. When no
  other tree has the base, the worktree ends on the updated base branch.

Do not edit files under `test_dir` that the reviewer wrote unless a finding
asks for it, and say so in `response-<n>.md`.

## Ending the day

Run `revali status`; if a run is in progress, either wait for the run to
finish (`revali wait` until it returns something other than 4) or
`revali stop`. State resumes on the next `run`.
