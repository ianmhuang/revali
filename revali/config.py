"""Configuration in three layers, most specific wins:

    defaults.toml (shipped with revali) < ~/.revali/config.toml (user) < revali.toml (project)

Unknown keys are errors in every layer: a typo in a command name must not
silently disable a step. No default value lives in this module; they are all
in defaults.toml, except `config_version`, whose default is CONFIG_VERSION.

One key is in none of the three: `[engines.claude] api_key_env`, which lets a session bill
an API key, is read only from `revali.toml` in the repository's common git directory
(`.git/revali.toml`), so each project switches it on for itself, on this machine.
"""

import os
import re
import sys
import tomllib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from revali import ALL_KINDS, CONFIG_VERSION, V1_PLATFORMS, gitops

TOOL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULTS_FILE = os.path.join(TOOL_ROOT, "defaults.toml")
PROJECT_FILE = "revali.toml"
USER_DIR_ENV = "REVALI_HOME"
SECTIONS = ("project", "review", "validate", "merge", "paths", "pr", "badges", "docs", "engines")
BADGE_KINDS = ("license", "test", "release", "python")  # what `[badges] skip` names, beside tools
# the one key of the repository's local file, and the engine it belongs to
LOCAL_ENGINE, LOCAL_KEY = "claude", "api_key_env"
LOCAL_LABEL = ".git/revali.toml"
DEFAULTS_LABEL = "defaults.toml"
# what `[engines.<name>] api_key_env` may hold: a variable's name. An API key is longer and
# has dashes, so a key pasted there is refused without being echoed.
ENV_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z")
PLATFORM_DEFAULTS_KEY = "platform"  # [validate.platform] in defaults.toml
RUNNERS = ("wsl", "local", "ssh")
USER_TOP_KEYS = ("checklist", "history_path")
RETIRED_USER_KEYS = {"review_model": "[review] model", "validate_model": "[validate] model"}
RETIRED_REVIEW_ENGINES = (
    "prompt",
    "hybrid",
)  # the old meaning of review.engine, now review.strategy


class ConfigError(Exception):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


# Dataclass fields carry types only; values come from defaults.toml.


@dataclass
class PathsCfg:
    state_dir: str = ""
    logs_dir: str = ""
    history_file: str = ""
    write_retry_s: float = 0.0
    archive_dir: str = ""  # where `merge` moves the branch directory; "" = delete it


@dataclass
class EngineCfg:
    name: str = ""
    tiers: List[str] = field(default_factory=list)
    helper_prefix: str = ""
    # the claude engine: the environment variable holding an API key a session that hits
    # the subscription's usage limit runs again on; "" = none. Set from the repository's
    # local file only (local_api_key_env)
    api_key_env: str = ""
    # the level a role's `effort = "auto"` stands for: `tier_effort[<tier>]` for a model on
    # that tier, else `effort`
    effort: str = ""
    tier_effort: Dict[str, str] = field(default_factory=dict)
    # models that left `tiers`: `auto` picks none of them, and `tier_effort` may still name them
    retired_tiers: List[str] = field(default_factory=list)
    # the highest tier `auto` gives the Reviewer; "" = the top of the ladder
    reviewer_top: str = ""
    # environment variables the sessions get although their names say they hold a credential
    # (Engine.withheld)
    keep_env: List[str] = field(default_factory=list)


@dataclass
class ProjectCfg:
    base_branch: str = ""
    release_branch: str = ""  # the branch `revali release` tags; empty = the base branch
    platforms: List[str] = field(default_factory=list)
    lint: str = ""
    format: str = ""
    test_dir: str = ""
    test_file_pattern: str = ""
    test_guide: str = ""
    change_source: str = ""
    context_files: List[str] = field(default_factory=list)
    config_version: int = CONFIG_VERSION


@dataclass
class ReviewCfg:
    engine: str = ""
    strategy: str = ""
    model: str = ""
    fallback_model: str = ""
    effort: str = ""
    max_fixes: int = 0
    max_diff_lines: int = 0
    small_max_lines: int = 0
    budget_usd: float = 0.0
    budget_tokens: int = 0  # 0 = none; for an engine that reports tokens but no price
    checklist: str = ""
    checklist_builtin: str = ""
    prompt: str = ""
    schema: str = ""
    timeout_min: int = 0
    exclude: List[str] = field(default_factory=list)
    security_paths: List[str] = field(default_factory=list)
    doc_roots: List[str] = field(default_factory=list)  # roots of the documentation graph
    doc_map_max: int = 0  # documents the prompt's map of the documentation lists at most
    tests: str = ""  # where the reviewer's tests go: "commit" (into the branch) | "archive"
    # (kept under <state_dir>/<branch>/tests/, never committed)
    # every session revali starts (Reviewer, diagnosis, doc audit): load the user's own agent
    # settings and instructions (true), or the project's only (false)
    user_context: bool = False
    cache_ttl: str = ""  # the prompt cache those sessions write: "5m" | "default" (the engine's)
    # the author's AC self-check (<state_dir>/<branch>/selfcheck.md): required before round 1
    # (true), or checked only when the author wrote one (false); changes under
    # selfcheck_min_lines lines and `kind: docs` are exempt
    selfcheck: bool = False
    selfcheck_min_lines: int = 0


