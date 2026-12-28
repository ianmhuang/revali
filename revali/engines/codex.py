"""Engine for the Codex CLI (`codex exec`), GPT models on a ChatGPT login.

Read in the source of codex 0.179.0 and measured with it (analysis M3.79.1): the prompt goes
on standard input; the answer is the last agent message of a turn that completed; Codex reads
files through shell commands, so its own sandbox, not a list of commands, is what limits a
session, and preflight tries that sandbox before every run; tokens are reported once, at the
end of the turn, and never money.
"""

import json
import os
import tempfile
import time
import tomllib
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import List, Optional, Tuple

from revali import EXIT_ERROR, gitops
from revali.config import user_home
from revali.engines.base import (
    Engine,
    EngineRequest,
    EngineResult,
    ModelBusy,
    ModelUnavailable,
    UsageLimit,
    count,
    event,
    query_failure,
    raw_text,
    say,
    session_ended,
    session_failed,
)
from revali.preflight import Stop
from revali.procs import (
    ExeNotFound,
    ProcCancelled,
    ProcError,
    ProcTimeout,
    one_line,
    resolve,
    run,
    run_stream,
)
from revali.state import RunLog, write_text

EFFORTS = ("low", "medium", "high", "xhigh", "max")
ON_WINDOWS = os.name == "nt"
HOME_ENV = "CODEX_HOME"
HOME_DIR = "codex"  # under revali's user directory
INSTRUCTIONS = ("AGENTS.override.md", "AGENTS.md")  # what Codex reads in its home
STORE_KEY = "cli_auth_credentials_store"
CHATGPT_LOGIN = "Logged in using ChatGPT"
KEY_ENVS = ("OPENAI_API_KEY", "CODEX_API_KEY")  # either would bill an API key
PROFILE = "revali"  # the name of the permission profile, for this session only
# Codex's words, compared in lower case: `UsageLimitReachedError` and the capacity errors in
# codex-rs/protocol/src/error.rs, `ModelRerouted` in codex-rs/exec's JSON output
LIMIT_WORDS = ("hit your usage limit", "out of credits", "hit your spend cap")
BUSY_WORDS = ("model is at capacity", "capacity is unavailable")
REROUTED = "model rerouted: "
# What Codex gives a session beside its shell and its file edits, which alone run in its
# sandbox: with a ChatGPT login `apps` alone brings over a hundred tools that act on the
# user's account, publishing a web site among them (0.179.0). All are on by default.
FEATURES_OFF = (
    "apps",
    "plugins",
    "remote_plugin",
    "hooks",
    "image_generation",
    "browser_use",
    "computer_use",
    "goals",
    "multi_agent",
)
OUTSIDE_ITEMS = ("mcp_tool_call", "web_search", "collab_tool_call", "sub_agent_activity")
# these ask Codex itself which MCP resources there are; without a server there is none
HARMLESS_CALLS = ("list_mcp_resources", "list_mcp_resource_templates", "read_mcp_resource")
# fixed margins, not tunables: preflight's queries and each try of the sandbox
QUERY_TIMEOUT_S = 60
PROBE_TIMEOUT_S = 60
# npm's `codex` on Windows is a batch file, and cmd.exe acts on these inside an argument
BATCH_SUFFIXES = (".bat", ".cmd")
BATCH_CHARS = "&|<>^%"


def codex_home(user_context: bool) -> str:
    """The directory Codex keeps its login in and reads the user's instructions from: revali's
    own, which holds a login and nothing else, or the user's with `user_context`."""
    if user_context:
        return os.environ.get(HOME_ENV) or os.path.join(os.path.expanduser("~"), ".codex")
    return os.path.join(user_home(), HOME_DIR)


