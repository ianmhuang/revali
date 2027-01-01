"""`revali init`: set a project up from revali's templates.

Writes, at the repository root, each setup file the project does not have yet: revali.toml,
CONVENTIONS.md, .github/release.yml, AGENTS.md (the author's instructions, the block of
templates/AGENTS-snippet.md) and the entry file of each author tool chosen with `--author`
(AUTHOR_TOOLS: a thin block that makes the tool read AGENTS.md and the checklist). Without
`--author` it asks for the tools when standard input is a terminal, and takes
DEFAULT_AUTHORS when it is not (an agent or a script runs it). A block is
appended to an existing file that lacks its heading, unless it is an entry file that
already holds its tool's `current` line. Makes the state directory ignored.
Never overwrites a file, never commits, never calls GitHub.
"""

import os
import sys
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

from revali import EXIT_ERROR, EXIT_OK, gitops
from revali.config import (
    PROJECT_FILE,
    TOOL_ROOT,
    ConfigError,
    paths_for,
    read_toml,
    user_home,
)

TEMPLATES_DIR = os.path.join(TOOL_ROOT, "templates")

# (path in the project, template name), written in this order
COPIES = (
    ("revali.toml", "revali.toml"),
    ("CONVENTIONS.md", "CONVENTIONS.md"),
    (".github/release.yml", "release.yml"),
)
AGENTS_FILE = "AGENTS.md"  # the author's instructions, for every author tool
AGENTS_TEMPLATE = "AGENTS-snippet.md"


class AuthorTool(NamedTuple):
    # the file the tool reads at the repository root and its block, under templates/; both
    # None for a tool that needs no file but AGENTS.md, which init writes for every tool
    entry: Optional[str]
    template: Optional[str]
    # a line the current block holds: an entry file with the heading but without this line
    # has the block of an earlier init, which init keeps and reports; None when there is none
    current: Optional[str]


# Every author tool revali sets a project up for. Adding one is a row here and, when it has
# an entry file, a template; nothing else in revali names an entry file.
AUTHOR_TOOLS: Dict[str, AuthorTool] = {
    "claude": AuthorTool("CLAUDE.md", "CLAUDE-snippet.md", "@AGENTS.md"),
    "agy": AuthorTool("GEMINI.md", "GEMINI-snippet.md", None),
    "codex": AuthorTool(None, None, None),
}
DEFAULT_AUTHORS = ("claude",)
OLD_MARK = " (old block)"  # after the file name in init's "kept" line

NEXT_STEPS = """next:
  - edit revali.toml: the [validate.<platform>] commands (setup, test, new_test) are
    examples for a Python project; set [project] lint and format if the project has them
  - AGENTS.md names revali's checkout as <revali dir>: replace it with the path, or name it
    once in your own global instructions
  - `revali badges` prints the README badges that fit the project, each a line to paste
  - review and commit these files; then each change starts with a change.md (docs/workflow.md)"""

# asked when init runs in a terminal without --author: the known tools, the default
QUESTION = "author tools for this project (%s; several separated by spaces or commas; Enter: %s): "

TOOLS_STEP = """  - author tools set up: %s; for another, run init again with --author <tool>
    (known: %s)"""

OLD_BLOCK = """  - %s has revali's heading but not the line `%s` (the block of an earlier init, or
    your own wording), so its tool repeats or misses AGENTS.md: replace that block (from
    its heading to the next heading) with
%s"""

PARTIAL_BLOCK = """  - %s already reads AGENTS.md, so init kept it as it is; it lacks these lines of
    revali's block, which init does not add to a file it keeps (add them yourself to have
    its tool load them, such as the checklist, without being told to):
%s"""


class InitError(Exception):
    """One line for the user: what failed and on which path."""


def _read_template(name: str) -> str:
    path = os.path.join(TEMPLATES_DIR, name)
    try:
        with open(path, "r", encoding="utf-8", newline="") as fh:
            return fh.read().replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError) as exc:
        raise InitError("cannot read the template %s (%s)" % (path, exc)) from exc


def snippet_block(text: str) -> str:
    """The part of a snippet template meant for the project's file: what follows its first
    HTML comment (the paste instruction)."""
    end = text.find("-->")
    if text.lstrip().startswith("<!--") and end >= 0:
        text = text[end + 3 :]
    return text.lstrip("\n")


def snippet_heading(block: str) -> str:
    """The block's `## ` heading (its first non-empty line when it has none): a file
    holding that line already has the block, in the user's own wording maybe. Taken from the
    template, so rewording the template's heading cannot leave init looking for the old one."""
    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
    for line in lines:
        if line.startswith("## "):
            return line
    return lines[0] if lines else ""


