"""`revali merge`: the one irreversible step, always started by a human."""

import json
import os
import shutil
import stat
import time
from typing import Dict, List, Optional, Tuple

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK, changedoc, cijobs, gitops, issues, mergetext
from revali.config import ConfigError, load_project_config
from revali.preflight import Stop
from revali.procs import RETRY_WAIT_S, ProcError, one_line, resolve, run, run_retry
from revali.secretscan import scan_text
from revali.state import RunLog, State, cost_per_round, safe_branch, tokens_line, write_text

POLL_ENV = "REVALI_POLL_SECONDS"


def _poll_seconds() -> float:
    try:
        return float(os.environ.get(POLL_ENV, "20"))
    except ValueError:
        return 20.0


def _branch_messages(
    state: State, root: str, new_commit: bool, log: RunLog
) -> Optional[List[tuple]]:
    """(sha, message) of the branch's commits since the base the run compared against; None,
    with a warning that names what goes without them, when they cannot be read. Not read when
    nothing needs them: a merge that makes no `new_commit` and a state without issues."""
    if not new_commit and not state.issues:
        return None
    problem = "" if state.base_sha else "no base sha in the state"
    if not problem:
        try:
            return gitops.commit_messages(state.base_sha, "HEAD", root)
        except (ProcError, gitops.GitError) as exc:
            problem = one_line(str(exc))
    without = ["the merge commit keeps GitHub's own text"] if new_commit else []
    without += ["issue comments skipped"] if state.issues else []
    log.stage(
        "merge",
        "warning: could not read the branch's commits (%s); %s" % (problem, ", ".join(without)),
    )
    return None


def _other_authors(state: State, root: str, log: RunLog) -> List[Tuple[str, str]]:
    """(name, email) of the authors of the branch's commits who are not the PR's author: a
    squash leaves only that one on the base branch. GitHub says which addresses are the PR
    author's; when it does not, nobody is named and a warning says so."""
    try:
        res = run(
            resolve("gh") + ["pr", "view", str(state.pr_number), "--json", "author,commits"],
            cwd=root,
            log=log.detail,
            timeout=120,
        )
        if not res.ok:
            raise ValueError(one_line(res.text) or "gh exited %d" % res.returncode)
        seen = json.loads(res.stdout)
        login = seen["author"]["login"]
        if not login:  # a commit author without an account has none either
            raise LookupError("login")
        writers = [c["authors"][0] for c in seen["commits"] if c["authors"]]
        own = {str(w["email"]).lower() for w in writers if w["login"] == login}
        authors = gitops.commit_authors(state.base_sha, "HEAD", root)
    except (ProcError, gitops.GitError, ValueError, LookupError, TypeError) as exc:
        reason = (
            "not in gh's answer"
            if isinstance(exc, (LookupError, TypeError))
            else one_line(str(exc))
        )
        log.stage(
            "merge",
            "warning: could not read the authors of the PR's commits (%s); the merge commit names "
            "only the co-authors the commit messages name" % reason,
        )
        return []
    return [(name, email) for name, email in authors if email.lower() not in own]


def _round_engines(rdir: str, state: State) -> Dict[int, str]:
    """The engine of each round, from the review files; a round without one is left out."""
    engines = {}
    for r in state.rounds:
        number = r.get("round", 0)
        try:
            with open(os.path.join(rdir, "review-%s.json" % number), encoding="utf-8") as fh:
                engines[number] = str(json.load(fh)["meta"]["engine"])
        except (OSError, ValueError, LookupError, TypeError):
            continue
    return engines


def commit_body(
    cfg, state: State, rdir: str, messages: List[tuple], authors: List[Tuple[str, str]]
) -> str:
    """Write the merge commit's body (mergetext) and return its path. Stops with exit 2 when
    it looks like it holds a credential: a commit on the base branch cannot be taken back."""
    try:
        doc = changedoc.load(os.path.join(rdir, "change.md"))
    except (OSError, ValueError):
        doc = changedoc.ChangeDoc()  # reported by check_title
    text = mergetext.compose(
        cfg,
        doc,
        state,
        [message for _, message in messages],
        _round_engines(rdir, state),
        # GitHub's title for a merge commit is "Merge pull request #n ..."; the PR's own title
        # is the body it would have written
        title=doc.title if cfg.merge.method == "merge" else "",
        authors=authors,
    )
    hits = scan_text(text.plain, label="the merge commit")
    if hits:
        raise Stop(
            EXIT_ACTION,
            "the merge commit's text looks like it holds a credential (%s); not merged. It comes "
            "from What, Why and Impact on users in change.md and from the branch's commit "
            "messages: take it out there, then merge again"
            % ", ".join(sorted({h.pattern for h in hits})),
        )
    path = os.path.join(rdir, cfg.paths.logs_dir, "merge-body.md")
    write_text(path, text.body)
    return path


