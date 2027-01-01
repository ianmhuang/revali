# Which model for which role

| Your situation | Reviewer | Known bugs caught, of 54 | Price of a review | Time |
|---|---|---|---|---|
| Nothing special: keep the default of 2.2.0 | `claude-opus-5-6` | 50 | $1.16 | 2.1 min |
| It has to be cheap | `claude-sonnet-5-6` | 46 | $0.62 | 2.5 min |
| A missed bug would be costly | the default, then one more run with `--reviewer-model fable`; [expect little from it](model-measurements.md#when-to-use-fable) | 46, Fable alone | $3.83 more | 8.3 min more |
| Claude is not available | `gemini-4-neon` at effort `xhigh` | 45 | $2.92 | 9.3 min |

The first row needs no setting; its diagnosis runs on `claude-sonnet-5-6` for an Opus Developer.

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

> [!NOTE]
> From 2.2.0 on the Reviewer of an Opus or Fable Developer is **Opus**, no longer Fable. It caught
> 50 of 54 known bugs and Fable 46 (within chance: "as many", not "more"), at about a third of the
> price and a quarter of the time. Developer and Reviewer of the same model may share blind spots;
> five changes showed no sign of it, too few to rule it out. To go back, set
> `reviewer_top = "fable"` under `[engines.claude]`.

- **To develop**, `claude-opus-5-6` and `gemini-4-carbon` did best, and `claude-sonnet-5-6` was the
  cheapest without a loss.
- **Limits:** one or two bugs more or less are within chance, and the cases and the prompts favour
  Claude.

The numbers behind this page:

- [model-measurements.md](model-measurements.md): a suggestion for every role, the Reviewer, the
  diagnosis, when to use Fable
- [model-measurements-more.md](model-measurements-more.md): writing the tests, the Developer, the
  whole pipeline, what limits the numbers, how they were measured
