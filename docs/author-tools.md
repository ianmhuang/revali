# agy and Codex as the author

What agy and Codex need to write the code and start `/revali`, beside the steps in
[docs/getting-started.md](getting-started.md). Name the tool when you set the project up:
`revali init --author agy` or `revali init --author codex`.

| Tool | System | How it finds the skill | How it starts a run | Tried |
|---|---|---|---|---|
| agy | Linux | a link, `~/.gemini/config/skills/revali` | `revali run` | yes, one headless session |
| agy | macOS | the same | the same | no |
| agy | Windows | an entry in `~/.gemini/config/skills.json` | `revali run --foreground`, as a background command | yes |
| Codex | Windows | from the project's `AGENTS.md`; a link adds `$revali` | `revali run`, outside Codex's sandbox | yes, the link only in a repository |
| Codex | Linux, macOS | the same | the same | no |

## agy as the author

For agy as the author, agy needs revali's `skill/` directory: on Linux linked as
`~/.gemini/config/skills/revali`, on Windows named in a file.

For agy, on Linux (macOS the same way, not yet tried on a Mac):

```
mkdir -p ~/.gemini/config/skills
ln -s "<revali dir>/skill" ~/.gemini/config/skills/revali
```

On Windows agy's skill scan does not follow a junction, so a link made the way above is
not found there. Name the checkout in `~/.gemini/config/skills.json` instead: agy looks for
skills in the directories under each entry's `path`.

For agy on Windows, a `~/.gemini/config/skills.json` that does not exist yet:

```
{"entries": [{"path": "<revali dir>"}]}
```

A `skills.json` that exists already may name other skills: add `{"path": "<revali dir>"}`
as one more item of its `entries` list and leave the rest of the file as it is; do not
replace the file. JSON writes each backslash in `<revali dir>` twice (`\` becomes `\\`).

agy expands `/revali` without reading the file, but the skill sends it to files in
`<revali dir>` ([templates/change.md](../templates/change.md)), outside the project: agy
asks before reading them, and a headless agy session refuses unless its settings allow
`read_file(<revali dir>)`.

### agy on Windows

On Windows agy ends every process a command started once the command returns, so the
detached run of a plain `revali run` ends at once (see
[docs/workflow/running.md](workflow/running.md#when-the-author-tool-ends-the-run));
with agy as the author there, run `revali run --foreground` as a background command, as
the skill says. This was seen on Windows only: in the one run made on Linux (a headless agy
session, 2026-12-15) the detached run outlived its command, and `wait` followed it to the
end.

In an interactive agy session on Windows (2026-12-09), agy ran each command in its own
sandbox first:

- A command that needed a path outside the workspace (revali's own checkout) or the
  network failed there, and agy ran it again outside the sandbox, so a first attempt that
  ends in `Permission denied` or `Could not resolve host` is not revali's error.
- Allowing the commands that start with `... revali.py run` did not cover
  `... revali.py run --foreground`: expect agy to ask once for each form of a command.

## Codex as the author

Codex as the author works without a link: the project's `AGENTS.md` sends it to
`<revali dir>/skill/SKILL.md`. The link adds the skill to Codex's own list, so that
`$revali` starts it, as a request in words does. Codex looks in `.agents/skills`, in your
home directory for every project or in a repository for that one.

For Codex, in PowerShell (not yet tried in the home directory; Codex did find the skill
through such a junction in a repository's `.agents/skills`):

```
New-Item -ItemType Directory -Force "$HOME\.agents\skills"
New-Item -ItemType Junction -Path "$HOME\.agents\skills\revali" -Target "<revali dir>\skill"
```

For Codex, on Linux or macOS (not yet tried on either):

```
mkdir -p ~/.agents/skills
ln -s "<revali dir>/skill" ~/.agents/skills/revali
```

### Codex's sandbox

Codex runs commands in a sandbox that, with `sandbox_mode = "workspace-write"`, writes only
to the project's files, not to its `.git` directory, and has no network.

- The skill's `git` commands that write (a new branch, a commit) need the first, and
  `revali preflight`, `run` and `merge` need both, beside revali's own user directory
  (`~/.revali`).
- They fail there, so Codex has to run them outside the sandbox, for which it asks you; a
  headless `codex exec` cannot ask and refuses them.
- With `sandbox_mode = "danger-full-access"` every command of the session can do what your
  own account can: keep it for a repository and a machine where that is acceptable.

On Windows a detached test process that a command started inside the sandbox ended with that
command, while one started outside outlived the whole session, and one headless session
outside took `run` and `wait` to the end (2026-12-28 and 29). Where Codex does end the
detached run (`wait` says it "ended before it recorded anything"), use
`revali run --foreground`.

### What was tried with Codex

What was tried, all on Windows with Codex 0.179.0 and `gpt-6.3-astra` (2026-12-29):

| Sessions | Effort and sandbox | What happened |
|---|---|---|
| five new, headless | `medium`, inside the sandbox, without personal instructions | each read the whole checklist and the whole skill before writing change.md and stopped there for approval |
| two headless | `medium`, outside the sandbox | each took a change from the request to READY TO MERGE with a Claude Reviewer, without a person editing a file |
| one interactive | `low`, `workspace-write` and approvals on request, with the user's own instructions | a small fix went from the request through review round 1, which found nothing |

- Of the two headless sessions outside the sandbox, one review found nothing. After the other
  the session reported the branch ready with two low findings open; told to go on, it fixed
  both and passed a second round.
- In the interactive one Codex asked for approval five times, for four things: the new branch,
  a test run in WSL, the tests with the commit and preflight (twice, since a restart of
  Codex's server interrupted the first), and `revali run --foreground`.

The sessions wrote `gpt-6` as their `author_model`, not the full name, which `auto` treats
alike. Not tried: Linux and macOS, other models, and the link in the home directory.
