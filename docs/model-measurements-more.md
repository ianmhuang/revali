# Model measurements: tests, Developer, whole pipeline

revali can run its roles on Claude, Gemini (agy) and GPT (Codex) models. These are the measurements
behind [model-comparison.md](model-comparison.md), made from 2026-12-29 to 2027-01-01. The
Reviewer and the diagnosis are in [model-measurements.md](model-measurements.md).

"The default" in the tables and the rules is that of revali 2.1.0, the version measured.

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
fixes, without the first development. Every model ran at its effort in the tables of the roles,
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

## What limits these numbers

- **The review cases favour Claude.** Ten of the 18 bugs were first found by a Claude Reviewer. The
  [Reviewer table](model-measurements.md#reviewer) gives the scores by group for that reason.
- **The prompts were tuned on Claude only.** Every vendor got the same ones, agy with a short note
  on its tools above them. The numbers say what a model did with revali's prompts of today, not what
  it can do.
- **Two repositories, both developed with Claude** and both in Python: revali and bmc-toolkit.
- **Some sets are too easy to tell models apart**, the diagnosis above all.
- **The runs are few.** One or two cases more or less are within chance.
- **The judges were models too**, one of each vendor. No person read all the answers.

Public benchmarks of code review rank the models differently, so read them beside these pages:

- Capy, <https://capy.ai/resources/ai-code-review-benchmark>: 60 real pull requests, both models at
  `xhigh`. Gemini 4 Neon found 2.72 bugs per pull request and Claude Opus 5.6 found 2.23 (each about
  0.44 either way), at 2.43 and 1.19 USD.
- Qodex, <https://qodex.ai/blog/gemini-4-neon-vs-claude-opus-5-5-vs-gpt-6-2-sol>: November 2026, all
  at medium. Of 102 chances to find a planted bug Gemini 4 Neon took 102, Claude Opus 5.5 101 and
  GPT-6.2 Sol 97, and they matched 17.3%, 12.6% and 14.6% of the comments people had made.

Both companies sell a code review product.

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
