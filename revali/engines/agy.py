"""Engine for the Antigravity CLI (`agy`): print mode with stream-json in and out, a home
directory of its own per session, and revali's hook (agy_hook.py) deciding every tool call.

Measured with agy 1.5.25 (analysis M3.28.1 and M3.28.3): the prompt goes on standard input
(a Windows command line holds 32 767 characters, a reviewer prompt about 100 KB); the
answer is the `result` event's `structured_output`; agy reports tokens, never money; a
permission refusal ends the turn, a hook denial does not.
"""

import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from typing import List, Optional, Tuple

from revali import EXIT_ERROR
from revali.engines import agy_hook
from revali.engines.base import Engine, EngineRequest, EngineResult, SessionCancelled
from revali.preflight import Stop
from revali.procs import (
    ExeNotFound,
    ProcCancelled,
    ProcError,
    ProcTimeout,
    resolve,
    run,
    run_stream,
)
from revali.state import RunLog, write_text

EFFORTS = ("low", "medium", "high", "xhigh", "max")  # what `agy --effort` takes
TOKEN_PATH = (".gemini", "antigravity-cli", "antigravity-oauth-token")  # the login
# on Windows agy keeps its login in the Credential Manager under this generic target instead,
# and a session with its own HOME and USERPROFILE still logs in through it (M3.28.4)
CREDENTIAL_TARGET = "gemini:antigravity"
CRED_TYPE_GENERIC = 1
ON_WINDOWS = os.name == "nt"
INSTRUCTIONS_PATH = (".gemini", "GEMINI.md")  # the user's own instructions
HOOKS_PATH = (".gemini", "config", "hooks.json")
HOOK_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agy_hook.py")
HOME_PREFIX = "revali-agy-"
SETTINGS_FILE = "session.settings.json"
POLICY_FILE = "policy.json"
SCHEMA_FILE = "schema.json"
DENIALS_FILE = "denials.jsonl"
SEEN_FILE = "hook-seen"  # the hook's mark that it ran in this session
NO_UPDATE_ENV = "AGY_CLI_DISABLE_AUTO_UPDATE"
ERROR_MARK = "AGY_ERROR:"  # agy's error line on standard error
TIMEOUT_REASON = "print_timeout"
# denied whatever the role: the web and MCP servers (web search itself is the hook's)
DENY_ALWAYS = ("read_url(*)", "execute_url(*)", "mcp(*)")
DENY_READ_ONLY = ("write_file(*)", "command(*)")
TOOL_STEPS = ("tool", "subagent")  # the step types of a tool call in agy's stream
# fixed margins, not tunables: the hook's own time limit, revali's kill after agy's
# --print-timeout, and preflight's `agy models` and `agy --version`
HOOK_TIMEOUT_S = 10
KILL_MARGIN_S = 60
QUERY_TIMEOUT_S = 60
RESUMED = "\n--- resumed turn ---\n"
REDACTED = "<agy login token>"
SECRET_MIN_LEN = 16  # a run of token characters this long in the token file is a secret


def user_home() -> str:
    """The user's own home directory, where agy keeps its login."""
    return os.path.expanduser("~")


def has_credential(target: str) -> bool:
    """Whether the Windows Credential Manager holds a generic credential named `target`.
    Only its existence is asked: the record Windows hands back is freed unread. False off
    Windows and whenever the question cannot be asked."""
    if os.name != "nt":
        return False
    try:
        import ctypes

        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        advapi32.CredReadW.argtypes = [
            ctypes.c_wchar_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        advapi32.CredReadW.restype = ctypes.c_int
        advapi32.CredFree.argtypes = [ctypes.c_void_p]
        advapi32.CredFree.restype = None
        record = ctypes.c_void_p()
        if not advapi32.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(record)):
            return False
        advapi32.CredFree(record)
        return True
    except (OSError, AttributeError, ValueError):
        return False


