"""revali's PreToolUse hook for agy sessions: decides every tool call.

agy starts it as `<python> agy_hook.py <policy.json>` for each tool call, with the call on
standard input (`{"toolCall": {"name": ..., "args": {...}}}`), and reads one JSON object
from standard output: `{"decision": "allow"}` or `{"decision": "deny", "reason": ...}`. A
denial lets the session go on with the reason, unlike agy's own permission refusals, which
end the turn (analysis M3.28.1). Every denial is appended to the policy's `denials` file,
which the engine reads after the session. Whatever goes wrong, the script still prints a
decision, and that decision is a denial.

Standard library only, and no revali import: agy starts it as a plain script.
"""

import json
import os
import shutil
import sys

# the tools that read or search the file system; `finish` ends the turn and reads nothing
FILE_TOOLS = ("read_file", "view_file", "list_dir", "grep_search", "find_by_name")
READ_TOOLS = FILE_TOOLS + ("finish",)
WRITE_TOOLS = ("write_file", "edit_file")
SHELL_TOOL = "run_command"
NUL = chr(0)
# what may not appear in an allowed command line: chaining, pipes, substitution and
# variables, redirects, a second line
SHELL_BANNED = (";", "|", "&", "$", "`", "<", ">", "\n", "\r", NUL)
# the only characters a command line may hold besides ASCII letters and digits. No quoting,
# escaping, globbing, grouping or expansion, so each word is the path or revision that is
# checked. On Windows agy runs a command in PowerShell (pwsh, else Windows PowerShell 5.1,
# never cmd.exe; measured in M3.28.4), where % and ^ are plain characters and the backslash
# is a separator, but @ splats a variable and , builds an array, so those two are refused
POSIX_CHARS = " -_./:=~+^@,%"
WINDOWS_CHARS = " -_./:=~+\\^%"
SHELL_CHARS = WINDOWS_CHARS if os.sep == "\\" else POSIX_CHARS
# options that make a read-only git command write a file (--output) or read files outside
# the repository (--no-index)
SHELL_BANNED_WORDS = ("--output", "--output-directory", "--no-index")
# PowerShell's stop-parsing token: after it, %NAME% is replaced by the environment variable,
# so a word checked as a path inside the repository reaches git as one outside it. Refused
# as the start of any word, on every platform (it means nothing to a POSIX shell)
STOP_PARSING = "--%"
# a program that is a batch file runs under cmd.exe, which expands %NAME% and reads ^ as its
# escape, so with one of these the two characters are refused, whatever the shell agy uses
BATCH_SUFFIXES = (".bat", ".cmd")
BATCH_CHARS = "%^"
# what tells Windows's program lookup (and so Python 3.12+'s shutil.which) to leave the
# current directory out, as PowerShell does for a bare command name
NO_CWD = "NoDefaultCurrentDirectoryInExePath"
# what in an argument's name says it names a location. agy sends `Path` (M3.28.1); every
# argument named like a location is checked, so a renamed or a second one is not missed
PATH_KEY_PARTS = ("path", "dir", "cwd")
# the policy's lists: each must be a list of strings, or missing
LIST_KEYS = ("may_read", "hidden", "may_write", "shell_allow")


def _path_args(args: dict) -> tuple:
    """The arguments whose name says they are a location: the non-empty strings, and the
    names of those holding a list or a table, which cannot be checked as one path."""
    found, unchecked = [], []
    for key, value in args.items():
        lower = str(key).lower()
        if not (any(part in lower for part in PATH_KEY_PARTS) or lower.endswith("file")):
            continue
        if isinstance(value, str) and value.strip():
            found.append(value)
        elif isinstance(value, (list, tuple, dict)):
            unchecked.append(str(key))
    return found, unchecked


def _norm(path: str) -> str:
    path = os.path.normcase(os.path.realpath(path))
    if sys.platform == "darwin":
        # macOS file systems ignore case by default, and normcase leaves the case there
        path = path.casefold()
    return path


def _inside(path: str, folder: str) -> bool:
    """Whether `path` lies in `folder`. Raises ValueError when that cannot be told: a path
    that cannot be resolved (a character the file system cannot take), or two drives one of
    which is a UNC or device path (`\\\\server\\share`, `\\\\?\\C:`), which can name the same
    file as a drive letter does. Two drive letters that differ are simply not inside."""
    path, folder = _norm(path), _norm(folder)
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:  # different drives on Windows
        if any(_drive(p)[:2] in ("\\\\", "//") for p in (path, folder)):
            raise
        return False


def _drive(path: str) -> str:
    return os.path.splitdrive(path)[0]


def _in_any(path: str, folders: list, unknown: bool) -> bool:
    """Whether `path` lies in one of `folders`; `unknown` when that cannot be told, so each
    caller fails closed: True for the hidden directories, False for the allowed ones."""
    try:
        return any(_inside(path, folder) for folder in folders)
    except ValueError:
        return unknown


