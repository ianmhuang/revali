"""revali's PreToolUse hook for agy sessions: decides every tool call.

agy starts it as `<python> agy_hook.py <policy.json>` for each tool call, with the call on
standard input (`{"toolCall": {"name": ..., "args": {...}}}`), and reads one JSON object
from standard output: `{"decision": "allow"}` or `{"decision": "deny", "reason": ...}`. A
denial lets the session go on with the reason, unlike agy's own permission refusals, which
end the turn (analysis M3.28.1). Every denial is appended to the policy's `denials` file,
which the engine reads after the session.

Standard library only, and no revali import: agy starts it as a plain script.
"""

import json
import os
import sys

READ_TOOLS = ("read_file", "view_file", "list_dir", "grep_search", "find_by_name", "finish")
WRITE_TOOLS = ("write_file", "edit_file")
SHELL_TOOL = "run_command"
# what may not appear in an allowed command line: chaining, pipes, substitution, redirects
SHELL_BANNED = (";", "|", "&", "$(", "`", "<", ">", "\n", "\r")
# options that make a read-only git command write a file
SHELL_BANNED_WORDS = ("--output", "--output-directory")


def _path_arg(args: dict) -> str:
    """The path a file tool names: agy calls it `Path`; other spellings are accepted so a
    renamed argument is still checked rather than missed."""
    for key in ("Path", "path", "AbsolutePath", "TargetFile", "FilePath", "file_path"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return value
    for key, value in args.items():
        if isinstance(value, str) and value.strip() and "path" in key.lower():
            return value
    return ""


def _norm(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _inside(path: str, folder: str) -> bool:
    path, folder = _norm(path), _norm(folder)
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:  # another drive on Windows
        return False


def _resolve(path: str, workspace: str) -> str:
    return path if os.path.isabs(path) else os.path.join(workspace, path)


def decide(name: str, args: dict, policy: dict) -> str:
    """ "" to allow the call, else the reason it is denied."""
    args = args if isinstance(args, dict) else {}
    workspace = policy.get("workspace") or os.getcwd()
    hidden = policy.get("hidden") or []
    if name in READ_TOOLS:
        path = _path_arg(args)
        if path and any(_inside(_resolve(path, workspace), h) for h in hidden):
            return "revali policy: %s is outside what this session may read" % path
        return ""
    if name == SHELL_TOOL:
        line = args.get("CommandLine") or args.get("command") or ""
        line = line.strip() if isinstance(line, str) else ""
        allowed = policy.get("shell_allow") or []
        if policy.get("read_only") or not allowed:
            return "revali policy: no command may run in this session; use the file tools"
        if any(mark in line for mark in SHELL_BANNED):
            return (
                "revali policy: a command line may not chain, pipe, substitute or redirect; "
                "run one of %s with its arguments only" % ", ".join(allowed)
            )
        words = line.split()
        if any(w == bad or w.startswith(bad + "=") for w in words for bad in SHELL_BANNED_WORDS):
            return "revali policy: a command may not write a file (--output)"
        if not any(line == p or line.startswith(p + " ") for p in allowed):
            return "revali policy: only %s may run; use the file tools instead" % ", ".join(allowed)
        return ""
    if name in WRITE_TOOLS:
        if policy.get("read_only"):
            return "revali policy: this session may not write files"
        path = _path_arg(args)
        if not path:
            return "revali policy: %s without a path" % name
        target = _resolve(path, workspace)
        dirs = policy.get("may_write") or []
        if not any(_inside(target, d) for d in dirs) or any(_inside(target, h) for h in hidden):
            return "revali policy: files may be written only under %s" % ", ".join(
                os.path.relpath(d, workspace) for d in dirs
            )
        return ""
    return "revali policy: the tool %s is not available in this session" % name


def main(argv) -> int:
    policy = {}
    if len(argv) > 1:
        try:
            with open(argv[1], encoding="utf-8") as fh:
                policy = json.load(fh)
        except (OSError, ValueError):
            policy = {}
    try:
        call = json.load(sys.stdin)
    except ValueError:
        call = {}
    tool = call.get("toolCall") if isinstance(call, dict) else None
    tool = tool if isinstance(tool, dict) else {}
    name = str(tool.get("name") or "")
    args = tool.get("args")
    if args is None:
        args = tool.get("parameters")
    if not policy:  # no policy read: deny everything rather than guess
        reason = "revali policy: the session's policy could not be read"
    else:
        reason = decide(name, args, policy)
    if reason:
        log = policy.get("denials")
        if log:
            try:
                with open(log, "a", encoding="utf-8", newline="\n") as fh:
                    fh.write(json.dumps({"tool": name, "reason": reason}) + "\n")
            except OSError:
                pass
        out = {"decision": "deny", "reason": reason}
    else:
        out = {"decision": "allow"}
    sys.stdout.write(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
