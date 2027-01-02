"""Preflight: everything that must be true before a branch is pushed for review.

Cheap, local checks first; gh calls after; lint last. Onboarding problems
(config, change.md) are collected and reported together so the author fixes
them in one pass instead of one per run.
"""

import os
import re
from dataclasses import dataclass, field
from typing import FrozenSet, List, Optional, Sequence, Tuple

from revali import (
    EXIT_ACTION,
    EXIT_ERROR,
    V1_KINDS,
    changedoc,
    doclength,
    gitops,
    linewidth,
    models,
    selfcheck,
    testedits,
)
from revali.build import build
from revali.config import (
    Config,
    ConfigError,
    UserConfig,
    load_project_config,
    load_user_config,
    paths_for,
    release_label,
    release_problem,
    tool_file,
)
from revali.procs import ProcError, ProcTimeout, run_shell
from revali.runners import wants_files
from revali.secretscan import format_hits, scan_diff
from revali.state import RunLog, owner_alive, read_tree_lock, review_dir, tree_lock_path

DISABLE_ENV = "REVALI_DISABLE"


class Stop(Exception):
    """Abort the pipeline with an exit code and a message for the author."""

    def __init__(
        self,
        exit_code: int,
        message: str,
        cost: float = 0.0,
        cost_unknown: bool = False,
        tokens: int = 0,
    ):
        self.exit_code = exit_code
        self.message = message
        self.cost = cost  # what a model session spent before it failed; 0.0 when none ran
        # a session in it reported no cost, so `cost` is only the known part (an attempt on
        # the login before a key session that timed out; PR #137 round 2 F7); 0.0 with
        # nothing known reads as unknown too, as before
        self.cost_unknown = cost_unknown
        # tokens a session in it used that its engine cannot price (0 for a priced one)
        self.tokens = tokens
        super().__init__(message)


@dataclass
class Context:
    cwd: str
    repo_root: str = ""
    branch: str = ""
    base: str = ""
    base_ref: str = ""  # ref actually compared against (origin/main or main)
    rdir: str = ""
    cfg: Optional[Config] = None
    user_cfg: Optional[UserConfig] = None
    doc: Optional[changedoc.ChangeDoc] = None
    repo: Optional[gitops.RepoInfo] = None
    login: str = ""
    head_sha: str = ""
    base_sha: str = ""
    diff_lines: int = 0
    changed_files: List[str] = field(default_factory=list)
    excluded_files: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    dry_run: bool = False
    log: Optional[RunLog] = None
    logs: str = ""  # <state_dir>/<branch>/<logs_dir>
    review_prompt: str = ""  # resolved files (project override or the built-in)
    review_schema: str = ""
    builtin_checklist: str = ""
    diagnose_prompt: str = ""
    diagnose_schema: str = ""
    issue_template: str = ""  # body of the issue opened for a pre-existing bug
    reviewer_model: str = ""  # `run --reviewer-model`: this run's reviewer over [review] model

    @property
    def compared(self) -> Tuple[str, str]:
        """The base and the head of this run's change, for gitops: the commits `check_base` saw,
        and the run's own since, so that every step reads the same change even when the base
        moves, and git is asked once. Their names before that."""
        if not (self.base_sha and self.head_sha):
            return self.base_ref, "HEAD"
        return gitops.Commit(self.base_sha, self.base_ref), gitops.Commit(self.head_sha, "HEAD")

    def say(self, msg: str) -> None:
        if self.log:
            self.log.stage("preflight", msg)

    def detail(self, msg: str) -> None:
        if self.log:
            self.log.detail(msg)

    def wsl_retry(self, msg: str) -> None:
        """The runners' `notice`: a wsl retry as a stage line and in the run's retry record."""
        if self.log:
            self.log.wsl_retry(msg)


def check_engines(cfg: Config) -> List[str]:
    """Both roles must name an engine revali implements, and a token budget only for an
    engine that can hold a session to one, before anything is pushed."""
    from revali import engines  # local: engines imports Stop from this module

    problems: List[str] = []
    for role in ("review", "validate"):
        try:
            engine = engines.for_role(cfg, role)
        except ConfigError as exc:
            problems.extend("%s.engine: %s" % (role, p) for p in exc.problems)
            continue
        if getattr(cfg, role).effort.strip().lower() == models.AUTO and not (
            engine.cfg.effort.strip()
        ):
            problems.append(
                '%s.effort is "auto", but [engines.%s] names no effort level for it to stand '
                "for; set %s.effort or engines.%s.effort" % (role, engine.name, role, engine.name)
            )
        budget = getattr(cfg, role).budget_tokens
        if budget > 0 and not engine.token_budget:
            problems.append(
                "%s.budget_tokens is %d, but the %s engine cannot hold a session to a token "
                "budget (it holds it to %s.budget_usd); set %s.budget_tokens = 0"
                % (role, budget, engine.name, role, role)
            )
        elif budget == 0 and not engine.priced:
            problems.append(
                "%s.budget_tokens is 0, but the %s engine reports tokens, not money, so "
                "%s.budget_usd cannot hold its sessions; set %s.budget_tokens to the tokens "
                "one session may use" % (role, engine.name, role, role)
            )
    return problems


