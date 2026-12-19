"""Stand-in for `agy`, driven by the scenario JSON's "agy" list (M3.28.3).

`agy models` prints the scenario's "agy_models" (default: the ids agy 1.6.0 listed, after
its "Fetching available models..." line) and `agy --version` prints "1.5.25" (tests pin it;
the two differ on purpose); both are
logged with exe "agy-query", so they are not sessions. Any other invocation is a session
and consumes the next entry:
  {"structured_output": {...}, "model": "gemini-4-neon-high",
   "calls": [{"tool": "run_command", "args": {"CommandLine": "ls"}, "content": "..."}],
   "step_tokens": [1000, 2000],     # one finished agent step each, with its usage
   "total_tokens": 3000,            # the result's usage (default: the sum of step_tokens)
   "denied_actions": [{"action": "command"}],   # agy's own refusal: no answer
   "status": "SUCCESS", "error": "", "finished_reason": "", "stderr": "", "exit": 0,
   "sleep": 0, "raw_stdout": "<override>", "no_hook": false,
   "models_exit": 0, "models_sleep": 0}  # (scenario level, beside "agy_models": `agy
                                         # models` fails or hangs)
Each call in "calls" is put to the hook named in $HOME/.gemini/config/hooks.json, as agy
does (with "no_hook", as an agy that looks for hooks.json elsewhere: allowed unasked), and
shows in the stream as a tool step, ACTIVE then DONE or ERROR; an allowed write_file /
edit_file writes "content" to its Path. The invocation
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

MODELS = [  # what `agy models` listed on 2026-12-19 (agy 1.6.0), one Claude model kept
    "gemini-4-neon-high",
    "gemini-4-neon-xhigh",
    "gemini-4-neon-medium",
    "gemini-4-neon-low",
    "gemini-4-carbon-medium",
    "gemini-4-carbon-high",
    "gemini-4-carbon-low",
    "gemini-helium-high",
    "gemini-helium-xhigh",
    "gemini-helium-medium",
    "gemini-helium-low",
    "gemini-4-hydrogen-high",
    "gemini-4-hydrogen-xhigh",
    "gemini-4-hydrogen-medium",
    "gemini-4-hydrogen-low",
    "gemini-pro-orchestrator-neon",
    "gemini-pro-orchestrator",
    "claude-opus-5-5-high",
]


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
            "init": {"model": entry.get("model", "gemini-4-neon-high"), "cwd": os.getcwd()},
        }
    )
    calls = entry.get("calls") or []
    for n, call in enumerate(calls):
        step = {"conversation_id": conv, "step_index": n, "step_type": "tool"}
        step["tool_name"] = call["tool"]
        emit({"event": "step_update", "step_update": dict(step, state="ACTIVE")})
        if entry.get("no_hook"):
            decision = {"decision": "allow"}
        else:
            decision = ask_hook(home, call["tool"], call.get("args") or {})
        record["decisions"].append({"tool": call["tool"], **decision})
        state = "DONE" if decision.get("decision") == "allow" else "ERROR"
        emit({"event": "step_update", "step_update": dict(step, state=state)})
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
                    "step_index": len(calls) + n,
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


def query(argv):
    """`agy models` and `agy --version`."""
    data = scenario()
    log = os.environ.get("REVALI_FAKE_LOG")
    if log:
        fakelog.record(log, {"exe": "agy-query", "argv": argv})
    if argv[:1] == ["--version"]:
        print("1.5.25")
        return 0
    if data.get("models_sleep"):  # a listing that hangs
        time.sleep(float(data["models_sleep"]))
    if data.get("models_exit"):
        print("error: not signed in", file=sys.stderr)
        return int(data["models_exit"])
    print("Fetching available models...")
    for model in data.get("agy_models", MODELS):
        print(model, model.replace("-", " ").title(), sep="\t")
    return 0


if __name__ == "__main__":
    args = sys.argv[1:]
    sys.exit(query(args) if args[:1] in (["models"], ["--version"]) else session(args))
