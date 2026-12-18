"""The author's AC self-check: `<state_dir>/<branch>/selfcheck.md`.

Before the first review round the author writes one line per acceptance criterion of
`change.md`: where the code and the test for it are, or that it is not met and why.
Preflight checks that every AC id has a line (`check`). The Reviewer is not given the
file: it is not in the prompt, and before every Reviewer session the file is moved out of
the repository (`move_out`) to a holding directory under the user directory, so no tool
the session runs on the working tree finds it. `merge` and `archive` put it back into the
branch directory before that is archived (`restore`); `clean` deletes it with the branch
directory (`discard`).

Nothing here starts a process or touches git. Removing this module and its calls removes
the feature.
"""

import errno
import hashlib
import os
import re
import shutil
from dataclasses import dataclass, field
from typing import List, Optional

from revali.config import user_home

FILENAME = "selfcheck.md"
HELD_DIR = "held"  # under the user directory
DOCS_KIND = "docs"
LINE_RE = re.compile(r"^\s*(?:[-*]\s*)?(AC-\d+)\s*[:\uff1a]\s*(.*?)\s*$")
NOT_MET_RE = re.compile(r"not met\b", re.IGNORECASE)
FORMAT = "- AC-n: <code location>; <test name>"
FORMAT_NOT_MET = "- AC-n: not met: <reason>"


@dataclass
class Outcome:
    """What the check found: `problem` stops preflight with exit 2 when not empty."""

    problem: str = ""
    notes: List[str] = field(default_factory=list)
    summary: str = ""  # the line preflight prints when the check passed


def held_dir(rdir: str) -> str:
    """The holding directory of one checkout's branch directory: outside the repository,
    named after the branch directory's resolved path, so two checkouts of one branch never
    share it and two spellings of one path (a symlink, a case or a separator) do."""
    key = os.path.normcase(os.path.realpath(rdir)).encode("utf-8", "surrogatepass")
    return os.path.join(user_home(), HELD_DIR, hashlib.sha256(key).hexdigest()[:16])


def source(rdir: str) -> Optional[str]:
    """The file the check reads: the branch directory's, else the one moved out before an
    earlier Reviewer session; None when there is neither."""
    for path in (os.path.join(rdir, FILENAME), os.path.join(held_dir(rdir), FILENAME)):
        if os.path.isfile(path):
            return path
    return None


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
    checked. `shown` is the branch directory's file as messages name it; a moved copy is
    named by its own path."""
    if rounds_done or kind == DOCS_KIND or diff_lines < min_lines:
        return Outcome()
    path = source(rdir)
    if path is None:
        if not required:
            return Outcome()
        return Outcome(
            problem="%s is missing; [review] selfcheck requires it for a change of %d lines "
            "or more before the first review round. Write one line per AC of change.md: "
            '"%s", or "%s"' % (shown, min_lines, FORMAT, FORMAT_NOT_MET),
        )
    if path != os.path.join(rdir, FILENAME):
        shown = path  # the copy moved out before an earlier Reviewer session
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        return Outcome(problem="cannot read %s: %s" % (shown, exc))
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return Outcome(problem="%s is not valid UTF-8" % shown)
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
    out = Outcome()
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


def move_out(rdir: str, round_no: int, repo_root: str) -> Optional[str]:
    """Move the branch directory's selfcheck.md to the holding directory before a Reviewer
    session; returns where it went, None when there was no file. Before round 1 it replaces
    an earlier held selfcheck.md (the one the check read); before a later round it is kept
    as selfcheck-r<n>.md, so the checked copy stays. Raises OSError when the file could not
    be moved, or when the holding directory is inside `repo_root` (a user directory set
    inside the checkout), where moving it would hide nothing."""
    src = os.path.join(rdir, FILENAME)
    if not os.path.isfile(src):
        return None
    held = held_dir(rdir)
    if _inside(held, repo_root):
        raise OSError(
            "the holding directory %s is inside the repository; set REVALI_HOME to a "
            "directory outside it" % held
        )
    os.makedirs(held, exist_ok=True)
    name = FILENAME if round_no <= 1 else "selfcheck-r%d.md" % round_no
    dest = os.path.join(held, name)
    _move(src, dest)
    return dest


def restore(rdir: str) -> str:
    """Put every held file back into the branch directory, before it is archived or
    deleted. A name the branch directory already has takes a `-checked` suffix. A file
    that cannot be put back is deleted, so no later change on this branch directory reads
    it as its own self-check. Returns "" or a line saying what went wrong."""
    held = held_dir(rdir)
    if not os.path.isdir(held):
        return ""
    failed = []
    for name in sorted(os.listdir(held)):
        src = os.path.join(held, name)
        dest = os.path.join(rdir, name)
        if os.path.exists(dest):
            stem, ext = os.path.splitext(name)
            dest = os.path.join(rdir, "%s-checked%s" % (stem, ext))
        try:
            _move(src, dest)
        except OSError as exc:
            failed.append("%s (%s)" % (name, exc))
    left = _delete_dir(held)
    if not failed:
        return left
    line = "could not put back into %s: %s" % (rdir, "; ".join(failed))
    return line + ("; " + left if left else "; deleted from %s instead" % held)


def discard(rdir: str) -> str:
    """Delete the held files of a branch directory that was deleted. Returns "" or a line
    saying what is left to delete by hand."""
    held = held_dir(rdir)
    if not os.path.isdir(held):
        return ""
    return _delete_dir(held)


def _delete_dir(path: str) -> str:
    try:
        shutil.rmtree(path)
    except OSError as exc:
        return "could not delete %s (%s); delete it by hand" % (path, exc)
    return ""


def _inside(path: str, root: str) -> bool:
    path = os.path.normcase(os.path.realpath(path))
    root = os.path.normcase(os.path.realpath(root))
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:  # different drives
        return False


def _move(src: str, dest: str) -> None:
    """os.replace, or copy and delete when the two are on different drives (the user
    directory and the repository may be). On OSError `src` is where it was and `dest` as
    it was, and no partial copy is left; the one exception, named in the error, is a
    file that could be neither put in place nor copied back."""
    try:
        os.replace(src, dest)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
    part = dest + ".part"
    try:
        shutil.copyfile(src, part)
        os.unlink(src)
    except OSError:
        _remove_quietly(part)
        raise
    try:
        os.replace(part, dest)
    except OSError as exc:
        try:  # put the file back where it came from (another drive: copy, not rename)
            shutil.copyfile(part, src)
        except OSError as back:
            raise OSError(
                "%s; copying it back failed too (%s): the file is at %s" % (exc, back, part)
            ) from exc
        _remove_quietly(part)
        raise


def _remove_quietly(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass
