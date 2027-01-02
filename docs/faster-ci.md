# Making CI faster

`revali merge` waits for your project's CI, so a slow CI is a slow merge. This page is what worked in
revali's own repository, where the last round of changes took the slowest job from 12 minutes to 5 with every
test kept.

The numbers here are revali's: a Python suite of about 6,800 tests that mostly start `git`. They show which
kind of change is worth a try; yours will differ, so measure before and after each one.

## Measure first

The slowest job decides how long a run takes. This lists the jobs of a GitHub Actions run, slowest first
(`gh run list` has the run's id):

```
gh api "repos/{owner}/{repo}/actions/runs/<run id>/jobs?per_page=100" --jq '[.jobs[] | select(.completed_at) | {n: .name, w: ((.started_at|fromdate) - (.created_at|fromdate)), j: ((.completed_at|fromdate) - (.started_at|fromdate)), s: ([.steps[] | select(.completed_at) | (.completed_at|fromdate) - (.started_at|fromdate)] | max)}] | sort_by(-.j) | .[] | [.w, .j, .s, .n] | @tsv'
```

| Column, in seconds | What it is | When it is the large part |
|---|---|---|
| first | the wait for a machine | fewer jobs or fewer runs; [more jobs make it worse](#how-many-jobs-run-at-once) |
| second | the whole job | the next two rows say which part |
| third | its longest step, normally the tests | the table below |
| second minus third | setup: checkout, installing, caches | fewer and larger jobs, or less to install |

- Take the median of at least three runs. GitHub's machines differ: the same tests took 40% longer on one
  processor model than on another, so print the model in the job and compare like with like.
- Try a change on a branch, on GitHub's machines. A gain on your own computer may not show there.
- Change one thing at a time, or you will not know what helped.

## What to change

| What you see | What to change | What it gave in revali |
|---|---|---|
| one long job | split the tests over several jobs | Windows: 28 to 44 minutes as one job, 22 as four |
| jobs of uneven length | share out the tests by recorded seconds instead of by number; record them on each system, and again when the jobs drift apart | 22 to 13 minutes, with six jobs instead of four |
| every test builds the same data or repository | build it once per process and copy it | 13 to 10 minutes |
| tests start a stand-in for another program, such as `gh`, thousands of times | answer in the test process, and keep a few tests that really start it and compare the two | starts from 29,434 to 221; with the next row, 10 to 16% less time on Windows, 33% on macOS, about 40% on Ubuntu |
| tests wait for real pauses, such as the one before a retry | set the pause to 0, except in the tests of the pause itself | part of the row above |
| the program under test asks another one the same thing again and again | record who starts what, and keep the answers that cannot change | `git` starts from 160,106 to 100,728: 25 to 30% less time on Windows, about 3% elsewhere |
| the processor is idle while the tests run | two test processes per processor | 12% less on macOS, 5 to 27% on Ubuntu; nothing on Windows |
| tests write many small files on GitHub's Windows machines | point `TEMP` and `TMP` at `RUNNER_TEMP`, which is on another drive | 6 to 15% less on AMD processors, nothing clear on Intel |

- The first three rows are from November 2026. The suite then grew until the slowest job took 12 minutes. The
  other rows, with 20 jobs instead of 15 and the times recorded again, brought it to 5 in January 2027.
- Starting a process is what costs most on Windows, so the rows about starts help there first.

## Check that nothing was lost

A faster run that tests less is no gain. After each change:

- **Every test once.** The jobs together run each test exactly once, and no job is empty.
- **The same tests skipped.** Compare the number of skipped tests on each system. Moving `TEMP` to another
  drive made 11 of revali's Windows tests skip without a word.
- **The same lines run.** Compare the coverage before and after, and look for lines that no longer run.
  revali [does this](development.md#how-much-of-revali-the-tests-run) with a script of its own.

## How many jobs run at once

GitHub limits the jobs of an account, over all its repositories together. On 2027-01-02 a free account ran
20 at once and Pro 40, in both at most 5 of them macOS. The current numbers are on GitHub's page on limits:
https://docs.github.com/en/actions/reference/limits

- Past the limit, jobs wait for each other, and splitting them further makes a run longer.
- Let a new push cancel the run of the one before (`concurrency` with `cancel-in-progress: true`).
- A macOS job can wait for a machine although the account is below its limit, when demand at GitHub is
  high: in revali 5 to 10 minutes now and then. GitHub ends a job that gets none after about 15 minutes,
  and `revali merge` [starts it again](configuration/pull-requests.md#a-check-no-machine-took).

## What gave nothing in revali

- Three test processes per processor instead of two: no faster.
- Starting tests from a saved copy of a prepared repository: 2 to 4%, and 11 tests broke.
- Turning off the virus scanner on Windows: GitHub's image already does.
- Turning off git's flush to disk (`core.fsync=none`): no difference on Linux; not tried elsewhere.
- Handing each test class to the next free process instead of planning it: nothing on top of fresh recorded
  seconds, in a calculation.
