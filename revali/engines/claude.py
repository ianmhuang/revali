"""Engine for Claude Code: `claude -p` with a JSON schema and a tool allowlist."""

import json
import os
import threading
from typing import List, Optional, Tuple

from revali import EXIT_ERROR
from revali.config import LOCAL_LABEL
from revali.engines.base import (
    Engine,
    EngineRequest,
    EngineResult,
    ModelBusy,
    ModelUnavailable,
    SessionCancelled,
    UsageLimit,
    note_api_key_session,
)
from revali.preflight import Stop
from revali.procs import ExeNotFound, ProcCancelled, ProcTimeout, resolve, run
from revali.state import RunLog, write_text

READ_ONLY_TOOLS = "Read,Grep,Glob"
EFFORTS = ("low", "medium", "high", "xhigh", "max")  # what `claude --effort` takes
BUDGET_SUBTYPE = "error_max_budget_usd"
USAGE_LIMIT = "usage_limit_reached"  # the result's `api_error` when the model's limit is reached
OVERLOADED_STATUS = "529"  # the API's "overloaded" status in `api_error_status`, number or text
PROJECT_SOURCES = "project,local"  # `--setting-sources` without `user`: no ~/.claude settings
# or instructions
CACHE_5M_ENV = "FORCE_PROMPT_CACHING_5M"  # "1" forces the 5-minute prompt cache TTL over every
# other TTL setting (Claude Code env-vars and prompt-caching pages)
# What a session started without the user's settings would lose (Claude Code settings,
# environment variable and authentication pages, read 2026-12-06): keys that choose how it
# logs in or which provider and endpoint it talks to, and `env` entries of the same kind.
LOGIN_KEYS = (
    "apiKeyHelper",
    "awsAuthRefresh",
    "awsCredentialExport",
    "gcpAuthRefresh",
    "forceLoginGatewayUrl",
    "modelOverrides",
)
LOGIN_ENV_PREFIXES = ("ANTHROPIC_", "CLAUDE_CODE_USE_", "CLAUDE_CODE_CLIENT_")
LOGIN_ENV_NAMES = ("CLAUDE_CODE_OAUTH_TOKEN", "AWS_BEARER_TOKEN_BEDROCK")
# `claude -p` uses this key over the user's login whenever it is set (Claude Code
# authentication page, "Authentication precedence", read 2026-12-07)
API_KEY_VAR = "ANTHROPIC_API_KEY"
# set once a session of this process has hit the subscription's usage limit and run again on
# the API key: the later sessions of the process (the rest of a run, of a tool's items) start
# on the key. A new process starts on the login again.
_on_key = threading.Event()


def forget_api_key() -> None:
    """Back to the login for the next session, as a new process would start."""
    _on_key.clear()


RAW_SUFFIX = ".raw.json"


def aside_path(raw_path: str) -> str:
    """Where the login attempt's raw output is kept: `<name>.raw.json` ->
    `<name>-subscription.raw.json`, whatever dots `<name>` holds (`README.md.raw.json`,
    a platform `ubuntu-24.04`); another file name gets `-subscription` before its extension."""
    if raw_path.endswith(RAW_SUFFIX):
        return raw_path[: -len(RAW_SUFFIX)] + "-subscription" + RAW_SUFFIX
    root, ext = os.path.splitext(raw_path)
    return root + "-subscription" + ext


def _say(log: Optional[RunLog], role: str, msg: str) -> None:
    """A line about the key: in the run's log, or on standard output for a caller without
    one (tools/doc_audit.py, tools/review_bench.py), so a switch to billed credits is never
    silent."""
    if log:
        log.stage(role, msg)
    else:
        print("%s: %s" % (role, msg), flush=True)


def _keep_aside(raw_path: str, log: Optional[RunLog], role: str) -> None:
    """Move the login attempt's raw output to `aside_path` before the next attempt writes
    `raw_path`; say where it went, or why it could not move."""
    if not os.path.exists(raw_path):
        return
    aside = aside_path(raw_path)
    try:
        os.replace(raw_path, aside)
    except OSError as exc:
        _say(
            log,
            role,
            "the login attempt's raw output could not be kept (%s); the next "
            "attempt overwrites %s" % (exc, raw_path),
        )
        return
    _say(log, role, "the login attempt's raw output is kept as %s" % aside)


def failure_message(
    role: str, payload: dict, returncode: int, budget_usd: float, raw_path: str
) -> str:
    """One line saying why a claude session did not deliver, from its result object."""
    errors = [str(e) for e in (payload.get("errors") or []) if str(e).strip()]
    if (
        payload.get("subtype") == BUDGET_SUBTYPE
        or payload.get("terminal_reason") == "budget_exhausted"
    ):
        return (
            "%s ran out of budget ($%.2f) after %s turns, spent $%.2f; raise budget_usd for this "
            "project or split the change; raw output saved to %s"
            % (
                role,
                budget_usd,
                payload.get("num_turns", "?"),
                float(payload.get("total_cost_usd") or 0.0),
                raw_path,
            )
        )
    detail = "; ".join(errors) or str(payload.get("result") or "")[:300] or "no error text"
    return "%s session failed (exit %d): %s; raw output saved to %s" % (
        role,
        returncode,
        detail,
        raw_path,
    )


