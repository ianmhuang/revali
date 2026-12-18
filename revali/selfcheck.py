"""The author's AC self-check: `<state_dir>/<branch>/selfcheck.md`.

Before the first review round the author writes one line per acceptance criterion of
`change.md`: where the code and the test for it are, or that it is not met and why.
Preflight checks that every AC id has a line (`check`). The Reviewer prompt never
carries the file.

Nothing here starts a process or touches git. Removing this module and its call in
preflight removes the feature.
"""

import os
import re
from dataclasses import dataclass, field
from typing import List, Optional

FILENAME = "selfcheck.md"
DOCS_KIND = "docs"
LINE_RE = re.compile(r"^\s*(?:[-*]\s*)?(AC-\d+)\s*[:\uff1a]\s*(.*?)\s*$")
NOT_MET_RE = re.compile(r"not met\b", re.IGNORECASE)
FORMAT = "- AC-n: <code location>; <test name>"
FORMAT_NOT_MET = "- AC-n: not met: <reason>"


@dataclass
class Outcome:
    """What the check found: `problem` stops preflight with exit 2 when not empty."""

    applies: bool = False
    problem: str = ""
    notes: List[str] = field(default_factory=list)
    summary: str = ""  # the line preflight prints when the check passed


def source(rdir: str) -> Optional[str]:
    """The file the check reads; None when there is none."""
    path = os.path.join(rdir, FILENAME)
    return path if os.path.isfile(path) else None


def check(
    rdir: str,
    ac_ids: List[str],
    kind: str,
    diff_lines: int,
    rounds_done: int,
    required: bool,
    min_lines: int,
    shown: str,
) -> Outcome:
    """The self-check for one preflight. It applies before the first round only, to a
    change that is not `kind: docs`, of at least `min_lines` lines. `required` is
    `[review] selfcheck`: without it a missing file is no problem, a present one is still
    checked. `shown` is the file's path as messages name it."""
    if rounds_done or kind == DOCS_KIND or diff_lines < min_lines:
        return Outcome()
    path = source(rdir)
    if path is None:
        if not required:
            return Outcome(applies=True)
        return Outcome(
            applies=True,
            problem="%s is missing; [review] selfcheck requires it for a change of %d lines "
            "or more before the first review round. Write one line per AC of change.md: "
            '"%s", or "%s"' % (shown, min_lines, FORMAT, FORMAT_NOT_MET),
        )
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        return Outcome(applies=True, problem="cannot read %s: %s" % (shown, exc))
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return Outcome(applies=True, problem="%s is not valid UTF-8" % shown)
    return _judge(text, ac_ids, shown)


def _judge(text: str, ac_ids: List[str], shown: str) -> Outcome:
    seen: List[str] = []
    not_met: List[str] = []
    for line in text.splitlines():
        found = LINE_RE.match(line)
        if not found:
            continue
        ac, rest = found.group(1), found.group(2)
        if ac not in seen:
            seen.append(ac)
        if NOT_MET_RE.match(rest) and ac not in not_met:
            not_met.append(ac)
    out = Outcome(applies=True)
    missing = [ac for ac in ac_ids if ac not in seen]
    if missing:
        out.problem = '%s has no line for %s; each AC of change.md needs one: "%s", or "%s"' % (
            shown,
            ", ".join(missing),
            FORMAT,
            FORMAT_NOT_MET,
        )
        return out
    extra = [ac for ac in seen if ac not in ac_ids]
    if extra:
        out.notes.append("%s names %s, which change.md does not have" % (shown, ", ".join(extra)))
    not_met = [ac for ac in ac_ids if ac in not_met]
    if not_met:
        out.notes.append(
            "%s marks %s not met; say in change.md why, so the review reads it as a known "
            "gap" % (shown, ", ".join(not_met))
        )
    out.summary = "selfcheck: %d AC, %d not met" % (len(ac_ids), len(not_met))
    return out