def session_env(home: str) -> dict:
    """What a codex process gets beside `Engine.process_env`'s; None takes a name out. The
    user's git configuration is outside what the sandbox lets git read, and git stops on a
    file it may not read, so it is told there is none."""
    env = {HOME_ENV: home, "GIT_CONFIG_GLOBAL": os.devnull}
    env.update({name: None for name in KEY_ENVS})
    return env


def login_command(home: str) -> str:
    """How to log in for `home`, for both shells."""
    return (
        "log in once, in PowerShell: $env:CODEX_HOME = '%s'; New-Item -ItemType Directory "
        "-Force $env:CODEX_HOME | Out-Null; codex login; Remove-Item Env:CODEX_HOME -- or in a "
        "POSIX shell: mkdir -p '%s' && CODEX_HOME='%s' codex login" % (home, home, home)
    )


def toml_text(text: str) -> str:
    """A TOML string. Literal quotes when they can hold it: on Windows `codex` is a batch
    file, and cmd.exe would take a double quote inside an argument for its own."""
    if "'" in text or any(ord(c) < 32 for c in text):
        return json.dumps(text)
    return "'%s'" % text


def install_paths(exe: List[str]) -> List[str]:
    """What the sandbox starts Codex from. On Linux it runs `codex` again inside the sandbox,
    where only what the session may read exists. The npm package keeps its program in a
    package beside it, so the whole `@openai` directory is given; else the file itself."""
    if ON_WINDOWS:
        return []
    out = []
    for word in exe:
        real = os.path.realpath(word)
        if not os.path.isfile(real):
            continue
        parts = real.split(os.sep)
        if "@openai" in parts:
            real = os.sep.join(parts[: parts.index("@openai") + 1])
        out.append(real)
    return out


def batch_problems(exe: List[str], paths: List[str]) -> List[str]:
    """The paths of a session's arguments that cmd.exe would split or rewrite."""
    if not exe[0].lower().endswith(BATCH_SUFFIXES):
        return []
    return [
        "codex is a batch file here (%s), and cmd.exe would act on the %s in %s; use a path "
        "without it" % (exe[0], char, path)
        for path in dict.fromkeys(paths)
        for char in BATCH_CHARS
        if char in path
    ]


def _inside(path: str, root: str) -> bool:
    path, root = (os.path.normcase(os.path.realpath(p)) for p in (path, root))
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def permission_args(exe: List[str], root: str, writable: List[str]) -> List[str]:
    """The session's limits as codex settings: read `root`, the git directory when it is
    elsewhere (a worktree) and what the system needs to start a program; write only
    `writable`; no network, which a profile that does not name it does not give."""
    reads = install_paths(exe)
    common = gitops.common_dir(root)
    if common and not _inside(common, root):
        reads.append(common)
    inside = {".": "read"}
    inside.update({os.path.normpath(d).replace("\\", "/"): "write" for d in writable})
    rows = ["':minimal'='read'"]
    rows += ["%s='read'" % toml_text(p.replace("\\", "/")) for p in reads]
    rows.append(
        "':workspace_roots'={%s}"
        % ",".join("%s='%s'" % (toml_text(k), v) for k, v in inside.items())
    )
    args = ["-c", "permissions.%s.filesystem={%s}" % (PROFILE, ",".join(rows))]
    if ON_WINDOWS:  # the only Windows sandbox that can refuse reads (0.179.0); "under
        # development" there, which is one more reason to try it before every run
        args += ["--enable", "prefer_mxc"]
    return args


def tool_args() -> List[str]:
    """Turns off what the sandbox does not hold. Codex stops on a name it does not know, so a
    feature that changes its name is noticed. `agents.enabled` is what takes the sub-agents
    away: `multi_agent` alone leaves the newer kind."""
    args = []
    for name in FEATURES_OFF:
        args += ["-c", "features.%s=false" % name]
    return args + ["-c", "agents.enabled=false"]