def session_scope_problems(ctx: Context) -> List[str]:
    """What the sessions' scope needs before anything is pushed: the user checklist the
    configuration names exists (the user's review rules reach the Reviewer only through it
    when the sessions skip the user's own settings), each engine's own check of what a
    session would lose, and, last, its try of the limits a session relies on. An engine's
    notes go to ctx.notes."""
    from revali import engines  # local: engines imports Stop from this module

    problems: List[str] = []
    user = ctx.user_cfg
    if user and user.checklist and not os.path.isfile(user.checklist):
        problems.append(
            'checklist in %s names %s, which is not a file; fix the path or set checklist = ""'
            % (user.path, user.checklist)
        )
    seen = set()
    for role in ("review", "validate"):
        engine = engines.for_role(ctx.cfg, role)
        if engine.name in seen:
            continue
        seen.add(engine.name)
        found, notes = engine.preflight_problems(ctx.cfg.review.user_context)
        problems.extend(found)
        ctx.notes.extend(notes)
        withheld = engine.withheld_note()
        if withheld:
            ctx.notes.append(withheld)
    if problems:  # the engine itself cannot run; its sessions' models are not asked about
        return problems
    for role, engine, chosen in planned_sessions(ctx):
        cfg = getattr(ctx.cfg, role)
        found, notes = engine.session_problems(
            models.REVIEWER if role == "review" else models.DIAGNOSER,
            chosen.model,
            engine.effort_for(cfg.effort, chosen.model),
            chosen.fallback,
            ctx.cfg.review.cache_ttl,
        )
        # two roles on one engine may say the same thing (a listing that failed, a setting
        # it ignores): each line once
        for line, lines in [(p, problems) for p in found] + [(n, ctx.notes) for n in notes]:
            if line not in lines:
                lines.append(line)
    if problems:
        return problems
    # a run holds the lock itself by now, so this is `preflight` beside a run: a file written
    # into the tree could end up among those the run takes for its reviewer's
    busy = owner_alive(read_tree_lock(tree_lock_path(ctx.repo_root, ctx.cfg.paths.state_dir)))
    for role, writable in (("review", [ctx.cfg.project.test_dir]), ("validate", [])):
        engine = engines.for_role(ctx.cfg, role)
        if engine.tries_in_tree and busy not in (None, os.getpid()):
            note = "%s's sandbox was not tried: a revali run (pid %d) is working in this tree"
            ctx.notes.append(note % (engine.name, busy))
            break
        found = engine.isolation_problems(ctx.repo_root, writable, ctx.cfg.review.user_context)
        problems.extend(p for p in found if p not in problems)
    return problems


def say_api_key(ctx: Context) -> None:
    """Whether a session that hits the usage limit may bill an API key, one line per engine in
    use that can (M3.74): the variable's name, never its value."""
    from revali import engines  # local: engines imports Stop from this module

    used = {e.name: e for e in (engines.for_role(ctx.cfg, r) for r in ("review", "validate"))}
    for engine in used.values():
        status = engine.api_key_status()
        if status:
            ctx.say("API key fallback: %s" % status)


def planned_session(ctx: Context, role: str) -> models.Resolved:
    """The model a role's session runs on, and why (explicit or auto): the one resolution the
    review and validate stages and preflight share. `run --reviewer-model`
    (ctx.reviewer_model) takes the place of `[review] model` for this run, and the reason
    then says so and where it stands against the author's tier."""
    from revali import engines  # local: engines imports Stop from this module

    engine = engines.for_role(ctx.cfg, role)
    cfg = getattr(ctx.cfg, role)
    author = ctx.doc.author_model if ctx.doc else ""
    override = ctx.reviewer_model if role == "review" else ""
    chosen = models.resolve(
        models.REVIEWER if role == "review" else models.DIAGNOSER,
        override or cfg.model,
        cfg.fallback_model,
        author,
        engine.tiers,
        ctx.cfg.foreign_ladders(engine.name),
        reviewer_top=engine.cfg.reviewer_top,
    )
    if override:
        chosen.reason = "--reviewer-model, %s" % models.against_author(
            chosen.model, author, engine.tiers
        )
    return chosen


def planned_sessions(ctx: Context):
    """(role, engine, models.Resolved) for the Reviewer and the diagnosis."""
    from revali import engines  # local: engines imports Stop from this module

    return [
        (role, engines.for_role(ctx.cfg, role), planned_session(ctx, role))
        for role in ("review", "validate")
    ]