TESTS_MODES = ("commit", "archive")
CACHE_TTLS = ("5m", "default")


@dataclass
class PlatformCfg:
    name: str = ""
    runner: str = ""
    distro: str = ""
    host: str = ""
    network: bool = False
    command_timeout_min: int = 0
    connect_timeout_s: int = 0
    transfer_timeout_min: int = 0
    wsl_retries: int = 0  # wsl only: retries of a call that failed with a transient error
    wsl_retry_wait_s: float = 0.0
    wsl_transient_errors: List[str] = field(default_factory=list)
    max_procs: int = 0  # wsl and ssh: `ulimit -u` in the sandbox (a per-user total); 0 = none
    sandbox_dir: str = ""
    setup: str = ""
    build: str = ""
    test: str = ""
    new_test: str = ""
    check_name: str = ""


@dataclass
class ValidateCfg:
    engine: str = ""
    model: str = ""
    fallback_model: str = ""
    effort: str = ""
    budget_usd: float = 0.0
    budget_tokens: int = 0  # 0 = none; for an engine that reports tokens but no price
    prompt: str = ""
    schema: str = ""
    reuse_baseline: bool = False  # skip `test` when only reviewer test commits followed it
    parallel_baseline: bool = False  # run the baseline alongside the PR stage and round 1 review
    rerun_on_base: bool = False  # on a new_test FAIL, rerun the reviewer's files on the base tip
    issue_on: bool = False  # open a GitHub issue when a failure is diagnosed as a pre-existing bug
    issue_assignee: str = ""  # "author" (the PR author's gh login) or "" (nobody)
    issue_template: str = ""  # empty = templates/issue.md shipped with revali
    # suite test files that run next to the reviewer's tests in every validation
    guard_tests: List[str] = field(default_factory=list)
    platforms: dict = field(default_factory=dict)  # name -> PlatformCfg


@dataclass
class MergeCfg:
    auto_merge: bool = False
    method: str = ""
    wait_for_checks: bool = False
    checks_timeout_min: int = 0
    # CI checks that must be reported as passed; a skipped or absent one is waited for
    required_checks: List[str] = field(default_factory=list)


@dataclass
class PrCfg:
    # the labels revali manages on its PRs (adds the wanted one, removes the others);
    # empty = revali leaves labels alone
    release_labels: List[str] = field(default_factory=list)
    kind_labels: dict = field(default_factory=dict)  # change.md kind -> one of release_labels
    # the release notes sections `revali release` folds into a <details> block
    collapse_headings: List[str] = field(default_factory=list)


@dataclass
class BadgesCfg:
    check: bool = False  # preflight and the first release name the badges that do not match
    skip: List[str] = field(default_factory=list)  # BADGE_KINDS or tools, in any case
    tools: List[str] = field(default_factory=list)  # AI tools the project wants a badge for


@dataclass
class DocsCfg:
    check: bool = False  # preflight names new text in Markdown files that is too long to read


@dataclass
class Config:
    project: ProjectCfg
    review: ReviewCfg
    validate: ValidateCfg
    merge: MergeCfg
    paths: PathsCfg
    engines: Dict[str, EngineCfg]
    pr: PrCfg = field(default_factory=PrCfg)
    badges: BadgesCfg = field(default_factory=BadgesCfg)
    docs: DocsCfg = field(default_factory=DocsCfg)
    path: str = ""
    warnings: List[str] = field(default_factory=list)

    def engine_for(self, role: str) -> EngineCfg:
        """role: 'review' or 'validate'."""
        name = self.review.engine if role == "review" else self.validate.engine
        return self.engines[name]

    def foreign_ladders(self, engine_name: str) -> List[List[str]]:
        """The tiers of every engine except the named one."""
        return [list(e.tiers) for n, e in self.engines.items() if n != engine_name]


def listed_label(labels: List[str], name) -> str:
    """`name` as `labels` spells it, compared in any case as GitHub compares label names;
    "" when it is not listed (or not a string)."""
    if not isinstance(name, str):
        return ""
    wanted = name.strip().lower()
    for label in labels:
        if isinstance(label, str) and label.lower() == wanted:
            return label
    return ""


def release_problem(cfg: Config, doc) -> str:
    """The problem with change.md's `release:` field, "" when it is unset or names a label of
    `[pr] release_labels` (in any case). Preflight refuses on it; `revali merge` reads
    change.md without preflight, and the file is untracked, so `pr.sync_labels` checks it
    again and leaves the labels alone."""
    release = (getattr(doc, "release", "") or "").strip()
    if not release or listed_label(cfg.pr.release_labels, release):
        return ""
    return "change.md: release '%s' is not one of [pr] release_labels (%s)" % (
        release,
        ", ".join(cfg.pr.release_labels) or "empty: labels off",
    )


def release_label(cfg: Config, doc) -> str:
    """The release label a PR for change.md `doc` carries, spelled as `[pr] release_labels`
    spells it: its `release` field, else `[pr] kind_labels` for its kind; "" when neither
    gives one, when `release` is not a listed label (`release_problem`), or when
    `release_labels` is empty (the feature is off)."""
    if not cfg.pr.release_labels or release_problem(cfg, doc):
        return ""
    release = (getattr(doc, "release", "") or "").strip()
    return listed_label(cfg.pr.release_labels, release or cfg.pr.kind_labels.get(doc.kind, ""))


