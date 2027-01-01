# The documentation audit

When the documents are checked against the code, how to run the check, and what it
leaves. Where it stands in a release is step 2 of
[docs/releasing/release.md](release.md#the-steps).

## When the documents are checked

At every third release, every document a reader can reach is checked against the code.

- Review covers the documents a change touches, those that link to a file it changes,
  and those whose code spans name a file it changes or a word on a line it adds or
  removes (see `doc_roots` in
  [docs/configuration/review.md](../configuration/review.md#doc_roots)).
- A statement elsewhere that has gone stale is only caught by reading each document
  against the code, which is what the audit does.
- Such statements pile up slowly, so the audit, one session per document, waits for the
  third release instead of running before each one.

## What it reads

[tools/doc_audit.py](../../tools/doc_audit.py) runs one session per document.

- A document is every Markdown page in the documentation graph built from `[review]
  doc_roots` (the pages reachable by links from README.md, CONVENTIONS.md, AGENTS.md and
  CLAUDE.md), plus the `.toml` files under `templates/` that the graph reaches.
- Code, schemas and other configuration files are not audited.
- Each session goes through revali's engine for the review role, read-only: it reads the
  repository with its file tools, cannot edit and cannot run commands.
- It answers in [tools/doc_audit.schema.json](../../tools/doc_audit.schema.json); the
  prompt is [tools/doc_audit_prompt.txt](../../tools/doc_audit_prompt.txt). They are not
  the Reviewer's prompt or schema, so changing them does not change `PROMPT_VERSION`.

| Severity of a finding | What it means |
|---|---|
| high | following the document fails or misleads about a public interface (a flag, a key, an exit code, a file or a side effect that does not exist or behaves otherwise) |
| medium | a statement about behaviour that is wrong or stale |
| low | wording, a missing detail, or a statement that is stale but harmless |

## Running the audit

Run it from the repository root:

```
python tools/doc_audit.py --dry-run                                  # list the documents, write the prompts
python tools/doc_audit.py --budget-usd 40 --doc-usd 2                # audit every document
python tools/doc_audit.py --budget-usd 3 --doc-usd 1.5 --only README.md docs/files.md
python tools/doc_audit.py --resume <dir> --budget-usd 50
```

| Flag | Meaning |
|---|---|
| `--budget-usd TOTAL` | required unless `--dry-run`, above 0; a document whose cap would take the spending past it is not started, nor is any later one |
| `--doc-usd N` | cap per document, above 0; default `[review] budget_usd` |
| `--model M` | default `[review] model` (`auto` = the top tier, as there is no author); effort and timeout are `[review]`'s |
| `--only DOC ...` | just these documents (paths as `--dry-run` lists them), audited once each in the order `--dry-run` lists them, not the order given; an unknown name stops the command |
| `--out DIR` | output directory; default a new temporary directory, printed at the start; a DIR that already holds a run is refused (continue it with `--resume`), one written by `--dry-run` is not |
| `--resume DIR` | run again the documents in DIR that are not done; [more below](#continuing-a-run) |
| `--dry-run` | write the prompts, start no session; the settings check still runs |

A document starts only while the spending so far plus its cap stays within the budget,
so the total has to leave room for one cap after the documents before it. With no
`--doc-usd` the cap is `[review] budget_usd`, which is set per project (8 in revali's
own revali.toml), so give `--doc-usd` whenever the budget is small.

### Continuing a run

`--resume DIR` takes DIR's selection, model and cap, and DIR's earlier spending counts
against `--budget-usd`.

- A `--doc-usd` given here replaces the recorded cap.
- A `--model` other than the recorded one is refused.
- It is refused for a DIR a dry run wrote, for another repository, or when the document
  list has changed.
- It cannot be combined with `--dry-run`, `--out` or `--only`.

## What the audit leaves

| In the output directory | What it holds |
|---|---|
| `results.json` | per document: its status, the model, cost, duration and findings |
| `<document>.md` | one report per document whose session ran, `/` in the path written as `__` |
| `<document>.prompt.txt` | the prompt |
| `<document>.raw.json` | the session's raw output |
| `summary.md`, except after a `--dry-run` | the counts per severity per document, every high and medium finding with its evidence, and the documents not audited |

`results.json` and `summary.md` are the latest run's; a run after a dry run in the same
directory rewrites the prompt of each document it selects, and the dry run's other
prompt files stay.

| Status of a document | When |
|---|---|
| `done` | its session answered |
| `error` | its session failed, was stopped, or answered outside the schema |
| `not-run` | the budget had no room for its cap, or a usage limit or an overloaded model had stopped an earlier document |
| `started` | the audit itself ended during its session; its cap counts as spent |
| `ready` | a dry run wrote its prompt |

## Exit codes

| Exit | When | What to do |
|---|---|---|
| `0` | no high or medium finding and every document audited, or a `--dry-run` that wrote its prompts | go on with the release |
| `2` | at least one high or medium finding, also when other documents were not audited | fix them; they block the release |
| `1` | otherwise: a document failed or was not run | `--resume` |
| `1` | the command could not start | do what its message says |

It does not start, and nothing is written, when:

- a flag is wrong, `--only` names an unknown document, or `--out` or `--resume` refuses
  its directory
- it is not in a git repository, or the configuration has a problem
- the claude executable is missing; a `--dry-run` runs without it
- the engine is agy or codex, which report tokens and no price, so a budget in dollars
  cannot hold their sessions; a `--dry-run` starts, and still makes that engine's own
  checks, its executable and login among them
  ([docs/configuration/agy.md](../configuration/agy.md#what-it-reads-and-what-preflight-checks),
  [docs/configuration/codex.md](../configuration/codex.md#what-preflight-tries))
- with `[review] user_context = false`, the user's Claude Code settings set a login key
  a session would lose: the check of `revali run`
  ([docs/configuration/models.md](../configuration/models.md#what-is-checked-first)),
  which stops a `--dry-run` and a `--resume` too

## When a session fails

| What happened | Its document | What is charged | The documents after it |
|---|---|---|---|
| it failed, or answered outside the schema | `error` | what it reported; its cap when it reported no cost (a timeout) | the audit goes on |
| it was stopped by its model's usage limit or by an overloaded model | `error` | what it reported | `not-run`; `--resume` after the reset, or later, runs them |

- With `[engines.claude] api_key_env` in the audited repository's `.git/revali.toml`
  naming a variable that holds an API key, a usage limit does not stop the audit: the
  session runs again on the key, a line says so, and the later documents start on the
  key ([docs/configuration/api-key.md](../configuration/api-key.md#the-api-key-switch)).
- The auditor has no auto fallback, like the Reviewer
  ([docs/configuration/models.md](../configuration/models.md#fallback-models)): with the
  default `[review] fallback_model = "auto"` it runs on its model only; a fallback model
  named there is used as written.
