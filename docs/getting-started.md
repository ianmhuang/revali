# Getting started

From nothing to the first review, with Claude Code. agy and Codex differ in steps 3 to 7.
`<revali dir>` is the directory you clone revali into, as an absolute path. Where Python 3 is only
`python3`, type `python3` for `python`.

1. Install what [the README's Requirements](../README.md#requirements) name, log in, and give git
   your name and email if it does not have them:

   ```
   git config --global user.name "<your name>"
   git config --global user.email "<your email>"
   gh auth login
   claude auth login
   ```

2. Clone revali and check out the newest release tag, which the second command lists first:

   ```
   git clone https://github.com/ianmhuang/revali <revali dir>
   git -C <revali dir> tag --sort=-v:refname
   git -C <revali dir> checkout v<version>
   ```

3. Link the skill, so that Claude Code knows `/revali`. On Linux or macOS
   ([on Windows](#installing-revali); [for agy or Codex](author-tools.md)):

   ```
   mkdir -p ~/.claude/skills
   ln -s "<revali dir>/skill" ~/.claude/skills/revali
   ```

4. In your project's repository, which has to be your own and on GitHub, write the files revali
   needs (for another tool add `--author agy` or `--author codex`):

   ```
   python <revali dir>/revali.py init
   ```

5. Edit the new files, then commit and push them to the base branch:
   - `revali.toml`: the `setup`, `test` and `new_test` commands, and
     `runner = "local"` where there is no WSL ([the runners compared](sandbox.md#in-short))
   - `revali.toml`: `base_branch`, when your default branch is not `main`
   - `AGENTS.md`: the path of your checkout in place of `<revali dir>`

   `git add` gets the files init listed as written: for agy `GEMINI.md` in place of
   `CLAUDE.md`, for Codex neither, and no `.gitignore` when init did not name it.

   ```
   git add revali.toml CONVENTIONS.md AGENTS.md CLAUDE.md .github/release.yml .gitignore
   git commit -m "Set up revali"
   git push
   ```

6. Start Claude Code there (`agy` or `codex` for the others) and ask for a change. It writes
   the acceptance criteria first; approve them, and it implements and commits:

   ```
   claude
   ```

7. In that session, ask for the review. It pushes your branch, opens a PR and comments on
   it: read [what revali does to your repository](side-effects.md) first. In Codex type
   `$revali` (with the link of step 3) or ask in words.

   ```
   /revali
   ```

The agent starts the run, waits for it, and fixes or answers what the review finds. At READY TO
MERGE, tell it to merge. [docs/workflow.md](workflow.md) explains each part.

## Installing revali

Clone the repository and check out the newest release tag (the repository's GitHub
Releases page lists them, or `git tag --sort=-v:refname` after the clone), not main:
main changes with every merged PR, and `PROMPT_VERSION` with some of them, so a
checkout that follows it changes the review of every project that runs from it. The
checkout is then a detached HEAD at the tag, which is expected.

```
git clone https://github.com/ianmhuang/revali <revali dir>
git -C <revali dir> checkout v<version>
```

Most commands in these pages start with `python`. On a system where Python 3 is only
`python3`, type `python3` instead.

Link its `skill/` directory as `~/.claude/skills/revali`, so Claude Code finds the
`/revali` skill: a junction on Windows, a symbolic link elsewhere.

- The first line of each pair below creates `~/.claude/skills` if it is not there yet;
  `~/.claude/skills/revali` itself must not exist yet (`ln -s` would put the link inside
  an existing directory).
- Write `<revali dir>` as an absolute path here: `ln -s` keeps a relative target as
  written and resolves it from the link's own directory, so `revali/skill` would point
  nowhere.

In PowerShell:

```
New-Item -ItemType Directory -Force "$HOME\.claude\skills"
New-Item -ItemType Junction -Path "$HOME\.claude\skills\revali" -Target "<revali dir>\skill"
```

In cmd:

```
if not exist "%USERPROFILE%\.claude\skills" mkdir "%USERPROFILE%\.claude\skills"
mklink /J "%USERPROFILE%\.claude\skills\revali" "<revali dir>\skill"
```

On Linux or macOS:

```
mkdir -p ~/.claude/skills
ln -s "<revali dir>/skill" ~/.claude/skills/revali
```

### Updating

The project's `AGENTS.md` names that checkout as `<revali dir>` (see
[Project setup](#project-setup)): write the path in, or name it once in your own global
instructions.

To update, fetch the tags and check out the newer one in the same checkout; the link
and every project follow it:

```
git -C <revali dir> fetch --tags
git -C <revali dir> checkout v<newer version>
```

A checkout used to develop revali is not the one other projects run from: give
development its own clone or worktree. A run in progress still reads files from its
checkout after it starts (prompts, schemas, templates), so move a checkout only while
no run from it is in progress.

## Project setup

Run `python <revali dir>/revali.py init` once in the project's repository. It writes each
of the files below that the project does not have yet, never overwrites one, commits
nothing, and lists what it wrote and kept; then edit the commands in `revali.toml` and
commit.

`--author <tool>` names an author tool to set the project up for: `claude`
(the default; its entry file is `CLAUDE.md`), `agy` (`GEMINI.md`) or `codex` (none, since
`AGENTS.md`, which init writes for every tool, is the file it reads); give it once per tool.
An unknown name stops init with exit 1 before anything is written.

The `next:` text init prints names the author tools it set up; to add one later, run init
again with its `--author`, which writes only what is missing.

Options for your machine, not for one project, go into `~/.revali/config.toml`
([docs/configuration.md](configuration.md#the-three-files)).

### Choosing the author tools

Without `--author`:

- Run in a terminal, init asks which author tools the project uses before it writes
  anything: type one or more names separated by spaces or commas, or press Enter for
  `claude`. An unknown name asks again; end of input or Ctrl-C stops init with exit 1 and
  nothing written.
- When standard input is not a terminal (an AI agent, a script or CI runs init), it does
  not ask and sets up `claude`. So an AI agent that sets a project up for someone must
  first ask the user which author tools they use, and pass each with `--author`; init does
  not detect the tools.

### The same by hand

What init does, which is also how to do it by hand:

1. Copy [templates/revali.toml](../templates/revali.toml) to the repo root and edit the
   commands.
2. Copy [templates/CONVENTIONS.md](../templates/CONVENTIONS.md) if the project has none.
3. Copy [templates/release.yml](../templates/release.yml) to `.github/release.yml`.
4. Add `.revali/` to `.gitignore`, or to `.git/info/exclude` if the line must stay out of
   the tracked `.gitignore` (see [docs/side-effects/run.md](side-effects/run.md#before-the-review)).
5. Paste [templates/AGENTS-snippet.md](../templates/AGENTS-snippet.md) into the project's
   `AGENTS.md`.
6. Paste each author tool's entry block into its file:
   [templates/CLAUDE-snippet.md](../templates/CLAUDE-snippet.md) into `CLAUDE.md`,
   [templates/GEMINI-snippet.md](../templates/GEMINI-snippet.md) into `GEMINI.md`; Codex
   has none.

init appends a block unless the file already has its `## Changes go through revali`
heading, and leaves `<revali dir>` in `AGENTS.md` for you to replace or to name in your
global instructions.

Before each run the author writes `.revali/<branch>/change.md` from
[templates/change.md](../templates/change.md) (branch `feature/x` maps to directory
`feature__x`); see
[docs/workflow/change.md](workflow/change.md#the-steps).

### A project set up by an earlier init

An earlier init put the whole workflow into `CLAUDE.md`, under the heading `## Changes go
through revali`. init keeps such files as they are:

| What the project has | What init does | What you do |
|---|---|---|
| a `CLAUDE.md` with that heading and no `@AGENTS.md` line: an earlier init's block, or your own wording | reports `kept CLAUDE.md (old block)`; its `next:` text gives the block to put in its place | replace the block; until you do, Claude Code goes on reading the old one, and the new `AGENTS.md` (which other tools read) repeats its main rules |
| a `CLAUDE.md` with an `@AGENTS.md` line, with or without the heading | keeps it too, since another block would import `AGENTS.md` twice | add `@CONVENTIONS.md` when the `next:` text names it as missing; without it Claude Code reads the checklist only because `AGENTS.md` tells it to |
| an `AGENTS.md` whose block still spells out the whole flow | reports a plain `kept AGENTS.md` | replace the block with the one in [templates/AGENTS-snippet.md](../templates/AGENTS-snippet.md): the long one does not know the authorization up to the merge, and falls behind when the skill changes |
