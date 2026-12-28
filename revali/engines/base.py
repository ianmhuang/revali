"""The seam between revali and the CLI that runs a Reviewer or diagnoser session.

An engine turns an EngineRequest (prompt, schema, model, budget, abstract
permissions) into one headless session and returns an EngineResult. Nothing
outside revali/engines/ knows a CLI flag.
"""

import json
import os
import re
import threading
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from revali import EXIT_ERROR, models
from revali.config import EngineCfg
from revali.preflight import Stop
from revali.procs import ProcCancelled, ProcTimeout, Result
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


# What several engines do the same way. An engine module takes these and never another
# engine's code, so each can be removed, and a new one added, on its own.


def say(log: Optional[RunLog], role: str, msg: str) -> None:
    """A line in the run's log, or on standard output for a caller without one
    (tools/doc_audit.py, tools/review_bench.py), so what it says is never silent."""
    if log:
        log.stage(role, msg)
    else:
        print("%s: %s" % (role, msg), flush=True)


def event(line: str) -> dict:
    """One line of a CLI's JSON event stream; {} for a line that is no JSON object."""
    try:
        data = json.loads(line)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def count(value) -> int:
    """A token count a CLI reported; 0 for what is not a number, or below it."""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def raw_text(stdout: str, stderr: str) -> str:
    """What a CLI printed, as the raw output file holds it."""
    return (stdout or "") + ("\n--- stderr ---\n" + stderr if (stderr or "").strip() else "")


def timed_out(request: EngineRequest) -> str:
    return "%s session timed out after %d minutes" % (request.role, request.timeout_s // 60)


def session_failed(role: str, returncode: int, detail: str, raw_path: str) -> str:
    """The one line of a session whose CLI failed; `detail` is the CLI's own words."""
    return "%s session failed (exit %d): %s; raw output saved to %s" % (
        role,
        returncode,
        detail,
        raw_path,
    )


def session_ended(request: EngineRequest, name: str, exc: Exception, tokens: int = 0) -> Stop:
    """The stop for a session whose process gave no result: cancelled, timed out, or `name`,
    the CLI, did not start."""
    if isinstance(exc, ProcCancelled):
        stop: Stop = SessionCancelled(request.role)
        stop.tokens = tokens
        return stop
    if isinstance(exc, ProcTimeout):
        return Stop(EXIT_ERROR, timed_out(request), tokens=tokens)
    return Stop(
        EXIT_ERROR, "%s session could not start %s: %s" % (request.role, name, exc), tokens=tokens
    )


def query_failure(res: Result) -> str:
    """Why a short question to a CLI (its models, its features) failed, on one line."""
    lines = (res.stderr.strip() or res.stdout.strip()).splitlines()
    return "exit %d: %s" % (res.returncode, lines[0][:200] if lines else "no output")


# A variable whose name has one of these parts (between underscores, in any case) holds a
# credential, as far as a name can tell.
CREDENTIAL_PARTS = frozenset(
    "TOKEN KEY APIKEY SECRET PASSWORD PASSWD PASSPHRASE CREDENTIAL CREDENTIALS PAT".split()
)
# git settings given by environment: GIT_CONFIG_COUNT says how many KEY_<n> and VALUE_<n> there
# are, and git stops when one is missing, so they go together
GIT_SETTINGS = re.compile(r"GIT_CONFIG_(COUNT|(KEY|VALUE)_[0-9]+)\Z")


def names_credential(name: str) -> bool:
    return not CREDENTIAL_PARTS.isdisjoint(name.upper().split("_"))


class Engine:
    name = ""
    supports_schema = True  # False: the prompt asks the model to write JSON to raw_path itself
    token_budget = False  # True: honours EngineRequest.budget_tokens
    priced = True  # False: reports tokens, never money; a role on it needs budget_tokens
    efforts: Tuple[str, ...] = ()  # the effort levels its CLI takes
    tries_in_tree = False  # True: `isolation_problems` writes into the working tree for a moment
    co_author = ""  # `Name <address>` for the Co-Authored-By trailer of the reviewer's test
    # commit; "" = none
    own_env: Tuple[str, ...] = ()  # what its CLI logs in with, kept in its environment: a name,
    # or the start of one when it ends with an underscore
    never_env: Tuple[str, ...] = ()  # what its CLI must not get, whatever `keep_env` says

    def __init__(self, cfg: EngineCfg):
        self.cfg = cfg
        self.tiers = list(cfg.tiers)
        self.helper_prefix = cfg.helper_prefix

    def run(self, request: EngineRequest, log: Optional[RunLog] = None) -> EngineResult:
        raise NotImplementedError

    def withheld(self) -> List[str]:
        """The variables of revali's environment the engine's processes do not get: those that
        by their names hold a credential, but for the CLI's own and `[engines.<name>] keep_env`,
        and the one `api_key_env` names, which a session gets as the CLI's own when it runs on
        the key."""
        names = {name for name in os.environ if self._withholds(name)}
        if any(GIT_SETTINGS.match(name) for name in names):
            names.update(name for name in os.environ if GIT_SETTINGS.match(name))
        return sorted(names)

    def _withholds(self, name: str) -> bool:
        if any(name.startswith(own) if own[-1] == "_" else name == own for own in self.own_env):
            return False
        if self._listed(name, [self.cfg.api_key_env, *self.never_env]):
            return True
        return names_credential(name) and not self._listed(name, self.cfg.keep_env)

    @staticmethod
    def _listed(name: str, names: List[str]) -> bool:
        same = str.upper if os.name == "nt" else str  # Windows: a name in any case is the same
        return same(name) in map(same, names)

    def process_env(self, extra: Optional[dict] = None) -> dict:
        """What every process the engine starts gets on top of revali's environment: None takes
        a name out (procs.child_env), then `extra`, the engine's own."""
        return {**dict.fromkeys(self.withheld()), **(extra or {})}

    def withheld_note(self) -> str:
        """Which variables the sessions go without, by name; "" when there is none. Those that
        `keep_env` cannot keep are left out: `api_key_status` names the API key's, and the
        engine itself those of `never_env`."""
        said = [self.cfg.api_key_env, *self.never_env]
        names = [n for n in self.withheld() if not self._listed(n, said)]
        if not names:
            return ""
        return "%s sessions do not get these environment variables: %s ([engines.%s] keep_env)" % (
            self.name,
            ", ".join(names),
            self.name,
        )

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

    def no_effect_notes(self, role: str, model: str, fallback: str, cache_ttl: str) -> List[str]:
        """Notes for `session_problems` of an engine whose CLI has neither a cache TTL to set
        nor a fallback model."""
        notes = []
        if cache_ttl == "5m":
            notes.append('[review] cache_ttl = "5m" has no effect on %s sessions' % self.name)
        if fallback:
            notes.append(
                "%s has no fallback model: the %s runs once on %s, not on %s"
                % (self.name, role, model, fallback)
            )
        return notes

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
