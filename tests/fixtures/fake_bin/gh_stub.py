"""Stand-in for the GitHub CLI, driven by a scenario JSON file.

Env:
  REVALI_FAKE_SCENARIO  path to a JSON file (see DEFAULT below)
  REVALI_FAKE_LOG       path; every invocation's argv is appended as one JSON line
Use via REVALI_GH_CMD="<python> <this file>". In a `RepoCase` revali's calls of it start no process:
tests/helpers.py hands them to `answer` below.
"""

import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fakelog  # noqa: E402

DEFAULT = {
    "auth_exit": 0,
    "login": "me",
    "owner": "me",
    "name": "sample",
    "visibility": "PRIVATE",
    "default_branch": "main",
    "url": "https://github.example/me/sample",
    "prs_open": [],
    "prs_all": [],
    "pr_create": {"number": 7, "url": "https://github.example/me/sample/pull/7"},
    "pr_title": "Add mul to calc",  # the sample change.md title; `pr view` reports it
    "pr_view_exit": 0,
    "title_edit_exit": 0,  # `pr edit --title` only; a body edit always succeeds
    # `pr checks`: the checks of the PR, or a dict for an answer of another shape: {"exit": n,
    # "error": <stderr>, "stdout": <text>}; `checks_sequence` lists one answer per call
    "checks": [],
    "merge_exit": 0,
    "comment_exit": 0,
    "labels": ["bug"],
    "label_list_exit": 0,
    "label_create_exit": 0,
    "label_create_exists": [],  # names `label create` reports as already existing (a race)
    "label_view_exit": 0,  # `api repos/{owner}/{repo}/labels/<name>`: a failure other than 404
    "label_edit_exit": 0,  # `pr edit` with --add-label / --remove-label
    # who wrote the PR's commits, for `pr view`; None: not in the answer
    "pr_author": "me",
    "pr_commits": [{"authors": [{"login": "me", "email": "fixture@example.invalid"}]}],
    "pr_labels": [],  # the labels `pr view` reports on the PR
    "issue_create": {"number": 41, "url": "https://github.example/me/sample/issues/41"},
    "issue_exit": 0,
    # `issue list`: the repository's issues ({"number", "title", "url", "state"}; state
    # defaults to OPEN), filtered by --state like GitHub does; `issue_list_raw` replaces the
    # output when not None
    "issues": [],
    "issue_list_exit": 0,
    "issue_list_raw": None,
    "issue_comment_exit": 0,
    # `api repos/{owner}/{repo}/commits/<sha>/check-runs`: the runs ({"name", "status",
    # "conclusion"}) reported for any commit
    "commit_checks": [],
    "commit_checks_exit": 0,
    # `api repos/{owner}/{repo}/actions/jobs/<id>`: id -> {"status", "conclusion", "steps" (their
    # number), "created_at", "completed_at"}, and `.../actions/runs/<id>`: id -> {"status",
    # "run_attempt"}; each `run rerun <id> --failed` that worked adds one to the attempt
    "jobs": {},
    "runs": {},
    "rerun_exit": 0,
    # `release view <tag>`: tag -> URL of the Releases that exist; any other tag is not found
    "releases": {},
    "release_view_exit": 0,  # a failure other than not found
    "release_view_error": None,  # what that failure prints, when not the default
    "release_create_exit": 0,
    # `api -X POST repos/{owner}/{repo}/releases/generate-notes -f tag_name=<tag> ...`:
    # {"name": <tag>, "body": generated_notes} (a body naming the tag when None);
    # `generate_notes_raw` replaces the whole answer when not None
    "generated_notes": None,
    "generate_notes_exit": 0,
    "generate_notes_raw": None,
    "repo_view_exit": 0,
    # `api repos/{owner}/{repo}/license` ({"path", "sha", "license": {"spdx_id"}}) and
    # `.../releases/latest` (a tag); None: 404
    "license": None,
    "latest_release": None,
    "badge_api_exit": 0,  # a failure of either, other than 404
}


def load_scenario(env):
    data = dict(DEFAULT)
    path = env.get("REVALI_FAKE_SCENARIO")
    if path and os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as fh:
            data.update(json.load(fh))
    return data


def log(argv, env=os.environ, cwd=""):
    path = env.get("REVALI_FAKE_LOG")
    if not path:
        return
    entry = {"exe": "gh", "argv": argv}
    for flag in ("--body-file", "--notes-file"):
        if flag not in argv:
            continue
        # recorded here because the caller may remove the file afterwards
        # (`merge` deletes the record directory once the PR is merged)
        body_path = os.path.join(cwd, argv[argv.index(flag) + 1])
        if os.path.isfile(body_path):
            with open(body_path, "r", encoding="utf-8") as fh:
                entry["body"] = fh.read()
    fakelog.record(path, entry, env)


def reruns(number, env, add=0):
    """How often run `number` was started again, counted in a file beside the scenario."""
    path = env.get("REVALI_FAKE_SCENARIO", "") + ".reruns_" + number
    count = 0
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as fh:
            count = int(fh.read())
    if add:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(str(count + add))
    return count + add


