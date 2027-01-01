# Reviewer catch-rate benchmark

`tools/review_bench.py` measures how often the reviewer finds a bug it is known to have
found before. Each case is a real review round of a project revali reviews, in which the
reviewer named a correctness or security bug that the next round found fixed; the case
replays that round's head commit and description against the reviewer as it is configured
now, as a first round, and checks whether a finding names the same place.

```
python tools/review_bench.py --dry-run                             # check every case, run no session
python tools/review_bench.py --budget-usd 55 --session-budget-usd 8   # every case under bench/cases/
python tools/review_bench.py --budget-usd 55 --model claude-sonnet-5-5
python tools/review_bench.py --budget-usd 8 pr69-staged-removal    # one case
python tools/review_bench.py --budget-usd 95 --session-budget-usd 8 \
    --cases bench/cases --cases ~/.revali/bench/cases --out ../bench-out
```

A session cost $2.80 to $6.10 with claude-fable-5-2; the 10 committed cases cost $43.70 and
the 18 with the private ones $81.13. The budget has to leave one session cap free for the last
case (see below), so 10 cases at a cap of $8 need about $55 and 18 about $95. `~` in a
`--cases` value is expanded by the tool, and a `--cases` value that is not a directory stops
the run before anything starts. These costs are from before 2.2.0: since then `auto` gives no
higher Reviewer than Opus ([docs/model-comparison.md](../docs/model-comparison.md)), so name the
model with `--model` when you compare a run with an older one.

`--dry-run` does everything up to the session for each case (clone, isolate, configuration,
prompt, written to `<case>/prompt.md`), spends nothing and needs no budget; each case is
`ready`, `error` or `malformed` (a case directory that does not load), or `not-run` when the
check of the sessions' scope, an `--effort` its review engine does not take or a
`.git/revali.toml` of this checkout that revali does not accept (all below) stops it and the
cases after it, and exit 1 means one is not ready. Run it after adding a case.

`--cases` may be given more than once; the cases of every directory run under one budget,
and a case name found in two directories stops the run before anything starts.

A real run needs a budget: `--budget-usd` for cases whose review engine prices its
sessions (claude), `--budget-tokens` for cases on an engine that reports tokens only (agy,
codex); a case whose engine's budget was not given stops the run there, before its session. A
token case is held to its repository's `[review] budget_tokens` per session and to
`--budget-tokens` in total the way a priced case is held to dollars below, and its line,
`results.json` (`tokens`, `charged_tokens`) and the summary count tokens. Each case runs
revali's preflight checks for its engine, so a case on agy first asks `agy --version` and
`agy models` (and stops when agy does not offer its model at its effort); agy's version and
the settings agy ignores are printed as `note:` lines, each once per run, and are not in
`results.json`.

