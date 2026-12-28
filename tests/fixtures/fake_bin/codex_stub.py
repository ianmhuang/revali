"""Stand-in for `codex`, driven by the scenario JSON (M3.79.2).

`codex exec` is a session and consumes the next entry of the scenario's "codex" list:
  {"answer": {...} or "text", "usage": {"input_tokens": 900, "output_tokens": 100},
   "events": [...],                # printed before the answer
   "failed": "message",            # the turn fails with it: no answer
   "write_files": {"tests/x.py": "..."}, "stderr": "", "exit": 0, "sleep": 0}
The other invocations are logged with exe "codex-query" and answer from the scenario itself:
"codex_login" (what `codex login status` prints), "codex_models" (slug -> efforts),
"codex_features" (the features that stay on whatever `-c` says),
"codex_leaks" (the limits the sandbox does not hold: "read", "write") and "codex_sandbox"
(an error: nothing starts in it). `codex sandbox` reads the permission profile it is given
and runs the command only when the profile allows it.
Each invocation (argv, the prompt, some of its environment) goes to REVALI_FAKE_LOG.
Use via REVALI_CODEX_CMD="<python> <this file>".
"""

import json
import os
import shutil
import subprocess
import sys
import time
import tomllib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fakelog  # noqa: E402

ALL = ["low", "medium", "high", "xhigh", "max"]
MODELS = {m: ALL for m in ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.3-astra")}
ENV = ("CODEX_HOME", "GIT_CONFIG_GLOBAL", "OPENAI_API_KEY", "CODEX_API_KEY")


def emit(event):
    print(json.dumps(event), flush=True)


def fail(text, code=1):
    sys.stderr.write(text + "\n")
    return code


def settings(argv):
    """Every `-c key=value`, the values parsed as Codex does."""
    pairs = [argv[i + 1].split("=", 1) for i, word in enumerate(argv) if word == "-c"]
    return {key: tomllib.loads("v = " + value)["v"] for key, value in pairs}


def sandbox(argv, data):
    if data.get("codex_sandbox"):
        return fail(data["codex_sandbox"])
    cut = argv.index("--")
    root, command = argv[argv.index("-C") + 1], argv[cut + 1 :]
    profile = settings(argv[:cut])["permissions.%s.filesystem" % argv[argv.index("-P") + 1]]
    inside = profile[":workspace_roots"]
    leaks = data.get("codex_leaks") or []
    if command[0] == "git":
        return subprocess.run(command, cwd=root).returncode
    if command[0] == "cat" or "type" in command:
        path = os.path.realpath(command[-1])
        if not path.startswith(os.path.realpath(root) + os.sep) and "read" not in leaks:
            return fail("Permission denied")
        with open(path, encoding="utf-8", errors="replace") as fh:
            sys.stdout.write(fh.read())
        return 0
    source, target = command[-2:]
    folder = os.path.dirname(target).replace("\\", "/") or "."
    if inside.get(folder) != "write" and "write" not in leaks:
        return fail("Read-only file system")
    shutil.copyfile(os.path.join(root, source), os.path.join(root, target))
    return 0


def session(argv, data):
    entries = data.get("codex") or [{}]
    counter = os.environ["REVALI_FAKE_SCENARIO"] + ".codex_idx"
    idx = os.path.getsize(counter) if os.path.isfile(counter) else 0
    with open(counter, "w", encoding="utf-8") as fh:
        fh.write("." * (idx + 1))
    entry = entries[min(idx, len(entries) - 1)]
    emit({"type": "thread.started", "thread_id": "t"})
    for event in entry.get("events") or []:
        emit(event)
    time.sleep(entry.get("sleep", 0))
    for name, text in (entry.get("write_files") or {}).items():
        with open(name, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    if "failed" in entry:
        emit({"type": "error", "message": "Reconnecting... 1/5"})
        emit({"type": "turn.failed", "error": {"message": entry["failed"]}})
    elif "answer" in entry:
        answer = entry["answer"]
        text = answer if isinstance(answer, str) else json.dumps(answer)
        emit({"type": "item.completed", "item": {"type": "agent_message", "text": "Looking."}})
        emit({"type": "item.completed", "item": {"type": "agent_message", "text": text}})
        usage = entry.get("usage") or {"input_tokens": 900, "output_tokens": 100}
        emit({"type": "turn.completed", "usage": usage})
    if entry.get("stderr"):
        fail(entry["stderr"])
    return entry.get("exit", 1 if "failed" in entry else 0)


def main():
    argv = sys.argv[1:]
    with open(os.environ["REVALI_FAKE_SCENARIO"], encoding="utf-8") as fh:
        data = json.load(fh)
    record = {"argv": argv, "env": {name: os.environ.get(name) for name in ENV}}
    if argv[0] == "exec":
        record["prompt"] = sys.stdin.buffer.read().decode("utf-8")
        with open(argv[argv.index("--output-schema") + 1], encoding="utf-8") as fh:
            record["schema"] = fh.read()
        fakelog.record(os.environ["REVALI_FAKE_LOG"], dict(record, exe="codex"))
        return session(argv, data)
    fakelog.record(os.environ["REVALI_FAKE_LOG"], dict(record, exe="codex-query"))
    if argv == ["--version"]:
        print("codex-cli 0.179.0")
    elif argv == ["login", "status"]:
        said = data.get("codex_login", "Logged in using ChatGPT")
        return fail(said, 0 if "ogged in using" in said or "API key" in said else 1)
    elif argv == ["debug", "models"]:
        rows = data.get("codex_models", MODELS).items()
        levels = {slug: [{"effort": e} for e in efforts] for slug, efforts in rows}
        print(
            json.dumps(
                {
                    "models": [
                        {"slug": s, "supported_reasoning_levels": v} for s, v in levels.items()
                    ]
                }
            )
        )
    elif argv[:2] == ["features", "list"]:
        if not os.path.isdir(os.environ["CODEX_HOME"]):
            return fail("Error: CODEX_HOME does not exist")
        for key, value in settings(argv).items():
            if key.startswith("features."):
                name = key.split(".", 1)[1]
                on = value or name in data.get("codex_features", [])
                print("%-40s stable             %s" % (name, str(on).lower()))
    elif argv[0] == "sandbox":
        return sandbox(argv, data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
