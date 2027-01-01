"""What revali's texts on a PR share: the line that gives the result, and the collapsed block.

The line is made of the state only, never of what the Reviewer wrote, so it is the same on a
public repository as on a private one.
"""

import re
from typing import List

from revali import mergetext
from revali.state import State

# The result for a stage; `needs_action` depends on the last verdict (ACTIONS).
RESULTS = {
    "preflight": "Review running",
    "pr": "Review running",
    "review": "Review running",
    "validate": "Validation running",
    "ready_to_merge": "Ready to merge",
    "needs_human": "A human must decide",
    "stopped": "Stopped before a result",
    "error": "Ended by an error",
    "merged": "Merged",
    "closed": "Closed without a merge",
}
ACTIONS = {
    "CHANGES_REQUESTED": "Changes requested",
    "NEEDS_INFO": "Question for the author",
    "FAIL": "Validation failed",
}
ACTION = "The author has to act"  # needs_action for another reason than the last verdict
# The line, when it is the first one of a PR text.
RESULT_LINE = re.compile(
    r"\A\*\*(%s)\. [^\n]*\*\*\r?\n\r?\n" % "|".join([*RESULTS.values(), *ACTIONS.values(), ACTION])
)
_STAGE_LINE = re.compile(r"^stage: `\w+`(?=\r?$)", re.M)


def fold(summary: str, lines: List[str]) -> List[str]:
    """`lines` in one collapsed block under `summary`, in bold; nothing for no lines. GitHub
    renders the Markdown in it only after the blank line."""
    if not lines:
        return []
    return ["<details>", "<summary><b>%s</b></summary>" % summary, "", *lines, "</details>", ""]


def result_line(doc, state: State) -> str:
    """The result and the numbers behind it, in one line; "" before the first review round."""
    if not state.rounds:
        return ""
    result = RESULTS.get(state.stage) or ACTIONS.get(state.last_verdict, ACTION)
    return "**%s. %s; %s; last round: %s**" % (
        result,
        mergetext.count(len(state.rounds), "review round"),
        _validation(doc, state),
        mergetext.last_findings(state),
    )


def _validation(doc, state: State) -> str:
    if not state.validations:
        return "not validated"
    if doc.kind == "docs":
        return "no tests run (docs)"
    last = state.validations[-1]
    text = "last validation " + ("passed" if last.get("result") == "PASS" else "failed")
    after = last.get("round") or len(state.rounds)
    return text + (" (after round %d)" % after if after < len(state.rounds) else "")


def restated(body: str, stage: str) -> str:
    """The PR text `body` with the result and the stage of `stage`, the rest as it is; "" when
    it has no result line."""
    m = RESULT_LINE.match(body)
    if not m:
        return ""
    rest = body[m.end(1) :]
    found = list(_STAGE_LINE.finditer(rest))
    if found:  # revali's own line is the last thing in the text; change.md may hold one too
        last = found[-1]
        rest = rest[: last.start()] + "stage: `%s`" % stage + rest[last.end() :]
    return "**" + RESULTS[stage] + rest