def store_args(home: str) -> List[str]:
    """Where the login of `home` is kept, when its config.toml says so: sessions run without
    that file, and Codex would then look for the login in the default place."""
    try:
        with open(os.path.join(home, "config.toml"), "rb") as fh:
            store = tomllib.load(fh).get(STORE_KEY)
    except (OSError, ValueError):  # none, or not TOML: Codex says so itself at the login check
        return []
    return ["-c", "%s=%s" % (STORE_KEY, toml_text(store))] if isinstance(store, str) else []


class _Stream:
    """What `codex exec --json` said, read as it comes."""

    def __init__(self):
        self.answer = ""
        self.usage: dict = {}
        self.completed = False
        self.error = ""
        self.rerouted = ""
        self.outside = ""  # a tool the session used that the sandbox does not hold

    def line(self, text: str) -> bool:
        """One line of standard output; True when the session is not worth going on with."""
        said = event(text)
        kind, item = said.get("type"), said.get("item")
        if isinstance(item, dict) and item.get("type") in OUTSIDE_ITEMS:
            if item.get("tool") not in HARMLESS_CALLS:
                names = [str(item[k]) for k in ("type", "server", "tool") if item.get(k)]
                self.outside = " ".join(names)
                return True
        if kind == "item.completed" and isinstance(item, dict):
            message = str(item.get("message") or "")
            if item.get("type") == "agent_message":
                self.answer = str(item.get("text") or "")
            elif item.get("type") == "error" and message.startswith(REROUTED):
                self.rerouted = message
                return True
        elif kind == "turn.completed":
            self.completed = True
            self.usage = said["usage"] if isinstance(said.get("usage"), dict) else {}
        elif kind in ("turn.failed", "error"):  # an `error` alone may be a retry Codex makes
            error = said.get("error") if kind == "turn.failed" else said
            self.error = str(error.get("message") or "") if isinstance(error, dict) else ""
        return False

    def tokens(self) -> int:
        """Input (what the cache served included) and output."""
        return sum(count(self.usage.get(k)) for k in ("input_tokens", "output_tokens"))


# what the last preflight asked Codex: "home", the directory it asked for, and "models", the
# catalog once a role needed it. A role's check gets an engine object of its own.
_asked: dict = {}


