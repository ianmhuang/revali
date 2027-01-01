# From a request to a commit

What happens before the review: you and the author session agree on the acceptance criteria, then it writes the
code, its tests and the description the Reviewer reads.

## The steps

The acceptance criteria come before the code. In a project that has `revali.toml`, the author session (Claude
Code, agy or Codex following [skill/SKILL.md](../../skill/SKILL.md), or you) goes through these steps:

1. It writes `.revali/<branch>/change.md` from [templates/change.md](../../templates/change.md), with the sections
   `Request`, `Goal`, numbered acceptance criteria, `Out of scope` and `Dependencies`, and `status: draft` in
   the front matter.
2. It shows the criteria to the user, who approves them.
3. It implements the change, writes its own tests and runs the existing suite.
4. It fills in [the text others read](#the-text-others-read), commits, runs `revali preflight`.
5. It acts on preflight's reminders: updates any document the change has made stale, rewraps long lines, gives
   long text another form, shortens a long title or `What`, and commits again.
6. The user asks for the review (types `/revali`, or says so in other words).

Approval means deleting the `status: draft` line; preflight refuses a draft (`change.md: status is 'draft';
review it and remove the status line`), so nothing runs on unapproved criteria. The reviewer's acceptance tests
come on top of the author's tests, not instead of them.

## The text others read

The title and these sections are [the text of the PR](../side-effects/comments-issues.md#the-text-of-the-pr),
and the first paragraph of `What` and of `Why` goes into the merge commit.

| Part | What to write |
|---|---|
| `title` | one main thing, at most 72 characters |
| `Impact on users` | optional: what a user notices and has to do |
| `What` | one paragraph that can be read on its own, then at most 5 items; no AC ids, except a `(real)` one with its result |
| `Why` | the problem; its first paragraph can be read on its own too |
| `Related` | optional: the pull requests and issues a reader has to know about |
| `How it was checked` | optional: what was compared, which tests changed, which commands ran |

- The PR shows `Impact on users`, `What`, `Why` and `Related`; the rest is in collapsed blocks, one for the goal
  and the scope, one for the acceptance criteria, one for how it was checked, one for the review rounds.
- `How it was checked` is collapsed, unless it contains the word `unverified`. What was not verified,
  and what users have to do, is never only there.
- `Related` has one item for each, `- #207: fixes the low finding of its round 2`, or `- owner/repo#207: ...`.
  They go into the merge commit as `Related: #207 (fixes the low finding of its round 2)`. revali checks no
  order between them and holds no merge back.

## Writing acceptance criteria

Each criterion is one bullet, `- AC-n: text`. There has to be at least one, with at least eight characters of text
in each. A criterion holds one behaviour that can be checked; a second one gets a criterion of its own. No check
enforces that.

| Part | What is allowed |
|---|---|
| a note | in parentheses before the colon (`- AC-2 (PR #30 F1): text`) |
| more lines | the text goes on over the lines after it, indented continuation lines or unindented ones |
| where the text ends | at a blank line, a `## ` section heading, a list item indented no deeper than the AC, or another AC line at any indent, which starts a new AC |

Only the Acceptance criteria section is checked. What else may look like a criterion in it:

| A line | What happens |
|---|---|
| that starts like an AC but is not one: `- **AC-3**: ...`, `- AC-3 text`, `1. AC-4: ...` | it stops preflight with exit 1, listed with the line's number among the other change.md problems |
| the same right under an AC | not every one stops preflight: inside an AC's text only a list item or an `AC-n:` line does, so `-AC-2 text` right under an AC joins it |
| a paragraph that merely begins with an AC id, without a bullet or a colon | it is prose |

Preflight's `ok:` line lists the ids it parsed, so a criterion that was not read is visible before anything is
pushed.

## Criteria tried on the real thing

The Reviewer sees the repository and the sandbox runs its tests, so neither notices when a fake or a hand-made
sample differs from the real thing. A criterion marked `(real)` covers that.

- When: the changed behaviour depends on something outside the repository that the tests replace with a fake or
  a sample: real files or data, hardware, an operating system, another program or service, a live model. A
  change that tests in the repository can show in full needs no such criterion.
- How: `- AC-3 (real): ...`, or `(real, PR #30 F1)` beside another note. The criterion says what will be tried
  on the real thing, which and how many, and the result expected.
- Who: the author tries it before the review and records what came out in `What`.

Preflight does not check any of this: it cannot tell whether a change depends on something outside.

### What the Reviewer does with it

The Reviewer cannot repeat the try. It compares the result in `What` with the one the criterion expects, and
lists the criterion without a test, with the result as the reason.

| `What` says | Then |
|---|---|
| the result the criterion expects | nothing blocks |
| a result that contradicts the criterion | it blocks the merge |
| no result, only that it ran, or less tried than the criterion asks | it blocks the merge |
| "unverified" and what is missing, since it could not be tried | it does not block; the review's summary says what was not tried. The author tells the user before the review, and the user decides whether to go on |

The prompt carries these rules only when change.md marks a criterion; an unmarked one is reviewed like any
other, and every other review gets the prompt it got before. A project's own `[review] prompt` needs the two
placeholders for them ([docs/configuration/review.md](../configuration/review.md#a-prompt-of-your-own)).

## Preflight's reminders

Seven things preflight names and never stops for, nor do they change the exit code. `revali run` prints them too,
but goes on to the review, so run `revali preflight` before a later round as well.

| Reminder | What it names |
|---|---|
| edits to a Reviewer's tests | each test file of an earlier Reviewer that the branch changes or deletes, with `no approval needed` or `ask the user` and the reason ([docs/workflow/test-edits.md](test-edits.md)) |
| long lines | lines of prose the change added or edited that run more than 8 columns past the text around them, the usual trace of a sentence spliced into a wrapped paragraph |
| the PR's text | a title over 72 characters; a `What` with more than 5 top-level items, or that names an AC id not marked `(real)`; `[docs] check = false` turns it off |
| `Related` | an item in another form, which the merge commit leaves out |
| long text | text the change makes too long to read ([docs/configuration/pull-requests.md](../configuration/pull-requests.md#document-length)) |
| related documents | the documents related to the change that it leaves as they are, at most 10, so that you update any it has made stale ([docs/configuration/review.md](../configuration/review.md#doc_roots)) |
| badges, with `[badges] check = true` | the README badges that do not match the project, each once; changing the README is up to you |

### How long lines are found

Preflight prints at most 10, as `<file>:<line>: <n> columns, the text around it <m>` (an East Asian wide
character counts as two). There is no width to configure.

- It looks at paragraphs and list items of Markdown, Python docstrings, whole-line comments and Kconfig help
  texts, in the files the review reads.
- It measures a line against the other lines of its paragraph when there are at least five, not counting the
  last, and else against the wider of the file's usual wrap and the paragraph's middle width.
- It leaves out lines under 60 columns, tables, code blocks, headings, a line that is mostly one URL, and text
  not wrapped at 100 columns or less.

## What the author session reads

For a session to do all this without being asked each time, the project's files have to say so. `revali init`
writes them ([Project setup](../getting-started.md#project-setup)); by hand, paste:

| Block | Into | For |
|---|---|---|
| [templates/AGENTS-snippet.md](../../templates/AGENTS-snippet.md) | `AGENTS.md` | every author tool |
| [templates/CLAUDE-snippet.md](../../templates/CLAUDE-snippet.md) | `CLAUDE.md` | Claude Code, which reads `AGENTS.md` only when the project has no `CLAUDE.md` |
| [templates/GEMINI-snippet.md](../../templates/GEMINI-snippet.md) | `GEMINI.md` | agy, which reads `AGENTS.md` itself but only includes the checklist through that file |

Codex reads `AGENTS.md` itself and needs no block of its own; it does not load the checklist by itself, but
reads it because the `AGENTS.md` block says so.

The `AGENTS.md` block is short: it sends the session to [skill/SKILL.md](../../skill/SKILL.md), the one place
that holds the whole flow, and keeps three rules that hold even before the session has read it.

## Leaving the rest to the session

The user can authorize the rest of an item while approving its acceptance criteria, in words that name the item
and the actions: commit, push, the revali runs and the merge. The session then goes on to the merge by itself
and stops to ask in the cases that [skill/SKILL.md](../../skill/SKILL.md) lists.

This is a rule for the authoring session; revali itself does not check it, and `revali merge` runs whenever it
is called. Without such words the user asks for the review and decides on the merge.
