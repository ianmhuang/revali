"""README badges: which ones fit a project and are missing, and which ones contradict it.

`look` compares the project (its license and releases as GitHub reports them, its workflows,
`requires-python`, `[badges] tools`) with the badges its README shows. `revali badges` prints
all of it; preflight (`remind`) and the first `revali release` (`after_release`) print what is
new, with `[badges] check = true`. Nothing here writes to the project.
"""

import fnmatch
import hashlib
import json
import os
import posixpath
import re
import tomllib
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Sequence, Set, Tuple
from urllib.parse import parse_qs, quote, unquote, urlsplit

from revali import EXIT_ERROR, EXIT_OK, docgraph, gitops
from revali.config import (
    BADGE_KINDS,
    TOOL_ROOT,
    BadgesCfg,
    ConfigError,
    load_badges_config,
    unknown_skips,
    user_home,
)
from revali.procs import ProcError
from revali.state import write_json_atomic

LICENSE, TEST, RELEASE, PYTHON = BADGE_KINDS
WORKFLOWS = ".github/workflows"
STYLES = os.path.join(TOOL_ROOT, "templates", "badges.toml")
SHIELDS = "https://img.shields.io/"
README_DIRS = (".github", "", "docs")  # where GitHub looks for the page it shows, in order


# ---- the badges a page shows -------------------------------------------------


@dataclass
class Image:
    line: int
    alt: str
    url: str

    @property
    def static(self) -> str:
        """The text a badge with fixed words shows, "" for one that asks a service."""
        parts = urlsplit(self.url)
        host, path = parts.netloc.lower(), parts.path
        if host.endswith("shields.io"):
            if path.startswith("/static/v1"):
                query = parse_qs(parts.query)
                return " ".join(query.get("label", []) + query.get("message", [])).strip()
            if path.startswith("/badge/"):
                # label-message-color; "--" and "__" stand for one of their character
                text = unquote(path[len("/badge/") :]).replace("--", "\0").replace("__", "\1")
                words = text.split("-")[:-1] or [text]
                text = " ".join(words).replace("_", " ")
                return text.replace("\0", "-").replace("\1", "_").strip()
        if host.endswith("badgen.net") and path.startswith("/badge/"):
            return " ".join(unquote(p) for p in path.split("/")[2:4]).strip()
        return ""

    @property
    def text(self) -> str:
        return ("%s %s" % (self.alt, self.static)).strip()


MD_IMAGE = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?[^)]*\)")
MD_REF_IMAGE = re.compile(r"!\[([^\]]*)\](?:\[([^\]]*)\])?(?![(\[])")
HTML_IMAGE = re.compile(r"<img\b[^>]*>", re.I)
HTML_ATTR = re.compile(r"""\b(src|alt)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""", re.I)
REFERENCE = re.compile(r"^\s{0,3}\[([^\]]+)\]:\s*<?([^\s>]+)>?", re.M)
COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)


def images(text: str) -> List[Image]:
    """The images of a Markdown page, in order: inline, by reference and `<img>`, without
    those in code or in comments."""
    lines = [""] * (text.count("\n") + 1)
    for no, line in docgraph.prose_lines(text):
        lines[no - 1] = line
    page = COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), "\n".join(lines))
    targets = {" ".join(k.lower().split()): v for k, v in REFERENCE.findall(page)}
    found = [(m.start(), m.group(1), m.group(2)) for m in MD_IMAGE.finditer(page)]
    for m in MD_REF_IMAGE.finditer(page):
        url = targets.get(" ".join((m.group(2) or m.group(1)).lower().split()))
        if url:
            found.append((m.start(), m.group(1), url))
    for m in HTML_IMAGE.finditer(page):
        attrs = {a[0].lower(): a[1] or a[2] or a[3] for a in HTML_ATTR.findall(m.group(0))}
        if attrs.get("src"):
            found.append((m.start(), attrs.get("alt", ""), attrs["src"]))
    shown = [
        Image(page.count("\n", 0, at) + 1, alt, url.replace("&amp;", "&"))
        for at, alt, url in sorted(found)
    ]
    return [image for image in shown if _parses(image.url)]