def listed_platform(cfg: Config, name: str = "") -> PlatformCfg:
    """The `[validate.<name>]` table, the first listed platform's without a name: an outcome
    carries a platform name only when several are listed, so this is the platform it ran on."""
    return cfg.validate.platforms[name or cfg.project.platforms[0]]


@dataclass
class UserConfig:
    checklist: str = ""
    history_path: str = ""
    path: str = ""
    sections: dict = field(default_factory=dict)  # raw [section] tables for layering


def user_home() -> str:
    return os.environ.get(USER_DIR_ENV) or os.path.join(os.path.expanduser("~"), ".revali")


def archive_root(paths: PathsCfg) -> str:
    """The directory `revali merge` and `revali archive` move branch directories under:
    [paths] archive_dir with `~` expanded, relative to the user directory (`~/.revali/`,
    `REVALI_HOME`) unless absolute; "" when the key is empty, which means delete instead of
    archive."""
    value = paths.archive_dir.strip()
    if not value:
        return ""
    value = os.path.expanduser(value)
    return os.path.normpath(value if os.path.isabs(value) else os.path.join(user_home(), value))


def tool_file(configured: str, repo_root: str, *default_parts: str) -> str:
    """A configurable file: empty = the one shipped with revali, else relative to the repo."""
    if configured:
        return configured if os.path.isabs(configured) else os.path.join(repo_root, configured)
    return os.path.join(TOOL_ROOT, *default_parts)


# ---- filling dataclasses ----------------------------------------------------


def _type_problem(current, value) -> str:
    if isinstance(current, bool):
        return "" if isinstance(value, bool) else "must be true/false"
    if isinstance(current, int):
        return (
            "" if isinstance(value, int) and not isinstance(value, bool) else "must be an integer"
        )
    if isinstance(current, float):
        return (
            ""
            if isinstance(value, (int, float)) and not isinstance(value, bool)
            else "must be a number"
        )
    if isinstance(current, str):
        return "" if isinstance(value, str) else "must be a string"
    if isinstance(current, list):
        return "" if isinstance(value, list) else "must be a list"
    if isinstance(current, dict):
        return "" if isinstance(value, dict) else "must be a table"
    return ""


def _fill(
    dc_type, data: dict, section: str, problems: list, type_errors: Optional[list] = None, **fixed
):
    """Instantiate a dataclass from a dict, rejecting unknown keys and wrong types.
    Type mismatches are also appended to `type_errors` when given."""
    obj = dc_type(**fixed)
    known = {f.name for f in obj.__dataclass_fields__.values()}
    for key, value in data.items():
        if key not in known or key in fixed:
            problems.append("%s: unknown key '%s'" % (section, key))
            continue
        why = _type_problem(getattr(obj, key), value)
        if why:
            problems.append("%s.%s %s" % (section, key, why))
            if type_errors is not None:
                type_errors.append("%s.%s" % (section, key))
            continue
        setattr(obj, key, value)
    return obj


def _split_validate(vdata: dict):
    """[validate] scalar keys and its [validate.<name>] sub-tables."""
    scalars = {k: v for k, v in vdata.items() if not isinstance(v, dict)}
    tables = {k: v for k, v in vdata.items() if isinstance(v, dict)}
    return scalars, tables


def _check_layer(sections: dict, label: str, problems: list) -> List[str]:
    """Every layer must use known sections and keys, checked against the dataclasses.
    Returns the keys whose value had the wrong type."""
    bad: List[str] = []
    for name in sections:
        if name not in SECTIONS:
            problems.append("%s: unknown section [%s]" % (label, name))
    _fill(ProjectCfg, sections.get("project", {}), "%s: project" % label, problems, bad)
    _fill(ReviewCfg, sections.get("review", {}), "%s: review" % label, problems, bad)
    _fill(MergeCfg, sections.get("merge", {}), "%s: merge" % label, problems, bad)
    _fill(PathsCfg, sections.get("paths", {}), "%s: paths" % label, problems, bad)
    _fill(PrCfg, sections.get("pr", {}), "%s: pr" % label, problems, bad)
    _fill(BadgesCfg, sections.get("badges", {}), "%s: badges" % label, problems, bad)
    _fill(DocsCfg, sections.get("docs", {}), "%s: docs" % label, problems, bad)
    scalars, tables = _split_validate(sections.get("validate", {}))
    _fill(ValidateCfg, scalars, "%s: validate" % label, problems, bad)
    for pname, table in tables.items():
        _fill(PlatformCfg, table, "%s: validate.%s" % (label, pname), problems, bad, name=pname)
    for ename, table in sections.get("engines", {}).items():
        if not isinstance(table, dict):
            problems.append("%s: engines.%s must be a table" % (label, ename))
            continue
        if LOCAL_KEY in table and (table[LOCAL_KEY] or label != DEFAULTS_LABEL):
            # the value is not repeated: it may be the key itself
            problems.append(
                "%s: engines.%s.%s is not read from this file: an API key is switched on per "
                "project, with [engines.%s] %s in the project's %s (docs/configuration/api-key.md)"
                % (label, ename, LOCAL_KEY, LOCAL_ENGINE, LOCAL_KEY, LOCAL_LABEL)
            )
            table = {k: v for k, v in table.items() if k != LOCAL_KEY}
        _fill(EngineCfg, table, "%s: engines.%s" % (label, ename), problems, bad, name=ename)
    return bad