def windows_login() -> bool:
    """Whether agy's login is in the Windows Credential Manager."""
    return has_credential(CREDENTIAL_TARGET)


def login_source() -> str:
    """Where agy's login is: "credential" (the Windows Credential Manager, asked on Windows
    only, nothing to copy), "file" (the token file, copied into each session home), or ""."""
    if ON_WINDOWS and windows_login():
        return "credential"
    if os.path.isfile(os.path.join(user_home(), *TOKEN_PATH)):
        return "file"
    return ""


def _also_no_credential() -> str:
    """What a missing login adds on Windows: the Credential Manager entry is missing too."""
    if not ON_WINDOWS:
        return ""
    return " and the Windows Credential Manager holds no %s" % CREDENTIAL_TARGET


def not_logged_in(detail: str) -> str:
    """Preflight's message for a missing login; on Windows it names the Credential Manager
    too."""
    return "agy is not logged in (%s%s); run `agy` once and log in" % (
        detail,
        _also_no_credential(),
    )


def tool_policy(request: EngineRequest) -> str:
    """What is put above the prompt: agy's models reach for the shell first, and the hook
    denies most of it (M3.28.1 finding 5). The characters a command may hold are the hook's
    own, so the two cannot drift."""
    if request.read_only or not request.shell_allow:
        shell = "No shell command may run in this session."
    else:
        refused = [c for c in "~^@,%" if c not in agy_hook.SHELL_CHARS]
        shell = (
            "The only shell commands you may run are %s, each without pipes or chaining, "
            "with plain arguments: ASCII letters, digits, spaces and %s only (`HEAD~1` works%s), "
            "and only paths inside the repository."
            % (
                ", ".join("`%s`" % p for p in request.shell_allow),
                " ".join("`%s`" % c for c in agy_hook.SHELL_CHARS.strip()),
                "; %s are refused" % ", ".join("`%s`" % c for c in refused) if refused else "",
            )
        )
    if request.read_only or not request.may_write:
        write = "No file may be written in this session."
    else:
        write = "Write files with write_file or edit_file, only under %s." % ", ".join(
            "`%s`" % d for d in request.may_write
        )
    return (
        "Tool policy for this session: %s Read, list and search files inside the repository "
        "with your file tools (%s). %s Any other tool is refused.\n\n"
        % (shell, ", ".join(agy_hook.FILE_TOOLS), write)
    )


def command_rule(prefix: str) -> str:
    """agy's own rule for one allowed command prefix. On POSIX shells agy matches
    `command(<prefix>)` word by word as a prefix. On Windows shells it matches that against
    the whole line, so `command(git log)` lets only a bare `git log` through; a `regex:`
    rule is matched across the whole line instead (agy docs, v1.5.8+; analysis M3.28.4b).
    The Windows pattern takes the prefix's words, then words of ASCII letters, digits and
    the hook's Windows characters, separated by spaces: what the hook allows, and nothing
    that chains, pipes, quotes or substitutes."""
    if not ON_WINDOWS:
        return "command(%s)" % prefix
    words = " +".join(re.escape(w) for w in prefix.split())
    chars = [c for c in agy_hook.WINDOWS_CHARS if c != " "]
    # inside a class only \ ^ ] are special, and - unless it comes last
    body = "".join("\\" + c if c in "\\^]" else c for c in chars if c != "-")
    tail = "-" if "-" in chars else ""
    return "command(regex: *%s( +[A-Za-z0-9%s%s]+)* *)" % (words, body, tail)


def session_settings(request: EngineRequest, writable: List[str]) -> dict:
    """What agy itself enforces; the hook is the first gate, this the backstop."""
    allow: List[str] = []
    deny = list(DENY_ALWAYS)
    if request.read_only:
        deny += DENY_READ_ONLY
    else:
        allow += [command_rule(p) for p in request.shell_allow]
        allow += ["write_file(%s)" % d for d in writable]
    return {
        "agentMode": "",
        "toolPermission": "request-review",
        "permissions": {"allow": allow, "deny": deny},
    }