`--budget-usd` is required for a real run of priced cases. Before each case the tool adds that session's own cap (`[review]
budget_usd` of the case's repository, or `--session-budget-usd`) to what it has spent; when
that would pass the budget the case and every later one are reported as `not-run`. revali's
own cap is $8, so a $15 budget is only sure to reach a third case with a lower
`--session-budget-usd`: at the $8 cap the third runs only if the first two spent $7 or less. A
session that fails still costs what it spent, and that counts; one that fails without saying
what it spent (a timeout, output that is not JSON) counts as its whole cap against the
budget, and its line says the cost is unknown. `--model` sets the reviewer model for every
case; without it the case repository's own configuration chooses, as `revali run` would.
`--effort` (any level a review engine takes: `low`, `medium`, `high`, `xhigh` or `max`
with the claude engine) does the same for `[review] effort`, replacing a case's own
`revali.toml` too; any other value is a usage error, and a case whose review engine does
not take the level is not run, and neither are the cases after it (`--effort <level>:
the <engine> engine of case <name> takes ...`). Each case's line and its entry in `results.json` (`effort`) give
the effort its session ran at, `--dry-run` included.
`--user-context` / `--no-user-context` and `--cache-ttl 5m|default` do the same for
`[review] user_context` and `[review] cache_ttl`
([docs/configuration/models.md](../docs/configuration/models.md#what-revalis-sessions-load)):
`--user-context --cache-ttl default` runs the sessions as revali did before both keys
existed, so the two can be measured on one set. `results.json` records them (`user_context`
is `null` and `cache_ttl` empty when the case configuration chose).

A case that fails in any way is reported as `error` (or `malformed` when its directory does
not load) and the next case runs, except a session
stopped by its model's usage limit or by an overloaded model (the Reviewer has no auto
fallback): that case and every later one are `not-run`, what the session reported spending
is charged (0 included), and `--resume` after the reset, or later, runs them. With
`[engines.claude] api_key_env` in this checkout's `.git/revali.toml` naming a variable that
holds an API key, a usage limit does not stop the bench: the session runs again on the key,
a line says so, and the later cases start on the key
([docs/configuration/api-key.md](../docs/configuration/api-key.md#the-api-key-switch)). When revali does not accept that file
(it cannot be read, holds anything else, or its value is not a variable's name), the case and
every later one are `not-run` with the file's problem as the message, nothing is charged, and
`--resume` runs them once it is fixed. Each case's line is printed and `results.json`
rewritten as soon as the case ends, and once more just before its session starts, with the
case marked `started` and its session cap charged. A run stopped with Ctrl-C marks the case
`interrupted` (its cap charged if the session had started, since the session never reports
what it spent) and the rest `not-run`; a run that ends without Python noticing (the machine
shuts down) leaves the case `started`. No case found (a mistyped `--cases`) is exit 1, and so
is a case named twice on the command line.

Before a case's session the tool runs the checks `revali run` runs on the sessions' scope
([docs/configuration/models.md](../docs/configuration/models.md#what-is-checked-first)), with the case's configuration after
`--user-context`: a user checklist that is not a file, or user Claude Code settings a
session would lose. A problem makes that case and every later one `not-run` with the same
message, charges nothing and starts no session; `--resume` runs them once it is fixed, and
`--dry-run` reports it the same way. A settings file that cannot be checked is said once, in
a `note:` line, and the run goes on.

## Continuing a stopped run

```
python tools/review_bench.py --resume ../bench-out --budget-usd 95
```

`--resume DIR` continues the run whose `results.json` is in DIR and writes to the same
directory. Cases that ended with a result (`caught-strict`, `caught-loose`, `missed`,
`error`, `malformed`) are kept and reported as kept; cases that are `started`,
`interrupted` or `not-run`, and cases of the run that the file does not list yet, run. The
cases of the run are the ones it was started on: `results.json` records their directories
(`selected`, absolute paths) when the first invocation named cases, and a resume without
names runs only those, never another case of the case directories; the cases a resume names
join them. A run started without names records `selected` as `null` and covers every case of
the case directories, cases added since included, and so does a `results.json` written
before `selected` existed. Cases kept from a file written before the wider score (Scoring,
below) have none; the wider line says how many cases it covers. A `started` or
`interrupted` case keeps the cap already charged for it, and a
`not-run` case stopped by the usage limit or an overloaded model keeps what its session
spent in both `cost` and `charged`; either is said in its message, and the case runs again. To run an `error` case again, run it by name into a new output
directory.

`--budget-usd` is the total of every invocation: what `results.json` already charges counts
against it before the first new session. The model, effort, session scope (`--user-context`,
`--cache-ttl`), session cap, line margin and case directories come from `results.json` (a
file written before `--effort` or the session scope existed resumes as one that gave none,
and a recorded `--effort` no review engine takes is refused,
since a resume passes it to every session); given on the command line they must match it, and so
must `PROMPT_VERSION`, or the run is refused before anything starts (a set measured with two
settings has no single rate). `--out` and `--dry-run` cannot go with `--resume`. The case
directories are recorded as absolute paths, so a resume may start from any directory. Case
names narrow the run as usual; the cases not named stay in `results.json` as they were, and
the summary always covers every case the file holds. A name that is neither in the earlier
run nor a directory with a `case.toml` is refused before anything runs, instead of becoming a
`malformed` entry every later resume would keep; a case of `selected` that no longer loads
(its directory removed before the run reached it) is not refused but recorded `malformed`,
as the first invocation would have recorded it. `results.json` is written to a temporary
file and moved into place (retried while Windows refuses the rename because another program
has the file open), so a run killed while writing it leaves the previous version whole.

## What a run does

For each case: `git clone` the repository into a temporary directory, fetch the refs the
case lists, remove the remote, check out the head commit on the case's branch, write the
case's own `revali.toml` (when it has one) into the clone and its `change.md` into the
state directory, read the configuration, point the base branch (`[project] base_branch` of
the case's repository, else the branch the source had checked out) at the case's base
commit, delete every other ref, `FETCH_HEAD`, `ORIG_HEAD` and the reflogs, build the
round-1 prompt with
revali's `build_prompt` and run one session with `spawn_reviewer`. The clone then looks as
the original round did: `git log main`, `git diff main...HEAD` and the like show the base,
not today's main with the fix merged. The objects of later commits are still in the clone's
object store, reachable by hash only. Nothing is pushed, no `gh` command runs, the sandbox
and the reviewer's own tests are not run, and the clone is deleted afterwards (a clone that
could not be deleted is named on the case's line). The output directory (`--out`, else a new
temporary directory) keeps `<case>/prompt.md`, `<case>/review.raw.json`,
`<case>/answer.json` and `results.json`, which also records the revali version and
`PROMPT_VERSION` that ran.

The prompt, schema and checklist are the ones of the revali running the benchmark, unless
the case's `revali.toml` sets its own `[review] prompt`, `schema` or `checklist_builtin`;
`~/.revali/config.toml` applies as in a normal run. The case repository contributes its own `revali.toml` (model, budget, test pattern, project
checklist, `doc_roots`) and its documents at the case's head commit. A project that keeps `revali.toml` out of git has none in the clone: its cases
carry a copy in the case directory, which is written into the clone first and replaces any
the clone has. A case whose `revali.toml` this revali does not accept ends as `error`, and
one that is not valid TOML as `malformed`.

## Scoring

A case is **caught** when a finding of kind correctness or security names the expected
file at a line inside the expected range widened by `--line-margin` (15 by default).
It is **strict** when that finding is medium or high and the verdict is
`CHANGES_REQUESTED`, **loose** otherwise. Other findings are recorded under the case in
`results.json` (`other_findings`), not printed and not scored. The summary line gives both rates over the cases that ended as caught or missed
(not `error`, `malformed`, `not-run`, `interrupted` or `started`) and the total cost.

Each scored case also gets a **wider** score, kept apart so the first one stays comparable
with every earlier run. It counts what the first one counts, and two kinds of finding more:

- a finding of kind convention at the expected place (same file, same widened range): the
  reviewer reported the bug and filed it under another kind;
- a finding whose text names a line of the expected range itself, without the margin: the
  reviewer reported two places in one finding and gave the line of the other one. In a
  finding on the expected file `line 267`, `lines 260-270` and `lines 267 and 552` count,
  unless the text ties the number to another file (`merge.py line 267`, `merge.py: line
  267`, `merge.py line 12 and line 267`, `line 267 of merge.py`); `path:267` with the
  expected file's path, or the end of it, counts in a finding on any file. A bare number
  does not count.

Only the wordings listed here are recognised. With other words between a file and the number
(`docs/x.md still says so at line 267`) the line is taken for one of the finding's own file,
and a line named in another way is not seen at all. The two scores can agree on such a case
and both be wrong, so read its `answer.json`.

Strict and loose mean the same in the wider score, and the strongest matching finding is taken.
`results.json` has it per case (`wider_outcome`, `wider_finding`) and in the summary
(`wider_scored`, `wider_strict`, `wider_loose`). The run prints it on a `wider:` line before
the summary line, followed by each case the two scores disagree on; those are the answers to
read.

```
python tools/review_bench.py --rescore ../bench-out
```

`--rescore DIR` scores the `answer.json` files of an earlier run again, both ways, against
the case directories as they are now, and prints the same lines. It is how a run made before
the wider score existed is compared with a later one. It starts no session, needs no budget
and writes nothing. The line margin and the case directories are the run's own unless
`--line-margin` or `--cases` gives others; no other option goes with it. A case whose score
is not the recorded one says `recorded as ...`. A scored case whose answer or case directory
is gone is printed as `error`, left out of the rates, and makes the exit code 1; a case the
run did not score is printed as it was.

What the number does not say:

- Each case is one sample. The same reviewer on the same commit answers differently from
  run to run; a single run of three cases shows whether the scoring works, not a rate.
- Both scores go by place. A finding at the right place may describe something else, and a
  correct finding may point a few lines away from where the original one did. Read
  `answer.json` before trusting a borderline case either way.
- The cases are bugs a reviewer already caught once, so they are within its reach.

## Comparing two runs

Two runs compare when they differ in one setting only: the same `PROMPT_VERSION` (in
`results.json`; a newer prompt is a new baseline), the same cases and the same model, e.g.

```
python tools/review_bench.py --budget-usd 95 --session-budget-usd 8 --effort high \
    --cases bench/cases --cases ~/.revali/bench/cases --out ../bench-high
