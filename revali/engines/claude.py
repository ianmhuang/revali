"""Engine for Claude Code: `claude -p` with a JSON schema and a tool allowlist."""

import json
import os
from typing import List, Optional, Tuple

from revali import EXIT_ERROR
from revali.engines.base import (
    Engine,
    EngineRequest,
    EngineResult,
    ModelBusy,
    SessionCancelled,
    UsageLimit,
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

    def preflight_problems(self, user_context: bool) -> Tuple[List[str], List[str]]:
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
        role = request.role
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
                env=scope_env(request),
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