def _tail(text: str, lines: int = 30) -> str:
    parts = text.strip().splitlines()
    return "\n".join(parts[-lines:])


def locate(
    cwd: str, base_override: str = "", log: Optional[RunLog] = None, root: str = ""
) -> Context:
    """Steps that need no network: repo, config, branch, review dir. `root` is the repository's
    root when the caller has asked git for it. Raises Stop."""
    ctx = Context(cwd=cwd, log=log)
    if os.environ.get(DISABLE_ENV, "").strip() not in ("", "0", "false"):
        raise Stop(EXIT_ERROR, "%s is set; revali is switched off on this machine" % DISABLE_ENV)

    root = root or gitops.repo_root(cwd) or ""
    if not root:
        raise Stop(EXIT_ERROR, "not inside a git repository: %s" % cwd)
    ctx.repo_root = root

    problems: List[str] = []
    try:
        ctx.user_cfg = load_user_config()
    except ConfigError as exc:
        problems.extend(exc.problems)
    try:
        ctx.cfg = load_project_config(root, ctx.user_cfg or UserConfig())
    except ConfigError as exc:
        problems.extend(exc.problems)

    ctx.branch = gitops.current_branch(root)
    if ctx.branch == "HEAD":
        problems.append("detached HEAD; check out the feature branch first")
    ctx.base = base_override or (ctx.cfg.project.base_branch if ctx.cfg else "")
    paths = ctx.cfg.paths if ctx.cfg else paths_for(root)
    ctx.rdir = review_dir(root, ctx.branch, paths.state_dir)
    ctx.logs = os.path.join(ctx.rdir, paths.logs_dir)
    if ctx.cfg:
        ctx.review_prompt = tool_file(ctx.cfg.review.prompt, root, "prompts", "review.md")
        ctx.review_schema = tool_file(ctx.cfg.review.schema, root, "schemas", "review.schema.json")
        ctx.builtin_checklist = tool_file(
            ctx.cfg.review.checklist_builtin, root, "checklists", "default.md"
        )
        ctx.diagnose_prompt = tool_file(ctx.cfg.validate.prompt, root, "prompts", "diagnose.md")
        ctx.diagnose_schema = tool_file(
            ctx.cfg.validate.schema, root, "schemas", "diagnose.schema.json"
        )
        ctx.issue_template = tool_file(
            ctx.cfg.validate.issue_template, root, "templates", "issue.md"
        )
        problems.extend(check_engines(ctx.cfg))

    doc_path = os.path.join(ctx.rdir, changedoc.FILENAME)
    if not os.path.isfile(doc_path):
        problems.append(
            "%s not found (copy templates/change.md, fill it in)" % os.path.relpath(doc_path, root)
        )
    else:
        ctx.doc = changedoc.load(doc_path)
        problems.extend(changedoc.validate(ctx.doc, V1_KINDS))
        release = release_problem(ctx.cfg, ctx.doc) if ctx.cfg else ""
        if release:
            problems.append(release)

    escape = changedoc.escape_problems(ctx.doc) if ctx.doc else []
    if problems or escape:
        # a setup fault is an error; optional fields the author wrote wrong are theirs to fix
        raise Stop(
            EXIT_ERROR if problems else EXIT_ACTION,
            "before revali can run:\n  - " + "\n  - ".join(problems + escape),
        )
    for warning in ctx.cfg.warnings:
        ctx.notes.append(warning)
    return ctx


def guard_problems(ctx: Context) -> List[str]:
    """`[validate] guard_tests`: each entry a file HEAD holds, and every listed platform's
    new_test a command with `{files}` to add them to. Checked by preflight only, so `reset`
    still runs on a branch whose guard file is gone."""
    guards = ctx.cfg.validate.guard_tests
    if not guards:
        return []
    problems = []
    for path in guards:
        if path not in gitops.committed_under(ctx.repo_root, path):
            problems.append("validate.guard_tests: %s is not a file in HEAD" % path)
    for name in ctx.cfg.project.platforms:
        plat = ctx.cfg.validate.platforms.get(name)
        if plat is not None and not wants_files(plat.new_test):
            problems.append(
                "validate.guard_tests is set but validate.%s.new_test has no {files} to add "
                "them to" % name
            )
    return problems


def dirty_tree_problem(root: str, state_dir: str, tolerate: Sequence[str] = ()) -> str:
    """The clean-tree refusal for `root`, or "" when the tree is clean. Changes under
    `state_dir` never count; `tolerate` lists paths that may be dirty: the reviewer's own
    uncommitted files from a NEEDS_INFO round (state.pending_test_files), which the next
    round commits or removes. Shared by preflight and the detached `run`, so both refuse
    the same tree with the same words."""
    allowed = {p.replace("\\", "/") for p in tolerate}
    dirty = [
        entry
        for entry in gitops.dirty_paths(root, (state_dir + "/",))
        if entry.split(" ", 1)[1].replace("\\", "/") not in allowed
    ]
    if not dirty:
        return ""
    return "working tree is not clean; commit or stash first:\n  " + "\n  ".join(dirty[:20])


