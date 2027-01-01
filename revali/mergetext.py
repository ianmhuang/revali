"""The body of the commit `revali merge` leaves on the base branch.

Without one GitHub strings the messages of the branch's commits together: steps on the way,
some undone by a later one. This body says what changed, why and how it was checked, from
change.md and the state, and carries over only the lines of those messages that something
else acts on: closing references, breaking changes, co-authors and sign-offs.
"""

import re
import textwrap
from collections import Counter
from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple

from revali.changedoc import related_items
from revali.config import Config, release_label
from revali.state import State

WIDTH = 72
NOT_STATED = "not stated"
UNKNOWN = "unknown"
SEVERITIES = ("high", "medium", "low")

_COMMENT = re.compile(r"<!--.*?-->", re.S)
_ITEM = re.compile(r"^([ \t]*)(?:[-*+]|\d+[.)])\s+(.*)$")
# The items that end a paragraph without a blank line between, as in Markdown: a wrapped line
# may well start with another number.
_LIST_BELOW = re.compile(r"^[ \t]*(?:[-*+]|1[.)])\s+\S")
# What GitHub closes an issue on: a keyword, an optional colon, then #n, owner/repo#n or the
# issue's URL. Wider than issues.FIX_REF, which only decides where revali itself comments.
_CLOSES = re.compile(
    r"(?<![\w-])(?:fix(?:e[sd])?|close[sd]?|resolve[sd]?):?\s+"
    r"(?:(?:[\w.-]+/[\w.-]+)?#\d+|https?://[^\s/]+/[\w.-]+/[\w.-]+/issues/\d+)\b",
    re.I,
)
_PEOPLE = re.compile(r"^(?:co-authored-by|signed-off-by):\s*\S", re.I)
_CO_AUTHOR = re.compile(r"^co-authored-by:.*<([^<>]*)>\s*$", re.I)
_BREAKING = re.compile(r"^BREAKING[ -]CHANGE:\s*\S")
# Another trailer ends the wrapped lines of a BREAKING CHANGE. A name with a dash is always
# one; one word is only with a capital and when nothing but trailers follows (_only_trailers),
# since a wrapped line can start with "Note: " or "value: " too.
_TRAILER = re.compile(r"^[A-Za-z]+(?:-[A-Za-z]+)+:\s")
_WORD_TRAILER = re.compile(r"^[A-Z][A-Za-z]*:\s")


@dataclass
class MergeText:
    body: str
    # the same text before it is wrapped: what the credential scan reads, one paragraph a line
    plain: str


def first_block(section: str) -> str:
    """What a change.md section says first, as one line: its first paragraph, or, when it
    starts with a list, that list's first item and how many more there are; "" for an empty
    section. The whole list would be long: most What sections are one, 2 KB in the median."""
    lines = _COMMENT.sub("", section).strip().splitlines()
    first = _ITEM.match(lines[0]) if lines else None
    block = [first.group(2)] if first else lines[:1]
    for line in lines[1:]:
        if not line.strip() or (_ITEM if first else _LIST_BELOW).match(line):
            break
        block.append(line)
    text = " ".join(" ".join(block).split())
    more = 0
    for line in lines[1:] if first else []:
        item = _ITEM.match(line)
        if item and item.group(1) == first.group(1):
            more += 1
        elif line.strip() and not item and not line[:1].isspace():
            break  # the list has ended
    return text + (" (and %d more in the PR)" % more if more else "")


def _only_trailers(lines: List[str]) -> bool:
    """Whether `lines`, up to the first blank one, are trailers and their indented wraps."""
    for line in lines:
        if not line.strip():
            break
        if not line[0].isspace() and not any(
            p.match(line) for p in (_WORD_TRAILER, _TRAILER, _CLOSES, _BREAKING)
        ):
            return False
    return True


def carried_over(messages: List[str]) -> Tuple[List[str], List[str]]:
    """(breaking changes and closing references, co-authors and sign-offs) of the branch's
    commit messages, in the order they appear; lines equal but for case and spacing once."""
    notes: List[str] = []
    people: List[str] = []
    seen = set()

    def add(to: List[str], text: str) -> None:
        text = " ".join(text.split())
        if text.lower() not in seen:
            seen.add(text.lower())
            to.append(text)

    for message in messages:
        breaking = ""
        lines = message.splitlines() + [""]
        for i, line in enumerate(lines):
            closes = [m.group(0) for m in _CLOSES.finditer(line)]
            starts = _BREAKING.match(line)
            ends = not line.strip() or starts or _TRAILER.match(line) or _CLOSES.match(line)
            ends = ends or (_WORD_TRAILER.match(line) and _only_trailers(lines[i:]))
            if breaking and ends:
                add(notes, breaking)
                breaking = ""
            if starts:
                breaking = line
            elif breaking:
                breaking += " " + line
            elif _PEOPLE.match(line):
                add(people, line)
            for ref in [] if breaking else closes:
                add(notes, ref)
    return notes, people