def _create(path: str, text: str) -> None:
    """Write a new file; "x" mode, so a file that appeared meanwhile is never replaced."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "x", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    except OSError as exc:
        raise InitError("cannot write %s (%s)" % (path, exc)) from exc


def _add_block(path: str, block: str, current: Optional[str] = None) -> Tuple[str, List[str]]:
    """Write the file holding `block`, or append the block to an existing file without its
    heading; returns the action and, for a file kept because it holds the line `current`,
    the other lines of the block it lacks. A file holding `current` is kept with or without
    the heading (it already reads AGENTS.md; appending would import it twice). "old" when
    the file has the heading but not `current` (an earlier init's block, or the user's own
    wording): kept, like any file with the heading."""
    if not os.path.exists(path):
        _create(path, block)
        return "wrote", []
    try:
        with open(path, "r", encoding="utf-8", newline="") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise InitError("cannot read %s (%s)" % (path, exc)) from exc
    heading = snippet_heading(block)
    # an editor may have saved the file with a BOM, which strip() keeps on the first line
    lines = [line.strip() for line in text.lstrip("\ufeff").splitlines()]
    if current and current in lines:
        wanted = [ln.strip() for ln in block.splitlines() if ln.strip()]
        missing = [ln for ln in wanted if ln not in (heading, current) and ln not in lines]
        return "kept", missing
    if heading and heading in lines:
        return ("old" if current else "kept"), []
    # the file's own line ending (CRLF in a Windows checkout with core.autocrlf), so the
    # appended block does not leave it with mixed endings
    prefix = ""
    if text:
        prefix = "\n" if text.endswith("\n") else "\n\n"
    data = prefix + block  # the block is LF (templates are read that way)
    if "\r\n" in text:
        data = data.replace("\n", "\r\n")
    try:
        with open(path, "a", encoding="utf-8", newline="") as fh:
            fh.write(data)
    except OSError as exc:
        raise InitError("cannot write %s (%s)" % (path, exc)) from exc
    return "appended", []


def check_authors(names: Optional[Sequence[str]]) -> Tuple[str, ...]:
    """The chosen author tools in AUTHOR_TOOLS order, DEFAULT_AUTHORS when none is given.
    Raises InitError naming the known tools for an unknown one."""
    chosen = set(names or DEFAULT_AUTHORS)
    unknown = sorted(chosen - set(AUTHOR_TOOLS))
    if unknown:
        raise InitError(
            "unknown author tool %s (known: %s)" % (", ".join(unknown), ", ".join(AUTHOR_TOOLS))
        )
    return tuple(name for name in AUTHOR_TOOLS if name in chosen)


def _stdin_is_terminal() -> bool:
    """Whether a person can answer: standard input is a terminal (not a pipe, a file, the
    null device, closed or missing, as when an agent or a script runs init)."""
    stdin = sys.stdin
    try:
        if stdin is None or not stdin.isatty():
            return False
    except (ValueError, OSError):  # a closed stream
        return False
    if os.name != "nt":
        return True
    # Windows: isatty() is true for any character device, the null device (NUL) included,
    # so ask the console itself; GetConsoleMode fails on a handle that is not a console
    try:
        fd = stdin.fileno()
    except (ValueError, OSError):  # no descriptor to ask the console about
        return True
    try:
        import ctypes
        import msvcrt

        mode = ctypes.c_uint32()
        handle = msvcrt.get_osfhandle(fd)
        return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))
    except (OSError, ValueError, AttributeError):
        return False


def ask_authors() -> Tuple[str, ...]:
    """Ask on standard output which author tools to set up and read the answer from
    standard input: names separated by spaces or commas, checked as `--author` is; an
    empty answer is DEFAULT_AUTHORS. Asks again after an unknown name. Raises InitError
    on end of input or Ctrl-C."""
    question = QUESTION % (", ".join(AUTHOR_TOOLS), ", ".join(DEFAULT_AUTHORS))
    while True:
        sys.stdout.write(question)
        sys.stdout.flush()
        try:
            line = sys.stdin.readline()
        except KeyboardInterrupt:
            line = None
        if not line:  # the question line is still open
            sys.stdout.write("\n")
            raise InitError(
                "no author tool chosen (%s); nothing written"
                % ("interrupted" if line is None else "end of input")
            )
        names = line.replace(",", " ").split()
        if not names:
            return check_authors(DEFAULT_AUTHORS)
        try:
            return check_authors(names)
        except InitError as exc:
            print(exc)


def _ignore(root: str) -> Tuple[str, str]:
    """(action, what it is about): `.gitignore` when that file was written, appended or
    already holds the rule, else the state directory, which git ignores by another rule
    (`.git/info/exclude`, a global excludes file)."""
    # [paths] state_dir comes from the user's config.toml and the project's revali.toml.
    # paths_for drops the [paths] of either file when it cannot parse it, so each file is
    # parsed here first: init stops on one that is not UTF-8 or not valid TOML, and names it
    # (an unknown key does not stop it: its [paths] still reach paths_for; preflight reports it)
    config_files = (os.path.join(user_home(), "config.toml"), os.path.join(root, PROJECT_FILE))
    for path in config_files:
        if not os.path.isfile(path):
            continue
        try:
            read_toml(path)
        except ConfigError as exc:  # in the words every other command uses
            raise InitError("; ".join(exc.problems)) from exc
        except OSError as exc:
            raise InitError("cannot read %s (%s)" % (path, exc)) from exc
    try:
        entry = paths_for(root).state_dir.rstrip("/") + "/"
    except ConfigError as exc:  # defaults.toml, which paths_for does not fall back from
        raise InitError("; ".join(exc.problems)) from exc
    except OSError as exc:  # a file changed after the check above
        raise InitError("cannot read %s or %s (%s)" % (config_files + (exc,))) from exc
    gitignore = os.path.join(root, ".gitignore")
    existed = os.path.isfile(gitignore)
    try:
        changed = gitops.ensure_gitignore(root, entry)
    except (OSError, UnicodeDecodeError) as exc:
        raise InitError("cannot update %s (%s)" % (gitignore, exc)) from exc
    if changed:
        return ("appended" if existed else "wrote"), ".gitignore"
    if existed:
        return "kept", ".gitignore"
    return "kept", "%s (already ignored by git)" % entry


def _blocks(authors: Sequence[str]) -> List[Tuple[str, str, Optional[str]]]:
    """(file, block, current line) for AGENTS.md and the entry file of each author tool
    that has one."""
    blocks = [(AGENTS_FILE, snippet_block(_read_template(AGENTS_TEMPLATE)), None)]
    for name in check_authors(authors):
        tool = AUTHOR_TOOLS[name]
        if tool.entry and tool.template:
            blocks.append((tool.entry, snippet_block(_read_template(tool.template)), tool.current))
    return blocks


class InitResult(NamedTuple):
    done: List[Tuple[str, str]]  # (action, path relative to the root), as reported
    old: List[Tuple[str, str, str]]  # (entry file, its `current` line, the block to put in)
    # (entry file, the block's other lines it lacks), for an entry file kept because it
    # holds its tool's `current` line
    partial: List[Tuple[str, List[str]]]


def init_project(
    root: str, report: Callable[[str, str], None], authors: Sequence[str] = DEFAULT_AUTHORS
) -> InitResult:
    """Set up the repository at `root` for the author tools `authors` (names in
    AUTHOR_TOOLS), calling `report(action, path relative to root)` as each file is done (so
    what was written before a failure is still reported). An entry file with the heading
    but without its `current` line is reported as "kept <file> (old block)" and listed in
    the result's `old`. Every template is read before anything is written, so a missing one
    writes nothing, and none is read after. Raises InitError."""
    texts = {name: _read_template(name) for _, name in COPIES}
    blocks = _blocks(authors)
    done: List[Tuple[str, str]] = []
    old: List[Tuple[str, str, str]] = []
    partial: List[Tuple[str, List[str]]] = []

    def record(action: str, rel: str) -> None:
        done.append((action, rel))
        report(action, rel)

    for rel, name in COPIES:
        path = os.path.join(root, *rel.split("/"))
        if os.path.exists(path):
            record("kept", rel)
            continue
        _create(path, texts[name])
        record("wrote", rel)
    for rel, block, current in blocks:
        action, missing = _add_block(os.path.join(root, rel), block, current)
        if action == "old":
            old.append((rel, current or "", block))
            record("kept", rel + OLD_MARK)
        else:
            if missing:
                partial.append((rel, missing))
            record(action, rel)
    record(*_ignore(root))
    return InitResult(done, old, partial)


def next_steps(result: InitResult, authors: Sequence[str]) -> str:
    """NEXT_STEPS, the author tools set up and how to add one, for each entry file kept
    with an old block the block that replaces it, and for each entry file kept because it
    reads AGENTS.md the lines of the block it lacks."""
    names = check_authors(authors)
    chosen = ", ".join(
        "%s (%s)" % (name, AUTHOR_TOOLS[name].entry or AGENTS_FILE) for name in names
    )
    text = NEXT_STEPS + "\n" + TOOLS_STEP % (chosen, ", ".join(AUTHOR_TOOLS))
    for rel, current, block in result.old:
        indented = "\n".join(("      " + line).rstrip() for line in block.splitlines())
        text += "\n" + OLD_BLOCK % (rel, current, indented)
    for rel, missing in result.partial:
        lines = "\n".join("      " + line for line in missing)
        text += "\n" + PARTIAL_BLOCK % (rel, lines)
    return text


def cmd_init(args) -> int:
    root = gitops.repo_root(os.getcwd())
    if not root:
        print("ERROR: not inside a git working tree; run `revali init` in the project's repository")
        return EXIT_ERROR
    print("repo: %s" % root)
    try:
        authors = getattr(args, "author", None)
        if not authors:
            authors = ask_authors() if _stdin_is_terminal() else DEFAULT_AUTHORS
        result = init_project(root, lambda action, rel: print("%s %s" % (action, rel)), authors)
        steps = next_steps(result, authors)
    except InitError as exc:
        print("ERROR: %s" % exc)
        return EXIT_ERROR
    print(steps)
    return EXIT_OK