def _holds_any(folder: str, inner: list) -> bool:
    """Whether one of `inner` lies in `folder`; True when that cannot be told (fail closed)."""
    try:
        return any(_inside(path, folder) for path in inner)
    except ValueError:
        return True


def _resolve(path: str, workspace: str) -> str:
    return path if os.path.isabs(path) else os.path.join(workspace, path)


def _shown(folder: str, workspace: str) -> str:
    try:
        return os.path.relpath(folder, workspace)
    except ValueError:  # another drive on Windows
        return folder


def _plain(c: str) -> bool:
    """An ASCII letter or digit."""
    return c.isascii() and c.isalnum()


def _char_name(c: str) -> str:
    """A character as a refusal names it: itself when it prints, else its code point (a tab
    or a no-break space written as itself would leave the reason blank)."""
    return c if c.isprintable() and not c.isspace() else "U+%04X" % ord(c)


def _command(line, policy: dict, workspace: str, hidden: list) -> str:
    """ "" to allow the command line, else the reason it is denied."""
    allowed = policy.get("shell_allow") or []
    if policy.get("read_only") or not allowed:
        return "revali policy: no command may run in this session; use the file tools"
    line = line if isinstance(line, str) else ""
    # checked before the line is stripped: a line that ends in a newline holds one
    if any(mark in line for mark in SHELL_BANNED):
        return (
            "revali policy: a command line may not chain, pipe, substitute, use variables "
            "or redirect; run one of %s with its arguments only" % ", ".join(allowed)
        )
    # the whole line, not stripped, and ASCII letters and digits only: agy's own rule on
    # Windows takes no more (agy.command_rule), and a refusal there ends the turn
    odd = sorted({c for c in line if not (_plain(c) or c in SHELL_CHARS)})
    if odd:
        return (
            "revali policy: a command line may not hold %s; it may hold ASCII letters, "
            "digits, spaces and %s only"
            % (" ".join(_char_name(c) for c in odd), SHELL_CHARS.strip())
        )
    line = line.strip()
    words = line.split()
    if any(w.startswith(STOP_PARSING) for w in words):
        return "revali policy: a command may not use %s" % STOP_PARSING
    held = sorted({c for c in line if c in BATCH_CHARS})
    if held and words and _batch_file(words[0]):
        return (
            "revali policy: %s is a batch file, which cmd.exe runs, so a command line may not "
            "hold %s" % (words[0], " ".join(held))
        )
    for bad in SHELL_BANNED_WORDS:
        if any(w == bad or w.startswith(bad + "=") for w in words):
            return "revali policy: a command may not use %s" % bad
    prefix = next((p for p in allowed if line == p or line.startswith(p + " ")), None)
    if prefix is None:
        return "revali policy: only %s may run; use the file tools instead" % ", ".join(allowed)
    for word in line[len(prefix) :].split():
        if word.startswith("-"):
            if "=" not in word:
                continue
            word = word.split("=", 1)[1]
        # a shell expands ~ at the start of a word, and bash also after = and : in a word
        # that looks like an assignment; HEAD~1 stays allowed
        if word.startswith("~") or "=~" in word or ":~" in word:
            return "revali policy: a command may not name the home directory (%s)" % word
        target = _resolve(word, workspace)
        if not _in_any(target, [workspace], False) or _in_any(target, hidden, True):
            return "revali policy: a command may name only paths inside the repository: %s" % word
    return ""


def _batch_file(program: str) -> bool:
    """Whether `program` resolves on PATH to a batch file (Windows), as PowerShell would find
    it: PATH and PATHEXT only, never the current directory (round 2 F4). Python 3.12+ skips
    the current directory with NO_CWD set; 3.11 searches it first whatever, so a program found
    there counts as a batch file, as does a lookup that fails: the check fails closed. A
    program not found at all is not one (PowerShell cannot run it either)."""
    saved = os.environ.get(NO_CWD)
    os.environ[NO_CWD] = "1"
    try:
        found = shutil.which(program)
    except (OSError, ValueError):
        return True
    finally:
        if saved is None:
            os.environ.pop(NO_CWD, None)
        else:
            os.environ[NO_CWD] = saved
    if not found:
        return False
    if os.path.dirname(found) in ("", os.curdir):
        return True
    return found.lower().endswith(BATCH_SUFFIXES)


def _same_dir(path: str, workspace: str) -> bool:
    try:
        return _norm(_resolve(path, workspace)) == _norm(workspace)
    except ValueError:
        return False


