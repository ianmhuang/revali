"""What a run adds to its history row for `revali stats --quality` (M3.96.1).

Only numbers about the change: nothing here decides anything, and a number that cannot be
had is left out of the row, which `stats` shows as no data."""

import os
import re
from typing import Dict, Tuple

from revali import gitops, testarchive
from revali.preflight import Context
from revali.procs import ProcError
from revali.review import under_test_dir
from revali.state import State, read_text

TEST_DIRS = frozenset(("test", "tests", "__tests__"))
TEST_NAME = re.compile(r"test_.+|.+[._](test|spec)\.[^.]+", re.IGNORECASE)
DOCUMENTS = (".md", ".markdown")


def kind_field(ctx: Context) -> Dict[str, str]:
    """The `kind:` of the change, for every row a round writes."""
    return {"kind": ctx.doc.kind}


def failure_fields(ctx: Context, outcome) -> dict:
    """The row of a run whose validation failed: the cause of each failed platform."""
    causes = [
        (part.diagnosis or {}).get("cause") or "unknown"
        for part in outcome.platforms
        if part.result == "FAIL"
    ]
    return {**kind_field(ctx), "failed_causes": causes}


def ready_fields(ctx: Context, state: State, rdir: str, data: dict) -> dict:
    """The row of a run that reached ready to merge; `data` is the last round's answer."""
    tested = {str(ac) for test in data.get("tests") or [] for ac in test.get("covers") or []}
    acs = ctx.doc.ac_ids
    out = {
        **kind_field(ctx),
        "acs": len(acs),
        "acs_untested": sum(ac not in tested for ac in acs),
        **ctx.doc.escape_fields(),
    }
    try:
        code, tests, reviewer = added_lines(ctx, state, rdir)
    except (gitops.GitError, ProcError, OSError, UnicodeDecodeError):
        return out  # the run has passed; these numbers may not stop it
    return {**out, "code_lines": code, "test_lines": tests, "reviewer_test_lines": reviewer}


def added_lines(ctx: Context, state: State, rdir: str) -> Tuple[int, int, int]:
    """(code, tests, the reviewer's tests) in lines the change adds. The reviewer's count among
    the tests in both modes of `[review] tests`: an archived file is not in the diff, so its
    lines are read from the archive. Markdown and `[review] exclude` are neither."""
    code = tests = 0
    mine = set(state.test_files)
    reviewer = 0
    for added, _, names in gitops.diff_numstat(*ctx.compared, ctx.repo_root):
        path = names[-1]
        if path in mine:
            reviewer += added
        elif path.lower().endswith(DOCUMENTS) or gitops.left_out(names, ctx.cfg.review.exclude):
            continue
        elif is_test(path, ctx.cfg.project.test_dir):
            tests += added
        else:
            code += added
    if testarchive.archive_mode(ctx, state):
        root = testarchive.archive_dir(rdir)
        for path in mine:
            full = os.path.join(root, path)
            if os.path.isfile(full):
                reviewer += len(read_text(full).splitlines())
    return code, tests + reviewer, reviewer


def is_test(path: str, test_dir: str) -> bool:
    """Whether a changed file is a test, by its path alone: under `test_dir` or a directory
    called test or tests, or named the way test files are (test_x.py, x_test.go, x.spec.ts)."""
    if under_test_dir(path, test_dir):
        return True
    *folders, name = path.split("/")
    if name.lower().endswith(DOCUMENTS):
        return False
    return any(part.lower() in TEST_DIRS for part in folders) or bool(TEST_NAME.fullmatch(name))