def _parses(url: str) -> bool:
    """False for an address no browser opens either, such as `https://[your-host]/badge.svg`."""
    try:
        return bool(urlsplit(url))
    except ValueError:
        return False


CI_HOST = re.compile(r"(?:travis-ci\.(?:org|com)|circleci\.com|appveyor\.com|dev\.azure\.com)$")
BADGE_HOST = re.compile(r"(?:shields\.io|badgen\.net|badge\.fury\.io)$")
# What a badge service is asked for, by the start of its path: what follows holds the names of
# an owner, a repository or a package, and those may be called anything ("pytest-cov").
HUBS = r"(?:github|gitlab|gitea)"
PACKAGES = r"(?:pypi|npm|crates|gem|nuget|packagist|conda|hackage|maven-central|docker)"
LICENSE_URL = re.compile(r"/%s/license/|/%s/l(?:icense)?/" % (HUBS, PACKAGES), re.I)
RELEASE_URL = re.compile(r"/%s/(?:v/)?(?:release|tag)/|/%s/v/" % (HUBS, PACKAGES), re.I)
PYTHON_URL = re.compile(r"/pypi/(?:pyversions|python)/", re.I)
COVERAGE_URL = re.compile(r"/(?:codecov|coveralls)/", re.I)
# a workflow's result: GitHub's own badge, by file or by name, or through shields.io
RESULT = re.compile(
    r"/([^/]+)/([^/]+)/(?:actions/)?workflows/([^/]+)/badge\.svg"
    r"|/github/(?:actions/)?workflow/status/([^/]+)/([^/]+)/([^/]+)",
    re.I,
)
TEST_NAME = re.compile(r"(?i)(?<![a-z])(?:(?:py|unit)?tests?|ci|builds?|checks?)(?![a-z])")


def is_badge(image: Image) -> bool:
    """A badge and no screenshot: from a badge service, or called one in its address."""
    parts = urlsplit(image.url)
    host = parts.netloc.lower()
    return bool(BADGE_HOST.search(host) or CI_HOST.search(host) or "badge" in parts.path.lower())


def _result(image: Image) -> Tuple[str, str, str]:
    """(owner, repository, what ran) of a badge that shows a result: a workflow's file or
    name, or the CI service with no repository; all "" for any other badge."""
    parts = urlsplit(image.url)
    host, m = parts.netloc.lower(), RESULT.match(unquote(parts.path))
    if m:
        return m.groups()[:3] if m.group(1) else m.groups()[3:]
    return ("", "", host if CI_HOST.search(host) else "")


def workflow_of(image: Image, owner: str, name: str) -> str:
    """The workflow file of this repository a badge shows the result of, "" for none."""
    there, repo, file = _result(image)
    same = (there.lower(), repo.lower()) == (owner.lower(), name.lower())
    github = urlsplit(image.url).netloc.lower() in ("github.com", "img.shields.io")
    return file if same and github and re.search(r"\.ya?ml$", file, re.I) else ""


def kinds_shown(image: Image, owner: str, name: str, workflows: Sequence[str]) -> Set[str]:
    """Which of the four kinds a badge shows, whatever its service and style. `workflows`:
    the files that run on a push, whose badge shows `test` whatever it is called."""
    if not is_badge(image):
        return set()
    parts, alt = urlsplit(image.url), image.alt.lower()
    owned, _, ran = _result(image)
    if alt.strip() != name.lower() or name.lower() not in BADGE_KINDS:  # the project's own name
        alt = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(name.lower() or "\0"), " ", alt)
    text = ("%s %s" % (alt, image.static.lower())).strip()
    if ran:  # a result, called by the name of what ran ("Python package", "Release")
        words = "%s %s" % (text, ran)
        tests = not owned or (TEST_NAME.search(words) and "coverage" not in words)
        return {TEST} if tests or workflow_of(image, owner, name) in workflows else set()
    asked = "" if image.static else unquote(parts.path) + "/"
    host = parts.netloc.lower()
    covers = COVERAGE_URL.match(asked) or re.search(r"codecov|coveralls", host)
    found = set()
    if TEST_NAME.search(text) and not covers and not re.search(r"coverage|\bcov\b", text):
        found.add(TEST)
    if re.search(r"\blicen[cs]e", text) or LICENSE_URL.match(asked):
        found.add(LICENSE)
    if re.search(r"\bpython\b", text) or PYTHON_URL.match(asked):
        found.add(PYTHON)
    if (
        re.search(r"\breleases?\b|^(?:latest )?version$|^(?:pypi|npm)(?: version)?$", text)
        or RELEASE_URL.match(asked)
        or host == "badge.fury.io"
    ):
        found.add(RELEASE)
    return found