def merge_layers(*layers: dict) -> dict:
    """Section-wise overlay of raw TOML dicts, earlier layers first.

    Every [validate.<name>] table starts from [validate.platform] merged across
    all layers, then takes the per-platform tables in layer order; so a later
    layer's [validate.platform] still reaches a platform an earlier layer named.
    [engines.<name>] tables layer per engine."""
    merged = {
        "project": {},
        "review": {},
        "validate": {},
        "merge": {},
        "paths": {},
        "pr": {},
        "badges": {},
        "docs": {},
        "engines": {},
        "_platforms": {},
    }
    platform_defaults: dict = {}
    platform_layers: List[Tuple[str, dict]] = []
    for layer in layers:
        if not layer:
            continue
        for name in ("project", "review", "merge", "paths", "pr", "badges", "docs"):
            merged[name].update(layer.get(name, {}))
        scalars, tables = _split_validate(layer.get("validate", {}))
        merged["validate"].update(scalars)
        if PLATFORM_DEFAULTS_KEY in tables:
            platform_defaults.update(tables.pop(PLATFORM_DEFAULTS_KEY))
        platform_layers.extend(tables.items())
        for ename, table in layer.get("engines", {}).items():
            if isinstance(table, dict):
                base = merged["engines"].get(ename, {})
                base.update(table)
                merged["engines"][ename] = base
    for pname, table in platform_layers:
        base = merged["_platforms"].get(pname) or dict(platform_defaults)
        base.update(table)
        merged["_platforms"][pname] = base
    merged["_platform_defaults"] = platform_defaults
    return merged


def _effort_level(value) -> bool:
    """An effort level an engine table may name: a non-empty string other than "auto"."""
    return isinstance(value, str) and bool(value.strip()) and value.strip().lower() != "auto"


def _repo_relative(value) -> bool:
    """A non-empty relative path with no `..` component, in either separator."""
    if not isinstance(value, str) or not value.strip():
        return False
    if os.path.isabs(value) or value.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", value):
        return False
    return ".." not in re.split(r"[\\/]", value)


def _plain_dir(value: str) -> str:
    """`value` "/" separated, without empty or `.` parts: `./tests/` and `tests\\` are
    `tests`, `.` is empty."""
    return "/".join(p for p in re.split(r"[\\/]", value) if p not in ("", "."))


def _repo_path(value) -> str:
    """`value` as a "/" separated path inside the repository without `.` parts, or "" when
    it is not one: not a string, absolute, through `..`, nothing but `.` parts, or a part
    with surrounding spaces (`tests ` would match no path)."""
    if not _repo_relative(value):
        return ""
    if any(p != p.strip() for p in re.split(r"[\\/]", value)):
        return ""
    return _plain_dir(value)


def _single_component(value: str) -> bool:
    return bool(value) and value not in (".", "..") and "/" not in value and "\\" not in value


def _badges_problems(badges: BadgesCfg) -> List[str]:
    """`[badges]`: tools whose name can stand in a badge, `skip` only what there is to skip."""
    problems = []
    for tool in badges.tools:
        fits = isinstance(tool, str) and tool == tool.strip() and tool.lower() not in BADGE_KINDS
        if not fits or not re.fullmatch(r"[^\[\]|\x00-\x1f]+", tool):
            problems.append(
                "badges.tools must list names of tools as a badge shows them, without brackets, "
                "'|' or surrounding spaces, and none of %s (got %r)"
                % (", ".join(BADGE_KINDS), tool)
            )
    if not all(isinstance(name, str) for name in badges.skip):
        problems.append("badges.skip must list names")
    return problems


def unknown_skips(badges: BadgesCfg) -> List[str]:
    """A name in `[badges] skip` that skips nothing: a typo, or a tool only another user's
    configuration names, so it is said and stops nothing."""
    known = BADGE_KINDS + tuple(tool.lower() for tool in badges.tools)
    return [
        "badges.skip names %s, which is not one of %s or a tool in badges.tools; it skips nothing"
        % (name, ", ".join(BADGE_KINDS))
        for name in badges.skip
        if name.lower() not in known
    ]


def _pr_problems(pr: PrCfg) -> List[str]:
    """`[pr]`: each release label a name gh can take in a comma-separated `--remove-label`;
    each `kind_labels` entry a change.md kind mapped to one of them. With `release_labels`
    empty the feature is off and `kind_labels` is not checked."""
    problems = []
    seen = set()
    for name in pr.release_labels:
        if not isinstance(name, str) or not name.strip() or "," in name or name != name.strip():
            problems.append(
                "pr.release_labels must list label names without commas or surrounding "
                "spaces (got %r)" % (name,)
            )
        elif name.lower() in seen:
            problems.append(
                "pr.release_labels lists '%s' more than once (label names compare in any case)"
                % name
            )
        else:
            seen.add(name.lower())
    for heading in pr.collapse_headings:
        if (
            not isinstance(heading, str)
            or not heading.strip()
            or "\n" in heading
            or heading != heading.strip()
            or heading.startswith("#")
        ):
            problems.append(
                "pr.collapse_headings must list category titles of release.yml, each one "
                "non-empty line without a leading '#' or surrounding spaces (got %r)" % (heading,)
            )
    if not pr.release_labels:
        return problems
    for kind, label in pr.kind_labels.items():
        if kind not in ALL_KINDS:
            problems.append(
                "pr.kind_labels.%s: '%s' is not a change.md kind (%s)"
                % (kind, kind, ", ".join(ALL_KINDS))
            )
        elif not listed_label(pr.release_labels, label):
            # the default table names minor, patch and docs, so a layer that drops one of
            # them from the list alone meets this error for a key it never wrote
            problems.append(
                "pr.kind_labels.%s: %r is not one of pr.release_labels (%s); a layer that "
                "drops a label kind_labels maps to sets kind_labels too"
                % (kind, label, ", ".join(str(n) for n in pr.release_labels))
            )
    return problems