def decide(name: str, args: dict, policy: dict) -> str:
    """ "" to allow the call, else the reason it is denied."""
    args = args if isinstance(args, dict) else {}
    # a string here would be taken one character at a time, `.` among them this directory
    for key in LIST_KEYS:
        value = policy.get(key)
        if value is not None and not (
            isinstance(value, list) and all(isinstance(v, str) for v in value)
        ):
            return "revali policy: the policy's %s is not a list of strings" % key
    workspace = policy.get("workspace") or os.getcwd()
    hidden = policy.get("hidden") or []
    paths, unchecked = _path_args(args)
    if unchecked and (name == SHELL_TOOL or name in READ_TOOLS or name in WRITE_TOOLS):
        return "revali policy: %s must be a single path" % ", ".join(unchecked)
    if name == SHELL_TOOL:
        # the words of a command are checked from the workspace, so it runs there only
        for path in paths:
            if not _same_dir(path, workspace):
                return "revali policy: a command runs in the repository only, not in %s" % path
        return _command(args.get("CommandLine") or args.get("command"), policy, workspace, hidden)
    if name in READ_TOOLS or name in WRITE_TOOLS:
        if any(NUL in p for p in paths):
            return "revali policy: a path may not hold a NUL character"
        # a path the tool may expand to the home directory, which the check cannot follow
        tilde = next((p for p in paths if p.strip().startswith("~")), None)
        if tilde is not None:
            return "revali policy: a path may not start with ~ (%s)" % tilde
    if name in READ_TOOLS:
        # a policy without the key reads the workspace alone; a file tool without a path
        # runs in the workspace, so that is what it reads or searches
        readable = policy.get("may_read")
        readable = [workspace] if readable is None else readable
        whole = "a %s without a path covers the whole repository, which" % name
        roots = paths or ([None] if name in FILE_TOOLS else [])
        for path in roots:
            target = _resolve(path or workspace, workspace)
            shown = path or whole
            if _in_any(target, hidden, True):
                return "revali policy: %s is outside what this session may read" % shown
            if not _in_any(target, readable, False):
                if path is None:
                    return (
                        "revali policy: %s this session may not read; name a path inside what "
                        "it may read" % whole
                    )
                return "revali policy: %s is outside the repository; read files there only" % path
            # a search rooted above a hidden directory would walk into it
            if _holds_any(target, hidden):
                return (
                    "revali policy: %s holds a directory this session may not read; name a "
                    "directory below it" % shown
                )
        return ""
    if name in WRITE_TOOLS:
        if policy.get("read_only"):
            return "revali policy: this session may not write files"
        if not paths:
            return "revali policy: %s without a path" % name
        dirs = policy.get("may_write") or []
        for path in paths:
            target = _resolve(path, workspace)
            if not _in_any(target, dirs, False) or _in_any(target, hidden, True):
                return "revali policy: files may be written only under %s" % ", ".join(
                    _shown(d, workspace) for d in dirs
                )
        return ""
    return "revali policy: the tool %s is not available in this session" % name


def _read_policy(argv) -> dict:
    if len(argv) < 2:
        return {}
    try:
        with open(argv[1], encoding="utf-8") as fh:
            policy = json.load(fh)
    except (OSError, ValueError):
        return {}
    return policy if isinstance(policy, dict) else {}


def _read_call() -> tuple:
    """The tool's name and arguments from standard input, read as UTF-8 whatever the
    platform's code page."""
    try:
        call = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    except Exception:  # RecursionError on deep nesting included: no call read is a denial
        call = {}
    tool = call.get("toolCall") if isinstance(call, dict) else None
    tool = tool if isinstance(tool, dict) else {}
    args = tool.get("args")
    if args is None:
        args = tool.get("parameters")
    return str(tool.get("name") or ""), args


def _mark(path) -> None:
    """Leaves the policy's `seen` file, so the engine knows agy ran this hook: a session with
    tool calls and no mark ran them unchecked."""
    if not isinstance(path, str) or not path or os.path.exists(path):
        return
    try:
        with open(path, "a", encoding="utf-8", newline="\n"):
            pass
    except OSError as exc:
        sys.stderr.write("revali hook: the mark was not left: %s\n" % exc)


def main(argv) -> int:
    policy = _read_policy(argv)
    _mark(policy.get("seen"))
    name, args = _read_call()
    if not policy:  # no policy read: deny everything rather than guess
        reason = "revali policy: the session's policy could not be read"
    else:
        try:
            reason = decide(name, args, policy)
        except Exception as exc:  # an answer is owed whatever happens, and it is a denial
            reason = "revali policy: the call could not be checked (%s: %s)" % (
                type(exc).__name__,
                exc,
            )
    if reason:
        log = policy.get("denials")
        if log:
            try:
                with open(log, "a", encoding="utf-8", newline="\n") as fh:
                    fh.write(json.dumps({"tool": name, "reason": reason}) + "\n")
            except (OSError, TypeError, ValueError) as exc:
                # the call is still denied; the engine cannot see this denial, so say so
                sys.stderr.write("revali hook: the denial was not recorded: %s\n" % exc)
        out = {"decision": "deny", "reason": reason}
    else:
        out = {"decision": "allow"}
    sys.stdout.write(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