def names_tool(image: Image, tool: str) -> bool:
    word = r"(?<!\w)%s(?!\w)" % re.escape(tool.lower())
    return is_badge(image) and not _result(image)[2] and bool(re.search(word, image.text.lower()))


# ---- what contradicts the project --------------------------------------------


def _numbers(version: str) -> Tuple[int, ...]:
    return tuple(int(n) for n in version.split("."))


def lowest_python(spec: str) -> str:
    """The lowest version `requires-python` lets in, "" when it names none."""
    for part in spec.split(","):
        m = re.match(r"\s*(?:>=|~=|===?)\s*(\d+(?:\.\d+)*)", part)
        if m:
            return m.group(1)
    return ""


def stale_python(image: Image, spec: str) -> str:
    """The Python version a badge with fixed words names and the project does not start at:
    the lowest one in it, compared as far as the badge writes it. "" when it fits."""
    lowest = lowest_python(spec)
    # with the word only beside the badge, its own words must be versions and nothing else
    alone = re.fullmatch(r"[\d.\s|,+~<>=-]+", image.static)
    if not lowest or not re.search(r"\bpython\b", (image.text if alone else image.static).lower()):
        return ""
    named = re.findall(r"(?<![\d.])\d+\.\d+(?:\.\d+)?", image.static)
    if not named:
        return ""
    first, needed = min(named, key=_numbers), _numbers(lowest)
    shown = _numbers(first)
    size = min(len(shown), len(needed))
    return "" if shown[:size] == needed[:size] else first


# the licenses a badge's words are read as, by the start of their SPDX ids
FAMILY = re.compile(
    r"\b(agpl|lgpl|gpl|apache|mpl|bsd|mit|isc|unlicense|cc0|epl|bsl|zlib)(?![a-uw-z])", re.I
)


def _licenses(words: str) -> Set[Tuple[str, str]]:
    """(family, version without trailing zeros) of every license the words name."""
    found, parts = set(), FAMILY.split(words)  # text, family, text, family, text, ...
    for family, rest in zip(parts[1::2], parts[2::2], strict=True):
        number = re.search(r"\d+(?:\.\d+)*", rest)
        version = re.sub(r"(?:\.0)+$", "", number.group(0)) if number else ""
        found.add((family.lower(), version))
    return found


def stale_license(image: Image, spdx: str) -> str:
    """What a badge with fixed words says when none of the licenses it names is the project's;
    "" when one is, or when either side is none this module knows."""
    if not re.search(r"\blicen[cs]e", image.text.lower()):
        return ""
    words = re.sub(r"(?i)^\W*licen[cs]e\W*", "", image.static)
    shown, ours = _licenses(words), _licenses(spdx)
    if not shown or not ours:
        return ""
    fits = (a == c and (b == d or not b or not d) for a, b in shown for c, d in ours)
    return "" if any(fits) else words


# ---- what the project has ----------------------------------------------------


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _items(value: str) -> List[str]:
    return [v.strip().strip("'\"") for v in value.strip().strip("[]").split(",") if v.strip()]


def _children(lines: List[str]) -> List[Tuple[str, str, List[str]]]:
    """(key, value on its line, the lines below it) of each entry of a YAML block; the
    entries of a list are keys without a value."""
    found: List[Tuple[str, str, List[str]]] = []
    depth = _indent(lines[0]) if lines else 0
    for line in lines:
        if found and _indent(line) > depth:
            found[-1][2].append(line)
            continue
        word = line.strip()
        if word.startswith("- "):
            found.append((word[2:].strip().strip("'\""), "", []))
            continue
        key, _, value = word.partition(":")
        found.append((key.strip().strip("'\""), value.strip(), []))
    return found