# ---- loading ----------------------------------------------------------------

_DEFAULTS_CACHE: dict = {}


def read_toml_text(path: str) -> str:
    """The text of a TOML file revali reads, which must be UTF-8. A file that is not is a
    ConfigError naming it and where the first bad byte is, as a file that is not valid TOML
    is (a UnicodeDecodeError names no file). A leading BOM, which some Windows editors
    write, is dropped: tomllib rejects it, and revali never writes these files back."""
    with open(path, "rb") as fh:
        data = fh.read()
    try:
        return data.decode("utf-8").removeprefix("\ufeff")
    except UnicodeDecodeError as exc:
        line = data[: exc.start].count(b"\n") + 1
        raise ConfigError(
            [
                "%s: not UTF-8 (line %d: byte 0x%02x); save it as UTF-8"
                % (path, line, data[exc.start])
            ]
        ) from exc


def read_toml(path: str) -> dict:
    """The TOML table of a file revali reads: a ConfigError naming the file when it is not
    UTF-8 (read_toml_text) or not valid TOML."""
    text = read_toml_text(path)
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(["%s: not valid TOML: %s" % (path, exc)]) from exc


def load_defaults(path: str = DEFAULTS_FILE) -> dict:
    if path in _DEFAULTS_CACHE:
        return _DEFAULTS_CACHE[path]
    if not os.path.isfile(path):
        raise ConfigError(["%s is missing; the revali checkout is incomplete" % path])
    data = read_toml(path)
    problems: List[str] = []
    _check_layer(data, DEFAULTS_LABEL, problems)
    if problems:
        raise ConfigError(problems)
    _DEFAULTS_CACHE[path] = data
    return data


