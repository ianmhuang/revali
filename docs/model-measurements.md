# Model measurements: Reviewer and diagnosis

revali can run its roles on Claude, Gemini (agy) and GPT (Codex) models. These are the measurements
behind [model-comparison.md](model-comparison.md), made from 2026-12-29 to 2027-01-01. They lead
to suggestions, and a project sets what it wants ([docs/configuration/models.md](configuration/models.md)).
The other roles, the limits and the method are in
[model-measurements-more.md](model-measurements-more.md).

"The default" in the tables and the rules is that of revali 2.1.0, the version measured.

## Suggestions

| Role | Default for an Opus Developer in 2.1.0 | Cheapest with no quality drop | Strongest, whatever it costs | When Claude is not available |
|---|---|---|---|---|
| Reviewer | `claude-fable-5-2`; `claude-opus-5-6` from 2.2.0 on | `claude-sonnet-5-6`; at `high`, since `medium` meets the rule only just | `claude-opus-5-6` | `gemini-4-neon` at effort `xhigh`: 45 of 54 known bugs against 46 for the default. It missed the mark set for a stand-in (46) by one |
| Diagnosis | `claude-sonnet-5-6` | `gemini-helium`, by 0.02 USD; with Claude only, the default | no single one: five models had no miss in three runs of the hardest set | `gemini-helium`: nothing lost |
| Writing the tests (the Reviewer does it today) | `claude-fable-5-2` | not answered: no rule was set for it | none shown; `gemini-4-neon` had the highest score, in one run | `gemini-4-neon`: nothing lost in one run |
| Developer | the user's choice | `claude-sonnet-5-6` | `claude-opus-5-6` and `gemini-4-carbon`, level | `gemini-4-carbon`: nothing lost, but about three times the time and the price of Opus |
| The whole pipeline | Opus, Fable, Sonnet | Opus, Opus, Sonnet (Developer, Reviewer, diagnosis) | not told apart | all Gemini, or GPT with `gemini-helium` for the diagnosis: both finished all five tasks |

"No quality drop" is measured against `claude-opus-5-6` for the Developer and against the default
for the other roles. The rules were written before the runs, and the section
of each role states its own.

The settings to copy are in [model-comparison.md](model-comparison.md).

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
  the default on average, and no more overrated or wrong findings.
  - At `medium` it meets the rule, exactly on the limit. We suggest `high` all the same, which is
    our judgement and not the rule: at `medium` it caught 1 of the 6 bugs that earlier reviews had
    missed, at `high` 4.
- **Strongest: `claude-opus-5-6`.** `gpt-6.3-astra` is one bug behind, which is within chance.
- **When Claude is not available: none reached the mark.** A stand-in had to catch at least the
  default's 46 with no more overrated or wrong findings. `gemini-4-neon` at `xhigh` caught 45. It is
  within the looser rule above, so it is the closest choice.
- The GPT models caught as many bugs as Claude. They also graded about two more findings per review
  too high, and each of those holds a change up. None of those findings was wrong, only overrated.

### A prompt supplement for Neon

A supplement to the prompt was tried for `gemini-4-neon` at `high`: 42 of 54 instead of 34. On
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

- **Cheapest with no quality drop: `gemini-helium`**, 0.17 against 0.19 USD. For a project
  on Claude alone the default is the cheapest that meets the rule.
  - The rule is read on the basic set: at most half a case of 12 fewer than the default on average,
    and no more faults of the code put down to the test or the environment, since that lets a bug
    through.
  - `gpt-6.2-sol` costs less and is 0.67 behind. `claude-haiku-5-5` costs less and is 0.33 behind,
    but let 4 such faults through in its three runs against the default's 3, and had 84 of 94 on
    the deep set.
- **Strongest: not one model.** Five had every deep test right in three runs, so the set cannot
  order them.
  - On a set between the two, 19 cases run once, every Claude and Gemini model had all of
    them right, `gpt-6.2-sol` 18 and `gpt-6.3-astra` 17; the prompt has since been changed to let a
    model whose only tool is a shell read files with it.
- **When Claude is not available: `gemini-helium`**, the fastest and cheapest of the three Gemini
  models, with nothing lost.

## When to use Fable

In no role that was measured was Fable the best choice, and in each it was the dearest model or the
second dearest. It stays on the ladder, and two uses are left:

- **A second look at a change where a missed bug would be costly**, by another model than the one
  that wrote it: `revali run --reviewer-model fable` for one run, or `[review] model = "fable"` for
  a project.
  - Expect little: Opus missed 4 of its 54 chances, three of them on one bug, and Fable caught
    that bug in one of its three runs.
- **Large and hard development work.** This was not measured. The changes in the Developer set are
  small or medium, and Fable ran only three of them, once: it solved one, and Opus two of the same.

The documentation audit of a release still runs on the top of the ladder, so on Fable. That was not
measured either.