def _lets_in(patterns: List[str], branch: str) -> bool:
    """GitHub's rule for a list of branch patterns: the last one that matches decides."""
    inside = False
    for pattern in patterns:
        out = pattern.startswith("!")
        if fnmatch.fnmatchcase(branch, pattern.lstrip("!").replace("**", "*")):
            inside = not out
    return inside


def _flow_push(value: str, branch: str) -> bool:
    """`runs_on_push` for the settings of `push` written in braces on one line."""
    for key, inside in (("branches", True), ("branches-ignore", False)):
        m = re.search(r"\b%s\s*:\s*\[([^\]]*)\]" % key, value)
        if m:
            return _lets_in(_items(m.group(1)), branch) is inside
    return not re.search(r"\btags", value)


def runs_on_push(text: str, branch: str) -> bool:
    """Whether a workflow file runs on a push to `branch`. Reads the `on:` block only, in the
    forms GitHub's documentation uses; there is no YAML parser in the standard library."""
    bare = re.sub(r"(?m)(?:^|[ \t])#.*$", "", text.replace("\r", ""))  # without its comments
    lines = [line.rstrip() for line in bare.split("\n") if line.strip()]
    heads = [re.match(r"""(?:on|"on"|'on')\s*:\s*(.*)$""", line) for line in lines]
    at = next((n for n, m in enumerate(heads) if m), None)
    if at is None:
        return False
    value = heads[at].group(1).strip()
    if value.startswith("{"):
        at = value.find("push")
        return at >= 0 and _flow_push(value[at:].split("}")[0], branch)
    if value:
        return "push" in _items(value)
    after = lines[at + 1 :]
    end = (n for n, line in enumerate(after) if not _indent(line) and not line.startswith("- "))
    push = next((c for c in _children(after[: next(end, None)]) if c[0] == "push"), None)
    if push is None or push[1].startswith("{"):
        return push is not None and _flow_push(push[1], branch)
    limits = {}
    for key, inline, more in _children(push[2]):
        limits[key] = _items(inline) if inline else [c[0] for c in _children(more)]
    if "branches" in limits:
        return _lets_in(limits["branches"], branch)
    if "branches-ignore" in limits:
        return not _lets_in(limits["branches-ignore"], branch)
    return not (set(limits) & {"tags", "tags-ignore"})


def workflow_files(root: str) -> List[str]:
    path = os.path.join(root, *WORKFLOWS.split("/"))
    if not os.path.isdir(path):
        return []
    return sorted(f for f in os.listdir(path) if f.lower().endswith((".yml", ".yaml")))


def _markdown(path: str) -> bool:
    return path.lower().endswith((".md", ".markdown"))


def find_readme(root: str) -> str:
    """The page GitHub shows for the repository, relative to its root, "" for none."""
    for directory in README_DIRS:
        path = os.path.join(root, directory)
        names = sorted(os.listdir(path)) if os.path.isdir(path) else []
        pages = [n for n in names if re.match(r"readme(\.[a-z]+)?$", n, re.I)]
        pages = [n for n in pages if os.path.isfile(os.path.join(path, n))]
        if pages:
            best = min(pages, key=lambda n: not _markdown(n))
            return posixpath.join(directory, best)
    return ""


def _read(root: str, rel: str) -> str:
    with open(os.path.join(root, rel), encoding="utf-8", errors="replace", newline="") as fh:
        return fh.read()


def _blob_ids(path: str) -> Set[str]:
    """The git object ids a file can have: as it is on disk, and with LF line endings."""
    with open(path, "rb") as fh:
        data = fh.read()
    return {
        hashlib.sha1(b"blob %d\0" % len(d) + d).hexdigest()
        for d in (data, data.replace(b"\r\n", b"\n"))
    }


# ---- the badges to paste -----------------------------------------------------


def _static(label: str, message: str, color: str) -> str:
    words = [w.replace("-", "--").replace("_", "__") for w in (label, message) if w]
    text = "-".join(quote(w, safe="") for w in words + [color])
    return SHIELDS + "badge/" + text


def _line(alt: str, url: str, link: str) -> str:
    return "[![%s](%s)](%s)" % (alt, url, link) if link else "![%s](%s)" % (alt, url)


