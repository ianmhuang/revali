"""Stand-in for `agy`, driven by the scenario JSON's "agy" list (M3.28.3).

Every invocation is a session and consumes the next entry:
  {"structured_output": {...}, "model": "gemini-4-carbon-medium",
   "calls": [{"tool": "run_command", "args": {"CommandLine": "ls"}, "content": "..."}],
   "step_tokens": [1000, 2000],     # one finished agent step each, with its usage
   "total_tokens": 3000,            # the result's usage (default: the sum of step_tokens)
   "denied_actions": [{"action": "command"}],   # agy's own refusal: no answer
   "status": "SUCCESS", "error": "", "finished_reason": "", "stderr": "", "exit": 0,
   "sleep": 0, "raw_stdout": "<override>"}
Each call in "calls" is put to the hook named in $HOME/.gemini/config/hooks.json, as agy
does; an allowed write_file / edit_file writes "content" to its Path. The invocation
(argv, the prompt line, the environment it was given, the session home's files and the
hook's decisions) is appended to REVALI_FAKE_LOG.
Use via REVALI_AGY_CMD="<python> <this file>".
"""

import hashlib
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fakelog  # noqa: E402


def scenario():
    path = os.environ.get("REVALI_FAKE_SCENARIO", "")
    if path and os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    return {}


def next_entry(data):
    entries = data.get("agy") or []
    idx_path = os.environ.get("REVALI_FAKE_SCENARIO", "") + ".agy_idx"
    idx = 0
    if os.path.isfile(idx_path):
        with open(idx_path, "r", encoding="utf-8") as fh:
            idx = int(fh.read().strip() or 0)
    with open(idx_path, "w", encoding="utf-8") as fh:
        fh.write(str(idx + 1))
    if not entries:
        return {"structured_output": {}, "step_tokens": [100]}
    return entries[min(idx, len(entries) - 1)]


def emit(event):
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


def arg(argv, flag):
    return argv[argv.index(flag) + 1] if flag in argv else ""


def home_files(home):
    out = []
    for root, _dirs, files in os.walk(home):
        for name in files:
            out.append(os.path.relpath(os.path.join(root, name), home).replace("\\", "/"))
    return sorted(out)


def ask_hook(home, tool, args):
    """The hook's answer for one call, started from hooks.json as agy starts it."""
    path = os.path.join(home, ".gemini", "config", "hooks.json")
    with open(path, encoding="utf-8") as fh:
        hooks = json.load(fh)
    decision = {"decision": "allow"}
    for group in hooks.values():
        for entry in group.get("PreToolUse", []):
            for hook in entry.get("hooks", []):
                res = subprocess.run(
                    hook["command"],
                    shell=True,
                    input=json.dumps({"toolCall": {"name": tool, "args": args}}),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=hook.get("timeout", 10) * 3,
                )
                decision = json.loads(res.stdout or "{}") or {"decision": "deny"}
    return decision


def session(argv):
    data = scenario()
    entry = next_entry(data)
    line = sys.stdin.read()
    home = os.environ.get("HOME", "")
    record = {
        "exe": "agy",
        "argv": argv,
        "stdin": line,
        "cwd": os.getcwd(),
        "home": home,
        "userprofile": os.environ.get("USERPROFILE", ""),
        "no_update": os.environ.get("AGY_CLI_DISABLE_AUTO_UPDATE", ""),
        "home_files": home_files(home) if home and os.path.isdir(home) else [],
        "decisions": [],
    }
    settings = arg(argv, "--settings")
    if settings and os.path.isfile(settings):
        with open(settings, encoding="utf-8") as fh:
            record["settings"] = json.load(fh)
    policy = os.path.join(home, "policy.json")
    if home and os.path.isfile(policy):
        with open(policy, encoding="utf-8") as fh:
            record["policy"] = json.load(fh)
    token = os.path.join(home, ".gemini", "antigravity-cli", "antigravity-oauth-token")
    if os.path.isfile(token):
        with open(token, "rb") as fh:
            record["token_sha256"] = hashlib.sha256(fh.read()).hexdigest()
        record["token_mode"] = oct(os.stat(token).st_mode & 0o777)
    conv = "conv-%d" % time.time_ns()
    emit(
        {
            "event": "init",
            "conversation_id": conv,
            "init": {"model": entry.get("model", "gemini-4-carbon-medium"), "cwd": os.getcwd()},
        }
    )
    for call in entry.get("calls") or []:
        decision = ask_hook(home, call["tool"], call.get("args") or {})
        record["decisions"].append({"tool": call["tool"], **decision})
        if decision.get("decision") == "allow" and call["tool"] in ("write_file", "edit_file"):
            target = call["args"]["Path"]
            target = target if os.path.isabs(target) else os.path.join(os.getcwd(), target)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(call.get("content", ""))
    log = os.environ.get("REVALI_FAKE_LOG")
    if log:
        fakelog.record(log, record)
    if "raw_stdout" in entry:
        sys.stdout.write(entry["raw_stdout"])
        return int(entry.get("exit", 0))
    steps = entry.get("step_tokens") or []
    for n, tokens in enumerate(steps):
        emit(
            {
                "event": "step_update",
                "step_update": {
                    "conversation_id": conv,
                    "step_index": n,
                    "step_type": "agent_response",
                    "state": "DONE",
                    "usage": {"total_tokens": tokens},
                },
            }
        )
        if entry.get("sleep_each"):  # a session that runs on, for a budget stop to catch
            time.sleep(float(entry["sleep_each"]))
    if entry.get("sleep"):
        time.sleep(float(entry["sleep"]))
    result = {
        "conversation_id": conv,
        "status": entry.get("status", "SUCCESS"),
        "response": "",
        "duration_seconds": 1.5,
        "num_turns": 1,
        "usage": {"total_tokens": entry.get("total_tokens", sum(steps))},
    }
    if entry.get("denied_actions"):
        result["denied_actions"] = entry["denied_actions"]
    elif "structured_output" in entry:
        result["structured_output"] = entry["structured_output"]
        result["response"] = json.dumps(entry["structured_output"])
    for key in ("error", "finished_reason"):
        if entry.get(key):
            result[key] = entry[key]
    emit({"event": "result", "result": result})
    if entry.get("stderr"):
        sys.stderr.write(entry["stderr"])
    return int(entry.get("exit", 0))


if __name__ == "__main__":
    sys.exit(session(sys.argv[1:]))