def remove_tree(path: str) -> None:
    def _onexc(func, p, exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    if os.path.isdir(path):
        try:
            shutil.rmtree(path, onexc=_onexc)
        except TypeError:
            shutil.rmtree(path, onerror=lambda f, p, e: _onexc(f, p, e[1]))


def archive_destination(root_dir: str, repo: str, pr_number: int, branch: str) -> str:
    """`<root_dir>/<owner>__<name>/<pr>-<safe branch>/`, with a `-<YYYYMMDD-HHMMSS>` suffix
    when that directory already exists (nothing archived is overwritten or merged into).
    `repo` is the state's `owner/name`; the caller passes the checkout's directory name when
    the state has none."""
    dest = os.path.join(root_dir, safe_branch(repo), "%d-%s" % (pr_number, safe_branch(branch)))
    if os.path.exists(dest):
        dest += time.strftime("-%Y%m%d-%H%M%S")
    return dest


def archive_review_dir(rdir: str, root_dir: str, repo: str, pr_number: int, branch: str) -> str:
    """After the merge: move `rdir` (the branch's `.revali/<branch>/`) under `root_dir`, by
    rename on the same device, by copy and delete across devices. Returns the summary line.
    A copy that fails leaves `rdir` where it is (the PR is merged; the record must not be
    lost over a full disk or a permission) and says so, the half-copied destination removed;
    a source that cannot be deleted after a complete copy is reported for the user to
    remove."""
    dest = archive_destination(root_dir, repo, pr_number, branch)
    created = False  # only what this call made is removed on failure, never an earlier archive
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        try:
            os.rename(rdir, dest)
        except OSError:
            os.mkdir(dest)  # exclusive: a name taken since archive_destination looked fails here
            created = True
            shutil.copytree(rdir, dest, dirs_exist_ok=True)
    except OSError as exc:
        if created:
            remove_tree(dest)
        return "could not archive %s (%s); left in place: %s" % (dest, exc, rdir)
    remove_tree(rdir)  # tolerant: a file held open on Windows leaves the rest
    if os.path.exists(rdir):
        return "archived to %s; could not remove %s (a file still open?), delete it by hand" % (
            dest,
            rdir,
        )
    return "archived to %s" % dest


def pr_checks(pr_number: int, cwd: str, log: Optional[RunLog]) -> List[dict]:
    """The PR's CI checks as gh lists them, [] when gh says there are none. Any other answer
    (gh failed or timed out, or printed something else) is asked for once more and then stops
    the merge: read as "no checks", it would merge a PR whose CI nobody looked at."""
    checks, why = _ask_checks(pr_number, cwd, log)
    if checks is None:
        if log:
            log.stage("merge", "gh pr checks failed, trying once more: %s" % why)
        time.sleep(RETRY_WAIT_S)
        checks, why = _ask_checks(pr_number, cwd, log)
    if checks is None:
        raise Stop(EXIT_ERROR, "gh pr checks failed twice, nothing was merged: %s" % why)
    return checks


def _ask_checks(
    pr_number: int, cwd: str, log: Optional[RunLog]
) -> Tuple[Optional[List[dict]], str]:
    """(checks, "") from one `gh pr checks`, or (None, what went wrong)."""
    try:
        res = run(
            resolve("gh") + ["pr", "checks", str(pr_number), "--json", "name,state,bucket,link"],
            cwd=cwd,
            log=log.detail if log else None,
            timeout=120,
        )
    except ProcError as exc:
        return None, one_line(str(exc), 300)
    if not res.ok:
        # gh exits 1 with "no checks reported on the '<branch>' branch" when there are none
        if "no checks reported" in res.text.lower():
            return [], ""
        return None, one_line(res.text, 300) or "exit %d" % res.returncode
    try:
        items = json.loads(res.stdout)
    except ValueError:
        items = None
    if not isinstance(items, list) or not all(isinstance(c, dict) for c in items):
        return None, "not a list of checks: %s" % (one_line(res.stdout) or "(no output)")
    return items, ""


def _waiting_for(
    buckets: Dict[str, List[str]], required: List[str], jobs: cijobs.NoMachine
) -> List[str]:
    """What the merge still waits for: the pending checks, those no machine took and, with
    `required`, each of those names that is not reported as passed, every entry then followed
    by its state."""
    pending, idle = buckets.get("pending", []), buckets.get("idle", [])
    idle_labels = {n: "%s (%s)" % (n, jobs.label(n)) for n in idle}
    if not required:
        return pending + list(idle_labels.values())
    waiting = []
    for name in dict.fromkeys(required):
        # two workflows may report one name, and then both must have passed
        states = [bucket for bucket, names in buckets.items() if name in names]
        if not states:
            waiting.append("%s (not reported)" % name)
        elif name in idle_labels:
            waiting.append(idle_labels[name])
        elif "pending" in states:
            waiting.append("%s (pending)" % name)
        elif states != ["pass"]:
            waiting.append("%s (skipped)" % name)  # failed and cancelled ended the merge
    waiting += [label for n, label in idle_labels.items() if n not in required]
    return waiting + ["%s (pending)" % n for n in pending if n not in required]


def _unverified(checks: List[dict], buckets: Dict[str, List[str]], jobs: cijobs.NoMachine):
    """The checks no machine has taken by now: without a result, or started again and queued."""
    queued = [
        str(c.get("name", "?"))
        for c in checks
        if str(c.get("state", "")).upper() == "QUEUED" and str(c.get("name", "?")) in jobs.again
    ]
    return list(dict.fromkeys(buckets.get("idle", []) + queued))


def wait_for_checks(
    pr_number: int,
    cwd: str,
    timeout_min: int,
    required: List[str],
    log: Optional[RunLog],
    logs_dir: str = "",
) -> None:
    """Return once the PR's CI is green: nothing failed or pending, and every check named in
    `required` passed. Without names a skipped check, or a PR without checks, is green. A job
    no machine took is started again and waited for (cijobs); at the time limit it does not
    hold the merge when `required` has names, all of them passed and it is none of them."""
    deadline = time.monotonic() + timeout_min * 60
    jobs = cijobs.NoMachine(cwd, log, logs_dir)
    while True:
        checks = pr_checks(pr_number, cwd, log)
        if not checks and not required:
            if log:
                log.stage("merge", "no CI checks on the PR")
            return
        buckets: Dict[str, List[str]] = {}
        for c in checks:
            buckets.setdefault(str(c.get("bucket", "")).lower(), []).append(str(c.get("name", "?")))
        if buckets.pop("fail", []) + buckets.pop("cancel", []):
            failed, idle = jobs.sort(
                [c for c in checks if str(c.get("bucket", "")).lower() in ("fail", "cancel")]
            )
            if failed:
                raise Stop(EXIT_ACTION, "CI checks failed: %s" % ", ".join(failed))
            buckets["idle"] = idle
        waiting = _waiting_for(buckets, required, jobs)
        late = time.monotonic() >= deadline
        unverified = _unverified(checks, buckets, jobs) if late and required else []
        if unverified:
            others = {b: [n for n in names if n not in unverified] for b, names in buckets.items()}
            if not _waiting_for(others, required, jobs):
                waiting, buckets = [], others
        if not waiting:
            if log:
                log.stage("merge", "CI checks green: %s" % ", ".join(sum(buckets.values(), [])))
                if unverified:
                    log.stage(
                        "merge",
                        "not verified, no machine: %s"
                        % ", ".join(
                            "%s (started again %s)" % (n, cijobs.times(jobs.again.get(n, 0)))
                            for n in unverified
                        ),
                    )
            return
        if late:
            if required:
                raise Stop(
                    EXIT_ERROR,
                    "CI checks not passed after %d minutes: %s; nothing was merged. `gh pr checks "
                    "%d --json name` prints the names [merge] required_checks must match"
                    % (timeout_min, ", ".join(waiting), pr_number),
                )
            raise Stop(
                EXIT_ERROR,
                "CI checks still pending after %d minutes: %s" % (timeout_min, ", ".join(waiting)),
            )
        if log:
            log.stage("merge", "waiting for CI: %s" % ", ".join(waiting))
        time.sleep(_poll_seconds())


def do_merge(cwd: str, rdir: str, state: State, log: RunLog) -> int:
    root = gitops.repo_root(cwd)
    try:
        cfg = load_project_config(root)
    except ConfigError as exc:
        raise Stop(EXIT_ERROR, "; ".join(exc.problems)) from exc
    if not gitops.gh_auth_ok(root, log.detail):
        raise Stop(EXIT_ERROR, "gh is not logged in")
    if not state.pr_number:
        raise Stop(EXIT_ERROR, "no PR number recorded; run the pipeline first")
    branch = state.branch
    base = state.base or cfg.project.base_branch
    if gitops.current_branch(root) != branch:
        raise Stop(
            EXIT_ERROR,
            "check out %s before merging (you are on %s)" % (branch, gitops.current_branch(root)),
        )
    if gitops.dirty_paths(root, (cfg.paths.state_dir + "/",)):
        raise Stop(EXIT_ERROR, "working tree is not clean")
    head = gitops.rev_parse("HEAD", root) or ""
    # head_sha: a ready state saved without validated_sha (State.load derives it for an older
    # layout, so only a state written by hand or by a test reaches this)
    validated = state.validated_sha or state.head_sha
    if validated and head != validated:
        raise Stop(
            EXIT_ACTION,
            "HEAD moved since validation (%s -> %s); run `revali run` again"
            % (validated[:10], head[:10]),
        )

    # In a linked worktree whose base branch is checked out elsewhere, gh's --delete-branch
    # would try to check out the base here and fail after the PR was merged; do the local
    # part by hand instead. Decided before the CI wait: a refusal must not cost that wait.
    elsewhere = gitops.worktree_holding(base, root)
    if elsewhere and not gitops.is_linked_worktree(root):
        # the primary tree cannot be detached and removed like a linked worktree
        # No alternative is offered: the branch is checked out here, so a new worktree cannot
        # take it, and this tree's .revali state would not follow it anyway.
        raise Stop(
            EXIT_ERROR,
            "%s is checked out in %s; remove or switch that worktree, then merge again "
            "(the layout that works alone is a linked worktree from the start: docs/workflow.md, "
            '"Several agents on one repository")' % (base, elsewhere),
        )

    # before the CI wait, like the worktree check: a refusal must not cost that wait
    check_title(state, rdir, root, log)
    check_labels(cfg, state, rdir, root, log)
    # read before the merge: `--delete-branch` makes the branch's commits unreachable
    new_commit = cfg.merge.method != "rebase"
    messages = _branch_messages(state, root, new_commit, log)
    body_path = ""
    if messages is not None and new_commit:
        # with `merge` the branch's own commits stay on the base branch and name their authors
        authors = _other_authors(state, root, log) if cfg.merge.method == "squash" else []
        body_path = commit_body(cfg, state, rdir, messages, authors)

    if cfg.merge.wait_for_checks:
        wait_for_checks(
            state.pr_number,
            root,
            cfg.merge.checks_timeout_min,
            cfg.merge.required_checks,
            log,
            os.path.join(rdir, cfg.paths.logs_dir),
        )

    fixes = issues.referenced_issues(messages or [], state.issues)

    argv = ["pr", "merge", str(state.pr_number), "--%s" % cfg.merge.method]
    if elsewhere:
        log.stage(
            "merge",
            "gh %s (worktree mode: %s is checked out in %s)" % (" ".join(argv), base, elsewhere),
        )
    else:
        argv.append("--delete-branch")
        log.stage("merge", "gh " + " ".join(argv))
    if body_path:
        argv += ["--body-file", body_path]
    state.pending_effect = "merge"
    state.save(rdir)
    res = run_retry(resolve("gh") + argv, retries=0, cwd=root, log=log.detail, timeout=300)
    if not res.ok:
        # gh can fail on its local follow-up after the PR itself merged; the PR is the truth
        if pr_merged(state.pr_number, root, log):
            log.stage(
                "merge",
                "gh reported an error but PR #%d is merged: %s"
                % (state.pr_number, res.text.strip()[:200]),
            )
        else:
            state.pending_effect = ""
            state.save(rdir)
            raise Stop(EXIT_ERROR, "gh pr merge failed: %s" % res.text.strip()[:400])
    state.pending_effect = ""
    state.set_stage(rdir, "merged", "merged PR #%d into %s" % (state.pr_number, base), EXIT_OK)
    issues.comment_after_merge(state, fixes, root, os.path.join(rdir, cfg.paths.logs_dir), log)

    if elsewhere:
        _worktree_follow_up(root, branch, base, elsewhere, log)
        return EXIT_OK
    # Local follow-up: gh usually switches to the base branch and deletes the local branch itself.
    # git itself failing in either step must not hide that the PR merged (history row,
    # archive); each step says what it could not do
    try:
        note = _update_base(root, base, log)
    except GIT_FAILURES as exc:
        note = (
            "updating the tree stopped: %s; look at %s with `git status`, check out %s and "
            "run `git pull` there" % (one_line(str(exc)), root, base)
        )
    try:
        on = gitops.current_branch(root)  # `git branch -D` does not move HEAD
        removed, why = _delete_local_branch(root, branch, log, when=on == base)
        local = "on %s, branch %s %s%s" % (on, branch, "removed" if removed else "kept", why)
    except GIT_FAILURES as exc:
        local = "could not tell whether branch %s was removed: %s" % (
            branch,
            one_line(str(exc)),
        )
    log.stage("merge", "local: " + local)
    if note:
        # the PR is merged either way, so this is a note and the exit code stays 0
        log.stage("merge", "note: " + note)
    return EXIT_OK


GIT_FAILURES = (ProcError, gitops.GitError, OSError)  # OSError: a spawn error, not a missing file


def _update_base(root: str, base: str, log: RunLog) -> str:
    """Check out `base` if gh left the tree elsewhere, then `git pull --prune`, tried twice
    (worktrees share refs/remotes/, and a fetch elsewhere can make one attempt fail). Returns
    "" when the tree is up to date, else what went wrong and what to run."""
    if gitops.current_branch(root) != base:
        reason = _git_failure(
            lambda: run(resolve("git") + ["checkout", "--quiet", base], cwd=root, log=log.detail)
        )
        if reason:
            return (
                "git checkout %s failed: %s; %s is still on %s and not up to date: check "
                "out %s there and run `git pull`"
                % (base, reason, root, gitops.current_branch(root), base)
            )

    def pull():
        return run(
            resolve("git") + ["pull", "--quiet", "--prune"], cwd=root, log=log.detail, timeout=300
        )

    first = _git_failure(pull)
    if not first:
        return ""
    time.sleep(RETRY_WAIT_S)
    second = _git_failure(pull)
    if not second:
        return ""
    # a first attempt that failed past its fetch (a conflict in the merge or rebase) leaves the
    # tree mid-way, and the second then fails for that reason: the first error is the cause
    reason = first if second == first else "%s; then: %s" % (first, second)
    return (
        "git pull --prune failed twice: %s; %s is not up to date with origin/%s: look at "
        "`git status` there and run `git pull` again" % (reason, root, base)
    )


def _git_failure(call) -> str:
    """ "" when `call()` returns a Result that is ok; otherwise git's error (or the reason it
    could not run) on one line, cut to 200 characters."""
    try:
        res = call()
    except GIT_FAILURES as exc:
        text = str(exc)
    else:
        if res.ok:
            return ""
        text = res.text or "exit %d" % res.returncode
    return one_line(text) or "failed"


def _delete_local_branch(root: str, branch: str, log: RunLog, when: bool) -> tuple:
    """`git branch -D <branch>` when `when` holds and the branch still exists. (removed, why):
    `why` is empty on success or when there was nothing to delete, and names git's error on
    one line otherwise, so the log line says why a branch is still there. git that cannot be
    run raises (GIT_FAILURES); the caller says it could not tell."""
    if not gitops.rev_parse(branch, root):
        return True, ""
    if not when:
        return False, ""
    res = run(resolve("git") + ["branch", "-D", branch], cwd=root, log=log.detail)
    if res.ok:
        return True, ""
    return False, " (git branch -D failed: %s)" % one_line(res.text)


def check_title(state: State, rdir: str, root: str, log: RunLog) -> None:
    """The last chance to keep a stale PR title off the base branch: a squash merge takes the
    title as the commit subject. Reads the PR's title and gives it change.md's when they
    differ; stops with exit 1 when that edit fails. When the title or change.md cannot be read
    there is nothing to compare, and the merge goes on with a warning."""
    from revali.pr import sync_title

    path = os.path.join(rdir, "change.md")
    if not os.path.isfile(path):
        log.stage("merge", "warning: no change.md to check the PR title against")
        return
    try:
        wanted = changedoc.load(path).title.strip()
    except (OSError, ValueError) as exc:  # held open, or bytes that are not UTF-8
        log.stage("merge", "warning: change.md could not be read (%s); PR title not checked" % exc)
        return
    if not wanted:
        log.stage("merge", "warning: change.md has no title to check the PR title against")
        return
    try:
        res = run(
            resolve("gh") + ["pr", "view", str(state.pr_number), "--json", "title"],
            cwd=root,
            log=log.detail,
            timeout=120,
        )
    except ProcError as exc:
        reason = str(exc)
    else:
        current = None
        if res.ok:
            try:
                current = json.loads(res.stdout).get("title")
            except (ValueError, AttributeError):
                current = None
        if isinstance(current, str):
            reason = ""
        elif res.ok:
            reason = "no title in gh's answer"
        else:
            reason = res.text.strip()[:200] or "gh exited %d" % res.returncode
    if reason:
        log.stage(
            "merge",
            "warning: could not read the PR title (%s); merging without checking it" % reason,
        )
        return
    problem = sync_title(root, state.pr_number, current, wanted, log, "merge")
    if problem:
        raise Stop(
            EXIT_ERROR,
            "PR #%d is titled '%s' but change.md says '%s', and the title could not be "
            "changed (%s); not merged, since the squash commit would carry the old title. "
            "Fix the title on GitHub or merge again"
            % (state.pr_number, current.strip(), wanted.strip(), problem),
        )


def check_labels(cfg, state: State, rdir: str, root: str, log: RunLog) -> None:
    """Make the PR's release labels match change.md once more before the merge, as each run
    does (`pr.sync_labels`). Never refuses: the labels group release notes and do not reach
    the base branch, so whatever cannot be read or changed is a warning."""
    from revali.pr import label_names, sync_labels

    path = os.path.join(rdir, "change.md")
    if not cfg.pr.release_labels or not os.path.isfile(path):
        return  # a missing change.md was already reported by check_title
    try:
        doc = changedoc.load(path)
    except (OSError, ValueError):
        return  # reported by check_title
    try:
        res = run(
            resolve("gh") + ["pr", "view", str(state.pr_number), "--json", "labels"],
            cwd=root,
            log=log.detail,
            timeout=120,
        )
    except ProcError as exc:
        reason = str(exc)
    else:
        current = None
        if res.ok:
            try:
                current = label_names(json.loads(res.stdout))
            except ValueError:
                current = None
        if current is not None:
            reason = ""
        elif res.ok:
            reason = "no labels in gh's answer"
        else:
            reason = res.text.strip()[:200] or "gh exited %d" % res.returncode
    if reason:
        log.stage(
            "merge", "warning: could not read the PR's labels (%s); merging without them" % reason
        )
        return
    sync_labels(root, state.pr_number, current, cfg, doc, log, "merge")


def pr_view_state(pr_number: int, cwd: str, log: Optional[RunLog]) -> Tuple[str, str]:
    """(state, problem): the PR's state from `gh pr view <n> --json state`, upper case (OPEN,
    MERGED, CLOSED), or "" and why it could not be read."""
    try:
        res = run(
            resolve("gh") + ["pr", "view", str(pr_number), "--json", "state"],
            cwd=cwd,
            log=log.detail if log else None,
            timeout=120,
        )
    except ProcError as exc:
        return "", one_line(str(exc)) or "gh could not be run"
    if not res.ok:
        return "", one_line(res.text) or "gh exited %d" % res.returncode
    try:
        value = json.loads(res.stdout).get("state")
    except (ValueError, AttributeError):
        value = None
    if not isinstance(value, str) or not value.strip():
        return "", "no state in gh's answer"
    return value.strip().upper(), ""


def pr_merged(pr_number: int, cwd: str, log: Optional[RunLog]) -> bool:
    return pr_view_state(pr_number, cwd, log)[0] == "MERGED"


OUTSIDE_STAGES = {"MERGED": "merged", "CLOSED": "closed"}


def record_outside(root: str, rdir: str, state: State, log: RunLog) -> str:
    """`revali archive`: record a PR that was merged or closed without `revali merge`. Reads
    the PR's state and never changes the PR. MERGED or CLOSED: the stage becomes `merged` or
    `closed` and the stage recorded before is returned. Anything else raises Stop (exit 1)
    with nothing written."""
    number = state.pr_number
    if not number:
        name = safe_branch(state.branch) if state.branch else os.path.basename(rdir)
        raise Stop(
            EXIT_ERROR,
            "no PR number recorded in %s; nothing to look up (`revali clean %s` deletes the "
            "directory)" % (rdir, name),
        )
    try:
        logged_in = gitops.gh_auth_ok(root, log.detail)
    except ProcError as exc:  # gh missing, or `gh auth status` timed out
        raise Stop(
            EXIT_ERROR, "gh could not be run (%s); nothing changed" % one_line(str(exc))
        ) from exc
    if not logged_in:
        raise Stop(EXIT_ERROR, "gh is not logged in; nothing changed")
    found, problem = pr_view_state(number, root, log)
    if found == "OPEN":
        raise Stop(
            EXIT_ERROR,
            "PR #%d is still open; `revali merge` merges it, `revali archive` only records a "
            "PR merged or closed elsewhere" % number,
        )
    if found not in OUTSIDE_STAGES:
        raise Stop(
            EXIT_ERROR,
            "could not tell how PR #%d ended (%s); nothing changed"
            % (number, problem or "gh reports state %s" % found),
        )
    before = state.stage
    # A stage already `merged` was written by `revali merge` (stopped before its move), or by
    # an earlier `archive` whose move failed; only the second sets merged_outside.
    outside = found == "MERGED" and (before != "merged" or state.merged_outside)
    if outside:
        message = "PR #%d merged outside `revali merge`; recorded by `revali archive`" % number
    elif found == "MERGED":
        message = (
            "PR #%d merged by `revali merge`; its record finished by `revali archive`" % number
        )
    else:
        message = "PR #%d closed without merging; recorded by `revali archive`" % number
    saved = (state.pending_effect, state.merged_outside, state.stage, state.message)
    state.pending_effect = ""  # a `revali merge` stopped between its merge and its state write
    state.merged_outside = outside
    try:
        state.set_stage(rdir, OUTSIDE_STAGES[found], message, EXIT_OK)
    except OSError as exc:
        state.pending_effect, state.merged_outside, state.stage, state.message = saved
        raise Stop(
            EXIT_ERROR, "the state file could not be updated (%s); nothing changed" % exc
        ) from exc
    log.stage("archive", message + " (stage was %s)" % before)
    return before


def _unpushed_test_head(state: State, remote: str, root: str) -> bool:
    """The recorded head is one of the reviewer's test commits and `origin/<branch>` (`remote`)
    does not hold it: a run that stopped before pushing that commit has recorded it all the
    same. With no `origin/<branch>` known (pruned once the PR merged) the head is trusted."""
    head = state.head_sha
    return bool(
        head
        and remote
        and head in state.test_commits
        and not gitops.is_ancestor(head, remote, root)
    )


def _covered(tip: str, state: State, remote: str, root: str) -> bool:
    """`tip` holds nothing the PR did not: it is the head revali last saw (`state.head_sha`),
    an ancestor of it, or an ancestor of the remote branch's last known tip (`remote`)."""
    head = "" if _unpushed_test_head(state, remote, root) else state.head_sha
    if head and (tip == head or gitops.is_ancestor(tip, head, root)):
        return True
    return bool(remote) and gitops.is_ancestor(tip, remote, root)


def drop_merged_branch(root: str, state: State, log: RunLog) -> str:
    """After `revali archive` found the PR merged: delete the local branch unless a working
    tree has it checked out or it has commits the PR did not show (made after the last run,
    or a new branch of the same name). Returns the line for the output; git failing is part
    of it."""
    branch = state.branch
    try:
        tip = gitops.rev_parse("refs/heads/" + branch, root)
        if not tip:
            return "local branch %s: none" % branch
        where = root if gitops.current_branch(root) == branch else ""
        where = where or gitops.worktree_holding(branch, root)
        if where:
            return (
                "local branch %s kept: checked out in %s; switch that tree to another branch, "
                "then `git branch -D %s`" % (branch, where, branch)
            )
        remote = gitops.rev_parse("refs/remotes/origin/" + branch, root)
        if not _covered(tip, state, remote, root):
            if tip == state.head_sha:  # distrusted by _unpushed_test_head
                return (
                    "local branch %s kept: its tip %s is the reviewer's test commit, which "
                    "origin/%s does not hold (its push did not go through); delete it "
                    "yourself once nothing on it is needed" % (branch, tip[:10], branch)
                )
            return (
                "local branch %s kept: its tip %s is not in what revali last saw of the PR "
                "(%s) nor in origin/%s; delete it yourself once nothing on it is needed"
                % (branch, tip[:10], (state.head_sha or "no head recorded")[:10], branch)
            )
        removed, why = _delete_local_branch(root, branch, log, when=True)
        return "local branch %s %s%s" % (branch, "removed" if removed else "kept", why)
    except GIT_FAILURES as exc:
        return "could not tell whether local branch %s was removed: %s" % (
            branch,
            one_line(str(exc)),
        )


def archive_summary(state: State, before: str) -> str:
    if state.stage == "closed":
        how = "closed without merging"
    elif not state.merged_outside:
        how = "merged by `revali merge`, which stopped before its archive"
    else:
        how = "merged outside `revali merge`"
    return (
        "ARCHIVED: PR #%d %s (stage was %s)\n  rounds: %d, fix cycles: %d, validations: %d, "
        "cost: $%.2f%s"
        % (
            state.pr_number,
            how,
            before,
            len(state.rounds),
            state.fixes,
            len(state.validations),
            state.cost_usd,
            ", %s" % tokens_line(state) if tokens_line(state) else "",
        )
    )


def _worktree_follow_up(root: str, branch: str, base: str, elsewhere: str, log: RunLog) -> None:
    """After the PR merged from a linked worktree: delete the remote branch, detach this
    worktree at the merged base, drop the local branch, and say what is left to the user.
    The PR is merged whatever happens here, so git failing or not running is a note or part
    of the `worktree:` line, never an exception."""
    reason = _git_failure(
        lambda: run(
            resolve("git") + ["push", "--quiet", "origin", "--delete", branch],
            cwd=root,
            log=log.detail,
            timeout=300,
        )
    )
    if reason:
        log.stage("merge", "note: could not delete origin/%s: %s" % (branch, reason))
    reason = _git_failure(lambda: gitops.fetch("origin", base, root, log.detail, prune=True))
    if reason:
        log.stage("merge", "note: git fetch failed: %s" % reason)
    else:
        reason = _git_failure(
            lambda: run(
                resolve("git") + ["checkout", "--quiet", "--detach", "FETCH_HEAD"],
                cwd=root,
                log=log.detail,
            )
        )
        if reason:
            log.stage("merge", "note: git checkout --detach failed: %s" % reason)
    try:
        removed, why = _delete_local_branch(
            root, branch, log, when=gitops.current_branch(root) == "HEAD"
        )
        local = "local branch %s %s%s" % (branch, "removed" if removed else "kept", why)
    except GIT_FAILURES as exc:
        local = "could not tell whether local branch %s was removed: %s" % (
            branch,
            one_line(str(exc)),
        )
    # asked again, apart from the deletion: a failure here must not lose the deletion's result
    try:
        now = gitops.current_branch(root)
        where = "detached at the merged %s" % base if now == "HEAD" else "still on %s" % now
    except GIT_FAILURES as exc:
        where = "could not tell where this worktree is (%s)" % one_line(str(exc))
    log.stage(
        "merge",
        "worktree: %s, %s; remove this worktree with `git worktree remove %s` and run "
        "`git pull` in %s" % (where, local, root, elsewhere),
    )


def merge_summary(state: State, base: str) -> str:
    per_round = cost_per_round(state)
    return (
        "MERGED: PR #%d into %s\n  rounds: %d, fix cycles: %d, validations: %d, cost: $%.2f\n"
        "%s%s  %s: %s"
        % (
            state.pr_number,
            base,
            len(state.rounds),
            state.fixes,
            len(state.validations),
            state.cost_usd,
            "  %s\n" % per_round if per_round else "",
            "  %s\n" % tokens_line(state) if tokens_line(state) else "",
            "tests archived" if state.tests_mode == "archive" else "tests landed",
            ", ".join(state.test_files) or "none",
        )
    )