def tool_line(tool: str) -> str:
    with open(STYLES, "rb") as fh:
        styles = {name.lower(): (name, s) for name, s in tomllib.load(fh).items()}
    name, style = styles.get(tool.lower(), (tool, {}))
    url = _static("", name, style.get("color", "555555"))
    if style.get("logo"):
        url += "?logo=%s&logoColor=white" % style["logo"]
    return _line(name, url, style.get("link", ""))


@dataclass
class Item:
    kind: str  # license, test, release, python, or a tool's name
    key: str  # what makes it the same difference next time: add or correct|kind|what
    text: str  # why, in one line
    line: str = ""  # the Markdown to paste; "" when there is nothing to put in its place
    wrong: bool = False  # a badge that contradicts the project, not one that is missing


@dataclass
class Report:
    readme: str = ""
    items: List[Item] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def leave_out(self, kind: str, why: str) -> None:
        self.notes.append("%s: not checked: %s" % (kind, why))


def _reason(exc: Exception) -> str:
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__


@dataclass
class _Look:
    """One comparison of a project with its README."""

    root: str
    cfg: BadgesCfg
    repo: Optional[gitops.RepoInfo]
    log: Optional[Callable[[str], None]] = None
    report: Report = field(default_factory=Report)
    images: List[Image] = field(default_factory=list)
    on_push: List[str] = field(default_factory=list)

    def read(self) -> bool:
        """Find the README and its images; False when it is no page this module can read."""
        self.report.readme = readme = find_readme(self.root)
        if readme and not _markdown(readme):
            self.report.notes.append("%s is not Markdown, so it was not checked" % readme)
            return False
        self.images = images(_read(self.root, readme)) if readme else []
        return True

    def rel(self, path: str) -> str:
        """`path` as a link from the README."""
        return posixpath.relpath(path, posixpath.dirname(self.report.readme) or ".")

    def shown(self, kind: str) -> List[Image]:
        owner, name = (self.repo.owner, self.repo.name) if self.repo else ("", "")
        return [i for i in self.images if kind in kinds_shown(i, owner, name, self.on_push)]

    def add(self, kind: str, what: str, text: str, line: str) -> None:
        self.report.items.append(Item(kind, "add|%s|%s" % (kind, what), text, line))

    def wrong(self, kind: str, image: Image, says: str, fact: str, line: str = "") -> None:
        where = "%s:%d" % (self.report.readme, image.line)
        text = "%s says %s, but %s" % (where, says, fact)
        key = "correct|%s|%s: %s" % (kind, says, fact)
        self.report.items.append(Item(kind, key, text, line, wrong=True))

    def run(self) -> Report:
        if not self.read():
            return self.report
        skip = {name.lower() for name in self.cfg.skip}
        for kind, check in (
            (TEST, self.test),
            (RELEASE, self.release),
            (LICENSE, self.license),
            (PYTHON, self.python),
        ):
            if kind in skip:
                continue
            try:
                check()
            except (gitops.GhError, ProcError, OSError, ValueError) as exc:
                self.report.leave_out(kind, _reason(exc))
        for tool in self.cfg.tools:
            if tool.lower() in skip or any(names_tool(i, tool) for i in self.images):
                continue
            self.add(tool, "", "named in [badges] tools", tool_line(tool))
        return self.report

    def asked(self) -> gitops.RepoInfo:
        if self.repo is None:
            raise gitops.GhError("GitHub did not say which repository this is")
        return self.repo

    def test(self) -> None:
        files = workflow_files(self.root)
        if not files and not any(_result(i)[0] for i in self.images):
            return
        repo = self.asked()
        gone = []
        for image in self.images:
            file = workflow_of(image, repo.owner, repo.name)
            if file and file not in files:
                gone.append(image)
                self.wrong(TEST, image, file, "%s/%s does not exist" % (WORKFLOWS, file))
        named = {}
        for file in files:
            text = _read(self.root, "%s/%s" % (WORKFLOWS, file))
            if runs_on_push(text, repo.default_branch):
                title = re.search(r"^name\s*:\s*(.+)$", text, re.M)
                named[file] = "%s %s" % (file, title.group(1) if title else "")
        # a workflow called a test when there is one, so a badge of another one (a deployment)
        # does not stand for it
        self.on_push = [f for f in named if TEST_NAME.search(named[f])] or list(named)
        if not named or any(i not in gone for i in self.shown(TEST)):
            return
        file = self.on_push[0]
        url = "https://github.com/%s/%s/actions/workflows/%s" % (repo.owner, repo.name, file)
        badge = "%s/badge.svg?branch=%s" % (url, quote(repo.default_branch, safe=""))
        why = "%s/%s runs on a push" % (WORKFLOWS, file)
        alt = "test" if TEST_NAME.search(named[file]) else os.path.splitext(file)[0]
        self.add(TEST, file, why, _line(alt, badge, url))

    def release(self, tag: str = "") -> None:
        if self.shown(RELEASE):
            return
        repo = self.asked()
        tag = tag or gitops.gh_latest_release(self.root, self.log)
        if not tag:
            return
        if repo.visibility != "PUBLIC":
            whose = "an internal" if repo.visibility == "INTERNAL" else "a private"
            why = "release: no badge suggested: shields.io cannot read those of %s repository"
            return self.report.notes.append(why % whose)
        here = "%s/%s" % (repo.owner, repo.name)
        url = "%sgithub/v/release/%s" % (SHIELDS, here)
        link = "https://github.com/%s/releases/latest" % here
        self.add(RELEASE, "", "%s is published" % tag, _line("release", url, link))

    def license(self) -> None:
        there = self.shown(LICENSE)
        fixed = [i for i in there if i.static]
        if there and not fixed:
            return
        self.asked()
        path, sha, spdx = gitops.gh_license(self.root, self.log)
        if not path or not spdx or spdx == "NOASSERTION":
            return
        full = os.path.join(self.root, *path.split("/"))
        if not os.path.isfile(full) or sha not in _blob_ids(full):
            why = "%s here is not the file GitHub read on the default branch"
            return self.report.leave_out(LICENSE, why % path)
        fact = "GitHub reads %s as %s" % (path, spdx)
        line = _line("license: %s" % spdx, _static("license", spdx, "blue"), self.rel(path))
        if not there:
            self.add(LICENSE, spdx, fact, line)
        for image in fixed:
            says = stale_license(image, spdx)
            if says:
                self.wrong(LICENSE, image, says, fact, line)

    def python(self) -> None:
        if not os.path.isfile(os.path.join(self.root, "pyproject.toml")):
            return
        try:
            project = tomllib.loads(_read(self.root, "pyproject.toml")).get("project", {})
        except tomllib.TOMLDecodeError as exc:
            raise ValueError("pyproject.toml is not valid TOML: %s" % exc) from exc
        spec = project.get("requires-python") if isinstance(project, dict) else None
        if not isinstance(spec, str) or not spec.strip():
            return
        spec = "".join(spec.split())
        m = re.fullmatch(r">=(\d+(?:\.\d+)*)", spec)
        words = "%s+" % m.group(1) if m else spec.replace(",", ", ")
        fact = "pyproject.toml has requires-python %s" % spec
        line = _line(
            "Python %s" % words, _static("python", words, "blue"), self.rel("pyproject.toml")
        )
        there = self.shown(PYTHON)
        if not there:
            self.add(PYTHON, spec, fact, line)
        for image in there:
            says = stale_python(image, spec)
            if says:
                self.wrong(PYTHON, image, says, fact, line)


