"""The seam between revali and the CLI that runs a Reviewer or diagnoser session.

An engine turns an EngineRequest (prompt, schema, model, budget, abstract
permissions) into one headless session and returns an EngineResult. Nothing
outside revali/engines/ knows a CLI flag.
"""

import threading
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from revali import EXIT_ERROR, models
from revali.config import EngineCfg
from revali.preflight import Stop
from revali.state import RunLog


class SessionCancelled(Stop):
    """A session stopped through EngineRequest.cancel. It reported nothing, so its cost is
    not known."""

    def __init__(self, role: str):
        super().__init__(EXIT_ERROR, "%s session stopped before it answered" % role)


class ModelUnavailable(Stop):
    """A session stopped because its model could not serve it. `text` is the engine's own
    words. Its own message gives no advice: what the user can do next differs for the
    Reviewer and the diagnosis, so each caller passes it to `line` (PR #99 round 1)."""

    what = "could not run"  # in the line: "<role> model <m> <what>: <text>"
    past = "could not run"  # "... the model <past> on an earlier <item>"
    when = "later"  # when the same model may serve again

    def __init__(self, role: str, model: str, text: str, raw_path: str, cost: float):
        self.role, self.model, self.text, self.raw_path = role, model, text, raw_path
        super().__init__(EXIT_ERROR, self.line(""), cost=cost)

    def with_advice(self, way_on: str) -> "ModelUnavailable":
        """The same stop, its message carrying the caller's advice; still of its class, so a
        caller further up can tell it from other failures."""
        out = type(self)(self.role, self.model, self.text, self.raw_path, self.cost)
        out.cost_unknown, out.tokens = self.cost_unknown, self.tokens
        out.message = out.line(way_on)
        out.args = (out.message,)
        return out

    def line(self, way_on: str) -> str:
        """The one line: what happened, `way_on` (the caller's advice, may be empty), where
        the raw output is."""
        return "%s model %s %s: %s; %sraw output saved to %s" % (
            self.role,
            self.model,
            self.what,
            self.text,
            way_on + "; " if way_on else "",
            self.raw_path,
        )


class UsageLimit(ModelUnavailable):
    """The model's usage limit is reached; `text` carries the reset time."""

    what = past = "hit its usage limit"
    when = "after the reset"


class ModelBusy(ModelUnavailable):
    """The model is overloaded (`api_error_status` 529) and no fallback took its place: the
    Reviewer and the auditor have none unless the user names one (PR #99 round 5), the
    diagnosis may have used its own up. Not verified against a real busy result."""

    what = "is overloaded"
    past = "was overloaded"


_api_key_lock = threading.Lock()
_api_key_spend = [0, 0.0]  # sessions run on an API key in this process, and their cost


def note_api_key_session(cost: float) -> None:
    """An engine ran a session on an API key instead of the user's login (M3.53)."""
    with _api_key_lock:
        _api_key_spend[0] += 1
        _api_key_spend[1] += cost


def take_api_key_spend() -> Tuple[int, float]:
    """The sessions run on an API key, and their cost, since the last call; a caller that
    adds them to the branch's record takes each once."""
    with _api_key_lock:
        taken = (_api_key_spend[0], round(_api_key_spend[1], 6))
        _api_key_spend[0], _api_key_spend[1] = 0, 0.0
    return taken


def run_advice(stop: ModelUnavailable) -> str:
    """What a `revali run` whose Reviewer model could not serve can do next."""
    return (
        "nothing is lost: run `revali run` again %s, or `revali run --reviewer-model <model>` "
        "for this run only" % stop.when
    )


def loop_advice(items: str, stop: ModelUnavailable) -> str:
    """The advice in a tool that runs one session per item (tools/doc_audit.py,
    tools/review_bench.py) and stops at a model that cannot serve; `--resume` keeps the
    recorded model, so another model is a new run."""
    return (
        "the %s left are not run; continue with `--resume <dir>` %s, or start a new run with "
        "`--model <model>`" % (items, stop.when)
    )


def loop_stopped(item: str, stop: ModelUnavailable) -> str:
    """Why an item after the one whose model could not serve is not run."""
    return "not run: the model %s on an earlier %s" % (stop.past, item)