def _cost(payload: dict) -> float:
    try:
        return float(payload.get("total_cost_usd") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def permission_args(request: EngineRequest) -> List[str]:
    """Abstract permissions -> claude flags."""
    args: List[str] = []
    if request.read_only:
        args += ["--tools", READ_ONLY_TOOLS]
        return args
    if request.may_write:
        args += ["--permission-mode", "acceptEdits"]
    if request.shell_allow:
        args += [
            "--allowedTools",
            " ".join("Bash(%s *)" % prefix for prefix in request.shell_allow),
        ]
    return args


def scope_args(request: EngineRequest) -> List[str]:
    """Where the session loads settings and instructions from."""
    return [] if request.user_context else ["--setting-sources", PROJECT_SOURCES]


def scope_env(request: EngineRequest) -> Optional[dict]:
    """The environment the session adds to revali's own; None adds nothing, so a value the
    user's environment already has passes through."""
    return {CACHE_5M_ENV: "1"} if request.cache_ttl == "5m" else None


def settings_path() -> str:
    """The user's Claude Code settings file."""
    folder = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(folder, "settings.json")


def settings_problems(data) -> Tuple[List[str], str]:
    """The entries of a parsed settings file that a session without the user's settings would
    lose ("env.<NAME>" for an `env` entry), and why the file could not be checked ("" when
    it could). Names only: a value may be a secret."""
    if not isinstance(data, dict):
        return [], "it is not a JSON object"
    found = [key for key in LOGIN_KEYS if key in data]
    env = data.get("env")
    if isinstance(env, dict):
        for name in env:  # an empty value counts: it clears a variable the shell has
            if name in LOGIN_ENV_NAMES or name.startswith(LOGIN_ENV_PREFIXES):
                found.append("env." + name)
    return found, ""


class ClaudeEngine(Engine):
    name = "claude"
    supports_schema = True
    efforts = EFFORTS
    co_author = "Claude <noreply@anthropic.com>"

    def preflight_problems(self, user_context: bool) -> Tuple[List[str], List[str]]:
        problems, notes = self._settings_problems(user_context)
        name = self.cfg.api_key_env
        if name and not os.environ.get(name):
            notes.append(
                "[engines.%s] api_key_env names %s, which is not set: a session that hits the "
                "subscription's usage limit stops the run" % (self.name, name)
            )
        return problems, notes

    def api_key_status(self) -> str:
        name = self.cfg.api_key_env
        if not name:
            return "off (no [engines.%s] api_key_env in %s)" % (self.name, LOCAL_LABEL)
        if not os.environ.get(name):
            return "off, %s is not set (%s)" % (name, LOCAL_LABEL)
        return "on, from %s (%s)" % (name, LOCAL_LABEL)

    def _settings_problems(self, user_context: bool) -> Tuple[List[str], List[str]]:
        if user_context:
            return [], []
        path = settings_path()
        if not os.path.exists(path):
            return [], []
        try:
            with open(path, encoding="utf-8-sig", newline="") as fh:  # a Windows editor's BOM
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            return [], ["%s not checked for login settings: %s" % (path, exc)]
        found, why = settings_problems(data)
        if why:
            return [], ["%s not checked for login settings: %s" % (path, why)]
        if not found:
            return [], []
        return [
            "%s sets %s, which the claude sessions would not load with [review] user_context = "
            "false; set [review] user_context = true (in ~/.revali/config.toml for every "
            "project) so they keep it" % (path, ", ".join(found))
        ], []

    def run(self, request: EngineRequest, log: Optional[RunLog] = None) -> EngineResult:
        """One session on the user's login; when that hits the subscription's usage limit and
        `api_key_env` names a variable that holds a key, the same session again on the key,
        and every later session of this process on the key from the start (M3.53)."""
        name = self.cfg.api_key_env
        key = os.environ.get(name, "") if name else ""
        if key and _on_key.is_set():
            _say(
                log,
                request.role,
                "on the API key from %s (the subscription hit its usage limit earlier in this "
                "process)" % name,
            )
            return self._run_on_key(request, log, name, key, 0.0)
        try:
            return self._run_once(request, log)
        except UsageLimit as stop:
            if not name:
                raise
            if not key:
                raise UsageLimit(
                    stop.role,
                    stop.model,
                    "%s ([engines.%s] api_key_env names %s, which is not set, so the session "
                    "did not run again on an API key)" % (stop.text, self.name, name),
                    stop.raw_path,
                    stop.cost,
                ) from stop
            _on_key.set()
            _say(
                log,
                request.role,
                "model %s hit the subscription's usage limit; running the session again on the "
                "API key from %s" % (request.model, name),
            )
            _keep_aside(request.raw_path, log, request.role)
            return self._run_on_key(request, log, name, key, stop.cost)

    def _run_on_key(
        self, request: EngineRequest, log: Optional[RunLog], name: str, key: str, spent: float
    ) -> EngineResult:
        """The session with the key in its environment, and only in its; `spent` is what an
        attempt on the login cost before it, counted in this session's cost. A failure here
        is not retried."""
        where = "the session ran on the API key from %s" % name
        try:
            result = self._run_once(request, log, {API_KEY_VAR: key})
        except ModelUnavailable as stop:
            note_api_key_session(stop.cost)
            raise type(stop)(
                stop.role,
                stop.model,
                "%s (%s)" % (stop.text, where),
                stop.raw_path,
                stop.cost + spent,
            ) from stop
        except SessionCancelled:
            note_api_key_session(0.0)  # it reported nothing, so its own cost is not known
            raise
        except Stop as stop:
            note_api_key_session(stop.cost)
            # 0.0 is "not known" (a timeout, unreadable output): the login attempt's cost is
            # still counted, and the stop says part of it is unknown, so a caller that charges
            # an unknown session its cap (the tools) charges the key session too (PR #137
            # round 1 F4, round 2 F7)
            raise Stop(
                stop.exit_code,
                "%s (%s)" % (stop.message, where),
                cost=stop.cost + spent,
                cost_unknown=not stop.cost,
            ) from stop
        note_api_key_session(result.cost)
        result.cost += spent
        return result

    def _run_once(
        self, request: EngineRequest, log: Optional[RunLog] = None, extra_env=None
    ) -> EngineResult:
        role = request.role
        env = scope_env(request)
        if extra_env:
            env = dict(env or {}, **extra_env)
        try:
            exe = resolve("claude")
        except ExeNotFound as exc:
            raise Stop(EXIT_ERROR, str(exc)) from exc
        cmd = (
            exe
            + [
                "-p",
                "--model",
                request.model,
                "--effort",
                request.effort,
                "--json-schema",
                request.schema_text,
                "--output-format",
                "json",
                "--max-budget-usd",
                str(request.budget_usd),
            ]
            + permission_args(request)
            + scope_args(request)
        )
        if request.fallback_model:
            cmd += ["--fallback-model", request.fallback_model]
        try:
            res = run(
                cmd,
                cwd=request.cwd,
                timeout=request.timeout_s,
                env=env,
                input_text=request.prompt,
                log=log.detail if log else None,
                cancel=request.cancel,
            )
        except ProcCancelled as exc:
            raise SessionCancelled(role) from exc
        except ProcTimeout as exc:
            raise Stop(
                EXIT_ERROR,
                "%s session timed out after %d minutes" % (role, request.timeout_s // 60),
            ) from exc
        except ExeNotFound as exc:  # resolved, but it would not start
            raise Stop(EXIT_ERROR, "%s session could not start claude: %s" % (role, exc)) from exc
        write_text(
            request.raw_path,
            res.stdout + ("\n--- stderr ---\n" + res.stderr if res.stderr.strip() else ""),
        )
        try:
            payload = json.loads(res.stdout)
        except ValueError as exc:
            text = (res.stderr.strip() or res.stdout.strip())[:300] or "no output"
            raise Stop(
                EXIT_ERROR,
                "%s returned invalid JSON (exit %d): %s; raw output saved to %s"
                % (role, res.returncode, text, request.raw_path),
            ) from exc
        if not isinstance(payload, dict):
            raise Stop(
                EXIT_ERROR, "%s output is not a JSON object; saved to %s" % (role, request.raw_path)
            )
        if payload.get("is_error") or res.returncode != 0:
            unavailable = (
                UsageLimit
                if payload.get("api_error") == USAGE_LIMIT
                else (
                    ModelBusy if str(payload.get("api_error_status")) == OVERLOADED_STATUS else None
                )
            )
            if unavailable is not None:
                text = " ".join(str(payload.get("result") or "").split())[:300]
                raise unavailable(
                    role,
                    request.model,
                    text or "no text from the engine",
                    request.raw_path,
                    _cost(payload),
                )
            raise Stop(
                EXIT_ERROR,
                failure_message(
                    role, payload, res.returncode, request.budget_usd, request.raw_path
                ),
                cost=_cost(payload),
            )
        data = payload.get("structured_output")
        if data is None:
            try:
                data = json.loads(payload.get("result", ""))
            except (TypeError, ValueError):
                data = None
        actual, fallback = self.pick_actual_model(payload.get("modelUsage") or {}, request.model)
        return EngineResult(
            data=data if isinstance(data, dict) else {},
            payload=payload,
            raw=res.stdout,
            model_requested=request.model,
            model_actual=actual or request.model,
            fallback=fallback,
            cost=_cost(payload),
            denials=list(payload.get("permission_denials") or []),
            duration_ms=int(payload.get("duration_ms") or 0),
        )