def look(
    root: str,
    cfg: BadgesCfg,
    repo: Optional[gitops.RepoInfo],
    log: Optional[Callable[[str], None]] = None,
) -> Report:
    """Compare the project with its README. What cannot be read or asked is left out and named
    in the report's notes; only a README that cannot be read is an OSError."""
    return _Look(root, cfg, repo, log).run()


# ---- what was printed before -------------------------------------------------


def record_path(repo: gitops.RepoInfo) -> str:
    return os.path.join(user_home(), "badges", "%s__%s.json" % (repo.owner, repo.name))


def _printed_before(repo: gitops.RepoInfo) -> List[str]:
    try:
        with open(record_path(repo), encoding="utf-8", newline="") as fh:
            keys = json.load(fh)["shown"]
        return [k for k in keys if isinstance(k, str)]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _readme_touched(root: str, readme: str, changed: Sequence[str]) -> bool:
    """Whether the change holds the README or a Markdown page it links to."""
    if readme in changed:
        return True
    page = _read(root, readme) if readme else ""
    here = posixpath.dirname(readme)
    linked = {
        posixpath.normpath(to.lstrip("/") if to.startswith("/") else posixpath.join(here, to))
        for _, to in docgraph.page_links(page)
    }
    return any(path in linked for path in changed if _markdown(path))


