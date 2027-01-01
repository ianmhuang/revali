# What revali writes on GitHub: comments and issues

The comments on the PR, the text of the PR, and the issues for bugs that the base branch already had.

## Comments on the PR

revali posts the result of every review round and every validation as a PR comment (`gh pr comment`). In a
private repository that is the full text. On a repository that is not private the comments are summaries,
and the full text stays in the state directory.

A comment that cannot be posted, a `gh` that times out or cannot be started included, is a warning in the log
and the run goes on. A comment that looks like it holds a credential is replaced by a note that says so.

### The summary of a review round

- the verdict
- the model; with `run --reviewer-model`, or when `reviewer_top` limited what `auto` picked, also the reason,
  which may name the author's model
- cost (and the token count, for an engine that reports no price)
- the number of questions
- finding ids with severity, kind and location
- the previous findings' ids and status
- counts of scope notes, changed existing test files (and how many are not justified) and dependency changes
- the test files and the AC coverage

### The summary of a validation

- the note that the existing suite was not rerun
- the note naming the `[validate] guard_tests` files that ran with the new tests
- a skipped validation's reason
- the step names with their exit codes (marked when timed out)
- on a FAIL: the failed step, the base rerun's result, the diagnosis model and cause, whether the base
  introduced it, and the number of failures examined, or that the diagnosis is unavailable, and the issue
  line for a bug the base already had

When several platforms are listed and the validation is not skipped as a whole, the validation summary has one
`### <platform>: RESULT` block per platform, with that platform's step exit codes and, on a FAIL, the lines
above for that platform, or its skipped reason.

### The text of the PR

The PR body is change.md without its `Request` section on every repository, private or not: the user's
verbatim words stay local. It opens with the sections Impact on users, What and Why, those that are filled in;
the rest of change.md and the status table are in one collapsed block below them.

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