@dataclass
class EngineRequest:
    role: str  # "reviewer" | "diagnoser", for messages
    prompt: str
    schema_text: str  # JSON schema the answer must match
    model: str
    fallback_model: str  # "" = none; comma-separated list otherwise
    effort: str
    budget_usd: float
    timeout_s: int
    cwd: str
    raw_path: str  # where the raw CLI output is saved
    may_write: List[str] = field(
        default_factory=list
    )  # directories the session is expected to edit;
    # an engine may grant broader write access,
    # revali's guard_worktree reverts anything outside
    read_only: bool = False  # no edits, no shell at all
    shell_allow: List[str] = field(
        default_factory=list
    )  # command prefixes it may run, e.g. "git diff"
    cancel: Optional[threading.Event] = None  # set by another thread to stop the session
    # (the parallel baseline failed); the engine then raises SessionCancelled
    user_context: bool = True  # load the user's own settings and instructions, or the
    # project's only; the default is the behaviour of a caller that does not say
    cache_ttl: str = "default"  # "5m" = ask for the 5-minute prompt cache; "default" = add
    # nothing, the engine and the environment choose
    budget_tokens: int = 0  # 0 = none; an engine with `token_budget` stops the session past
    # it, or, when its CLI tells the tokens at the end only, says that it went over


@dataclass
class EngineResult:
    data: dict  # the structured answer ({} when none)
    payload: dict  # the CLI's whole result object, engine-specific
    raw: str
    model_requested: str
    model_actual: str  # "" when the engine cannot tell
    fallback: bool  # the work was done by a model outside the requested family
    cost: float  # 0.0 when the engine cannot tell
    denials: list  # tool calls the engine refused, engine-specific rows
    duration_ms: int
    tokens: int = 0  # the session's tokens when the engine cannot price it; 0 when `cost` is
    # the price


class Engine:
    name = ""
    supports_schema = True  # False: the prompt asks the model to write JSON to raw_path itself
    token_budget = False  # True: honours EngineRequest.budget_tokens
    priced = True  # False: reports tokens, never money; a role on it needs budget_tokens
    efforts: Tuple[str, ...] = ()  # the effort levels its CLI takes
    co_author = ""  # `Name <address>` for the Co-Authored-By trailer of the reviewer's test
    # commit; "" = none

    def __init__(self, cfg: EngineCfg):
        self.cfg = cfg
        self.tiers = list(cfg.tiers)
        self.helper_prefix = cfg.helper_prefix

    def run(self, request: EngineRequest, log: Optional[RunLog] = None) -> EngineResult:
        raise NotImplementedError

    def preflight_problems(self, user_context: bool) -> Tuple[List[str], List[str]]:
        """What stops a run before anything is pushed, and notes for the log, given how the
        sessions will load the user's own settings. The base engine has nothing to check."""
        return [], []

    def api_key_status(self) -> str:
        """Whether a session may run again on an API key, and why: "on, ..." or "off ...",
        naming the variable and never its value. "" for an engine that cannot (the base)."""
        return ""

    def session_problems(
        self, role: str, model: str, effort: str, fallback: str, cache_ttl: str
    ) -> Tuple[List[str], List[str]]:
        """What stops a run, and notes, for one role's session as it is planned: its model,
        its resolved effort, its fallback model and its cache TTL. Nothing for the base
        engine."""
        return [], []

    def isolation_problems(self, root: str, writable: List[str], user_context: bool) -> List[str]:
        """What does not hold of the limits a session on `root` that may write `writable`
        relies on, found by trying them; for an engine whose CLI, not revali, enforces them.
        Nothing for the base engine."""
        return []

    def effort_for(self, effort: str, model: str) -> str:
        """The level a session on `model` runs at: `effort` as written, or for "auto" the
        engine's level for the model's tier, a retired one included (`[engines.<name>]
        tier_effort`, else `effort`)."""
        if (effort or "").strip().lower() != models.AUTO:
            return effort
        for names in (self.tiers, self.cfg.retired_tiers):
            idx = models.tier_index(model, names)
            if idx is not None:
                return self.cfg.tier_effort.get(names[idx], self.cfg.effort)
        return self.cfg.effort

    def model_family(self, model: str) -> str:
        """The tier name inside a model id ("claude-opus-5" -> "opus"), else the id itself."""
        idx = models.tier_index(model, self.tiers)
        return self.tiers[idx].lower() if idx is not None else (model or "").lower()

    def pick_actual_model(self, model_usage: dict, requested: str):
        """The non-helper model that did the work; fallback when it is not the requested family."""
        candidates = {
            k: v
            for k, v in (model_usage or {}).items()
            if not (self.helper_prefix and k.startswith(self.helper_prefix))
        }
        if not candidates:
            return "", False
        wanted = self.model_family(requested)
        for name in candidates:
            if self.model_family(name) == wanted:
                return name, False
        best = max(candidates, key=lambda k: float((candidates[k] or {}).get("costUSD", 0) or 0))
        return best, True
