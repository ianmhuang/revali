# What revali writes on GitHub: comments and issues

The comments on the PR, the text of the PR, and the issues for bugs that the base branch already had.

## Comments on the PR

revali posts the result of every review round and every validation as a PR comment (`gh pr comment`). In a
private repository it holds the full text. On a repository that is not private the comments are summaries
without a word the Reviewer wrote, and the full text stays in the state directory.

A comment that cannot be posted, a `gh` that times out or cannot be started included, is a warning in the log
and the run goes on. A comment that looks like it holds a credential is replaced by a note that says so.

### The comment of a review round

What blocks or still needs someone is visible. What is settled is in one collapsed block, left out when it
would be empty. In the full text every item comes with the Reviewer's words; a summary holds:

- the verdict
- the model; with `run --reviewer-model`, or when `reviewer_top` limited what `auto` picked, also the reason,
  which may name the author's model
- cost (and the token count, for an engine that reports no price)
- what blocks: finding ids, files and AC ids
- the number of questions
- finding ids with severity, kind and location
- the previous findings' ids and status
- counts of scope notes and of follow-up suggestions
- the files of changed existing tests and dependencies, and whether each change is justified
- the test files and the AC coverage

| Collapsed | Visible |
|---|---|
| previous findings that are resolved | the others |
| changes to tests and dependencies that are justified | those that are not |
| the coverage of each AC with a test or a reason | an AC with neither |
| the tests written, the follow-up suggestions | everything else |

An AC for which the Reviewer gave a reason instead of a test reads `no new test`: with `(docs change)` for
`kind: docs`, else with the reason, or in a summary with the name of the file that holds it.

`review-<n>.md` on the author's machine is not collapsed and keeps its own wording.

### The comment of a validation

After a pass the result and the notes on what did not run are visible and the table of steps is collapsed. A
failed or a skipped validation is shown whole. A summary holds:

- the note that the existing suite was not rerun
- the note naming the `[validate] guard_tests` files that ran with the new tests
- a skipped validation's reason
- the step names with their exit codes (marked when timed out)
- on a FAIL: the failed step, the base rerun's result, the diagnosis model and cause, whether the base
  introduced it, and the number of failures examined, or that the diagnosis is unavailable, and the issue
  line for a bug the base already had

When several platforms are listed and the validation is not skipped as a whole, the validation summary has one
`### <platform>: RESULT` block per platform, with that platform's step exit codes and, on a FAIL, the lines
above for that platform, or its skipped reason. When all of them passed, a line per platform is visible and
the blocks are in the collapsed one.

### The text of the PR

The PR body is change.md without its `Request` section on every repository, private or not: the user's
verbatim words stay local. No section's text is changed. From top to bottom:

1. From the first review round on, one line in bold: the result, the number of review rounds, the last
   validation's result and the last round's findings by severity.
2. Impact on users, What, Why and Related, those that are filled in.
3. `How it was checked`, only when it contains the word `unverified`.
4. Everything else in up to four collapsed blocks, each of which opens on its own. One with nothing in it is
   left out.

With none of the sections of 2 and 3 filled in, nothing is collapsed.

| The block | What it holds |
|---|---|
| Goal and scope | Goal, Out of scope, Dependencies, and every section named nowhere else here |
| Acceptance criteria (*number*) | that section |
| How it was checked | that section, unless it is above (3) |
| Review rounds (*number*), and the header of change.md | the front matter of change.md and the table of the rounds; before the first round `Header of change.md`, without the table |

| The result | When |
|---|---|
| Review running, Validation running | a run is at it |
| Changes requested, Question for the author, Validation failed | the author has to act on that |
| The author has to act | a run stopped with exit 2 for another reason |
| A human must decide | a run stopped with exit 3 |
| Ended by an error | a run that had passed preflight ended with exit 1 |
| Stopped before a result | `revali stop` |
| Ready to merge | a validation has passed |

A run that ends in preflight, or because the working tree moved under it, leaves the text as it is, and so does
one whose PR is merged or closed. `revali stop` sends the text again with only the result and the stage changed
(`gh pr edit`), and prints a warning when that fails. A run that was killed or interrupted in another way shows
`Review running` or `Validation running` until `revali stop` or the next run.

## Issues for bugs the base already had

After a failed validation whose diagnosis marks a failure `cause: code` and `introduced_by: base`, with
`[validate] issue_on` (the default), revali opens an issue as the author: at most one `gh issue create` per
failing platform. A validation that fails on two platforms with different failing tests opens two issues.

### What the issue holds

| Part | Value |
|---|---|
| title | `Pre-existing: <test> fails on <base>`, or `Pre-existing: <test> and <n> more fail on <base>` when there are several, `<test>` the first in sort order |
| body | from [templates/issue.md](../../templates/issue.md); it passes the same credential scan as a comment. On a repository that is not private the output, the diagnosis text and the suggested fix are withheld |
| label | `--label bug`, only when `gh label list` shows that label |
| assignee | `--assignee <author>`, unless `issue_assignee = ""` |

### When an issue is there already

| The case | What happens |
|---|---|
| an issue of this branch already names the failures, from an earlier validation | nothing is opened |
| an open issue has exactly that title: another branch or worktree hit the same bug first. `gh issue list --state open --limit 200 --json number,title,url` is read before `gh issue create` | it is reused and nothing is opened; the log says it was opened outside this branch |
| two runs list the issues before either has opened its own | both open one |

The branch state records a reused issue, so later validations and `Fixes #n` at the merge treat it like one
revali opened. `stats` does not count it as opened.

### When `gh` fails

A `gh` call here that fails, times out or cannot be started is a warning in the log; the validation result and
exit code stand. After a failed listing the issue is opened as before.

A `gh issue create` that timed out may have opened the issue all the same: the warning says so, and another
platform of the same validation with the same failures reuses that issue when the listing shows it and opens
none when it does not. A later validation lists the open issues again.

### The comment after the merge

Once `revali merge` has merged the PR, every such issue that a commit in `<base sha>..HEAD` references gets
one `gh issue comment`. A reference is `Fixes #n`, `Closes #n` or `Resolves #n`, or another form of those
keywords (`fix`, `fixed`, `close`, `closed`, `resolve`, `resolved`, in any case) followed by `#n`.

The comment names the merged PR, the commit, and the diagnosis cause and suggested fix recorded when the issue
was opened. For an issue that was open already they are the ones recorded when this PR hit the failure. The
fix text is withheld on a repository that is not private.

A comment that fails, times out or cannot be started is a warning, and the rest of the merge goes on. Closing
the issue is left to GitHub's handling of those keywords.