def remind(
    root: str,
    cfg: BadgesCfg,
    repo: gitops.RepoInfo,
    changed: Sequence[str],
    say: Callable[[str], None],
    log: Callable[[str], None],
) -> None:
    """Preflight's reminder (`[badges] check`): each difference once, and those printed before
    again when the change touches the README or a page it links to. Never stops anything: what
    fails is logged and left out."""
    try:
        report = look(root, cfg, repo, log)
        for note in report.notes:
            log("README badges: " + note)
        before = _printed_before(repo)
        known = [i for i in report.items if i.key in before]
        again = bool(known) and _readme_touched(root, report.readme, changed)
        new = [i for i in report.items if again or i.key not in before]
        if new:
            say("README badges to add or correct (`revali badges`: all; `[badges] skip`: fewer):")
            for item in new:
                say("  - %s: %s%s" % (item.kind, item.text, ": " + item.line if item.line else ""))
        # nothing is taken off: another branch may still have a difference this one has not
        first = [i.key for i in report.items if i.key not in before]
        if first:
            write_json_atomic(record_path(repo), {"shown": before + first}, retry_s=0)
    except (OSError, gitops.GitError, ProcError) as exc:
        log("README badges: not checked this time: %s" % _reason(exc))


# ---- commands ----------------------------------------------------------------


def _print(report: Report) -> None:
    readme = report.readme or "the README (there is none yet)"
    for title, wrong in (("correct in %s:", True), ("add to %s:", False)):
        items = [i for i in report.items if i.wrong == wrong]
        if items:
            print(title % readme)
        for item in items:
            print("  %s: %s" % (item.kind, item.text))
            if item.line:
                print("    %s" % item.line)
    if not report.items and (not report.readme or _markdown(report.readme)):
        print("badges: nothing to add or correct in %s" % readme)
    for note in report.notes:
        print("note: %s" % note)


def cmd_badges(args) -> int:
    root = gitops.repo_root(os.getcwd())
    if not root:
        print("ERROR: not inside a git working tree; run it in the project's repository")
        return EXIT_ERROR
    try:
        cfg = load_badges_config(root)
    except ConfigError as exc:
        for problem in exc.problems:
            print("ERROR: %s" % problem)
        return EXIT_ERROR
    for problem in unknown_skips(cfg):
        print("note: %s" % problem)
    try:
        repo = gitops.gh_repo_info(root)
    except (gitops.GhError, ProcError) as exc:
        print("note: %s" % _reason(exc))
        repo = None
    try:
        _print(look(root, cfg, repo))
    except OSError as exc:
        print("ERROR: the README cannot be read: %s" % _reason(exc))
        return EXIT_ERROR
    return EXIT_OK


def awaits_first_release(root: str) -> bool:
    """Before `revali release` publishes: whether this is the project's first Release and the
    project wants to hear about its badge."""
    try:
        cfg = load_badges_config(root)
        if not cfg.check or RELEASE in {s.lower() for s in cfg.skip}:
            return False
        return not gitops.gh_latest_release(root)
    except (ConfigError, OSError, gitops.GhError, ProcError):
        return False


def after_first_release(root: str, tag: str) -> None:
    """Print the release badge when the README has none; the release itself is done."""
    try:
        cfg, repo = load_badges_config(root), gitops.gh_repo_info(root)
        found = _Look(root, cfg, repo)
        if not found.read():
            return
        found.release(tag)
        for item in found.report.items:
            print("badge for %s: %s" % (found.report.readme or "the README", item.line))
        for note in found.report.notes:
            print("note: %s" % note)
    except (ConfigError, OSError, gitops.GhError, ProcError) as exc:
        print("note: the README's release badge was not checked: %s" % _reason(exc))