def hook_command(policy_path: str) -> str:
    """The command line `hooks.json` gives agy for each tool call."""
    argv = [sys.executable, HOOK_SCRIPT, policy_path]
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def _write_private(path: str, data: bytes) -> None:
    """A file only its owner may read (the login token)."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def _write_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, indent=1)


def fill_home(home: str, request: EngineRequest) -> None:
    """The session's home directory: the login token (unless the login is in the Windows
    Credential Manager), the hook, the settings, the policy and the schema, and
    the user's GEMINI.md only with `user_context`. Made and removed by the caller, so a
    home left behind is reported on every way out."""
    if login_source() != "credential":
        token = os.path.join(user_home(), *TOKEN_PATH)
        try:
            with open(token, "rb") as fh:
                secret = fh.read()
        except OSError as exc:
            raise Stop(
                EXIT_ERROR,
                "agy is not logged in: %s cannot be read (%s)%s; run `agy` once and log in"
                % (token, exc.strerror or exc, _also_no_credential()),
            ) from exc
        _write_private(os.path.join(home, *TOKEN_PATH), secret)
    if request.user_context:
        own = os.path.join(user_home(), *INSTRUCTIONS_PATH)
        if os.path.isfile(own):
            os.makedirs(os.path.dirname(os.path.join(home, *INSTRUCTIONS_PATH)), exist_ok=True)
            shutil.copyfile(own, os.path.join(home, *INSTRUCTIONS_PATH))
    workspace = os.path.abspath(request.cwd)
    writable = (
        []
        if request.read_only
        else [os.path.abspath(os.path.join(workspace, d)) for d in request.may_write]
    )
    policy_path = os.path.join(home, POLICY_FILE)
    _write_json(
        policy_path,
        {
            "workspace": workspace,
            "shell_allow": [] if request.read_only else list(request.shell_allow),
            "may_write": writable,
            "may_read": [workspace],
            "read_only": request.read_only,
            "hidden": [home],
            "denials": os.path.join(home, DENIALS_FILE),
            "seen": os.path.join(home, SEEN_FILE),
        },
    )
    _write_json(os.path.join(home, SETTINGS_FILE), session_settings(request, writable))
    _write_json(
        os.path.join(home, *HOOKS_PATH),
        {
            "revali-policy": {
                "PreToolUse": [
                    {
                        "matcher": ".*",
                        "hooks": [
                            {
                                "type": "command",
                                "command": hook_command(policy_path),
                                "timeout": HOOK_TIMEOUT_S,
                            }
                        ],
                    }
                ]
            }
        },
    )
    with open(os.path.join(home, SCHEMA_FILE), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(request.schema_text)


def remove_home(home: str) -> bool:
    """Removes the session home, the login token copy first and on its own; False when
    anything is left, for the caller to report."""
    try:
        os.remove(os.path.join(home, *TOKEN_PATH))
    except OSError:
        pass  # not there yet, or held open: the tree removal tries again

    def retry(func, path, _exc):
        try:
            os.chmod(path, 0o700)
            func(path)
        except OSError:
            pass  # what is left is reported below

    if sys.version_info >= (3, 12):
        shutil.rmtree(home, onexc=retry)
    else:  # pragma: no cover - Python 3.11
        shutil.rmtree(home, onerror=lambda f, p, e: retry(f, p, e))
    return not os.path.exists(home)


def _secrets(home: str) -> List[str]:
    """The login token as agy might echo it: the file's text and each long run of token
    characters in it (an access or refresh token in its JSON), longest first."""
    try:
        with open(os.path.join(home, *TOKEN_PATH), "rb") as fh:
            text = fh.read().decode("utf-8", "replace").strip()
    except OSError:
        return []
    found = set(re.findall(r"[\w.~+/=-]{%d,}" % SECRET_MIN_LEN, text))
    return sorted(found | ({text} if text else set()), key=len, reverse=True)


def _redact(text: str, secrets: List[str]) -> str:
    for secret in secrets:
        text = text.replace(secret, REDACTED)
    return text


class _Turn:
    """What one `agy` invocation's stream said, read as it comes."""

    def __init__(self, budget: int, spent_before: int):
        self.budget, self.before = budget, spent_before
        self.tokens = 0  # this turn's, from the steps
        self.model = ""
        self.conversation = ""
        self.result: Optional[dict] = None
        # the tool calls the stream showed: their step indexes, and for a step without one,
        # how many started (ACTIVE) and how many ended (any other state)
        self.tools: set = set()
        self.unindexed = {"started": 0, "ended": 0}

    def line(self, text: str) -> bool:
        """One line of standard output; True when the token budget is passed."""
        try:
            event = json.loads(text)
        except ValueError:
            return False
        if not isinstance(event, dict):
            return False
        kind = event.get("event")
        if kind == "init":
            init = event.get("init") or {}
            self.model = str(init.get("model") or "") if isinstance(init, dict) else ""
            self.conversation = str(event.get("conversation_id") or "")
        elif kind == "result" and isinstance(event.get("result"), dict):
            self.result = event["result"]
            self.conversation = str(self.result.get("conversation_id") or self.conversation)
        elif kind == "step_update":
            step = event.get("step_update") or {}
            if not isinstance(step, dict):
                return False
            if step.get("step_type") in TOOL_STEPS:  # each call shows ACTIVE, then DONE
                if step.get("step_index") is not None:
                    self.tools.add(str(step["step_index"]))
                else:
                    self.unindexed["started" if step.get("state") == "ACTIVE" else "ended"] += 1
            usage = step.get("usage")
            if isinstance(usage, dict) and step.get("state") == "DONE":
                self.tokens += _int(usage.get("total_tokens"))
                if self.budget and self.before + self.tokens > self.budget:
                    return True
        return False

    def calls(self) -> int:
        """The tool calls this turn made, each once though its step shows twice."""
        return len(self.tools) + max(self.unindexed["started"], self.unindexed["ended"])

    def spent(self) -> int:
        """The result's count when it gave one, else what the steps added up to."""
        usage = (self.result or {}).get("usage")
        if isinstance(usage, dict) and "total_tokens" in usage:
            return _int(usage.get("total_tokens"))
        return self.tokens