def check_tree(ctx: Context, tolerate: Sequence[str] = ()) -> None:
    """Refuse a dirty working tree (see dirty_tree_problem)."""
    problem = dirty_tree_problem(ctx.repo_root, ctx.cfg.paths.state_dir, tolerate)
    if problem:
        raise Stop(EXIT_ERROR, problem)


TRACKED_SHOWN = 20  # files listed in the refusal; the rest are counted


def check_state_dir_untracked(ctx: Context) -> None:
    """Refuse while git tracks anything under the state directory (a forced add, or a base
    that already carries one): revali writes and archives that directory on its own, and a
    tracked copy would reach the base with the next merge. Both the index and HEAD count:
    the clean-tree check skips the state directory, so a removal only staged would pass the
    index alone while the push still carries the files. Runs before any network call."""
    state_dir = ctx.cfg.paths.state_dir
    index = gitops.tracked_under(ctx.repo_root, state_dir)
    head = gitops.committed_under(ctx.repo_root, state_dir)
    tracked = sorted(set(index) | set(head))
    if not tracked:
        return
    staged_removal = len(set(head) - set(index))
    shown = tracked[:TRACKED_SHOWN]
    more = len(tracked) - len(shown)
    if not index:
        # nothing is left in the index, so `git rm --cached` would fail: name it as done and
        # ask for the commit
        fix = "the removal (`git rm -r --cached %s`) is staged but not committed: commit it" % (
            state_dir
        )
    else:
        fix = "remove them from the index with `git rm -r --cached %s` and commit" % state_dir
        if staged_removal:
            fix += " (%d %s out of the index already)" % (
                staged_removal,
                "is" if staged_removal == 1 else "are",
            )
    raise Stop(
        EXIT_ACTION,
        "git tracks %d file(s) under %s/, revali's state directory:\n  %s%s\n"
        "%s; the directory itself belongs in .gitignore (revali adds it there)"
        % (
            len(tracked),
            state_dir,
            "\n  ".join(shown),
            "\n  ... and %d more" % more if more else "",
            fix,
        ),
    )


def check_github(ctx: Context) -> None:
    if not gitops.gh_available():
        raise Stop(EXIT_ERROR, "gh (GitHub CLI) not found on PATH")
    if not gitops.gh_auth_ok(ctx.repo_root, ctx.detail):
        raise Stop(EXIT_ERROR, "gh is not logged in; run: gh auth login")
    try:
        ctx.login = gitops.gh_login(ctx.repo_root, ctx.detail)
        ctx.repo = gitops.gh_repo_info(ctx.repo_root, ctx.detail)
    except gitops.GhError as exc:
        raise Stop(EXIT_ERROR, "GitHub lookup failed: %s" % exc) from exc
    if not ctx.repo.owner or ctx.repo.owner.lower() != ctx.login.lower():
        raise Stop(
            EXIT_ERROR,
            "repo owner is '%s' but you are '%s'; revali only runs on your own repos"
            % (ctx.repo.owner, ctx.login),
        )
    if not ctx.base:
        ctx.base = ctx.repo.default_branch
        if not ctx.base:
            raise Stop(EXIT_ERROR, "cannot determine the base branch; set project.base_branch")
    if ctx.branch == ctx.base:
        raise Stop(
            EXIT_ERROR, "you are on '%s'; revali reviews a feature branch, not the base" % ctx.base
        )


def check_runner(ctx: Context) -> None:
    """The sandbox runner of every listed platform must be reachable before anything is
    pushed, probed in list order (skipped on dry runs). With more than one platform the
    first that cannot start is named (`validate.windows: ...`)."""
    if ctx.dry_run:
        return
    from revali.runners import probe_runner

    names = ctx.cfg.project.platforms
    for name in names:
        problem = probe_runner(
            ctx.cfg.validate.platforms[name], log=ctx.detail, notice=ctx.wsl_retry
        )
        if problem:
            raise Stop(
                EXIT_ERROR, problem if len(names) == 1 else "validate.%s: %s" % (name, problem)
            )


def check_base(ctx: Context) -> None:
    root = ctx.repo_root
    ref = ctx.base
    if gitops.has_remote("origin", root):
        res = gitops.fetch("origin", ctx.base, root, ctx.detail)
        if res.ok:
            ref = "origin/%s" % ctx.base
        else:
            ctx.notes.append(
                "could not fetch origin/%s (tried twice: %s); comparing against local %s"
                % (ctx.base, gitops.first_line(res.text) or "exit %d" % res.returncode, ctx.base)
            )
    base_sha = gitops.rev_parse(ref, root)
    if base_sha is None:
        raise Stop(EXIT_ERROR, "base branch '%s' does not exist" % ref)
    ctx.base_ref = ref
    counts = gitops.behind_and_ahead(ref, "HEAD", root)
    if counts is None or counts[0]:
        raise Stop(
            EXIT_ACTION,
            "branch is behind %s; rebase onto it and run again (the review restarts)" % ref,
        )
    ctx.head_sha = gitops.rev_parse("HEAD", root) or ""
    ctx.base_sha = base_sha
    if not counts[1]:
        raise Stop(EXIT_ERROR, "no commits on this branch beyond %s; nothing to review" % ref)