def parse_project_config(
    text: str,
    path: str = PROJECT_FILE,
    defaults: Optional[dict] = None,
    user_sections: Optional[dict] = None,
    repo_root: str = "",
) -> Config:
    problems: List[str] = []
    warnings: List[str] = []
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(["%s: not valid TOML: %s" % (path, exc)]) from exc
    defaults = defaults if defaults is not None else load_defaults()
    user_sections = user_sections or {}

    type_errors = _check_layer(user_sections, "user config", problems)
    type_errors += _check_layer(data, path, problems)
    if type_errors:
        # A wrong-typed value leaves the zero value behind; semantic checks on
        # that would only repeat the problem in another wording.
        raise ConfigError(problems)

    # Unknown keys were reported per layer above; fill the merged result
    # quietly so the semantic checks below still run and everything is
    # reported in one pass.
    quiet: List[str] = []
    merged = merge_layers(defaults, user_sections, data)
    project = _fill(ProjectCfg, merged["project"], "project", quiet)
    review = _fill(ReviewCfg, merged["review"], "review", quiet)
    merge = _fill(MergeCfg, merged["merge"], "merge", quiet)
    paths = _fill(PathsCfg, merged["paths"], "paths", quiet)
    pr = _fill(PrCfg, merged["pr"], "pr", quiet)
    badges = _fill(BadgesCfg, merged["badges"], "badges", quiet)
    docs = _fill(DocsCfg, merged["docs"], "docs", quiet)
    validate = _fill(ValidateCfg, merged["validate"], "validate", quiet)
    for pname, table in merged["_platforms"].items():
        validate.platforms[pname] = _fill(
            PlatformCfg, table, "validate.%s" % pname, quiet, name=pname
        )
    engines = {}
    for ename, table in merged["engines"].items():
        engines[ename] = _fill(EngineCfg, table, "engines.%s" % ename, quiet, name=ename)

    # Semantic checks.
    if project.config_version != CONFIG_VERSION:
        problems.append(
            "project.config_version is %s, this revali expects %d"
            % (project.config_version, CONFIG_VERSION)
        )
    if not project.platforms:
        problems.append("project.platforms must list at least one platform")
    for name in project.platforms:
        if name not in V1_PLATFORMS:
            problems.append(
                "platform '%s' is not supported in this version (v1.0: %s)"
                % (name, ", ".join(V1_PLATFORMS))
            )
            continue
        plat = validate.platforms.get(name)
        if plat is None:
            problems.append("missing [validate.%s] section for listed platform" % name)
            continue
        if not plat.new_test.strip():
            problems.append("validate.%s.new_test is required (how to run test_dir)" % name)
        if plat.runner not in RUNNERS:
            problems.append("validate.%s.runner must be one of %s" % (name, ", ".join(RUNNERS)))
            continue
        if name == "windows" and plat.runner == "wsl":
            problems.append(
                'validate.windows.runner cannot be "wsl": WSL runs Linux; use "local" on a '
                'Windows host or "ssh" to a Windows machine'
            )
        if name == "windows" and plat.runner == "local" and os.name != "nt":
            problems.append(
                'validate.windows.runner = "local" needs a Windows host; this host is %s'
                % sys.platform
            )
        if plat.runner == "ssh" and not plat.host.strip():
            problems.append(
                "validate.%s.host is required for the ssh runner "
                "(an ssh destination or a ~/.ssh/config alias)" % name
            )
        if plat.runner in ("wsl", "ssh") and not plat.sandbox_dir.strip():
            problems.append(
                "validate.%s.sandbox_dir must not be empty for the %s runner" % (name, plat.runner)
            )
        if plat.runner == "ssh" and any(ch.isspace() for ch in plat.sandbox_dir.strip()):
            problems.append(
                "validate.%s.sandbox_dir must not contain whitespace for the ssh runner" % name
            )
        if plat.runner == "ssh" and (plat.connect_timeout_s <= 0 or plat.transfer_timeout_min <= 0):
            problems.append(
                "validate.%s.connect_timeout_s and transfer_timeout_min must be positive" % name
            )
        if plat.wsl_retries < 0:
            problems.append("validate.%s.wsl_retries must be >= 0" % name)
        if plat.wsl_retry_wait_s < 0:
            problems.append("validate.%s.wsl_retry_wait_s must be >= 0" % name)
        if plat.max_procs < 0:
            problems.append("validate.%s.max_procs must be >= 0 (0 = no limit)" % name)
        if not all(isinstance(p, str) and p.strip() for p in plat.wsl_transient_errors):
            problems.append("validate.%s.wsl_transient_errors must list non-empty strings" % name)
    for role, cfg in (("review", review), ("validate", validate)):
        if role == "review" and cfg.engine in RETIRED_REVIEW_ENGINES and cfg.engine not in engines:
            problems.append(
                "%s.engine '%s' is now %s.strategy; engine names the CLI: use engine = \"claude\""
                % (role, cfg.engine, role)
            )
        elif cfg.engine not in engines:
            problems.append(
                "%s.engine '%s' is unknown (available: %s)"
                % (role, cfg.engine, ", ".join(sorted(engines)) or "none")
            )
    for ename, eng in engines.items():
        if not eng.tiers:
            problems.append("engines.%s.tiers must list at least one tier" % ename)
        if eng.effort and not _effort_level(eng.effort):
            problems.append('engines.%s.effort must name an effort level, not "auto"' % ename)
        if not all(isinstance(n, str) and ENV_NAME_RE.match(n) for n in eng.keep_env):
            # the entry is not repeated: it may be the credential itself
            problems.append(
                "engines.%s.keep_env must list names of environment variables (a letter or "
                "underscore, then letters, digits or underscores, at most 64)" % ename
            )
        if eng.reviewer_top and eng.reviewer_top not in eng.tiers:
            if any(
                "reviewer_top" in layer.get("engines", {}).get(ename, {})
                for layer in (user_sections, data)
            ):
                problems.append(
                    "engines.%s.reviewer_top is %s, which is not one of its tiers (%s)"
                    % (ename, eng.reviewer_top, ", ".join(eng.tiers))
                )
            else:
                # revali's own default, and the user replaced the ladder it names a tier of
                eng.reviewer_top = ""
        for tier, level in eng.tier_effort.items():
            if tier not in eng.tiers and tier not in eng.retired_tiers:
                problems.append(
                    "engines.%s.tier_effort names %s, which is not one of its tiers (%s)"
                    % (ename, tier, ", ".join(eng.tiers))
                )
            if not _effort_level(level):
                problems.append(
                    'engines.%s.tier_effort.%s must name an effort level (not empty, not "auto")'
                    % (ename, tier)
                )
    if review.strategy != "prompt":
        problems.append(
            "review.strategy '%s' is not available in this version (use 'prompt')" % review.strategy
        )
    if project.change_source != "manual":
        problems.append(
            "project.change_source '%s' is not available in this version" % project.change_source
        )
    if review.max_fixes < 0:
        problems.append("review.max_fixes must be >= 0")
    for role, cfg in (("review", review), ("validate", validate)):
        if cfg.budget_tokens < 0:
            problems.append("%s.budget_tokens must be >= 0 (0 = no token budget)" % role)
    if review.doc_map_max < 0:
        problems.append("review.doc_map_max must be >= 0 (0 = no map)")
    if review.selfcheck_min_lines < 0:
        problems.append("review.selfcheck_min_lines must be >= 0 (0 = every change)")
    for root in review.doc_roots:
        if not _repo_relative(root):
            problems.append(
                "review.doc_roots must list paths inside the repository, relative to its root "
                "(got %r)" % root
            )
    if review.cache_ttl not in CACHE_TTLS:
        problems.append(
            "review.cache_ttl must be %s (got %r)"
            % (" or ".join('"%s"' % t for t in CACHE_TTLS), review.cache_ttl)
        )
    if review.tests not in TESTS_MODES:
        problems.append(
            "review.tests must be %s (got %r)"
            % (" or ".join('"%s"' % m for m in TESTS_MODES), review.tests)
        )
    elif review.tests == "archive" and not paths.archive_dir.strip():
        problems.append(
            'review.tests = "archive" needs a non-empty paths.archive_dir: the archived tests '
            "would be deleted with the branch directory at merge"
        )
    if merge.method not in ("squash", "merge", "rebase"):
        problems.append("merge.method must be squash, merge or rebase")
    # names compare exactly, so one with a space at either end would be waited for in vain
    if not all(
        isinstance(name, str) and name and name == name.strip() for name in merge.required_checks
    ):
        problems.append(
            "merge.required_checks must list check names, each a non-empty string without "
            "surrounding spaces (got %r)" % (merge.required_checks,)
        )
    if merge.required_checks and not merge.wait_for_checks:
        problems.append(
            "merge.required_checks names checks to wait for, but merge.wait_for_checks is false: "
            "set wait_for_checks = true, or required_checks = []"
        )
    if validate.issue_assignee not in ("author", ""):
        problems.append(
            'validate.issue_assignee must be "author" or "" (got %r)' % validate.issue_assignee
        )
    guards = []
    for entry in validate.guard_tests:
        path = _repo_path(entry)
        if not path:
            problems.append(
                "validate.guard_tests must list files inside the repository, relative to its "
                "root (got %r)" % (entry,)
            )
        elif path not in guards:
            guards.append(path)
    validate.guard_tests = guards
    for name in sorted({p for p in project.platforms if project.platforms.count(p) > 1}):
        problems.append("project.platforms lists '%s' more than once" % name)
    if merge.auto_merge:
        warnings.append("merge.auto_merge is ignored in this version; merges stay manual")
        merge.auto_merge = False
    if _repo_path(project.test_dir):
        # one spelling for every `under_test_dir` caller, the prompt and the write permission
        project.test_dir = _repo_path(project.test_dir)
    else:
        problems.append(
            "project.test_dir must be a directory inside the repository, relative to its root "
            "(got %r)" % project.test_dir
        )
    if "{topic}" not in project.test_file_pattern:
        problems.append("project.test_file_pattern must contain {topic}")
    if not _single_component(paths.state_dir):
        problems.append(
            "paths.state_dir must be a single directory name (got %r)" % paths.state_dir
        )
    if not _single_component(paths.logs_dir):
        problems.append("paths.logs_dir must be a single directory name (got %r)" % paths.logs_dir)
    if not _single_component(paths.history_file):
        problems.append(
            "paths.history_file must be a single file name (got %r)" % paths.history_file
        )
    problems.extend(_pr_problems(pr))
    problems.extend(_badges_problems(badges))
    if "history_file" in data.get("paths", {}):
        problems.append(
            "paths.history_file is a user-level key (~/.revali/config.toml), not a project one"
        )
    if repo_root:
        for key, value in (
            ("review.prompt", review.prompt),
            ("review.schema", review.schema),
            ("review.checklist_builtin", review.checklist_builtin),
            ("validate.prompt", validate.prompt),
            ("validate.schema", validate.schema),
            ("validate.issue_template", validate.issue_template),
        ):
            if value and not os.path.isfile(tool_file(value, repo_root)):
                problems.append("%s: file not found: %s" % (key, value))

    if problems:
        raise ConfigError(problems)
    warnings.extend(unknown_skips(badges))
    return Config(
        project=project,
        review=review,
        validate=validate,
        merge=merge,
        paths=paths,
        engines=engines,
        pr=pr,
        badges=badges,
        docs=docs,
        path=path,
        warnings=warnings,
    )


