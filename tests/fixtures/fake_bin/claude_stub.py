"""Stand-in for `claude -p`, driven by the scenario JSON's "claude" list.

Each invocation consumes the next entry:
  {"exit": 0, "structured_output": {...}, "model": "claude-fable-5", "cost": 0.5,
   "write_files": {"tests/test_review_x.py": "..."}, "delete_files": ["tests/test_review_y.py"],
   "raw_stdout": "<override>", "read_delay": <seconds before it reads the prompt>,
   "is_error": false, "record_tree": true}
"record_tree" logs every file under the working directory (`tree`) as the session starts.
The prompt (last argv element) and argv are appended to REVALI_FAKE_LOG.
Use via REVALI_CLAUDE_CMD="<python> <this file>".
"""

import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fakelog  # noqa: E402


def scenario_path():
    return os.environ.get("REVALI_FAKE_SCENARIO", "")


def next_entry():
    path = scenario_path()
    data = {}
    if path and os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    entries = data.get("claude") or []
    idx_path = path + ".claude_idx"
    idx = 0
    if os.path.isfile(idx_path):
        with open(idx_path, "r", encoding="utf-8") as fh:
            idx = int(fh.read().strip() or 0)
    with open(idx_path, "w", encoding="utf-8") as fh:
        fh.write(str(idx + 1))
    if not entries:
        return {"exit": 0, "structured_output": {}, "model": "claude-fable-5", "cost": 0.1}
    return entries[min(idx, len(entries) - 1)]


def working_tree(root):
    """Every file under `root` but .git, ignored ones included, as sorted relative paths."""
    found = []
    for top, dirs, names in os.walk(root):
        if ".git" in dirs:
            dirs.remove(".git")
        for name in names:
            found.append(os.path.relpath(os.path.join(top, name), root).replace("\\", "/"))
    return sorted(found)


def main(argv):
    entry = next_entry()
    if entry.get("touch"):  # "the session has started": its start time, for ordering checks
        with open(entry["touch"], "w", encoding="utf-8") as fh:
            fh.write(json.dumps(time.time()))
    if entry.get("read_delay"):  # a claude that is slow to start reading its prompt
        time.sleep(float(entry["read_delay"]))
    prompt = sys.stdin.read() if not sys.stdin.isatty() else ""
    log = os.environ.get("REVALI_FAKE_LOG")
    if log:
        entry_log = {"exe": "claude", "argv": argv, "prompt": prompt, "cwd": os.getcwd()}
        if "FORCE_PROMPT_CACHING_5M" in os.environ:  # the prompt-cache TTL asked for (M3.49.2)
            entry_log["cache_5m"] = os.environ["FORCE_PROMPT_CACHING_5M"]
        if "ANTHROPIC_API_KEY" in os.environ:  # the API key the session ran on (M3.53): its
            # digest only, so the log itself never holds the value a test searches for
            key = os.environ["ANTHROPIC_API_KEY"].encode("utf-8")
            entry_log["api_key_sha256"] = hashlib.sha256(key).hexdigest()
        if entry.get("record_tree"):  # every file the session could open in its working tree
            entry_log["tree"] = working_tree(os.getcwd())
        fakelog.record(log, entry_log)
    for rel, content in (entry.get("write_files") or {}).items():
        path = os.path.join(os.getcwd(), rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
    for rel in entry.get("delete_files") or []:  # a reviewer dropping one of its own earlier files
        path = os.path.join(os.getcwd(), rel)
        if os.path.isfile(path):
            os.remove(path)
    if entry.get("sleep"):  # a long session; a stopped one never reaches done_marker
        time.sleep(float(entry["sleep"]))
    if entry.get("done_marker"):
        with open(entry["done_marker"], "w", encoding="utf-8") as fh:
            fh.write("answered\n")
    if "raw_stdout" in entry:
        sys.stdout.write(entry["raw_stdout"])
        return int(entry.get("exit", 0))
    model = entry.get("model", "claude-fable-5")
    cost = float(entry.get("cost", 0.1))
    out = {
        "type": "result",
        "subtype": "error" if entry.get("is_error") else "success",
        "is_error": bool(entry.get("is_error", False)),
        "num_turns": 3,
        "duration_ms": 1234,
        "total_cost_usd": cost,
        "structured_output": entry.get("structured_output", {}),
        "result": json.dumps(entry.get("structured_output", {})),
        "permission_denials": entry.get("permission_denials", []),
        "modelUsage": {
            "claude-haiku-4-5-20251001": {"costUSD": 0.001},
            model: {"costUSD": cost - 0.001},
        },
        "session_id": "fake-session",
    }
    sys.stdout.write(json.dumps(out))
    return int(entry.get("exit", 0))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
