"""PR stage: .gitignore, push, draft PR, comments, body updates. All via gh."""

import os
import re
import time
import urllib.parse
from typing import Dict, List, Optional

from revali import EXIT_ERROR, changedoc, gitops
from revali.config import release_label, release_problem
from revali.preflight import Context, Stop, check_tree_unmoved
from revali.procs import RETRY_WAIT_S, ProcError, one_line, resolve, run, run_retry
from revali.prtext import restated, result_line
from revali.secretscan import scan_text
from revali.state import RunLog, State, round_cost, write_text

STOP_GH_S = 30  # each of the two gh calls of `revali stop`, which the user waits for


def _log(log: Optional[RunLog]):
    return log.detail if log else None


def ensure_pr(ctx: Context, state: State, rdir: str, log: Optional[RunLog]) -> bool:
    """Push, and open the draft PR or find the open one; True for one that was there already."""
    root = ctx.repo_root
    entry = ctx.cfg.paths.state_dir + "/"
    check_tree_unmoved(ctx)
    if gitops.ensure_gitignore(root, entry):
        gitops.git_ok(["add", ".gitignore"], root)
        res = run(
            resolve("git") + ["commit", "--quiet", "-m", "chore: ignore %s" % entry],
            cwd=root,
            log=_log(log),
        )
        if not res.ok:
            raise Stop(EXIT_ERROR, "could not commit .gitignore: %s" % res.text.strip())
        ctx.head_sha = gitops.rev_parse("HEAD", root) or ctx.head_sha
        if log:
            log.stage("pr", "added %s to .gitignore" % entry)

    if ctx.dry_run:
        if log:
            log.stage("pr", "dry run: would push %s and open a draft PR" % ctx.branch)
        return False

    check_tree_unmoved(ctx)
    state.pending_effect = "push"
    state.save(rdir)
    res = gitops.push_branch(ctx.branch, root, _log(log), force=state.force_push)
    if not res.ok:
        raise Stop(EXIT_ERROR, "git push failed: %s" % res.text.strip())
    if state.force_push and log:
        log.stage("pr", "force-pushed (with lease) after the history rewrite")
    state.force_push = False
    state.pending_effect = ""
    state.save(rdir)

    try:
        pr = gitops.gh_pr_open(ctx.branch, root, _log(log))
    except gitops.GhError as exc:
        raise Stop(EXIT_ERROR, str(exc)) from exc
    if pr is None:
        closed = [
            p
            for p in gitops.gh_pr_any(ctx.branch, root, _log(log))
            if str(p.get("state", "")).upper() != "OPEN"
        ]
        if closed:
            raise Stop(
                EXIT_ERROR,
                "PR #%s for this branch is %s; reopen it or start a new branch"
                % (closed[0].get("number"), str(closed[0].get("state", "")).lower()),
            )
        state.pending_effect = "pr-create"
        state.save(rdir)
        number, url = create_draft(ctx, rdir, log)
        state.pending_effect = ""
        current: Optional[List[str]] = []
    else:
        number, url = int(pr.get("number", 0)), pr.get("url", "")
        if log:
            log.stage("pr", "reusing open PR #%d" % number)
        problem = sync_title(root, number, pr.get("title"), ctx.doc.title, log, "pr")
        if problem and log:
            log.stage("pr", "warning: could not update the PR title: %s" % problem)
        current = label_names(pr)
    state.pr_number = number
    state.pr_url = url
    state.save(rdir)
    if number:
        sync_labels(root, number, current, ctx.cfg, ctx.doc, log, "pr")
    return pr is not None


def label_names(pr: dict) -> Optional[List[str]]:
    """The label names of a PR as gh's JSON gives them (`labels: [{name}]`); None when the
    answer has no usable `labels` list."""
    labels = pr.get("labels") if isinstance(pr, dict) else None
    if not isinstance(labels, list):
        return None
    return [str(lb.get("name", "")) for lb in labels if isinstance(lb, dict) and lb.get("name")]


LABEL_DESCRIPTION = "Release notes group (set by revali)"