def test_pattern_glob(ctx: Context) -> str:
    return ctx.cfg.project.test_file_pattern.replace("{topic}", "*")


def review_left_out(ctx: Context) -> Tuple[List[str], FrozenSet[str]]:
    """What the review leaves out, as `gitops.left_out` takes it: the `[review] exclude`
    patterns, and the files this branch adds that match `test_file_pattern` (the reviewer's
    own tests). A file already on the base is reviewed like any other change, an earlier
    change's reviewer test included, whether it is modified, deleted or renamed; so is a
    pattern file git pairs by -M with a base file this branch deletes, even one the
    reviewer wrote on this branch."""
    drop = gitops.added_matching(*ctx.compared, ctx.repo_root, [test_pattern_glob(ctx)])
    return list(ctx.cfg.review.exclude), drop


SIZE_LIST_MAX = 5  # files a refusal over max_diff_lines names in each of its two lists
LEFT_OUT_REASON = {"exclude": "[review] exclude", "drop": "reviewer test"}


def check_diff_size(ctx: Context) -> None:
    cfg = ctx.cfg
    exclude, drop = review_left_out(ctx)
    total = 0
    files = []
    counted: List[Tuple[int, str, str]] = []
    left: List[Tuple[int, str, str]] = []
    for added, deleted, names in gitops.diff_numstat(*ctx.compared, ctx.repo_root):
        path = names[-1]  # a rename is listed under its new name
        why = gitops.left_out_by(names, exclude, drop)
        if why is not None:
            ctx.excluded_files.append(path)
            left.append((added + deleted, path, LEFT_OUT_REASON[why]))
            continue
        total += added + deleted
        files.append(path)
        counted.append((added + deleted, path, ""))
    ctx.diff_lines = total
    ctx.changed_files = files
    if not files and not ctx.excluded_files:
        raise Stop(EXIT_ERROR, "the diff against %s is empty" % ctx.base_ref)
    if total > cfg.review.max_diff_lines:
        head = "diff is %d lines (limit %d); split the change into smaller PRs" % (
            total,
            cfg.review.max_diff_lines,
        )
        raise Stop(EXIT_ACTION, "\n".join([head] + size_breakdown(counted, left)))


def size_breakdown(
    counted: List[Tuple[int, str, str]], left: List[Tuple[int, str, str]]
) -> List[str]:
    """The lines under a refusal over max_diff_lines: the counted files, then the files the
    count left out (only when there are any). Each entry is (lines, path, reason)."""
    out = ["counted, largest first:"] + _largest(counted)
    if left:
        out += ["left out of the count:"] + _largest(left)
    return out


def _largest(entries: List[Tuple[int, str, str]]) -> List[str]:
    """At most SIZE_LIST_MAX entries, most lines first and equal counts by path, then one
    line for the rest."""
    order = sorted(entries, key=lambda e: (-e[0], e[1]))
    shown, rest = order[:SIZE_LIST_MAX], order[SIZE_LIST_MAX:]
    out = ["  %d  %s%s" % (n, path, " (%s)" % why if why else "") for n, path, why in shown]
    if rest:
        lines = sum(e[0] for e in rest)
        out.append(
            "  ... and %d more %s, %d %s"
            % (
                len(rest),
                "file" if len(rest) == 1 else "files",
                lines,
                "line" if lines == 1 else "lines",
            )
        )
    return out


def check_selfcheck(ctx: Context, rounds_done: int) -> None:
    """The author's AC self-check (revali/selfcheck.py), before lint, the secrets scan and
    the baseline, so a stop for it starts nothing."""
    cfg = ctx.cfg.review
    path = os.path.join(ctx.rdir, selfcheck.FILENAME)
    out = selfcheck.check(
        ctx.rdir,
        ctx.doc.ac_ids,
        ctx.doc.kind,
        ctx.diff_lines,
        rounds_done,
        cfg.selfcheck,
        cfg.selfcheck_min_lines,
        os.path.relpath(path, ctx.repo_root).replace("\\", "/"),
    )
    if out.problem:
        raise Stop(EXIT_ACTION, out.problem)
    ctx.notes.extend(out.notes)
    if out.summary:
        ctx.say(out.summary)


RELATED_REMINDER_MAX = 10  # documents the reminder lists; the review prompt lists them all


