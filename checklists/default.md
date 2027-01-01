# Built-in review checklist (generic, language-neutral)

Findings from this list are kind `convention` unless they also break
behaviour, in which case they are `correctness`, or expose secrets or
confidential material as item 3 describes, in which case they are `security`.

1. Behaviour changes have tests that fail without the change.
2. Existing tests are not weakened, skipped, or deleted without a stated reason.
3. No credentials, tokens, private endpoints, personal data, or confidential
   material (customer or NDA content, employer-internal figures) in code,
   tests, fixtures, or docs.
4. New or changed dependencies are justified in the change description.
5. Public interfaces (API, CLI, config format) that changed have their
   documentation updated in the same change. That includes documents the diff
   does not touch: a document listed as related to this change that still
   describes the behaviour from before the change is a finding.
6. Error and failure paths are handled; no silent `except: pass`.
7. No dead code, commented-out blocks, or debugging leftovers.
8. The diff does only what the change description says (no unrelated edits).
   Neither the description nor any documentation in the diff (README, docs,
   comments) claims behaviour the diff does not implement or work that was
   not verified.
9. The PR's release label (change.md's `release:`, else the label its kind
   maps to) fits the diff: `internal` or `skip-changelog` on a change a user
   of the project can notice (a behaviour, an interface, a document a user
   reads) is a finding. The change that releases a version may carry
   `skip-changelog` also when it fixes documents a user reads (the audit's
   findings), since the release's changelog section records those fixes.
10. Documents the diff writes show what they can as a table (things with
   several properties), a list (steps, conditions) or a small diagram
   (branches, several parties) instead of long prose, and a diagram the
   change makes wrong is corrected or removed. A finding here names the
   form to use, leaves alone text the diff does not touch, and is low,
   never medium or high for this alone. The project's conventions win.