def uncredited(people: List[str], authors: List[Tuple[str, str]]) -> List[str]:
    """A co-author line for each of `authors` (name, email) whose email no line of `people`
    names as a co-author yet. GitHub adds these to its own squash text, not to a given one."""
    credited = {m.group(1).strip().lower() for m in map(_CO_AUTHOR.match, people) if m}
    lines = []
    for name, email in authors:
        if email.lower() not in credited:
            credited.add(email.lower())
            lines.append("Co-Authored-By: %s <%s>" % (name, email))
    return lines


def count(n: int, noun: str) -> str:
    return "%d %s%s" % (n, noun, "" if n == 1 else "s")


def last_findings(state: State) -> str:
    """The last round's findings by severity: "1 medium finding, 2 low findings"."""
    found = Counter(
        f.get("severity") for f in (state.rounds[-1].get("data") or {}).get("findings") or []
    )
    return ", ".join(count(found[s], s + " finding") for s in SEVERITIES if found[s]) or (
        "no findings"
    )


def checked(doc, state: State) -> str:
    """How the change was checked, from the state's last validation and last round."""
    platforms = (state.validations[-1].get("platforms") or []) if state.validations else []
    if not state.validations:
        ran = "not validated"
    elif doc.kind == "docs":
        ran = "no tests run (docs)"
    else:
        ran = ", ".join(
            "%s %s"
            % (p.get("name") or UNKNOWN, "passed" if p.get("result") == "PASS" else "failed")
            for p in platforms
        ) or ("passed" if state.validations[-1].get("result") == "PASS" else "failed")
    parts = [ran, count(len(state.rounds), "review round")]
    if state.rounds:
        parts.append("last round: " + last_findings(state))
    return "; ".join(parts)


def model_record(doc, state: State, engines: Dict[int, str]) -> List[str]:
    """Who wrote and who reviewed: one line per reviewer model, with its engine and rounds."""
    lines = ["Revali-Author-Model: %s" % (doc.author_model or UNKNOWN)]
    rounds: Dict[Tuple[str, str], List[int]] = {}
    for r in state.rounds:
        number = r.get("round", 0)
        key = (r.get("model") or UNKNOWN, engines.get(number) or UNKNOWN)
        rounds.setdefault(key, []).append(number)
    for (model, engine), numbers in rounds.items():
        lines.append(
            "Revali-Reviewer-Model: %s (%s, round%s %s)"
            % (model, engine, "" if len(numbers) == 1 else "s", ", ".join(map(str, numbers)))
        )
    if not rounds:
        lines.append("Revali-Reviewer-Model: " + UNKNOWN)
    return lines


def _is_major(cfg: Config, doc) -> bool:
    return (release_label(cfg, doc) or doc.release).lower() == "major"


def _wrap(text: str) -> str:
    return textwrap.fill(
        text,
        WIDTH,
        initial_indent="- ",
        subsequent_indent="  ",
        break_long_words=False,
        break_on_hyphens=False,
    )


def compose(
    cfg: Config,
    doc,
    state: State,
    messages: List[str],
    engines: Dict[int, str],
    title: str = "",
    authors: Sequence[Tuple[str, str]] = (),
) -> MergeText:
    """The commit's body. `messages` are the branch's commit messages, oldest first;
    `engines` maps a round to the engine that ran it; `title` goes on top when given;
    `authors` are the (name, email) of the commit authors to credit beside the PR's."""
    notes, people = carried_over(messages)
    people += uncredited(people, list(authors))
    bullets = [
        ("Type", doc.kind or NOT_STATED),
        ("What", first_block(doc.section("what")) or NOT_STATED),
        ("Why", first_block(doc.section("why")) or NOT_STATED),
    ]
    if _is_major(cfg, doc) and not any(_BREAKING.match(n) for n in notes):
        impact = first_block(doc.section("impact_on_users"))
        bullets.append(("Breaking", impact or "yes (release label major)"))
    related = related_items(doc.section("related"))[0]
    if related:
        bullets.append(("Related", "; ".join("%s (%s)" % item for item in related)))
    bullets.append(("Checked", checked(doc, state)))
    plain = ["%s: %s" % bullet for bullet in bullets]
    wrapped = [_wrap(line) for line in plain]
    tail = ["\n".join(part) for part in (notes, model_record(doc, state, engines) + people) if part]
    head = [title] if title else []
    return MergeText(
        body="\n\n".join(head + ["\n".join(wrapped)] + tail) + "\n",
        plain="\n".join(head + plain + tail) + "\n",
    )