def remind_related_docs(ctx: Context) -> None:
    """Once every check has passed: the documents of the Reviewer prompt's related list
    that this change leaves as they are (review.related_documents), so the author can fix
    a stale one before the review. A reminder only: nothing here stops preflight.
    Nothing with `[review] doc_roots = []`."""
    if not ctx.cfg.review.doc_roots:
        return
    from revali import review  # review imports this module

    try:
        graph, found = review.related_documents(ctx)
    except OSError as exc:
        ctx.say(
            "related documents: unavailable this time: %s"
            % review._os_error_text(exc, ctx.repo_root)
        )
        return
    except (gitops.GitError, ProcError) as exc:  # a git call that failed or timed out
        ctx.say(
            "related documents: unavailable this time: %s"
            % (str(exc).strip().splitlines() or ["git failed"])[0]
        )
        return
    if not graph.nodes:
        ctx.say(
            "related documents: none of the documentation roots exists (%s)"
            % ", ".join(ctx.cfg.review.doc_roots)
        )
        return
    left = [r for r in found if not r.changed]
    if not left:
        return
    ctx.say("related documents this change leaves as they are; update any it has made stale:")
    for r in left[:RELATED_REMINDER_MAX]:
        ctx.say("  " + review._related_entry(r))
    if len(left) > RELATED_REMINDER_MAX:
        ctx.say(
            "  and %d more; the review prompt lists them all" % (len(left) - RELATED_REMINDER_MAX)
        )


TITLE_MAX = 72  # characters; git and GitHub cut a longer commit subject
WHAT_ITEMS_MAX = 5
_AC_ID = re.compile(r"\bAC-\d+\b")
_FENCED = re.compile(r"^[ \t]*(```|~~~).*?(?:^[ \t]*\1[^\n]*$|\Z)", re.M | re.S)


def remind_pr_text(ctx: Context) -> None:
    """Once every check has passed: what makes the PR and the merge commit hard to read. A
    reminder only. `[docs] check = false` leaves out all but the items of `## Related` that
    the merge commit would lose."""
    doc = ctx.doc
    other = changedoc.related_items(doc.section("related"))[1]
    if other:
        ctx.say(
            "Related: not %s, so left out of the merge commit: %s"
            % (changedoc.RELATED_FORM, "; ".join(other))
        )
    if not ctx.cfg.docs.check:
        return
    if len(doc.title) > TITLE_MAX:
        ctx.say(
            "PR text: the title has %d characters, over the limit of %d; name one main thing"
            % (len(doc.title), TITLE_MAX)
        )
    what = _FENCED.sub("", changedoc.COMMENT_RE.sub("", doc.sections.get("what", "")))
    indents = [
        len(line) - len(line.lstrip())
        for line in what.expandtabs(4).splitlines()
        if changedoc.LIST_ITEM_RE.match(line)
    ]
    top = indents.count(min(indents, default=0))
    if top > WHAT_ITEMS_MAX:
        ctx.say(
            "PR text: What has %d items, over the limit of %d; keep what a reader of the PR "
            "needs" % (top, WHAT_ITEMS_MAX)
        )
    named = [i for i in dict.fromkeys(_AC_ID.findall(what)) if i not in doc.real_acs]
    if named:
        ctx.say(
            "PR text: What names %s; say what changed, a reader of the merge commit does not "
            "have the criteria" % ", ".join(named)
        )


DOC_LENGTH_MAX = 10  # entries the reminder lists


def remind_doc_length(ctx: Context) -> None:
    """Once every check has passed, unless `[docs] check` is false: the text this change adds to
    Markdown files that is too long to read (revali/doclength.py), with the form to use in its
    place. A reminder only: nothing here stops preflight."""
    if not ctx.cfg.docs.check:
        return
    found: List[Tuple[str, doclength.Long]] = []
    try:
        was = {
            names[-1]: names[0]
            for status, names in gitops.name_status(*ctx.compared, ctx.repo_root)
            if status != "A"
        }
        base = ""
        for path in ctx.changed_files:
            full = os.path.join(ctx.repo_root, path)
            if os.path.splitext(path)[1].lower() not in linewidth.MARKDOWN:
                continue
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            try:
                with open(full, "r", encoding="utf-8", errors="replace", newline="") as fh:
                    text = fh.read()
            except OSError:  # remind_long_lines names it
                continue
            page = doclength.has_page_limit(path)
            if not doclength.grown(text, page=page):  # nothing over a limit: no need for git
                continue
            old = ""
            if path in was:
                if not base:
                    base = ctx.compared[0]  # the branch is on top of it: `check_base`
                old = gitops.file_at(base, was[path], ctx.repo_root)
            found += [(path, x) for x in doclength.grown(text, old, page)]
    except (gitops.GitError, ProcError) as exc:  # a git call that failed or timed out
        why = (str(exc).strip().splitlines() or ["git failed"])[0]
        ctx.say("documents: length not checked this time: %s" % why)
        return
    if not found:
        return
    ctx.say("documents: what this change adds over the length limits; give it another form:")
    for path, x in found[:DOC_LENGTH_MAX]:
        ctx.say(
            "  %s:%d: a %s of %s words, %s over the limit of %s: %s"
            % (
                path,
                x.line,
                doclength.NAMES[x.kind],
                format(x.size, ","),
                format(x.size - doclength.LIMITS[x.kind], ","),
                format(doclength.LIMITS[x.kind], ","),
                doclength.ADVICE[x.kind],
            )
        )
    if len(found) > DOC_LENGTH_MAX:
        ctx.say("  and %d more" % (len(found) - DOC_LENGTH_MAX))
    if any(x.wide for _, x in found[:DOC_LENGTH_MAX]):
        ctx.say("  (words; a Chinese, Japanese or Korean character counts as 0.6)")