def _seconds(result: Optional[dict]) -> float:
    try:
        return float((result or {}).get("duration_seconds") or 0)
    except (TypeError, ValueError):
        return 0.0


def _int(value) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def error_line(stderr: str) -> Tuple[str, dict]:
    """agy's `AGY_ERROR: {...}` line on standard error, as text and parsed ("", {} if none)."""
    for line in reversed(stderr.splitlines()):
        line = line.strip()
        if line.startswith(ERROR_MARK):
            body = line[len(ERROR_MARK) :].strip()
            try:
                data = json.loads(body)
            except ValueError:
                data = {}
            return line, data if isinstance(data, dict) else {}
    return "", {}


# executable -> what `agy models` gave, (ids, why it failed), emptied by every preflight
_models_cache: dict = {}


def listed_models(name: str) -> Tuple[List[str], str]:
    """The model ids `agy models` lists, asked once per preflight, a failure included;
    ([], why) when it fails."""
    try:
        exe = resolve(name)
    except ExeNotFound as exc:
        return [], str(exc)
    key = tuple(exe)
    if key not in _models_cache:
        _models_cache[key] = _ask_models(exe)
    ids, why = _models_cache[key]
    return list(ids), why


def _ask_models(exe: List[str]) -> Tuple[List[str], str]:
    """An id is the first word of a line that starts with no space and holds a `-`, which
    skips the `Fetching available models...` line agy 1.5.25 prints first."""
    try:
        res = run(exe + ["models"], timeout=QUERY_TIMEOUT_S)
    except (ProcError, OSError) as exc:
        return [], str(exc)
    if not res.ok:
        text = (res.stderr.strip() or res.stdout.strip()).splitlines()
        return [], "exit %d: %s" % (res.returncode, text[0][:200] if text else "no output")
    ids = []
    for line in res.stdout.splitlines():
        words = line.split()
        if words and not line[:1].isspace() and "-" in words[0]:
            ids.append(words[0])
    return (ids, "") if ids else ([], "it listed no model")


