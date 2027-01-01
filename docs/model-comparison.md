# Which model for which role

## In short

| Your situation | Reviewer | Known bugs caught, of 54 | Price of a review | Time |
|---|---|---|---|---|
| Nothing special: keep the default of 2.2.0 | `claude-opus-5-6` | 50 | $1.16 | 2.1 min |
| It has to be cheap | `claude-sonnet-5-6` | 46 | $0.62 | 2.5 min |
| A missed bug would be costly | the default, then one more run with `--reviewer-model fable`; expect little from it | 46, Fable alone | $3.83 more | 8.3 min more |
| Claude is not available | `gemini-4-neon` at effort `xhigh` | 45 | $2.92 | 9.3 min |

- For the diagnosis keep the default, `claude-sonnet-5-6` for an Opus Developer.
- To develop, `claude-opus-5-6` and `gemini-4-carbon` did best; `claude-sonnet-5-6` was the
  cheapest without a loss.
- Differences of one or two bugs are within chance.
- The cases and the prompts favour Claude.

## On this page

- [The default from 2.2.0 on](#the-default-from-220-on)
- [Suggestions](#suggestions)
- [When to use Fable](#when-to-use-fable)
- [What limits these numbers](#what-limits-these-numbers)
- [Reviewer](#reviewer)
- [Diagnosis](#diagnosis)
- [Writing the tests](#writing-the-tests)
- [Developer](#developer)
- [The whole pipeline](#the-whole-pipeline)
- [How it was measured](#how-it-was-measured)

## The default from 2.2.0 on

revali can run its roles on Claude, Gemini (agy) and GPT (Codex) models. This page says which model
suits which role, then shows the measurements behind it. They were made from 2026-12-29 to
2027-01-01. These are suggestions, and a project sets what it wants
([docs/configuration.md](configuration.md)). One default came out of them:

> [!NOTE]
> From 2.2.0 on the Reviewer of an Opus or Fable Developer is **Opus**, no longer Fable. Opus caught 50
> of 54 known bugs and Fable 46, at about a third of the price and a quarter of the time. The
> difference in bugs is within chance: read it as "as many", not as "more". A Developer and a
> Reviewer of the same model may share blind spots; five changes run through the whole pipeline
> showed no sign of it, which is too few to rule it out. To go back, set `reviewer_top = "fable"` under
> `[engines.claude]`. When Fable is worth it is [below](#when-to-use-fable).

"The default" in the tables and the rules below is that of revali 2.1.0, the version measured.

## Suggestions

| Role | Default for an Opus Developer in 2.1.0 | Cheapest with no quality drop | Strongest, whatever it costs | When Claude is not available |
|---|---|---|---|---|
| Reviewer | `claude-fable-5-2`; `claude-opus-5-6` from 2.2.0 on | `claude-sonnet-5-6`; at `high`, since `medium` meets the rule only just | `claude-opus-5-6` | `gemini-4-neon` at effort `xhigh`: 45 of 54 known bugs against 46 for the default. It missed the mark set for a stand-in (46) by one |
| Diagnosis | `claude-sonnet-5-6` | `gemini-helium`, by 0.02 USD; with Claude only, the default | no single one: five models had no miss in three runs of the hardest set | `gemini-helium`: nothing lost |
| Writing the tests (the Reviewer does it today) | `claude-fable-5-2` | not answered: no rule was set for it | none shown; `gemini-4-neon` had the highest score, in one run | `gemini-4-neon`: nothing lost in one run |
| Developer | the user's choice | `claude-sonnet-5-6` | `claude-opus-5-6` and `gemini-4-carbon`, level | `gemini-4-carbon`: nothing lost, but about three times the time and the price of Opus |
| The whole pipeline | Opus, Fable, Sonnet | Opus, Opus, Sonnet (Developer, Reviewer, diagnosis) | not told apart | all Gemini, or GPT with `gemini-helium` for the diagnosis: both finished all five tasks |

"No quality drop" is measured against `claude-opus-5-6` for the Developer and against the default
for the other roles. The rules were written before the runs, and each section below states its own.

A cheaper Claude Reviewer, or Opus on revali 2.1.0 and older:

```toml
[review]
model = "claude-sonnet-5-6"    # or "claude-opus-5-6"
```

The Reviewer and the diagnosis on agy, for when Claude is not available:

```toml
[review]
engine = "agy"
model = "gemini-4-neon"
effort = "xhigh"               # "auto" runs it at high, which caught 34 of 54
budget_tokens = 3000000

[validate]
engine = "agy"
model = "gemini-helium"
budget_tokens = 3000000
```

## When to use Fable

In no role that was measured was Fable the best choice, and in each it was the dearest model or the
second dearest. It stays on the ladder, and two uses are left:

- **A second look at a change where a missed bug would be costly**, by another model than the one
  that wrote it: `revali run --reviewer-model fable` for one run, or `[review] model = "fable"` for a
  project. Expect little: Opus missed 4 of its 54 chances, three of them on one bug, and Fable caught
  that bug in one of its three runs.
- **Large and hard development work.** This was not measured. The changes in the Developer set are
  small or medium, and Fable ran only three of them, once: it solved one, and Opus two of the same.

The documentation audit of a release still runs on the top of the ladder, so on Fable. That was not
measured either.

## What limits these numbers

- **The review cases favour Claude.** Ten of the 18 bugs were first found by a Claude Reviewer. The
  Reviewer table gives the scores by group for that reason.
- **The prompts were tuned on Claude only.** Every vendor got the same ones, agy with a short note
  on its tools above them. The numbers say what a model did with revali's prompts of today, not what
  it can do.
- **Two repositories, both developed with Claude** and both in Python: revali and bmc-toolkit.
- **Some sets are too easy to tell models apart**, the diagnosis above all.
- **The runs are few.** One or two cases more or less are within chance.
- **The judges were models too**, one of each vendor. No person read all the answers.

Public benchmarks of code review rank the models differently, so read them beside this page:

- Capy, <https://capy.ai/resources/ai-code-review-benchmark>: 60 real pull requests, both models at
  `xhigh`. Gemini 4 Neon found 2.72 bugs per pull request and Claude Opus 5.6 found 2.23 (each about
  0.44 either way), at 2.43 and 1.19 USD.
- Qodex, <https://qodex.ai/blog/gemini-4-neon-vs-claude-opus-5-5-vs-gpt-6-2-sol>: November 2026, all
  at medium. Of 102 chances to find a planted bug Gemini 4 Neon took 102, Claude Opus 5.5 101 and
  GPT-6.2 Sol 97, and they matched 17.3%, 12.6% and 14.6% of the comments people had made.

Both companies sell a code review product.

## Reviewer

18 known bugs, three runs each, so 54 chances. "Caught" means that the review describes the bug,
grades it medium or high, and asks for changes. "Overrated or wrong" counts the other medium and
high findings that most judges did not accept, per review.

| Model | Effort | Runs | Caught, of 54 | By run | Found first by Claude, of 30 | Missed by earlier reviews, of 6 | Planted, of 18 | Overrated or wrong, per review | USD | Median time |
|---|---|---|---|---|---|---|---|---|---|---|
| `claude-opus-5-6` | high | 3 | 50 | 17, 17, 16 | 26 | 6 | 18 | 0.11 | 1.16 | 2.1 min |
| `gpt-6.3-astra` | high | 3 | 49 | 17, 17, 15 | 27 | 4 | 18 | 2.03 | 1.54 | 3.2 min |
| `gpt-6.2-sol` | high | 3 | 47 | 15, 17, 15 | 26 | 3 | 18 | 2.64 | 0.35 | 3.8 min |
| `claude-opus-5-6` | medium | 3 | 47 | 15, 15, 17 | 23 | 6 | 18 | 0.06 (two judges) | 0.86 | 1.5 min |
| `claude-sonnet-5-6` | high | 3 | 46 | 16, 16, 14 | 24 | 4 | 18 | 0.08 | 0.62 | 2.5 min |
| `claude-fable-5-2` (default) | high | 3 | 46 | 16, 17, 13 | 25 | 3 | 18 | 0.22 | 3.83 | 8.3 min |
| `gemini-4-neon` | xhigh | 3 | 45 | 14, 16, 15 | 22 | 5 | 18 | 0.19 | 2.92 | 9.3 min |
| `claude-sonnet-5-6` | medium | 3 | 43 | 14, 14, 15 | 24 | 1 | 18 | 0.06 (two judges) | 0.39 | 1.4 min |
| `gemini-4-carbon` | medium | 3 | 38 | 13, 12, 13 | 17 | 3 | 18 | 0.15 | 3.17 | 11.8 min |
| `gemini-4-neon` | high | 3 | 34 | 11, 12, 11 | 16 | 0 | 18 | 0.09 | 1.77 | 5.5 min |
| `gemini-helium` | high | 3 | 34 | 10, 12, 12 | 14 | 2 | 18 | 0.11 | 0.52 | 2.0 min |

For the Claude and GPT models at `high` the overrated or wrong findings are those of runs 2 and 3;
run 1, like the two Claude rows at `medium`, was read by two judges, before the third joined. With
two judges a finding counts as overrated or wrong, and a bug as caught, only when both say so. By
two judges the default had 0.11.

- **Cheapest with no quality drop: `claude-sonnet-5-6`.** The rule allows one case of 18 fewer than
  the default on average, and no more overrated or wrong findings. At `medium` it meets the rule,
  exactly on the limit. We suggest `high` all the same, which is our judgement and not the rule: at
  `medium` it caught 1 of the 6 bugs that earlier reviews had missed, at `high` 4.
- **Strongest: `claude-opus-5-6`.** `gpt-6.3-astra` is one bug behind, which is within chance.
- **When Claude is not available: none reached the mark.** A stand-in had to catch at least the
  default's 46 with no more overrated or wrong findings. `gemini-4-neon` at `xhigh` caught 45. It is
  within the looser rule above, so it is the closest choice.
- The GPT models caught as many bugs as Claude. They also graded about two more findings per review
  too high, and each of those holds a change up. None of those findings was wrong, only overrated.
- A supplement to the prompt was tried for `gemini-4-neon` at `high`: 42 of 54 instead of 34. On
  eight bugs from other people's projects it made no clear difference (12 of 24 against 11 of 24)
  while the overrated or wrong findings rose from 5 to 14, so revali does not use it.

## Diagnosis

After a failed validation the diagnosis says whether the code, the test or the environment is at
fault. The basic set has 12 failures, six of them from real runs. The deep set has 22 made ones with
94 failing tests, each with one known cause. The price and the time are those of the deep set.

| Model | Effort | Runs | Basic, of 12 | Deep, of 94 | USD | Median time |
|---|---|---|---|---|---|---|
| `gemini-helium` | high | 3 | 11, 11, 11 | 94, 94, 94 | 0.17 | 39 s |
| `gpt-6.3-astra` | high | 3 | 11, 11, 11 | 94, 94, 94 | 0.23 | 31 s |
| `gemini-4-neon` | high | 3 | 11, 11, 11 | 94, 94, 94 | 0.51 | 96 s |
| `gemini-4-carbon` | medium | 3 | 11, 11, 11 | 94, 94, 94 | 0.98 | 223 s |
| `gpt-6.2-sol` | high | 3 | 11, 10, 10 | 94, 94, 94 | 0.07 | 40 s |
| `claude-sonnet-5-6` (default) | high | 3 | 11, 11, 11 | 93, 93, 93 | 0.19 | 39 s |
| `claude-fable-5-2` | high | 1 | 11 | 94 | 0.71 | 54 s |
| `claude-opus-5-6` | high | 1 | 11 | 93 | 0.35 | 31 s |
| `gpt-6.1-terra` | high | 1 | 9 | 91 | 0.03 | 28 s |
| `claude-haiku-5-5` | high | 3 basic, 1 deep | 11, 11, 10 | 84 | 0.02 | 78 s |
| `gpt-6-luna` | high | 3 basic, 1 deep | 10, 10, 9 | 83 | 0.002 | 37 s |

- **Cheapest with no quality drop: `gemini-helium`**, 0.17 against 0.19 USD. The rule is read on the
  basic set: at most half a case of 12 fewer than the default on average, and no more faults of the
  code put down to the test or the environment, since that lets a bug through. `gpt-6.2-sol` costs
  less and is 0.67 behind. `claude-haiku-5-5` costs less and is 0.33 behind, but let 4 such faults
  through in its three runs against the default's 3, and had 84 of 94 on the deep set. For a project
  on Claude alone the default is the cheapest that meets the rule.
- **Strongest: not one model.** Five had every deep test right in three runs, so the set cannot
  order them. On a set between the two, 19 cases run once, every Claude and Gemini model had all of
  them right, `gpt-6.2-sol` 18 and `gpt-6.3-astra` 17; the prompt has since been changed to let a
  model whose only tool is a shell read files with it.
- **When Claude is not available: `gemini-helium`**, the fastest and cheapest of the three Gemini
  models, with nothing lost.

## Writing the tests

The Reviewer writes the acceptance tests today; revali has no separate role for it. Here the models
wrote tests for eight merged changes, and 152 small random errors were then put into the code. The
score is the share of the errors that the tests noticed, as the mean over the changes.

| Model | Effort | Runs | Session | Errors noticed | Wrong tests | USD | Median time |
|---|---|---|---|---|---|---|---|
| `gemini-4-neon` | high | 1 | tests only | 85.3% | 1 of 179 | 1.19 | 4.3 min |
| `gemini-4-carbon` | medium | 1 | tests only | 84.4% | 2 of 171 | 2.14 | 9.3 min |
| `gemini-helium` | high | 1 | tests only | 81.9% | 8 of 178 | 0.39 | 1.9 min |
| `claude-fable-5-2` | high | 1 | tests only | 79.1% | 0 of 255 | 3.80 | 7.8 min |
| `gpt-6.3-astra` | high | 1 | tests only | 78.5% | 0 of 128 | 1.07 | 2.9 min |
| `claude-opus-5-6` | high | 1 | review and tests | 78.3% | 1 of 154 | 1.25 | 3.0 min |
| `claude-opus-5-6` | high | 1 | tests only | 78.2% | 2 of 189 | 0.95 | 2.3 min |
| `claude-fable-5-2` (default) | high | 1 | review and tests | 77.1% | 2 of 237 | 4.36 | 10.2 min |
| `gpt-6.2-sol` | high | 1 | tests only | 76.7% | 1 of 95 | 0.29 | 3.6 min |
| `claude-sonnet-5-6` | high | 1 | tests only | 71.5% | 2 of 135 | 0.43 | 1.8 min |
| `claude-sonnet-5-6` | high | 1 | review and tests | 70.7% | 6 of 112 | 0.66 | 2.8 min |

- **Cheapest with no quality drop: not answered.** The only rule set beforehand was the next one.
- **Strongest: none shown.** A model had to notice 10 points more than today's 77.1%.
  `gemini-4-neon` came closest with 8.2 more, in one run of eight changes.
- **When Claude is not available: `gemini-4-neon`**, with nothing lost in that run.
- The same model noticed about as much with a session of its own as when it also wrote the review.

## Developer

Seven real changes, three runs each. The model got the goal and the acceptance criteria, and the
change's own hidden tests scored it. "Solved" means that they all pass and nothing else breaks.

| Model | Effort | Runs | Solved, of 21 | By run, of 7 | USD | Median time |
|---|---|---|---|---|---|---|
| `claude-opus-5-6` | high | 3 | 18 | 6, 7, 5 | 1.50 | 5.7 min |
| `gemini-4-carbon` | medium | 3 | 18 | 6, 6, 6 | 4.30 | 19.8 min |
| `claude-sonnet-5-6` | high | 3 | 17 | 5, 6, 6 | 0.68 | 4.5 min |
| `gpt-6.2-sol` | high | 3 | 15 | 5, 5, 5 | 0.47 | 6.3 min |
| `gemini-helium` | high | 3 | 15 | 4, 6, 5 | 0.64 | 3.1 min |
| `gemini-4-neon` | high | 3 | 15 | 5, 5, 5 | 2.00 | 8.9 min |
| `claude-haiku-5-5` | high | 3 | 13 | 5, 4, 4 | 0.40 | 7.8 min |

`gpt-6.3-astra` ran once and solved 5 of 7.

- **Cheapest with no quality drop: `claude-sonnet-5-6`.** The rule allows half a change of seven
  fewer than `claude-opus-5-6` on average.
- **Strongest: `claude-opus-5-6` and `gemini-4-carbon`**, level.
- **When Claude is not available: `gemini-4-carbon`.** It solved as many as `claude-opus-5-6`, at
  about three times the time and the price.

## The whole pipeline

Five of those changes went through a complete revali run in each set-up. "Let through" is a change
that reached READY TO MERGE although a hidden test still failed. The price is for the review and the
fixes, without the first development. Every model ran at its effort in the tables above,
`gemini-4-neon` at `high` and not at the `xhigh` suggested for a Reviewer.

| Developer | Reviewer | Diagnosis | Runs | Finished | Let through | USD per change | Median time |
|---|---|---|---|---|---|---|---|
| `claude-opus-5-6` | `claude-fable-5-2` (default) | `claude-sonnet-5-6` | 1 | 5 of 5 | 2 | 3.75 | 7.9 min |
| `claude-opus-5-6` | `claude-opus-5-6` | `claude-sonnet-5-6` | 1 | 5 of 5 | 2 | 1.12 | 3.5 min |
| `claude-opus-5-6` | `gpt-6.3-astra` | `claude-sonnet-5-6` | 1 | 5 of 5 | 2 | 3.30 | 10.5 min |
| `claude-sonnet-5-6` | `claude-opus-5-6` | `claude-sonnet-5-6` | 1 | 5 of 5 | 1 | 1.17 | 3.6 min |
| `gpt-6.2-sol` | `claude-opus-5-6` | `gemini-helium` | 1 | 5 of 5 | 2 | 1.39 | 3.4 min |
| `gpt-6.2-sol` | `gpt-6.3-astra` | `gemini-helium` | 1 | 5 of 5 | 2 | 2.48 | 13.3 min |
| `gemini-4-carbon` | `claude-opus-5-6` | `gpt-6.2-sol` | 1 | 5 of 5 | 1 | 4.16 | 17.5 min |
| `gemini-4-carbon` | `gemini-4-neon` | `gemini-helium` | 1 | 5 of 5 | 1 | 2.83 | 10.0 min |

- **Cheapest with no quality drop: `claude-opus-5-6` as its own Reviewer.** It let no more through
  than the default set-up.
- **Strongest: not told apart.** The changes let through were always the same two tasks, and what
  counted most was whether the Developer had solved them. Of the 40 runs, a review rescued one
  unsolved change, and one fix after a review broke a solved one.
- **When Claude is not available:** the two set-ups without a Claude model finished all five, and
  let through 2 (GPT) and 1 (Gemini) against the default's 2.

## How it was measured

- **Dates:** 2026-12-29 to 2027-01-01.
- **Versions:** revali 2.1.0; prompt version 30, and 31 from 2026-12-30 on, which changed only the
  diagnosis prompt; Claude Code 2.1.358, Codex CLI 0.179.0, agy 1.6.4 up to the evening of
  2026-12-30 and 1.6.6 after it.
- **Sessions:** each ran through revali's own engine for its CLI, in a clone that held no later
  commit, without the user's own instructions. Tests ran in WSL.
- **Judging the reviews:** every answer was read without its model's name by `claude-opus-5-6`,
  `gpt-6.2-sol` and, from run 2 on, `gemini-4-carbon`, and the majority counts. Where only the first
  two read, both had to agree. The other roles were scored by a program: the known cause, or the
  tests.
- **Prices:** public list prices of 2026-12-30, as the mean per session. A subscription bills
  differently.
- **Times:** other work ran on the same machine, so they are rough.
- **Cases:** all from the public repositories revali and bmc-toolkit, and the eight bugs from other
  public projects. Of the 18 review cases ten are the committed ones of
  [bench/README.md](../bench/README.md), two are bugs that earlier reviews missed and six were
  planted; they are not the 18 that page speaks of.
- **Not published:** the notes, the answers and the judges' readings. The author keeps them, and
  every number here was computed from them again on 2027-01-01.
- 37 hidden tests of the Developer role were dropped after run 1 and one more after run 3, since
  they asked for something the task did not say.