LONG_LINES_MAX = 10  # lines the reminder lists


def remind_long_lines(ctx: Context) -> None:
    """Once every check has passed: the lines of prose this change left longer than the text
    around them (revali/linewidth.py), in the files the review reads, so the author rewraps
    them before the review. A reminder only: nothing here stops preflight."""
    from revali import review  # review imports this module

    found: List[Tuple[str, linewidth.LongLine]] = []
    try:
        base = ctx.compared[0]  # the branch is on top of it: `check_base`
        ranges = gitops.changed_line_ranges(base, "HEAD", ctx.repo_root, removals=False)
    except (gitops.GitError, ProcError) as exc:  # a git call that failed or timed out
        ctx.say(
            "long lines: not checked this time: %s"
            % (str(exc).strip().splitlines() or ["git failed"])[0]
        )
        return
    unread: List[str] = []
    for path in ctx.changed_files:
        full = os.path.join(ctx.repo_root, path)
        if path not in ranges or not linewidth.known(path) or os.path.islink(full):
            continue
        if not os.path.isfile(full):  # a submodule, or a path this system cannot hold
            continue
        try:
            with open(full, "r", encoding="utf-8", errors="replace", newline="") as fh:
                text = fh.read()
        except OSError as exc:
            unread.append(review._os_error_text(exc, ctx.repo_root))
            continue
        changed = {n for first, last in ranges[path] for n in range(first, last + 1)}
        found += [(path, x) for x in linewidth.long_lines(path, text, changed)]
    if unread:
        more = " and %d more" % (len(unread) - 1) if len(unread) > 1 else ""
        ctx.say("long lines: a file was not checked: %s%s" % (unread[0], more))
    if not found:
        return
    ctx.say("lines this change leaves longer than the text around them; rewrap them:")
    for path, x in found[:LONG_LINES_MAX]:
        ctx.say("  %s:%d: %d columns, the text around it %d" % (path, x.line, x.width, x.around))
    if len(found) > LONG_LINES_MAX:
        ctx.say("  and %d more" % (len(found) - LONG_LINES_MAX))


def check_secrets(ctx: Context) -> None:
    text = gitops.diff_text(*ctx.compared, ctx.repo_root)
    hits = scan_diff(text)
    if hits:
        raise Stop(EXIT_ERROR, format_hits(hits))


def check_lint(ctx: Context) -> None:
    fmt = ctx.cfg.project.format.strip()
    if fmt and not wants_files(fmt):
        raise Stop(
            EXIT_ACTION,
            "[project] format must name the reviewer's files through {files} (e.g. "
            '"black {files}"); revali formats only those: %s' % fmt,
        )
    if fmt:
        ctx.say("format: %s (the reviewer's test files that differ from HEAD)" % fmt)
    cmd = ctx.cfg.project.lint.strip()
    if not cmd:
        ctx.notes.append(
            "lint is empty; formatting and style are not checked, neither on this diff "
            "nor on the reviewer's tests before they are committed ([project] lint)"
            + ("; the format line still rewrites the reviewer's files" if fmt else "")
        )
        return
    ctx.say("lint: %s" % cmd)
    if ctx.dry_run:
        return
    try:
        res = run_shell(
            cmd, cwd=ctx.repo_root, timeout=ctx.cfg.review.timeout_min * 60, log=ctx.detail
        )
    except ProcTimeout as exc:
        raise Stop(EXIT_ERROR, "lint timed out: %s" % exc) from exc
    if not res.ok:
        raise Stop(
            EXIT_ACTION,
            "lint failed (exit %d); fix and run again:\n%s" % (res.returncode, _tail(res.text)),
        )


