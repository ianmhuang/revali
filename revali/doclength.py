"""Text in Markdown that is too long to read: preflight's reminder (`[docs] check`).

Length is counted in words. A Chinese, Japanese or Korean character counts as 0.6 of one. Chinese
and Japanese put no space between words, and a Korean word holds several English ones. On 1,136
paragraphs of the Vue documentation and its Chinese translation one character stood for 0.57
English words; Japanese and Korean were not measured. Which form suits which content is in
skill/writing-documents.md.
"""

from __future__ import annotations

import os
import re
from collections import Counter, namedtuple
from typing import List

LIMITS = {"paragraph": 80, "item": 60, "cell": 40, "page": 1500}
NAMES = {"paragraph": "paragraph", "item": "list item", "cell": "table cell", "page": "page"}
ADVICE = {
    "paragraph": "make it a list (steps, conditions), a table (things with several properties) or "
    "a diagram (branches, several parties), or give it its own section",
    "item": "keep the point here and move the details to a table or a section of their own",
    "cell": "keep the fact here and move the details below the table",
    "page": "split it by topic, and leave the old page as the index of the new ones",
}
# the page limit is for what a person reads from top to bottom; these have limits of their own
# (a README) or are read by agents
NO_PAGE_LIMIT = {"readme.md", "agents.md", "claude.md", "gemini.md", "conventions.md", "skill.md"}

# kind: paragraph, item, cell or diagram; line: its first one; size: words, or lines of a diagram;
# section: the number of the heading it stands under
Block = namedtuple("Block", "kind line size section text")
Long = namedtuple("Long", "line kind size wide")  # wide: holds characters counted as 0.6

_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]")
_CJK_MARK = re.compile(r"[\u3000-\u303f\uff00-\uffef]")  # full-width punctuation
_FENCE = re.compile(r"(`{3,}(?!.*`)|~{3,})\s*(\w*)")
_ITEM = re.compile(r"(?:[-*+]|\d+[.)])\s+")
_QUOTE = re.compile(r"(?:>\s*)+")
_HEADING = re.compile(r"#{1,6}\s")
_RULE = re.compile(r"(?:=+|-{3,}|\*{3,}|_{3,})$")  # also the line under a heading
_ADDRESS = re.compile(r"\[(?!\^)[^\]]+\]:\s+\S")  # a link's address on a line of its own
_JUMP = re.compile(r"\W*\[[^\]]+\]\(#[^)\s]*\)\W*")  # a link within the page, alone: back to top
_RAW = re.compile(r"<(script|style|pre|textarea)\b", re.I)
_DELIMITER = re.compile(r"\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?$|\|\s*:?-+:?\s*\|$")
_CELL = re.compile(r"(?<!\\)\|")
# in this order: a code span stays as it is; an image, a comment and a tag go
_MARKUP = re.compile(
    r"(`+[^`]*`+)|!\[[^\]]*\]\([^)]*\)|<!--.*?-->|</?[a-zA-Z][\w-]*(?:\s[^<>]*=[^<>]*)?/?>"
)
_LINK = re.compile(r"\]\((?:[^()]|\([^()]*\))*\)")


def _plain(text: str) -> str:
    return _LINK.sub("]", _MARKUP.sub(lambda m: m.group(1) or "", text))


def size(text: str) -> int:
    """The length of a text in words."""
    text = _plain(text)
    wide = len(_CJK.findall(text))
    rest = _CJK_MARK.sub(" ", _CJK.sub(" ", text)).split()
    return sum(any(c.isalnum() for c in w) for w in rest) + (6 * wide + 5) // 10