def sync_labels(
    root: str,
    number: int,
    current: Optional[List[str]],
    cfg,
    doc,
    log: Optional[RunLog],
    stage: str,
) -> None:
    """Make PR `number`'s release labels match change.md (`release_label`): add the wanted
    one, remove every other label of `[pr] release_labels`, leave the rest alone. Names
    compare in any case, as GitHub's do. `current` None (unknown) is taken as no labels, so
    nothing is removed. A label the repository lacks is created first. A `release:` that is
    not a listed label (`release_problem`) changes nothing and is one warning. Never raises:
    each failure is one warning line, and the caller's stage goes on."""
    managed = list(cfg.pr.release_labels)
    if not managed:
        return
    problem = release_problem(cfg, doc)
    if problem:
        # change.md changed after preflight (revali merge reads it without one)
        if log:
            log.stage(stage, "warning: %s; the PR's labels are left as they are" % problem)
        return
    wanted = release_label(cfg, doc)
    have = list(current or [])
    lowered = {n.lower() for n in have}
    managed_lower = {n.lower() for n in managed}
    add = wanted if wanted and wanted.lower() not in lowered else ""
    remove = [n for n in have if n.lower() in managed_lower and n.lower() != wanted.lower()]
    if not add and not remove:
        return
    if add and not _ensure_label(root, add, log, stage):
        add = ""
        if not remove:
            return
    args = ["pr", "edit", str(number)]
    if add:
        args += ["--add-label", add]
    if remove:
        args += ["--remove-label", ",".join(remove)]
    try:
        res = run_retry(resolve("gh") + args, cwd=root, log=_log(log), timeout=120)
        problem = "" if res.ok else (res.text.strip()[:200] or "gh exited %d" % res.returncode)
    except ProcError as exc:
        problem = str(exc)
    if not log:
        return
    if problem:
        log.stage(
            stage, "warning: could not update the release label of PR #%d: %s" % (number, problem)
        )
        return
    change = (["+" + add] if add else []) + ["-" + n for n in remove]
    log.stage(stage, "PR #%d release label: %s" % (number, " ".join(change)))


def _ensure_label(root: str, name: str, log: Optional[RunLog], stage: str) -> bool:
    """True when label `name` may be applied: the repository has it (GitHub looks a label up
    in any case), it was created now, or the lookup failed for another reason than "not
    found" (then applying it is still tried). False, with a warning, when creating it
    failed. One exact lookup, so a repository with many labels is no different."""
    path = "repos/{owner}/{repo}/labels/%s" % urllib.parse.quote(name, safe="")
    try:
        # no retry: "not found" is the usual answer the first time, not a transient failure
        res = run(resolve("gh") + ["api", path], cwd=root, log=_log(log), timeout=120)
        found = res.ok
        problem = "" if res.ok or "HTTP 404" in res.text else (res.text or "gh api failed")
    except ProcError as exc:
        found, problem = False, str(exc)
    if found:
        return True
    if problem:
        if log:
            log.stage(
                stage,
                "warning: could not check the label '%s': %s" % (name, one_line(problem)),
            )
        return True
    create = resolve("gh") + ["label", "create", name, "--description", LABEL_DESCRIPTION]
    try:
        res = run(create, cwd=root, log=_log(log), timeout=120)
        if not res.ok and "already exists" not in res.text:
            # a transient failure gets one more try, as run_retry gives; "already exists"
            # would only answer the same again
            time.sleep(RETRY_WAIT_S)
            res = run(create, cwd=root, log=_log(log), timeout=120)
        problem = "" if res.ok else (res.text.strip()[:200] or "gh exited %d" % res.returncode)
    except ProcError as exc:
        problem = str(exc)
    if "already exists" in problem:
        return True  # another run created it since the lookup
    if problem:
        if log:
            log.stage(stage, "warning: could not create the label '%s': %s" % (name, problem))
        return False
    if log:
        log.stage(stage, "created the label '%s'" % name)
    return True


def sync_title(
    root: str,
    number: int,
    current: Optional[str],
    wanted: str,
    log: Optional[RunLog],
    stage: str,
) -> str:
    """Give PR `number` the title `wanted` (change.md's) when gh reported a different one. A
    squash merge takes the PR title as the commit subject, so a stale one would land on the
    base branch. Returns gh's message when the edit failed, "" otherwise (also when there was
    nothing to do: equal titles, or no title reported)."""
    wanted = (wanted or "").strip()
    if current is None or not wanted or current.strip() == wanted:
        return ""
    try:
        res = run_retry(
            resolve("gh") + ["pr", "edit", str(number), "--title", wanted],
            cwd=root,
            log=_log(log),
            timeout=120,
        )
    except ProcError as exc:  # a hung or missing gh is a failed edit like any other
        return str(exc)
    if not res.ok:
        return res.text.strip()[:200] or "gh exited %d" % res.returncode
    if log:
        log.stage(stage, "PR title updated: '%s' -> '%s'" % (current.strip(), wanted))
    return ""