def respond(argv, env, cwd, out, err):
    log(argv, env, cwd)
    sc = load_scenario(env)
    if not argv:
        return 1
    if argv[:2] == ["auth", "status"]:
        return int(sc["auth_exit"])
    if argv[:2] == ["api", "user"]:
        print(sc["login"], file=out)
        return 0
    if argv[:1] == ["api"] and len(argv) > 1 and "/labels/" in argv[1]:
        # one label looked up by name, in any case, as GitHub does
        if int(sc["label_view_exit"]):
            print("gh_stub: label lookup failed (HTTP 502)", file=err)
            return int(sc["label_view_exit"])
        import urllib.parse  # only here: it adds to the start of every other call

        name = urllib.parse.unquote(argv[1].rsplit("/", 1)[1])
        if name.lower() not in {n.lower() for n in sc["labels"]}:
            print("gh: Not Found (HTTP 404)", file=err)
            return 1
        print(json.dumps({"name": name}), file=out)
        return 0
    if argv[:1] == ["api"] and len(argv) > 1 and argv[1].endswith(("/license", "/releases/latest")):
        if int(sc["badge_api_exit"]):
            print("gh_stub: %s failed (HTTP 502)" % argv[1], file=err)
            return int(sc["badge_api_exit"])
        tag = sc["latest_release"]
        data = sc["license"] if argv[1].endswith("/license") else tag and {"tag_name": tag}
        if not data:
            print("gh: Not Found (HTTP 404)", file=err)
            return 1
        print(json.dumps(data), file=out)
        return 0
    if argv[:1] == ["api"] and any("releases/generate-notes" in a for a in argv):
        if int(sc["generate_notes_exit"]):
            print("gh_stub: generate-notes failed (HTTP 502)", file=err)
            return int(sc["generate_notes_exit"])
        if sc["generate_notes_raw"] is not None:
            print(sc["generate_notes_raw"], file=out)
            return 0
        fields = dict(a.split("=", 1) for a in argv if "=" in a and not a.startswith("-"))
        tag = fields.get("tag_name", "")
        body = sc["generated_notes"]
        if body is None:
            body = "## What's Changed\n* a change for %s\n" % tag
        print(json.dumps({"name": tag, "body": body}), file=out)
        return 0
    if argv[:1] == ["api"] and any("/check-runs" in a for a in argv):
        if int(sc["commit_checks_exit"]):
            print("gh_stub: check-runs failed (HTTP 502)", file=err)
            return int(sc["commit_checks_exit"])
        runs = sc["commit_checks"]
        if "--jq" in argv:  # `.check_runs[] | {...}`: one compact object per line, every page
            for item in runs:
                print(
                    json.dumps({k: item.get(k) for k in ("name", "status", "conclusion")}), file=out
                )
        else:
            print(json.dumps({"total_count": len(runs), "check_runs": runs}), file=out)
        return 0
    if argv[:1] == ["api"] and len(argv) > 1 and "/actions/" in argv[1]:
        kind, number = argv[1].rsplit("/", 2)[1:]
        found = sc[kind].get(number)
        if found is None:
            print("gh: Not Found (HTTP 404)", file=err)
            return 1
        if kind == "runs":
            found = dict(found, run_attempt=found["run_attempt"] + reruns(number, env))
        print(json.dumps(found), file=out)
        return 0
    if argv[:2] == ["run", "rerun"]:
        if int(sc["rerun_exit"]):
            print("gh_stub: run rerun failed (HTTP 403)", file=err)
            return int(sc["rerun_exit"])
        reruns(argv[2], env, add=1)
        return 0
    if argv[:2] == ["release", "view"]:
        if int(sc["release_view_exit"]):
            message = sc["release_view_error"] or "gh_stub: release view failed (HTTP 502)"
            print(message, file=err)
            return int(sc["release_view_exit"])
        if argv[2] not in sc["releases"]:
            print("release not found", file=err)
            return 1
        print(sc["releases"][argv[2]], file=out)
        return 0
    if argv[:2] == ["release", "create"]:
        if int(sc["release_create_exit"]):
            print("gh_stub: release create failed (HTTP 502)", file=err)
            return int(sc["release_create_exit"])
        print("%s/releases/tag/%s" % (sc["url"], argv[2]), file=out)
        return 0
    if argv[:2] == ["repo", "view"]:
        if int(sc["repo_view_exit"]):
            print("gh_stub: repo view failed (HTTP 502)", file=err)
            return int(sc["repo_view_exit"])
        print(
            json.dumps(
                {
                    "owner": {"login": sc["owner"]},
                    "name": sc["name"],
                    "visibility": sc["visibility"],
                    "defaultBranchRef": {"name": sc["default_branch"]},
                    "url": sc["url"],
                }
            ),
            file=out,
        )
        return 0
    if argv[:2] == ["pr", "list"]:
        state = argv[argv.index("--state") + 1] if "--state" in argv else "open"
        print(json.dumps(sc["prs_open"] if state == "open" else sc["prs_all"]), file=out)
        return 0
    if argv[:2] == ["pr", "create"]:
        print(sc["pr_create"]["url"], file=out)
        return 0
    if argv[:2] == ["pr", "view"]:
        if int(sc["pr_view_exit"]):
            print("gh_stub: pr view failed", file=err)
            return int(sc["pr_view_exit"])
        labels = [{"name": n} for n in sc["pr_labels"]]
        seen = dict(sc["pr_create"], title=sc["pr_title"], labels=labels)
        if sc["pr_commits"] is not None:
            seen.update(author={"login": sc["pr_author"]}, commits=sc["pr_commits"])
        print(json.dumps(seen), file=out)
        return 0
    if argv[:2] == ["pr", "comment"]:
        return int(sc["comment_exit"])
    if argv[:2] == ["pr", "checks"]:
        seq = sc.get("checks_sequence")
        if seq:
            idx_path = env.get("REVALI_FAKE_SCENARIO", "") + ".checks_idx"
            idx = 0
            if os.path.isfile(idx_path):
                with open(idx_path, "r", encoding="utf-8") as fh:
                    idx = int(fh.read().strip() or 0)
            with open(idx_path, "w", encoding="utf-8") as fh:
                fh.write(str(idx + 1))
            checks = seq[min(idx, len(seq) - 1)]
        else:
            checks = sc["checks"]
        if isinstance(checks, dict):
            print(checks.get("stdout", ""), end="", file=out)
            print(checks.get("error", ""), file=err)
            return int(checks.get("exit", 0))
        if not checks:
            print("no checks reported on the '%s' branch" % "x", file=err)
            return 1
        print(json.dumps(checks), file=out)
        return 0
    if argv[:2] == ["pr", "edit"]:
        if "--title" in argv and int(sc["title_edit_exit"]):
            print("gh_stub: pr edit --title failed", file=err)
            return int(sc["title_edit_exit"])
        labelled = "--add-label" in argv or "--remove-label" in argv
        if labelled and int(sc["label_edit_exit"]):
            print("gh_stub: pr edit label failed", file=err)
            return int(sc["label_edit_exit"])
        return 0
    if argv[:2] == ["pr", "ready"]:
        return 0
    if argv[:2] == ["pr", "merge"]:
        return int(sc["merge_exit"])
    if argv[:2] == ["label", "list"]:
        if int(sc["label_list_exit"]):
            print("gh_stub: label list failed", file=err)
            return int(sc["label_list_exit"])
        print(json.dumps([{"name": n} for n in sc["labels"]]), file=out)
        return 0
    if argv[:2] == ["label", "create"]:
        if argv[2:3] and argv[2].lower() in {n.lower() for n in sc["label_create_exists"]}:
            # gh's answer when the label appeared since the lookup
            print(
                'label with name "%s" already exists; use `--force` to update its color '
                "and description" % argv[2],
                file=err,
            )
            return 1
        if int(sc["label_create_exit"]):
            print("gh_stub: label create failed", file=err)
            return int(sc["label_create_exit"])
        return 0
    if argv[:2] == ["issue", "create"]:
        if int(sc["issue_exit"]):
            print("gh_stub: issue create failed", file=err)
            return int(sc["issue_exit"])
        print(sc["issue_create"]["url"], file=out)
        return 0
    if argv[:2] == ["issue", "comment"]:
        return int(sc["issue_comment_exit"])
    if argv[:2] == ["issue", "list"]:
        if int(sc["issue_list_exit"]):
            print("gh_stub: issue list failed", file=err)
            return int(sc["issue_list_exit"])
        if sc["issue_list_raw"] is not None:
            print(sc["issue_list_raw"], file=out)
            return 0
        state = argv[argv.index("--state") + 1].upper() if "--state" in argv else "OPEN"
        limit = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else 30
        rows = [
            {k: i[k] for k in ("number", "title", "url") if k in i}
            for i in sc["issues"]
            if state == "ALL" or str(i.get("state", "OPEN")).upper() == state
        ]
        print(json.dumps(rows[:limit]), file=out)
        return 0
    print("gh_stub: unhandled: %s" % " ".join(argv), file=err)
    return 2


def answer(argv, env=os.environ, cwd=""):
    """(exit code, stdout, stderr) of `gh <argv>` in the environment `env` and the directory
    `cwd`. `RepoCase` calls this in the test process, and the program below prints it: one
    code for both, so that they cannot differ."""
    out, err = io.StringIO(), io.StringIO()
    try:
        code = respond(argv, env, cwd, out, err)
    except Exception:  # as the interpreter ends a program
        import traceback  # only here: it adds to the start of every other call

        traceback.print_exc(file=err)
        code = 1
    return code, out.getvalue(), err.getvalue()


def main(argv):
    code, out, err = answer(argv)
    sys.stdout.write(out)
    sys.stderr.write(err)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