def local_config_path(repo_root: str) -> str:
    """The repository's local file: `revali.toml` in the git directory its worktrees share,
    which git never tracks or lists; "" outside a repository."""
    common = gitops.common_dir(repo_root)
    return os.path.join(common, PROJECT_FILE) if common else ""


def read_local_config(path: str) -> str:
    """The name `[engines.claude] api_key_env` gives in a local file, "" for none. Anything
    else in the file is a ConfigError, and no message repeats the key's value."""
    try:
        data = read_toml(path)
    except OSError as exc:
        raise ConfigError(["%s: cannot be read (%s)" % (path, exc.strerror or exc)]) from exc
    only = "%s: unknown key '%%s'; this file holds [engines.%s] %s and nothing else" % (
        path.replace("%", "%%"),
        LOCAL_ENGINE,
        LOCAL_KEY,
    )
    problems = [only % name for name in data if name != "engines"]
    tables = data.get("engines", {})
    if not isinstance(tables, dict):
        raise ConfigError(problems + ["%s: engines must be a table" % path])
    problems += [only % ("engines.%s" % name) for name in tables if name != LOCAL_ENGINE]
    table = tables.get(LOCAL_ENGINE, {})
    if not isinstance(table, dict):
        raise ConfigError(problems + ["%s: engines.%s must be a table" % (path, LOCAL_ENGINE)])
    problems += [only % name for name in table if name != LOCAL_KEY]
    value = table.get(LOCAL_KEY, "")
    where = "%s: engines.%s.%s" % (path, LOCAL_ENGINE, LOCAL_KEY)
    if not isinstance(value, str):
        problems.append("%s must be a string" % where)
    elif value and not ENV_NAME_RE.match(value):
        # a key pasted in place of its variable's name must not reach the logs (PR #137
        # round 1 F1)
        problems.append(
            "%s must be the name of an environment variable (a letter or underscore, then "
            "letters, digits or underscores, at most 64), not the key itself" % where
        )
    if problems:
        raise ConfigError(problems)
    return value


