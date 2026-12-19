"""Prose lines a change left much longer than the lines around them (preflight's reminder).

A sentence spliced into a wrapped paragraph leaves one long line that no formatter touches:
Markdown, docstrings, whole-line comments and Kconfig help texts. Projects wrap at different
widths, so a line is measured against the text around it, not against a fixed limit.
"""

from __future__ import annotations

import io
import os
import re
import tokenize
import unicodedata
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Set, Tuple

MARGIN = 8  # columns over the surrounding width before a line counts as long
MIN_WIDTH = 60  # a narrower line is never reported
MAX_AROUND = 100  # wider surroundings are text nobody wraps
MIN_SAMPLE = 5  # wrapped lines a paragraph, or else the file, needs to show its own width

HASH = {".py", ".toml", ".yml", ".yaml", ".sh", ".cfg", ".ini", ".cmake", ".mk", ".conf"}
HASH |= {".ps1", ".rb", ".dts", ".dtsi", ".bb", ".bbappend", ".inc"}
SLASH = {".c", ".h", ".cc", ".cpp", ".hpp", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"}
SLASH |= {".css", ".scss", ".rs", ".go", ".java", ".astro", ".dts", ".dtsi"}
MARKDOWN = {".md", ".markdown"}

Line = Tuple[int, str]  # 1-based number, text
Block = List[Line]

# a backtick fence's info string holds no backtick: "```x``` is" opens nothing
_FENCE = re.compile(r"^\s*(?:>\s*)*(`{3,}(?!.*`)|~{3,})")
_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_NOT_PROSE = re.compile(r"^\s*(?:>\s*)*(?:#{1,6}\s|\||\[[^\]]+\]:\s|<|={3,}\s*$|-{3,}\s*$|!\[)")
# the second row of a table, the only one that tells a table without outer pipes from prose
_DELIMITER = re.compile(r"^\s*(?:>\s*)*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?\s*$")
_HASH_LINE = re.compile(r"^\s*#+(?!!)(?:\s|$)")
_SETTING = re.compile(r"^\s*#+\s*[\w.\"-]+\s*=\s")  # a setting commented out
_TAG = re.compile(r"^\s*(?:/\*\*|\*|//+)\s*@\w")  # a JSDoc or Doxygen tag is one line by habit
_HELP = re.compile(r"^\s*(?:---)?help(?:---)?\s*$")


@dataclass(frozen=True)
class LongLine:
    line: int
    width: int
    around: int  # the width of the lines around it


def width(text: str) -> int:
    """Terminal columns: 2 for an East Asian wide character, 0 for a combining mark, a tab to
    the next multiple of 8."""
    n = 0
    for ch in text.expandtabs(8):
        if unicodedata.combining(ch):
            continue
        n += 2 if unicodedata.east_asian_width(ch) in "WF" else 1
    return n


def _split(lines: Iterable[Line], blank: Callable[[str], bool]) -> List[Block]:
    """Runs of neighbouring lines; a line `blank` accepts, or one left out, ends a run."""
    out: List[Block] = []
    block: Block = []
    last = None
    for no, text in lines:
        if blank(text) or (last is not None and no != last + 1):
            if block:
                out.append(block)
            block = []
        if not blank(text):
            block.append((no, text))
        last = no
    if block:
        out.append(block)
    return out


def _table_rows(lines: List[str]) -> Set[int]:
    """The 1-based lines of the tables: the header, the delimiter row and the rows under it."""
    rows: Set[int] = set()
    for i, text in enumerate(lines):
        if i and "|" in lines[i - 1] and _DELIMITER.match(text):
            end = i + 1
            while end < len(lines) and "|" in lines[end]:
                end += 1
            rows.update(range(i, end + 1))
    return rows


def _markdown(lines: List[str]) -> List[Block]:
    keep: List[Line] = []
    tables = _table_rows(lines)
    fence = ""
    start = 0
    if lines and lines[0].strip() == "---":  # front matter
        for i, text in enumerate(lines[1:], 1):
            if text.strip() == "---":
                start = i + 1
                break
    item = False
    before = ""
    for no, text in enumerate(lines[start:], start + 1):
        m = _FENCE.match(text)
        if fence:
            if m and m.group(1).startswith(fence) and not text.strip(" >`~"):
                fence = ""
            before = text
            continue
        if m:
            fence = m.group(1)
            before = text
            continue
        if _ITEM.match(text):
            item = True
        elif text.strip() and not text[:1].isspace():
            item = item and bool(before.strip())
        code = not item and text.startswith(("    ", "\t")) and not before.strip()
        if not _NOT_PROSE.match(text) and not code and no not in tables:
            keep.append((no, text))
        before = text if not code else ""
    return _split(keep, lambda t: not t.strip(" \t>"))


def _comments(lines: List[str], ext: str) -> List[Block]:
    keep: List[Line] = []
    inside = False
    for no, text in enumerate(lines, 1):
        body = text.strip()
        if ext in SLASH:
            if inside or body.startswith("/*"):
                opened = not inside
                inside = "*/" not in (body[2:] if opened else body)
                if inside or body.endswith("*/"):
                    keep.append((no, text))
                continue
            if body.startswith("//"):
                keep.append((no, text))
        if ext in HASH and _HASH_LINE.match(text):
            keep.append((no, text))
    return _split(keep, lambda t: not t.strip(" \t#/*"))


def _docstrings(text: str) -> List[Block]:
    """Triple-quoted strings that are a statement of their own."""
    keep: List[Line] = []
    start = True
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.STRING and start and tok.string.rstrip()[-3:] in ('"""', "'''"):
                first = tok.start[0]
                rows = tok.string.split("\n")
                rows[0] = " " * tok.start[1] + rows[0]
                keep += [(first + i, row) for i, row in enumerate(rows)]
            if tok.type in (tokenize.NL, tokenize.COMMENT):
                continue
            start = tok.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)
            start = start or tok.type == tokenize.ENCODING
    except (tokenize.TokenError, SyntaxError, ValueError):
        pass
    return _split(keep, lambda t: not t.strip(" \"'"))