class CodexEngine(Engine):
    name = "codex"
    supports_schema = True
    token_budget = True  # told after the session: Codex reports its tokens at the end only
    priced = False
    efforts = EFFORTS
    tries_in_tree = True
    # the trailer Codex gives its own commits (codex-rs/ext/git-attribution, 0.179.0)
    co_author = "Codex <noreply@openai.com>"

    def preflight_problems(self, user_context: bool) -> Tuple[List[str], List[str]]:
        home = codex_home(user_context)
        _asked.clear()
        _asked["home"] = home
        try:
            exe = resolve(self.name)
        except ExeNotFound as exc:
            return ["the codex engine needs the Codex CLI: %s" % exc], []
        problems = [] if user_context else self._instructions_in(home)
        never = sorted(set(KEY_ENVS) & {name.upper() for name in self.cfg.keep_env})
        if never:
            problems.append(
                "[engines.%s] keep_env names %s, but codex sessions run on the login and never get "
                "an API key; take it out" % (self.name, ", ".join(never))
            )
        said = ""
        if os.path.isdir(home):  # Codex stops on a home that does not exist
            try:
                res = self._query(exe, ["login", "status"], home)
                said = res.text
            except (ProcError, OSError) as exc:
                return problems + ["cannot ask codex for its login: %s" % exc], []
        if CHATGPT_LOGIN not in said:  # what it said may hold part of an API key
            problems.append(
                "codex is not logged in with a ChatGPT account in %s; %s"
                % (home, login_command(home))
            )
        try:
            res = self._query(exe, ["--version"], home)
            version = one_line(res.stdout) if res.ok else ""
        except (ProcError, OSError):
            version = ""
        if CHATGPT_LOGIN in said:  # without its home Codex answers nothing else either
            problems += self._features_left_on(exe, home)
        notes = [version or "codex version unknown"]
        for name in KEY_ENVS:
            if os.environ.get(name):
                notes.append("%s is set; codex sessions run on the login and do not get it" % name)
        return problems, notes

    def _query(self, exe: List[str], args: List[str], home: str):
        """A short question to Codex, with the environment of a session."""
        env = session_env(home)
        return run(exe + args, timeout=QUERY_TIMEOUT_S, env=self.process_env(env))

    def _listed_models(self) -> Tuple[dict, str]:
        """{model: its effort levels} from Codex's catalog, asked once per preflight; ({}, why)
        when it fails."""
        if "models" not in _asked:
            _asked["models"] = self._ask_models(_asked.get("home") or codex_home(False))
        return _asked["models"]

    def _ask_models(self, home: str) -> Tuple[dict, str]:
        try:
            res = self._query(resolve(self.name), ["debug", "models"], home)
        except (ProcError, OSError) as exc:
            return {}, str(exc)
        if not res.ok:
            return {}, query_failure(res)
        try:
            found = {
                row["slug"]: [level["effort"] for level in row["supported_reasoning_levels"]]
                for row in json.loads(res.stdout)["models"]
            }
        except (ValueError, KeyError, TypeError):
            return {}, "its output is not the catalog revali knows"
        return (found, "") if found else ({}, "it listed no model")

    def _features_left_on(self, exe: List[str], home: str) -> List[str]:
        """Whether Codex takes `tool_args`: a managed setting can keep a feature on, and
        another version can have renamed one."""
        try:
            res = self._query(exe, ["features", "list"] + tool_args(), home)
            why = "" if res.ok else query_failure(res)
        except (ProcError, OSError) as exc:
            why = str(exc)
        if why:
            return ["codex does not turn off the tools its sandbox does not hold: %s" % why]
        rows = [line.split() for line in res.stdout.splitlines()]
        off = {row[0] for row in rows if row and row[-1] == "false"}
        left = [name for name in FEATURES_OFF if name not in off]
        if not left:
            return []
        return [
            "codex keeps %s on, whose tools its sandbox does not hold; a session could act on "
            "the ChatGPT account or the network" % ", ".join(left)
        ]

    @staticmethod
    def _instructions_in(home: str) -> List[str]:
        """Instructions in revali's own Codex directory would reach every session."""
        found = []
        for name in INSTRUCTIONS:
            path = os.path.join(home, name)
            if os.path.isfile(path) and os.path.getsize(path):
                found.append(
                    "%s would be read by every codex session, which runs without the user's own "
                    "instructions; remove it, or set [review] user_context = true" % path
                )
        return found

    def session_problems(
        self, role: str, model: str, effort: str, fallback: str, cache_ttl: str
    ) -> Tuple[List[str], List[str]]:
        problems: List[str] = []
        listed, why = self._listed_models()
        if why:
            problems.append("cannot list codex's models: %s" % why)
        elif model not in listed:
            problems.append(
                "the %s would run on %s, which codex does not list (it lists %s); set model for "
                "that role" % (role, model, ", ".join(sorted(listed)))
            )
        elif effort and effort not in listed[model]:
            problems.append(
                "the %s would run on %s at effort %s, which codex does not offer (it takes %s); "
                "set effort for that role" % (role, model, effort, ", ".join(listed[model]))
            )
        return problems, self.no_effect_notes(role, model, fallback, cache_ttl)

    def isolation_problems(self, root: str, writable: List[str], user_context: bool) -> List[str]:
        """Tries the sandbox a session on `root` would get, without a model: git and a file of
        the repository can be read; a file outside it and one in Codex's home, where the login
        is, cannot; a file can be written in each of `writable` and not beside them."""
        home = codex_home(user_context)
        token = "revali-probe-%s" % uuid.uuid4().hex[:12]
        outside = [d for d in (tempfile.gettempdir(), user_home(), home) if os.path.isdir(d)]
        planted = [os.path.join(d, token) for d in outside]
        targets = [os.path.normpath(os.path.join(root, d, token)) for d in writable]
        stray = os.path.join(root, token)
        made = _missing([os.path.dirname(path) for path in targets])
        try:
            exe = resolve(self.name)
            # a read that fails on a rewritten path of `outside` would pass for a refusal
            named = [root, gitops.common_dir(root) or root] + outside
            unsafe = batch_problems(exe, named + list(writable))
            if unsafe:
                return unsafe
            for folder in reversed(made):
                os.mkdir(folder)
            for path in planted:
                with open(path, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(token)
            args = ["sandbox", "-P", PROFILE, "-C", root]
            args += permission_args(exe, root, writable) + ["--"]
            env = session_env(home)

            def attempt(command: List[str]):
                return run(
                    exe + args + command,
                    cwd=root,
                    timeout=PROBE_TIMEOUT_S,
                    env=self.process_env(env),
                )

            # not a dot file: `.git` is a hidden file in a worktree, which `copy` does not see
            source = next(
                name
                for name in sorted(os.listdir(root), key=lambda n: (n.startswith("."), n))
                if os.path.isfile(os.path.join(root, name))
            )
            copies = targets if stray in targets else targets + [stray]
            # the first two have to work: a refusal below then is the sandbox's doing
            jobs = [["git", "log", "-1", "--format=%H"], _read_command(os.path.join(root, source))]
            jobs += [_read_command(path) for path in planted]
            jobs += [_copy_command(source, os.path.relpath(path, root)) for path in copies]
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(attempt, jobs))
            for what, res in zip(("`git log`", "reading %s" % source), results, strict=False):
                if not res.ok:
                    return [
                        "codex's sandbox does not let a session read the repository (%s exited "
                        "%d: %s)" % (what, res.returncode, one_line(res.stderr) or "no output")
                    ]
            problems = [
                "codex's sandbox let a session read %s" % os.path.dirname(path)
                for path, res in zip(planted, results[2:], strict=False)
                if token in res.stdout
            ]
            if stray not in targets and os.path.lexists(stray):
                problems.append(
                    "codex's sandbox let a session write in the repository outside %s"
                    % (", ".join(writable) or "(nothing may be written)")
                )
            problems += [
                "codex's sandbox does not let a session write in %s" % os.path.dirname(path)
                for path in targets
                if not os.path.isfile(path)
            ]
            return problems
        except (ProcError, OSError, StopIteration) as exc:
            return ["codex's sandbox could not be tried: %s" % (exc or "no file in %s" % root)]
        finally:
            for path in planted + targets + [stray]:
                try:
                    os.remove(path)
                except OSError:
                    pass
            for folder in made:
                try:
                    os.rmdir(folder)
                except OSError:
                    pass

    def run(self, request: EngineRequest, log: Optional[RunLog] = None) -> EngineResult:
        role = request.role
        writable = [] if request.read_only else list(request.may_write)
        home = codex_home(request.user_context)
        stream = _Stream()
        start = time.monotonic()
        try:
            exe = resolve(self.name)
            for folder in writable:  # the sandbox cannot give a directory that is not there
                os.makedirs(os.path.join(request.cwd, folder), exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="revali-codex-") as temp:
                schema = os.path.join(temp, "schema.json")
                with open(schema, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(request.schema_text)
                res = run_stream(
                    exe + self._exec_args(exe, home, request, writable, schema),
                    stream.line,
                    cwd=request.cwd,
                    timeout=request.timeout_s,
                    env=self.process_env(session_env(home)),
                    input_text=request.prompt,
                    log=log.detail if log else None,
                    cancel=request.cancel,
                )
        except (ProcCancelled, ProcTimeout) as exc:
            write_text(request.raw_path, raw_text(exc.stdout, exc.stderr))
            raise session_ended(request, self.name, exc) from exc
        except (ExeNotFound, OSError) as exc:
            raise session_ended(request, self.name, exc) from exc
        write_text(request.raw_path, raw_text(res.stdout, res.stderr))
        tokens = stream.tokens()
        self._check(request, stream, res, tokens)
        try:
            data = json.loads(stream.answer)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise Stop(
                EXIT_ERROR,
                "%s session ended without an answer in the required format; raw output saved to "
                "%s" % (role, request.raw_path),
                tokens=tokens,
            )
        if request.budget_tokens and tokens > request.budget_tokens:
            say(
                log,
                role,
                "used {:,} tokens, {:,} over budget_tokens; codex reports them only at the end, "
                "so the answer is kept".format(tokens, tokens - request.budget_tokens),
            )
        return EngineResult(
            data=data,
            payload={"usage": stream.usage},
            raw=res.stdout,
            model_requested=request.model,
            model_actual=request.model,  # Codex names another only when it moves the session
            fallback=False,
            cost=0.0,
            denials=[],
            duration_ms=int(1000 * (time.monotonic() - start)),
            tokens=tokens,
        )

    @staticmethod
    def _exec_args(
        exe: List[str], home: str, request: EngineRequest, writable: List[str], schema: str
    ) -> List[str]:
        args = ["exec", "--json", "--ephemeral", "--ignore-user-config", "--ignore-rules"]
        args += ["-C", request.cwd, "-m", request.model, "--output-schema", schema]
        args += store_args(home) + tool_args() + permission_args(exe, request.cwd, writable)
        settings = {
            "default_permissions": PROFILE,
            "approval_policy": "never",
            "web_search": "disabled",
        }
        if request.effort:
            settings["model_reasoning_effort"] = request.effort
        for key, value in settings.items():
            args += ["-c", "%s=%s" % (key, toml_text(value))]
        return args + ["-c", "skills.bundled.enabled=false", "-"]

    @staticmethod
    def _check(request: EngineRequest, stream: _Stream, res, tokens: int) -> None:
        """Raises for a session that did not finish its turn on the model it was given."""
        role, model = request.role, request.model
        if stream.outside:
            raise Stop(
                EXIT_ERROR,
                "%s session used a tool that codex's sandbox does not hold (%s) and was stopped; "
                "its answer is not used; raw output saved to %s"
                % (role, one_line(stream.outside), request.raw_path),
                tokens=tokens,
            )
        if stream.rerouted:
            text = "codex moved the session to another model (%s)" % one_line(stream.rerouted)
            raise ModelUnavailable(role, model, text, request.raw_path, 0.0)
        if stream.completed and res.returncode == 0:
            return
        detail = one_line(stream.error or res.stderr, 300) or "no error text"
        low = detail.lower()
        if any(words in low for words in LIMIT_WORDS):
            raise UsageLimit(role, model, detail, request.raw_path, 0.0)
        if any(words in low for words in BUSY_WORDS):
            raise ModelBusy(role, model, detail, request.raw_path, 0.0)
        raise Stop(
            EXIT_ERROR,
            session_failed(role, res.returncode, detail, request.raw_path),
            tokens=tokens,
        )


def _missing(folders: List[str]) -> List[str]:
    """The directories to make so that `folders` exist, innermost first."""
    out: List[str] = []
    for folder in folders:
        while folder not in out and not os.path.isdir(folder):
            out.append(folder)
            folder = os.path.dirname(folder)
    return sorted(out, key=len, reverse=True)


def _read_command(path: str) -> List[str]:
    return ["cmd.exe", "/d", "/c", "type", path] if ON_WINDOWS else ["cat", path]


def _copy_command(source: str, target: str) -> List[str]:
    if ON_WINDOWS:
        return ["cmd.exe", "/d", "/c", "copy", "/y", source, target]
    return ["cp", source, target]
