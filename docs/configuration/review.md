# The review's input and its files

What revali gives the Reviewer besides the diff, what it leaves out, and where the review's files go.
Each key with its default is in [docs/configuration/keys.md](keys.md#review); which model reviews is
in [Models](models.md).

## What the Reviewer sees

### `exclude`

`[review] exclude` (default `[]`) lists the changed files the review leaves out. A pattern matches a
file's whole path, its file name, or a `dir/**` prefix; a renamed file is judged by its new name. The
reviewer's test pattern (`test_file_pattern`) leaves files out the same way, but only the files the
branch adds:

| A test file that matches `test_file_pattern` | In the review |
|---|---|
| the branch adds it | left out |
| it is already on the base, an earlier change's reviewer test included | reviewed and counted like any other change |
| git reports it as renamed from a base file the branch deletes (at 50% similarity), even when the reviewer wrote it on this branch | reviewed and counted too |

The files left out are missing from:

- the reviewer's diff (the prompt names them)
- preflight's diff size and list of long lines ([docs/workflow/change.md](../workflow/change.md#preflights-reminders))
- the related documents under [doc_roots](#doc_roots)

A test file already on the base that `exclude` leaves out stays on the prompt's list of existing test
files the change modifies, deletes or renames, marked as omitted from the diff (with its new path when
it was renamed), so the reviewer still judges its change.

When the diff size is over `[review] max_diff_lines`, preflight's refusal lists below its first line the
counted files with the most lines and then the files left out, each with its line count, a file left out
with its reason (`reviewer test` or `[review] exclude`).

### `selfcheck`

`[review] selfcheck` (default `false`) and `[review] selfcheck_min_lines` (default 300) are about the
Developer's AC self-check, `.revali/<branch>/selfcheck.md` (its format is in
[docs/files/branch.md](../files/branch.md#the-self-check)). Preflight checks the file before the first
review round only, for a change that is not `kind: docs` and has at least `selfcheck_min_lines` lines by
preflight's own count (the `diff:` line); `revali preflight` and `run --dry-run` check it the same way.

| The file | What preflight does |
|---|---|
| is missing | stops with exit 2 when `selfcheck = true` |
| has no line for an AC of `change.md` | names each such AC and stops with exit 2, whatever the key says, before lint, the secrets scan and the baseline |
| cannot be read or is not UTF-8 (a BOM is ignored) | stops the same way |
| has a line marked `not met` | goes on, notes it and asks for the reason in `change.md` |
| passes | prints `selfcheck: <n> AC, <m> not met` |

The file is not in the Reviewer prompt, and revali moves it out of the repository before every Reviewer
session, whatever `selfcheck` is set to, so the Reviewer's tools do not find it in the working tree
([docs/files/branch.md](../files/branch.md#the-self-check) says where it goes and how it comes back for
the archive).

### `doc_roots`

`[review] doc_roots` (default `["README.md", "CONVENTIONS.md", "AGENTS.md", "CLAUDE.md"]`) are the roots
of the project's documentation graph: every file reachable from them through relative Markdown links, at
any depth. The prompt lists its documents that the change concerns, for the reviewer to compare with the
new behaviour (the checklist's documentation item), and preflight prints at most 10 of them.

A Markdown document of the graph is listed when it does one of these:

- It links to a file the diff changes.
- It names in a code span a changed file's whole path.
- It names in a code span something the diff adds or removes: a word with a `_`, `-`, `.`, `/` or
  camelCase hump (`max_procs`, `--branch`; not `run`) found as a whole word on a changed line of
  another file.

The limits:

- The changed lines of files under `test_dir` do not count (a test's identifiers would list documents
  the change does not concern); a link to a test file, or its whole path, does.
- Files the review leaves out ([exclude](#exclude) and the test pattern) do not count.
- Documents outside the graph are not searched.

A document the diff changes itself is marked so. The list ends with a map of the graph's documents and
their depth, at most `doc_map_max` of them (default 100; 0 leaves the map out).

| The case | What happens |
|---|---|
| `doc_roots = []` | all of it is off |
| a root does not exist | it is skipped |
| the graph cannot be read | it is logged and noted in the prompt, and the review goes on |
| a project's own `[review] prompt` | gets the section through `$related_docs_section`; one written before the placeholder existed leaves it out |

Preflight (`revali preflight`, `run --dry-run` and the preflight of `run`, in the run's log) prints the
list when every other check has passed: without the documents the diff changes, in the prompt's order,
then how many more there are. It prints nothing when none is left, one line when the graph cannot be
read, a git call for it fails or none of the roots exists, and never stops for it.

### A prompt of your own

A project's own `[review] prompt` also needs `$real_step_section` and `$real_tests_section`, which carry
the rules for an AC marked `(real)`
([docs/workflow/change.md](../workflow/change.md#criteria-tried-on-the-real-thing)) whatever `doc_roots` says;
without them such an AC is reviewed like any other.

## Where the review files go

`[paths] archive_dir` (default `archive`) is where `revali merge` moves the branch's
`.revali/<branch>/` once the PR is merged (and `revali archive` once the PR was merged or closed
elsewhere), as `<owner>__<repo>/<pr>-<branch>/` under it: the review record outlives the branch as a
local or shared knowledge base. The user file and the project file may both set it.

| `archive_dir` | Where that is |
|---|---|
| a relative path | under `~/.revali/` (`REVALI_HOME`) |
| a path with `~` | `~` is expanded |
| an absolute path | as written |
| empty | nowhere: the directory is deleted, as before the key existed |

### The Reviewer's tests

`[review] tests` says where the reviewer's acceptance tests go.

- `commit`, the default, is the behaviour described everywhere else in these docs: each round's files
  are committed on the branch with the `Revali-Round` trailer and merge with it.
- `tests = "archive"` keeps them out of the repository. It needs a non-empty `archive_dir`; the pair is
  refused otherwise.

With `archive`, a round goes like this:

1. Before each later round the earlier files are copied back into `test_dir` (untracked) for the
   reviewer to update or delete.
2. The reviewer writes into `test_dir`, and the `lint` line and the smoke run see the files there.
3. At the end of the round they move to `.revali/<branch>/tests/<their repository path>` and nothing is
   committed or pushed; the working tree is clean between rounds.
4. Validation and the base rerun send them into the sandbox as extra files at the same paths.
5. At `revali merge` they move to `archive_dir` with the rest of `.revali/<branch>/`.

What is different from `commit`:

- It never commits a test file.
- A rebase or amend does not restart the review, since there is no reviewer commit to lose (the next
  push is forced with lease).
- On every run the state's list of the reviewer's files is rebuilt from the archive directory, so
  `revali reset` loses none of them.
- An archived path that HEAD tracks is yours and is removed from the archive (`run --dry-run` only says
  so and deletes nothing).
- `revali status` prints the recorded mode (`tests: archive`) once the branch has a round.

### Changing the mode

The mode cannot change while a branch has review rounds: a run with the other value stops with exit 2
before it pushes anything. Start a new branch for the other mode.

A commit-mode run that finds `.revali/<branch>/tests/` non-empty (rounds in archive mode, then a
`reset` and the key switched) logs the files it will never use, on `run --dry-run` too; delete the
directory yourself, or they move to `archive_dir` with the rest at merge.