def remind_test_edits(ctx: Context) -> None:
    """Which edits to an earlier Reviewer's test files the author may make alone. Only says
    it: the exit code stays."""
    from revali.review import TRAILER

    head = "edits to an earlier Reviewer's test files:"
    try:
        found = testedits.edited(*ctx.compared, test_pattern_glob(ctx), TRAILER, ctx.repo_root)
    except (gitops.GitError, ProcError) as exc:
        ctx.say("%s not checked this time: %s" % (head, gitops.first_line(str(exc))))
        return
    if found:
        ctx.say(head)
    for path, why in found:
        ctx.say("  %s: %s" % (path, "ask the user: " + why if why else "no approval needed"))


def remind_badges(ctx: Context) -> None:
    """Once every check has passed, with `[badges] check`: the README badges that do not match
    the project (revali/badges.py). A reminder only: nothing here stops preflight."""
    if not ctx.cfg.badges.check:
        return
    from revali import badges

    changed = ctx.changed_files + ctx.excluded_files
    badges.remind(ctx.repo_root, ctx.cfg.badges, ctx.repo, changed, ctx.say, ctx.detail)


def preflight(
    cwd: str,
    base_override: str = "",
    dry_run: bool = False,
    log: Optional[RunLog] = None,
    baseline=None,
    before_tree=None,
    tolerate: Sequence[str] = (),
    reviewer_model: str = "",
    rounds_done: int = 0,
    root: str = "",
) -> Context:
    """Run every check. Returns a populated Context or raises Stop.

    `baseline` is an optional callable(ctx) supplied by the validate stage (it
    runs the existing suite in the sandbox); None skips it. `before_tree` is an
    optional callable(ctx) run before the clean-tree check (the run stage uses
    it to discard what an interrupted review round left behind). `tolerate`
    lists the paths the clean-tree check accepts dirty (see check_tree). `reviewer_model`
    is `run --reviewer-model`, so the sessions are checked on the model they will use.
    `rounds_done` is the branch's recorded review rounds: the self-check runs before the
    first only. `root` is as in `locate`.
    """
    ctx = locate(cwd, base_override, log, root)
    ctx.reviewer_model = reviewer_model
    problems = guard_problems(ctx) + session_scope_problems(ctx)
    if problems:
        raise Stop(EXIT_ERROR, "before revali can run:\n  - " + "\n  - ".join(problems))
    ctx.dry_run = dry_run
    ctx.say("repo %s, branch %s, revali %s" % (ctx.repo_root, ctx.branch, build()))
    say_api_key(ctx)
    if before_tree is not None:
        before_tree(ctx)
    check_tree(ctx, tolerate)
    check_state_dir_untracked(ctx)
    check_github(ctx)
    ctx.say(
        "GitHub: %s/%s (%s), base %s"
        % (ctx.repo.owner, ctx.repo.name, ctx.repo.visibility.lower(), ctx.base)
    )
    if ctx.repo.visibility != "PRIVATE":
        ctx.say(
            "%s repository: PR comments will carry summaries only; "
            "the full review text stays under %s"
            % (ctx.repo.visibility.lower() or "non-private", ctx.cfg.paths.state_dir)
        )
    check_base(ctx)
    check_runner(ctx)
    check_diff_size(ctx)
    ctx.say(
        "diff: %d lines in %d files%s"
        % (
            ctx.diff_lines,
            len(ctx.changed_files),
            " (+%d excluded)" % len(ctx.excluded_files) if ctx.excluded_files else "",
        )
    )
    check_selfcheck(ctx, rounds_done)
    check_secrets(ctx)
    check_lint(ctx)
    if baseline is not None:
        baseline(ctx)
    for note in ctx.notes:
        ctx.say("note: " + note)
    remind_test_edits(ctx)
    remind_pr_text(ctx)
    remind_doc_length(ctx)
    remind_long_lines(ctx)
    remind_related_docs(ctx)
    remind_badges(ctx)
    ids = ctx.doc.ac_ids
    label = release_label(ctx.cfg, ctx.doc)
    ctx.say(
        "ok: %s (%s, %d AC: %s%s)"
        % (
            ctx.doc.title,
            ctx.doc.kind,
            len(ids),
            ", ".join(ids),
            "; label %s" % label if label else "",
        )
    )
    return ctx


def check_tree_unmoved(ctx: Context, tail: str = "nothing was committed or pushed") -> None:
    """Stop when something else changed the checked-out branch or HEAD since the run last
    looked. Called before the reviewer is spawned, before its tests are committed, before
    every push and before validation; `ctx.head_sha` advances only with the run's own commits."""
    moved = tree_moved(ctx)
    if moved:
        raise Stop(EXIT_ERROR, "the working tree moved under the run: %s; %s" % (moved, tail))


def tree_moved(ctx: Context) -> str:
    """How the checked-out branch and HEAD differ from what the run expects; "" when they do
    not."""
    branch, head = gitops.branch_and_head(ctx.repo_root)
    if branch == ctx.branch and head == ctx.head_sha:
        return ""
    return "expected branch %s at %s, found %s at %s" % (
        ctx.branch,
        ctx.head_sha[:10],
        branch,
        head[:10],
    )