def create_draft(ctx: Context, rdir: str, log: Optional[RunLog]):
    body_path = os.path.join(ctx.logs, "pr-body.md")
    write_text(body_path, pr_body(ctx, None))
    res = run_retry(
        resolve("gh")
        + [
            "pr",
            "create",
            "--draft",
            "--base",
            ctx.base,
            "--head",
            ctx.branch,
            "--title",
            ctx.doc.title,
            "--body-file",
            body_path,
        ],
        cwd=ctx.repo_root,
        log=_log(log),
        timeout=120,
    )
    if not res.ok:
        raise Stop(EXIT_ERROR, "gh pr create failed: %s" % res.text.strip())
    url = res.stdout.strip().splitlines()[-1] if res.stdout.strip() else ""
    m = re.search(r"/pull/(\d+)", url)
    number = int(m.group(1)) if m else 0
    if not number:
        pr = gitops.gh_pr_open(ctx.branch, ctx.repo_root, _log(log))
        if pr:
            number, url = int(pr.get("number", 0)), pr.get("url", url)
    if log:
        log.stage("pr", "opened draft PR #%d %s" % (number, url))
    return number, url


def is_public(ctx: Context) -> bool:
    """Anything but PRIVATE (public, internal, unknown) gets summaries on the PR."""
    return bool(ctx.repo) and ctx.repo.visibility != "PRIVATE"


def strip_request(text: str) -> str:
    """change.md without its Request section: the heading line and everything up to the next
    heading (or the end). A heading is what changedoc.parse takes for one (`## request`,
    `##  Request`, a CRLF line), so whatever validated as the Request is what goes; the words
    inside another section stay. Line endings are kept as they are."""
    kept = []
    skipping = False
    for line in text.splitlines(keepends=True):
        key = changedoc.section_key(line)
        if key:
            skipping = key == "request"
        if not skipping:
            kept.append(line)
    return "".join(kept)


# change.md's sections the PR body opens with, in this order; everything else is collapsed
FIRST_SECTIONS = ("impact_on_users", "what", "why", "related")
# the record of the checks: collapsed too, unless it says that something was not checked
CHECKS = "how_it_was_checked"
UNVERIFIED = re.compile(r"\bunverified\b", re.I)
BLOCK_START = "<details>\n<summary><b>%s</b></summary>\n\n"
BLOCK_END = "\n</details>\n"
# the titles of the collapsed blocks in their order, as patterns: tools/backfill_archive.py
# finds the blocks by them
BLOCK_TITLES = (
    r"Goal and scope",
    r"Acceptance criteria \(\d+\)",
    r"How it was checked",
    r"(?:Review rounds \(\d+\), and the header of change\.md|Header of change\.md)",
)


def lay_out(text: str, status: str, result: str = "", rounds: int = 0) -> str:
    """The PR body for change.md `text` (without its Request) and the `status` table of its
    `rounds`: the line `result`, what a user notices first, the rest in one collapsed block per
    topic. A section's text is not changed. With nothing to show first but the result, nothing
    is collapsed."""
    doc = changedoc.parse(text)
    shown = FIRST_SECTIONS + ((CHECKS,) if UNVERIFIED.search(doc.section(CHECKS)) else ())
    head = result + "\n\n" if result else ""
    # the text per place: a section that has one of its own, "header" for what stands before
    # the first section, "goal" for every other section
    parts: Dict[str, str] = {}
    place = "header"
    for line in text.splitlines(keepends=True):
        key = changedoc.section_key(line)
        if key:
            place = key if key in (*shown, "acceptance", CHECKS) else "goal"
        parts[place] = parts.get(place, "") + line
    eol = "\r\n" if "\r\n" in text else "\n"
    # nothing but headings says nothing
    filled = {
        place: part.strip() + eol
        for place, part in parts.items()
        if any(ln.strip() and not changedoc.section_key(ln) for ln in part.splitlines())
    }
    first = [filled[k] + eol for k in shown if k in filled]
    if not first:
        return head + text.strip() + "\n" + ("\n" + status + "\n" if status else "")
    last = "Review rounds (%d), and the header of change.md" % rounds
    blocks = (
        ("Goal and scope", filled.get("goal", "")),
        ("Acceptance criteria (%d)" % len(doc.acs), filled.get("acceptance", "")),
        ("How it was checked", "" if CHECKS in shown else filled.get(CHECKS, "")),
        (
            last if status else "Header of change.md",
            filled.get("header", "") + ("\n" + status if status else ""),
        ),
    )
    folded = [BLOCK_START % title + held + BLOCK_END for title, held in blocks if held]
    return head + "".join(first) + "\n".join(folded)