def blocks(text: str) -> List[Block]:
    """The paragraphs, list items, table cells and diagrams of a page. Left out are front matter,
    headings, code, HTML that shows no text, a paragraph that is only a link within the page
    (`Back to top`), and the marker of an item or a quotation."""
    lines = [x.rstrip() for x in text.lstrip("\ufeff").replace("\r\n", "\n").split("\n")]
    found: List[Block] = []
    held: List[str] = []
    kind, start, section = "", 0, 0
    fence, opened, diagram = "", 0, False
    until = ""  # what ends a comment or a script
    table = False
    listed = False  # in a list: an indented paragraph belongs to its item

    def close() -> None:
        nonlocal kind
        if kind:
            joined = " ".join(" ".join(held).split())
            if kind != "paragraph" or not _JUMP.fullmatch(joined):
                found.append(Block(kind, start, size(joined), section, joined))
        held.clear()
        kind = ""

    first = 0
    if lines[0] in ("---", "+++") and lines[0] in lines[1:]:  # YAML or TOML
        first = lines.index(lines[0], 1) + 1
    for at in range(first, len(lines)):
        line, no = lines[at], at + 1
        quote = _QUOTE.match(line.lstrip())
        bare = line.lstrip()[quote.end() :] if quote else line.strip()
        mark = _FENCE.match(bare)
        if fence:
            if mark and mark.group(1).startswith(fence) and not bare.strip("`~"):
                if diagram:
                    found.append(Block("diagram", opened, no - opened - 1, section, ""))
                fence = ""
            continue
        if until:
            until = "" if until in bare.lower() else until
            continue
        if line.startswith(("|", "```", "~~~")):
            listed = False
        if mark:
            close()
            fence, opened, diagram = mark.group(1), no, mark.group(2) == "mermaid"
            continue
        raw = _RAW.match(bare)
        if raw or bare.startswith("<!--"):
            close()
            end = "</%s>" % raw.group(1).lower() if raw else "-->"
            until = "" if end in bare.lower() else end
            continue
        if _HEADING.match(bare):
            close()
            section += not quote
            listed = table = False
            continue
        below = lines[at + 1].lstrip("> ") if at + 1 < len(lines) else ""
        table = "|" in bare and (table or bare.startswith("|") or bool(_DELIMITER.match(below)))
        if table:
            close()
            if not _DELIMITER.match(bare):
                for cell in _CELL.split(bare.strip().strip("|")):
                    cell = " ".join(cell.split())
                    found.append(Block("cell", no, size(cell), section, cell))
            continue
        if not _plain(bare).strip() or _RULE.match(bare) or _ADDRESS.match(bare):
            close()
            continue
        item = _ITEM.match(bare)
        if item:
            close()
            kind, start, listed = "item", no, True
        elif not kind:
            listed = listed and line.startswith((" ", "\t"))
            if line.startswith(("    ", "\t")) and not listed:
                continue  # indented code
            kind, start = "paragraph", no
        held.append(_QUOTE.sub("", bare[item.end() :], count=1) if item else bare)
    close()
    return found


def page_words(found: List[Block]) -> int:
    return sum(b.size for b in found if b.kind != "diagram")


def _tokens(text: str) -> Counter:
    return Counter(_CJK.findall(text) + re.findall(r"\w+", _CJK.sub(" ", text)))


def _origins(new: List[Block], old: List[Block]) -> List[int]:
    """For each of `new` the size of the text in `old` that it mostly consists of; 0 for new
    text. The closest pairs first, and a word of `old` counts once: a paragraph cut in two is
    the origin of both parts, and not of text added beside them in the same words."""
    mine = [_tokens(b.text) for b in new]
    left = [_tokens(b.text) for b in old]
    sizes = [0] * len(new)
    need = [(m.total() + 1) // 2 for m in mine]  # half of its words make a text an old one
    shared = {(i, n): (m & t).total() for i, m in enumerate(mine) for n, t in enumerate(left)}
    while True:
        # an overlap only falls as words are used up: what is too little now stays so
        shared = {pair: count for pair, count in shared.items() if count >= max(1, need[pair[0]])}
        if not shared:
            break
        i, n = max(shared, key=lambda pair: (shared[pair], -pair[0]))
        sizes[i] = old[n].size
        left[n] = left[n] - mine[i]
        shared = {pair: count for pair, count in shared.items() if pair[0] != i}
        shared.update({(j, k): (mine[j] & left[n]).total() for j, k in shared if k == n})
    return sizes


def grown(new: str, old: str = "", page: bool = True) -> List[Long]:
    """The text of `new` over a limit that is not in `old`, or is shorter there. A kind is only
    looked at when `new` has more words over its limit than `old`; `page` is the limit for the
    page as a whole, which counts once: when `old` was within it."""
    now, then = blocks(new), blocks(old)
    out: List[Long] = []
    for kind in ("paragraph", "item", "cell"):
        limit = LIMITS[kind]
        mine, others = ([b for b in x if b.kind == kind] for x in (now, then))
        excess, was = (sum(max(0, b.size - limit) for b in x) for x in (mine, others))
        if excess <= was:
            continue
        same = Counter(b.text for b in others)
        fresh = []
        for b in mine:
            if same[b.text]:
                same[b.text] -= 1
            elif b.size > limit:
                fresh.append(b)
        rest = [b for b in others if b.size > limit and same[b.text]]
        for b, origin in zip(fresh, _origins(fresh, rest), strict=True):
            if b.size > origin:
                out.append(Long(b.line, kind, b.size, bool(_CJK.search(b.text))))
    total = page_words(now)
    if page and total > LIMITS["page"] >= page_words(then):
        out.append(Long(1, "page", total, any(_CJK.search(b.text) for b in now)))
    return sorted(out)


def has_page_limit(path: str) -> bool:
    return os.path.basename(path).lower() not in NO_PAGE_LIMIT
