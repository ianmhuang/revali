# Fix cycles and low findings

What the author does after an exit code 2, how many times that can go on, and when a low finding is better
answered than fixed. The other results are in [docs/workflow/results.md](results.md).

## What counts

After exit code 2 the author fixes or answers in `.revali/<branch>/response-<n>.md` (`- F1: fixed` /
`- F1: wontfix: <reason>`), commits, and runs again.

- What counts: a cycle after a CHANGES_REQUESTED round or a failed validation counts against
  `review.max_fixes`, and answering a NEEDS_INFO round or fixing a preflight refusal does not.
- When it counts: the cycle is owed from the moment a CHANGES_REQUESTED round is saved (from the exit 2 of a
  failed validation) until a run passes preflight on a new commit and counts it.
- The findings: the exit 2 message lists what blocks and also the findings that did not block, with the path of
  `review-<n>.md`. The `wait` line carries the blocking / non-blocking counts and that path. READY TO MERGE
  lists the approving round's non-blocking findings too.
- An open finding: a `low` or `medium convention` finding left unanswered comes back as unresolved in the next
  round.

### The last cycle

After the round that used the last cycle (`fixes` equal to `max_fixes`) the messages say so:

| Message | Ends with |
|---|---|
| exit 2, the sentence that tells the author what to do | "fix cycles used up (<fixes> of <max_fixes>): the next run on a new commit stops for a human to decide" instead of "commit, run again". What blocks, the other findings and a hint still follow it |
| the stage message, which `wait` and `status` print | "last fix cycle: the next run stops for a human" |

The next run that passes preflight on a new commit counts one more cycle and stops with exit 3 without a review.
A run that preflight refuses first still exits 2.

### A run that stops in between

A run that stops before the review (preflight, the refusal before detaching, `revali stop`, an unexpected error)
or after a CHANGES_REQUESTED verdict is saved (the push of the test commit fails, the tree moved) neither loses
nor repeats a fix cycle:

- The next run on the HEAD the reviewer left (its test commit, when it made one) is still refused with "nothing
  changed", naming the round and its `review-<n>.md`.
- The next run on a new commit counts the cycle once.
- A test commit that was not pushed goes out with the next run that gets past preflight.

## Low findings in the last fix

This `hint:` line says that all the findings of a round sit in the last fix, so that answering them costs less than
changing those lines again. It appears from round 2 on, when all of this holds:

- every finding of the round is `low`
- none of the previous round's findings is left `unresolved`
- every one is at a line inside, or within 3 lines of, what the author changed since the previous round (from
  the reviewer's test commit of that round, when it made one, to the head this round reviewed)
- the round ends in READY TO MERGE, or in a CHANGES_REQUESTED verdict that only the reviewer's own verdict asks
  for

| On | The hint says |
|---|---|
| READY TO MERGE | answering them in `response-<n>.md` (`wontfix` or a follow-up) costs less than another round |
| CHANGES_REQUESTED, where merging needs another round anyway | answer them there rather than changing those lines again; the next round still runs or, when that round used the last fix cycle (`review.max_fixes`), the next run stops for a human to decide |

The stage message, which `wait` and `status` print, carries a short form of it, followed by `; last fix cycle:
the next run stops for a human` when that round used the last fix cycle. The hint changes nothing else: the exit
code, the stage, `max_fixes` and `merge` are as without it.

There is no hint after:

- a NEEDS_INFO round, or a failed validation
- a round that revali blocks for another reason: an unjustified test or dependency change, an AC without a test,
  a question asked a second time
- a finding at line 0 or in a file the fix did not touch
- a previous tip that is no longer an ancestor of the head, which revali.log names. It comes from a rebase in
  archive mode or after a round that committed no tests (in commit mode a rebase that drops the reviewer's test
  commit starts the review over at round 1)
- a git call that fails, so that revali cannot tell what the fix changed

## Low findings about conventions

Another `hint:` line says that the branch can be merged as it is once each finding is answered in
`response-1.md` (`wontfix` or a follow-up). It appears under READY TO MERGE when all of this holds:

- the round is the first one
- it has findings, and every one is `low` and of kind `convention`
- the validation passed

The stage message carries a short form of this one too, and like the other it changes nothing else. What becomes
of a finding that is not fixed is in [skill/SKILL.md](../../skill/SKILL.md), "Convention findings that stay". With a
low finding of another kind there is no hint: fix it and run again, or leave it to the user.