def local_api_key_env(repo_root: str) -> str:
    """The environment variable whose API key this repository's sessions may use, "" when its
    local file is absent or names none."""
    path = local_config_path(repo_root)
    return read_local_config(path) if path and os.path.isfile(path) else ""


def load_project_config(
    repo_root: str, user_cfg: Optional[UserConfig] = None, local: bool = True
) -> Config:
    """The layered config with the API key switch of the repository's local file; `local` =
    False leaves that file unread."""
    path = os.path.join(repo_root, PROJECT_FILE)
    if not os.path.isfile(path):
        raise ConfigError(
            ["%s not found in %s (copy templates/revali.toml)" % (PROJECT_FILE, repo_root)]
        )
    if user_cfg is None:
        user_cfg = load_user_config()
    key_env, problems = "", []
    if local:
        try:
            key_env = local_api_key_env(repo_root)
        except ConfigError as exc:
            problems = exc.problems
    try:
        cfg = parse_project_config(
            read_toml_text(path), path, user_sections=user_cfg.sections, repo_root=repo_root
        )
    except ConfigError as exc:
        raise ConfigError(exc.problems + problems) from exc
    if problems:
        raise ConfigError(problems)
    cfg.engines[LOCAL_ENGINE].api_key_env = key_env
    return cfg


def load_badges_config(repo_root: str) -> BadgesCfg:
    """`[badges]` for a repository, also for one without a revali.toml: the user's and
    revali's own values then."""
    user = load_user_config()
    if os.path.isfile(os.path.join(repo_root, PROJECT_FILE)):
        return load_project_config(repo_root, user, local=False).badges
    merged = merge_layers(load_defaults(), user.sections)
    badges = _fill(BadgesCfg, merged["badges"], "badges", [])
    problems = _badges_problems(badges)
    if problems:
        raise ConfigError(problems)
    return badges


def load_user_config() -> UserConfig:
    path = os.path.join(user_home(), "config.toml")
    if not os.path.isfile(path):
        return UserConfig(path=path)
    data = read_toml(path)
    problems: List[str] = []
    cfg = UserConfig(path=path)
    for key, value in data.items():
        if key in RETIRED_USER_KEYS:
            problems.append("user config: '%s' moved to %s" % (key, RETIRED_USER_KEYS[key]))
        elif key in USER_TOP_KEYS:
            if not isinstance(value, str):
                problems.append("user config: %s must be a string" % key)
            else:
                setattr(cfg, key, value)
        elif isinstance(value, dict):
            cfg.sections[key] = value
        else:
            problems.append("user config: unknown key '%s'" % key)
    _check_layer(cfg.sections, "user config", problems)
    if problems:
        raise ConfigError(problems)
    if cfg.checklist and not os.path.isabs(cfg.checklist):
        cfg.checklist = os.path.join(user_home(), cfg.checklist)
    return cfg


def paths_for(repo_root: str) -> PathsCfg:
    """The [paths] table for a repo: from its config when it loads; else the raw [paths]
    tables of the user's config.toml and then revali.toml, each skipped when its file does
    not parse, over the defaults (so a broken config still points at the right state dir,
    and `merge` still archives where the user or project said). Used by commands that must
    find the state directory before a full config is required. The repository's local file
    holds no paths, so it is not read and a broken one changes nothing here."""
    try:
        return load_project_config(repo_root, local=False).paths
    except ConfigError:
        pass
    paths = _fill(PathsCfg, load_defaults().get("paths", {}), "paths", [])
    for file in (os.path.join(user_home(), "config.toml"), os.path.join(repo_root, PROJECT_FILE)):
        for key, value in _raw_paths(file).items():
            if not isinstance(value, str):
                continue
            if key == "archive_dir" or (
                key in ("state_dir", "logs_dir") and _single_component(value)
            ):
                setattr(paths, key, value)
    return paths


def _raw_paths(file: str) -> dict:
    """The [paths] table of a TOML file as written, {} when absent or unreadable (not UTF-8
    or not valid TOML included)."""
    if not os.path.isfile(file):
        return {}
    try:
        table = read_toml(file).get("paths", {})
    except (OSError, ConfigError):
        return {}
    return table if isinstance(table, dict) else {}


def history_path(user_cfg: Optional[UserConfig] = None) -> str:
    """history_path from the user file wins; else [paths] history_file from the user file
    or defaults.toml, under the user directory. The project file has no say (history is
    per machine)."""
    if user_cfg and user_cfg.history_path:
        return user_cfg.history_path
    paths = _fill(PathsCfg, load_defaults().get("paths", {}), "paths", [])
    if user_cfg:
        name = user_cfg.sections.get("paths", {}).get("history_file")
        if name is not None:
            if not isinstance(name, str) or not _single_component(name):
                raise ConfigError(
                    [
                        "user config: paths.history_file must be a single file name (got %r)"
                        % (name,)
                    ]
                )
            paths.history_file = name
    return os.path.join(user_home(), paths.history_file)