python tools/review_bench.py --budget-usd 95 --session-budget-usd 8 --effort medium \
    --cases bench/cases --cases ~/.revali/bench/cases --out ../bench-medium
```

and read them case by case, not only by the summary: with one sample per case, a
difference of one or two cases can be noise, and a case caught by one run and missed by
the other is the one to run again.

## Building a case from an archived round

`revali merge` archives `.revali/<branch>/` under `~/.revali/archive/<owner>__<repo>/
<pr>-<branch>/`. `tools/bench_case.py` turns one finding of one archived round into a case:

```
python tools/bench_case.py --list ~/.revali/archive/<owner>__<repo>      # candidates, in selection order
python tools/bench_case.py ~/.revali/archive/<owner>__<repo>/<pr>-<branch> \
    --round 1 --finding F1 --out bench/cases/<name> \
    --request "As you suggest." [--config <project>/revali.toml]
```

`tools/bench_case.py` does not expand `~` itself: the lines above rely on the shell doing
it, so where the shell does not (a quoted path, or a shell without tilde expansion) write
the home directory out.

Only a medium or high correctness or security finding with a line, which the next round
marked resolved, makes a case; the tool refuses anything else, a head the repository cannot
reach, or an output directory that exists, and says why. `--request` replaces the body of
the `## Request` section; without it the section is copied as it was, which is right for a
private case only. `--config` copies the project's `revali.toml` into the case when the
project keeps it out of git. `--repo` overrides the repository (default
`https://github.com/<owner>/<repo>`). Run `--dry-run` on the new case before paying for it.