def pr_body(ctx: Context, state: Optional[State]) -> str:
    """change.md minus the request (the user's verbatim words stay local, on every repository),
    plus the result line and a status table once there are rounds, as `lay_out` orders them."""
    status = result = ""
    if state and state.rounds:
        rows = [
            "## revali status",
            "",
            "| round | verdict | model | cost |",
            "|---|---|---|---|",
        ]
        for r in state.rounds:
            rows.append(
                "| %d | %s | %s%s | %s |"
                % (
                    r.get("round", 0),
                    r.get("verdict", "?"),
                    r.get("model", "?"),
                    " (fallback)" if r.get("fallback") else "",
                    round_cost(r),
                )
            )
        rows.append("")
        rows.append("stage: `%s`" % state.stage)
        status = "\n".join(rows) + "\n"
        result = result_line(ctx.doc, state)
    rounds = len(state.rounds) if state else 0
    return lay_out(strip_request(ctx.doc.raw), status, result, rounds)


def _gh_problem(ctx: Context, args: List[str], log: Optional[RunLog]) -> str:
    """Run a gh command that only reports a result: "" when it worked, else why it did not. A
    gh that times out or cannot be started is a failure like any other, so the run keeps the
    result it was reporting."""
    try:
        res = run_retry(resolve("gh") + args, cwd=ctx.repo_root, log=_log(log), timeout=120)
    except ProcError as exc:
        return str(exc)
    return "" if res.ok else (res.text.strip()[:200] or "gh exited %d" % res.returncode)


def update_body(ctx: Context, state: State, rdir: str, log: Optional[RunLog]) -> None:
    if ctx.dry_run or not state.pr_number:
        return
    path = os.path.join(ctx.logs, "pr-body.md")
    write_text(path, pr_body(ctx, state))
    problem = _gh_problem(ctx, ["pr", "edit", str(state.pr_number), "--body-file", path], log)
    if problem and log:
        log.stage("pr", "warning: could not update the PR body: %s" % problem)


def still_open(root: str, branch: str, number: int, **limits) -> bool:
    """Whether PR `number` is the branch's open one. A run that ends asks before it touches the
    text: a merged or closed PR keeps its own. Raises GhError or ProcError when gh fails."""
    found = gitops.gh_pr_open(branch, root, **limits)
    return bool(found) and found.get("number") == number


def restate_body(root: str, branch: str, logs_dir: str, number: int, stage: str) -> str:
    """The PR text that was sent last, again with the result and the stage of `stage`: for
    `revali stop`, which has no checked change.md to build a text from. Returns why it could
    not be sent, "" when it was, when there is no such text or the PR is no longer open."""
    path = os.path.join(logs_dir, "pr-body.md")
    try:
        if not still_open(root, branch, number, timeout=STOP_GH_S, retries=0):
            return ""
    except (gitops.GhError, ProcError) as exc:
        return str(exc)
    try:
        with open(path, "r", encoding="utf-8", newline="") as fh:
            body = restated(fh.read(), stage)
        if not body:
            return ""
        write_text(path, body)
    except FileNotFoundError:
        return ""
    except OSError as exc:
        return str(exc)
    args = ["pr", "edit", str(number), "--body-file", path]
    try:
        res = run(resolve("gh") + args, cwd=root, timeout=STOP_GH_S)
    except ProcError as exc:
        return str(exc)
    return "" if res.ok else (res.text.strip()[:200] or "gh exited %d" % res.returncode)


def mark_ready(ctx: Context, state: State, log: Optional[RunLog]) -> None:
    """Draft -> ready for review, once validation passed."""
    if ctx.dry_run or not state.pr_number:
        return
    problem = _gh_problem(ctx, ["pr", "ready", str(state.pr_number)], log)
    if log:
        log.stage(
            "pr",
            (
                "warning: gh pr ready failed: %s" % problem
                if problem
                else "PR #%d marked ready" % state.pr_number
            ),
        )


def post_comment(
    ctx: Context, state: State, rdir: str, name: str, body: str, log: Optional[RunLog]
) -> bool:
    """Post a comment after a credential scan. Returns True when posted."""
    if ctx.dry_run or not state.pr_number:
        return False
    hits = scan_text(body, label=name)
    if hits:
        body = (
            "revali withheld this comment: it looked like it contained a credential (%s). "
            "The full text is in %s/ on the author's machine."
            % (", ".join(sorted({h.pattern for h in hits})), ctx.cfg.paths.state_dir)
        )
        if log:
            log.stage("pr", "comment %s withheld: possible credential" % name)
    path = os.path.join(ctx.logs, "comment-%s.md" % name)
    write_text(path, body)
    state.pending_effect = "comment:" + name
    state.save(rdir)
    problem = _gh_problem(ctx, ["pr", "comment", str(state.pr_number), "--body-file", path], log)
    state.pending_effect = ""
    state.save(rdir)
    if problem:
        if log:
            log.stage("pr", "warning: could not post comment %s: %s" % (name, problem))
        return False
    return True