def _kconfig(lines: List[str]) -> List[Block]:
    keep: List[Line] = []
    depth = -1  # the help keyword's indentation while inside a help text
    for no, text in enumerate(lines, 1):
        cols = text.expandtabs(8)
        indent = len(cols) - len(cols.lstrip())
        if _HELP.match(text):
            depth = indent
            continue
        if depth >= 0 and text.strip() and indent <= depth:
            depth = -1
        if depth >= 0:
            keep.append((no, cols))
        elif _HASH_LINE.match(text):
            keep.append((no, cols))
    return _split(keep, lambda t: not t.strip(" #"))


def _kind(path: str) -> Tuple[str, str]:
    """(file name, extension); a file known by its name alone gets the extension it reads as."""
    name = os.path.basename(path)
    if name in ("Makefile", "Dockerfile", "CMakeLists.txt"):
        return name, ".mk"
    return name, os.path.splitext(name)[1].lower()


def known(path: str) -> bool:
    """Whether `blocks` finds prose in this kind of file."""
    name, ext = _kind(path)
    return name.startswith("Kconfig") or ext in MARKDOWN | HASH | SLASH


def blocks(path: str, text: str) -> List[Block]:
    """The paragraphs of prose in a file: none for a kind of file this module does not know."""
    name, ext = _kind(path)
    lines = text.split("\n")
    if ext in MARKDOWN:
        return _markdown(lines)
    if name.startswith("Kconfig"):
        return _kconfig(lines)
    out = _comments(lines, ext)
    if ext == ".py":
        out += _docstrings(text)
    return out


def _percentile(values: List[int], share: float) -> int:
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * share))]


def _breakable(text: str, limit: int) -> bool:
    """False when one word (a URL, a path) is most of the line: wrapping cannot help."""
    longest = max((width(w) for w in re.split(r"\s+|(?<=[^\x00-\u2fff])", text)), default=0)
    return longest <= limit * 0.6


def long_lines(path: str, text: str, changed: Set[int]) -> List[LongLine]:
    """The `changed` lines (1-based) of prose that run more than MARGIN columns past the width
    of the text around them: the paragraph's own wrap when it has enough other lines, else
    the wider of the file's usual wrap (from its unchanged lines when there are enough of
    them) and the middle width of the paragraph's other lines. A paragraph of one line has
    nothing to be measured against."""
    text = text.replace("\r\n", "\n")
    found = [b for b in blocks(path, text) if len(b) > 1]
    # a paragraph's last line ends where its text does, so it says nothing about the wrap
    body: Dict[int, int] = {no: width(t.rstrip()) for b in found for no, t in b[:-1]}
    old = [w for no, w in body.items() if no not in changed]
    usual = 0
    if len(old) >= MIN_SAMPLE:
        usual = _percentile(old, 0.85)
    elif len(body) >= MIN_SAMPLE:  # mostly new text: the long lines themselves are in it
        usual = _percentile(list(body.values()), 0.75)
    out: Dict[int, LongLine] = {}  # a `#` line inside a docstring is in two blocks
    for b in found:
        for no, t in b:
            w = width(t.rstrip())
            if no not in changed or w < MIN_WIDTH or _TAG.match(t) or _SETTING.match(t):
                continue
            others = [body[n] for n, _ in b[:-1] if n != no]
            if len(others) >= MIN_SAMPLE:
                # never the widest: it may be a second long line
                around = min(_percentile(others, 0.85), sorted(others)[-2])
            elif usual:
                around = max(usual, _percentile(others, 0.5) if others else 0)
            else:  # too little text to know the file's wrap: every neighbour must be narrower
                around = max(others) if len(others) > 1 else 0
            if 0 < around <= MAX_AROUND and w > around + MARGIN and _breakable(t, around):
                out[no] = LongLine(no, w, around)
    return [out[no] for no in sorted(out)]