The selection rule, so the set is not hand-picked: per repository, PRs newest first, one case
per PR (the first qualifying finding of the earliest round that has one, which is what
`--list` prints), skipping a candidate the builder or the dry run refuses, until the
repository's quota. The committed set is revali 6 (the three pilot cases #43, #61, #69 and
the three newest others) and bmc-toolkit 4; 8 more come from two private projects and live
in `~/.revali/bench/cases/`, outside any repository.

What the builder takes from the archive:

- `head`: `head_sha` of `review-<n>.json`. revali adds fixes on top of it, so it stays
  reachable through `refs/pull/<pr>/head` after the branch is deleted.
- `base`: `git merge-base <head> origin/<base branch>`, in a temporary clone.
- `change.md`: the text between "## The author's description (change.md)" and "## The diff"
  in `logs/prompt-r<n>-1.md`. The archived `change.md` is the final one; its What may
  already describe the fix. A committed case's `## Request` is a short English paraphrase
  (`--request`): it holds the user's own words, which revali keeps off GitHub (the PR body
  leaves it out). The replayed description then differs from the original round in that
  section only; a test fails when a committed Request has a non-ASCII character.
- `[expected]`: `file` and `line` of the finding, and its first sentence as the
  description, without its full stop and cut to 200 characters ending in `...` when it is
  longer.
- `[source]`: the PR, the round and the finding id. A case from a later round is replayed
  as a first round: the reviewer sees the whole diff at that head, without the earlier
  rounds' findings.

```toml
[case]
repo = "https://github.com/ianmhuang/revali"   # a URL or a local path
fetch = ["refs/pull/69/head"]
base = "<40-hex sha>"
head = "<40-hex sha>"
branch = "feature/state-dir-untracked"

[expected]
file = "revali/preflight.py"
lines = [188, 188]                             # first and last line, 1-based
description = "The check reads the index only"

[source]
pr = 69
round = 1
finding = "F1"
```

A case from a private repository does not belong in this public repository: keep it in
`~/.revali/bench/cases/` (or any directory of its own) and pass a second `--cases`.