class AgyEngine(Engine):
    name = "agy"
    supports_schema = True
    token_budget = True
    priced = False
    efforts = EFFORTS
    co_author = ""  # Google publishes no address for it; the Revali-Engine trailer says agy

    def preflight_problems(self, user_context: bool) -> Tuple[List[str], List[str]]:
        _models_cache.clear()  # asked again by every preflight, once for all its roles
        try:
            exe = resolve(self.name)
        except ExeNotFound as exc:
            return ["the agy engine needs the Antigravity CLI: %s" % exc], []
        problems: List[str] = []
        if not login_source():
            token = os.path.join(user_home(), *TOKEN_PATH)
            problems.append(not_logged_in("%s not found" % token))
        try:
            res = run(exe + ["--version"], timeout=QUERY_TIMEOUT_S)
            lines = (res.stdout.strip() or res.stderr.strip()).splitlines()
            if not res.ok:
                notes = ["agy version unknown: `agy --version` exited %d" % res.returncode]
            else:
                notes = ["agy %s" % lines[0] if lines else "agy version unknown: no output"]
        except (ProcError, OSError) as exc:
            notes = ["agy version unknown: %s" % exc]
        return problems, notes

    def session_problems(
        self, role: str, model: str, effort: str, fallback: str, cache_ttl: str
    ) -> Tuple[List[str], List[str]]:
        problems: List[str] = []
        notes: List[str] = []
        level = next((e for e in EFFORTS if model.endswith("-" + e)), "")
        if level:
            problems.append(
                "the %s's model %s carries its effort in the id; write %s and set that role's "
                'effort = "%s" (revali passes the effort as --effort)'
                % (role, model, model[: -len(level) - 1], level)
            )
        else:
            listed, why = listed_models(self.name)
            wanted = "%s-%s" % (model, effort) if effort else model
            if why:
                problems.append("cannot list agy's models (%s); is agy logged in?" % why)
            elif wanted not in listed and model in listed:  # a model without effort levels
                problems.append(
                    "the %s would run on %s at effort %s, but agy lists %s without effort "
                    'levels; set that role\'s effort = "" to run it without --effort'
                    % (role, model, effort, model)
                )
            elif wanted not in listed:
                takes = sorted(
                    m[len(model) + 1 :]
                    for m in listed
                    if m.startswith(model + "-") and m[len(model) + 1 :] in EFFORTS
                )
                problems.append(
                    "the %s would run on %s at effort %s, which agy does not offer (%s); set "
                    "effort or model for that role"
                    % (
                        role,
                        model,
                        effort or "(none)",
                        (
                            "it takes %s" % ", ".join(takes)
                            if takes
                            else "`agy models` does not list %s" % model
                        ),
                    )
                )
        if cache_ttl == "5m":
            notes.append('[review] cache_ttl = "5m" has no effect on agy sessions')
        if fallback:
            notes.append(
                "agy has no fallback model: the %s runs once on %s, not on %s"
                % (role, model, fallback)
            )
        return problems, notes

    def run(self, request: EngineRequest, log: Optional[RunLog] = None) -> EngineResult:
        try:
            exe = resolve(self.name)
        except ExeNotFound as exc:
            raise Stop(EXIT_ERROR, str(exc)) from exc
        home = tempfile.mkdtemp(prefix=HOME_PREFIX)  # owner-only on POSIX
        try:
            fill_home(home, request)
            return self._session(exe, home, request, log)
        finally:
            if not remove_home(home):
                left = "%s session home %s could not be removed; delete it by hand" % (
                    request.role,
                    home,
                )
                if log:
                    log.stage(request.role, left)
                else:
                    sys.stderr.write("revali: %s\n" % left)

    def _session(
        self, exe: List[str], home: str, request: EngineRequest, log: Optional[RunLog]
    ) -> EngineResult:
        role = request.role
        prompt = tool_policy(request) + request.prompt
        raws: List[str] = []
        # the timeout is the session's: a resumed turn gets what is left of it
        deadline = time.monotonic() + request.timeout_s
        secrets = _secrets(home)
        first = self._turn(exe, home, request, prompt, "", 0, raws, log, deadline, secrets)
        turns = [first]
        refused = _refused(first)
        if refused:
            if deadline - time.monotonic() < 1:
                raise Stop(EXIT_ERROR, _timed_out(request), tokens=first.spent())
            if log:
                log.stage(role, "agy refused %s and ended the turn; resuming it once" % refused)
            again = (
                "The %s you tried was refused by the session's policy and stays refused. Use "
                "only the tools the policy allows and give your final answer in the required "
                "format." % refused
            )
            second = self._turn(
                exe,
                home,
                request,
                again,
                first.conversation,
                first.spent(),
                raws,
                log,
                deadline,
                secrets,
            )
            turns.append(second)
            refused = _refused(second)
        tokens = sum(t.spent() for t in turns)
        last = turns[-1]
        if refused:
            raise Stop(
                EXIT_ERROR,
                "%s session ended twice on a permission refusal (%s) without an answer; raw "
                "output saved to %s" % (role, refused, request.raw_path),
                tokens=tokens,
            )
        result = last.result or {}
        data = result.get("structured_output")
        denials = []
        for turn in turns:
            denials += list((turn.result or {}).get("denied_actions") or [])
        denials += _hook_denials(home)
        return EngineResult(
            data=data if isinstance(data, dict) else {},
            payload=result,
            raw="".join(raws),
            model_requested=request.model,
            model_actual=next((t.model for t in reversed(turns) if t.model), "") or request.model,
            fallback=False,
            cost=0.0,
            denials=denials,
            duration_ms=int(1000 * sum(_seconds(t.result) for t in turns)),
            tokens=tokens,
        )

    def _turn(
        self,
        exe: List[str],
        home: str,
        request: EngineRequest,
        text: str,
        conversation: str,
        spent_before: int,
        raws: List[str],
        log: Optional[RunLog],
        deadline: float,
        secrets: List[str],
    ) -> _Turn:
        """One invocation of agy, until `deadline`; raises Stop for every way it fails to
        finish its turn. What agy printed is saved and quoted with the login token taken out."""
        role = request.role
        seconds = max(1, math.ceil(deadline - time.monotonic()))
        cmd = exe + [
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--json-schema",
            os.path.join(home, SCHEMA_FILE),
            "--settings",
            os.path.join(home, SETTINGS_FILE),
            "--model",
            request.model,
        ]
        if request.effort:
            cmd += ["--effort", request.effort]
        cmd += ["--print-timeout", "%ds" % seconds]
        if conversation:
            cmd += ["--conversation", conversation]
        line = json.dumps({"event": "user", "message": {"role": "user", "content": text}})
        turn = _Turn(request.budget_tokens, spent_before)
        seen = os.path.join(home, SEEN_FILE)
        try:  # each turn must show the hook ran in it, a resumed one too
            os.remove(seen)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise Stop(
                EXIT_ERROR,
                "%s session cannot clear the hook's mark %s: %s" % (role, seen, exc),
                tokens=spent_before,
            ) from exc
        env = {"HOME": home, "USERPROFILE": home, NO_UPDATE_ENV: "true"}
        timed_out = _timed_out(request)
        try:
            res = run_stream(
                cmd,
                turn.line,
                cwd=request.cwd,
                timeout=seconds + KILL_MARGIN_S,
                env=env,
                input_text=line + "\n",
                log=log.detail if log else None,
                cancel=request.cancel,
            )
        except ProcCancelled as exc:
            self._save(request, raws, exc.stdout, exc.stderr, secrets)
            stop = SessionCancelled(role)
            stop.tokens = spent_before + turn.spent()
            raise stop from exc
        except ProcTimeout as exc:
            self._save(request, raws, exc.stdout, exc.stderr, secrets)
            raise Stop(EXIT_ERROR, timed_out, tokens=spent_before + turn.spent()) from exc
        except ExeNotFound as exc:  # resolved, but it would not start
            raise Stop(
                EXIT_ERROR, "%s session could not start agy: %s" % (role, exc), tokens=spent_before
            ) from exc
        stderr = _redact(res.stderr or "", secrets)
        self._save(request, raws, res.stdout, stderr, secrets)
        spent = spent_before + turn.spent()
        if res.stopped:
            raise Stop(
                EXIT_ERROR,
                "%s ran out of its token budget (%s tokens) after spending %s; raise "
                "budget_tokens for this project or split the change; raw output saved to %s"
                % (
                    role,
                    "{:,}".format(request.budget_tokens),
                    "{:,}".format(spent),
                    request.raw_path,
                ),
                tokens=spent,
            )
        err_text, err = error_line(stderr)
        result = turn.result or {}
        if TIMEOUT_REASON in (err.get("reason"), result.get("finished_reason")):
            raise Stop(EXIT_ERROR, timed_out, tokens=spent)
        # an AGY_ERROR line stops the session even beside a successful result
        failed = res.returncode != 0 or turn.result is None or result.get("status") != "SUCCESS"
        if failed or err_text:
            detail = (
                err_text
                or _redact(str(result.get("error") or ""), secrets)
                or stderr.strip()[-300:]
                or "no result from agy"
            )
            raise Stop(
                EXIT_ERROR,
                "%s session failed (exit %d): %s; raw output saved to %s"
                % (role, res.returncode, " ".join(detail.split())[:300], request.raw_path),
                tokens=spent,
            )
        if turn.calls() and not os.path.exists(seen):
            # agy looked for its hooks elsewhere, or the hook could not read its policy (no
            # mark path; it then denied every call): either way the answer is not trusted
            raise Stop(
                EXIT_ERROR,
                "%s session ran %d tool call(s) without revali's hook, so its limits on "
                "reading, writing and commands did not apply; the answer is not used (has agy "
                "moved hooks.json, or could the hook not read its policy or leave its "
                "mark?); raw output saved to %s" % (role, turn.calls(), request.raw_path),
                tokens=spent,
            )
        return turn

    @staticmethod
    def _save(
        request: EngineRequest, raws: List[str], stdout: str, stderr: str, secrets: List[str]
    ) -> None:
        """The raw output so far, every turn of the session in one file, without the token."""
        text = (stdout or "") + ("\n--- stderr ---\n" + stderr if (stderr or "").strip() else "")
        raws.append((RESUMED if raws else "") + _redact(text, secrets))
        write_text(request.raw_path, "".join(raws))


def _timed_out(request: EngineRequest) -> str:
    return "%s session timed out after %d minutes" % (request.role, request.timeout_s // 60)


def _refused(turn: _Turn) -> str:
    """The actions agy refused when the turn ended on them without an answer, else ""."""
    result = turn.result or {}
    denied = result.get("denied_actions") or []
    if not denied or result.get("structured_output") is not None:
        return ""
    names = []
    for row in denied:
        name = row.get("action") if isinstance(row, dict) else row
        if name and str(name) not in names:
            names.append(str(name))
    return ", ".join(names) or "an action"


def _hook_denials(home: str) -> list:
    """What the hook denied during the session, one row per call."""
    path = os.path.join(home, DENIALS_FILE)
    rows = []
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    rows.append(dict(row, source="hook"))
    except OSError:
        pass
    return rows
