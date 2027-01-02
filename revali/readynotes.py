"""What READY TO MERGE says the tests and checks did not cover: the acceptance criteria without a
test, the skips and lint suppressions the branch adds, and the CI workflow and lint configuration
files it changes. It only names them; nothing is stopped."""

import configparser
import re
import tomllib
from collections import Counter
from typing import Dict, List, Sequence

from revali import gitops
from revali.procs import ProcError

SUPPRESSION = re.compile(
    r"(#|//|/\*|--|<!--)\s*(noqa\b|type:\s*ignore|pyright:\s*ignore|pylint:\s*disable"
    r"|fmt:\s*(off|skip)|ruff:\s*noqa|eslint-disable|@ts-(ignore|expect-error|nocheck)"
    r"|biome-ignore|prettier-ignore|NOLINT|nolint|clang-format off|shellcheck\s+disable"
    r"|rubocop:\s*disable|yamllint\s+disable|markdownlint-disable|checkpatch-ignore)"
    r"|#!?\[allow\(|@SuppressWarnings\b"
)
SKIP = re.compile(
    r"@(unittest\.)?(skip(If|Unless)?|expectedFailure)\b|\b(self\.)?skipTest\(|\bSkipTest\b"
    r"|\bpytest\.(mark\.)?(skip|skipif|xfail|importorskip)\b"
    r"|\b(it|test|describe)\.(skip|todo|failing)\b|\b(xit|xdescribe|xtest)\("
    r"|\bt\.Skip(f|Now)?\(|#\[ignore|@(Disabled|Ignore)\b|\bGTEST_SKIP\b"
)
PROSE = ("*.md", "*.markdown", "*.rst", "*.txt", "*.adoc")
CI = re.compile(
    r"^\.github/(workflows|actions)/|^\.circleci/|^\.buildkite/|^\.gitlab/ci/"
    r"|(^|/)(\.gitlab-ci[^/]*|\.travis\.ya?ml|azure-pipelines[^/]*|bitbucket-pipelines\.yml"
    r"|\.drone\.ya?ml|\.cirrus\.ya?ml|appveyor\.yml|Jenkinsfile[^/]*)$"
)
LINT = re.compile(
    r"(^|/)(\.?ruff\.toml|\.flake8|\.?pylintrc|\.?mypy\.ini|pyrightconfig\.json|\.isort\.cfg"
    r"|\.pre-commit-config\.ya?ml|\.editorconfig|\.eslintrc[^/]*|\.eslintignore"
    r"|eslint\.config\.[^/]+|\.prettierrc[^/]*|\.prettierignore|prettier\.config\.[^/]+"
    r"|\.stylelintrc[^/]*|biome\.jsonc?|\.clang-(format|tidy)|\.golangci\.[^/]+"
    r"|\.?rustfmt\.toml|\.?clippy\.toml|\.shellcheckrc|\.yamllint[^/]*|\.markdownlint[^/]*"
    r"|\.rubocop\.yml|checkstyle[^/]*\.xml)$"
)
# files that hold other settings too: named only when the tables of these tools differ
TOOLS = re.compile(
    r"^(ruff|black|isort|flake8|pylint|pycodestyle|pydocstyle|mypy|pyright|basedpyright|yapf"
    r"|autopep8|autoflake|bandit|codespell)\b"
)


def uncovered(data: dict, ac_ids: Sequence[str]) -> List[str]:
    """`AC-2: <reason>` for the criteria no test covers; those with one reason share a line."""
    covered = {ac for t in data.get("tests", []) for ac in t.get("covers", [])}
    reasons = {
        n.get("ac"): " ".join(str(n.get("reason") or "").split())
        for n in data.get("not_testable", [])
        if isinstance(n, dict)
    }
    by_reason: Dict[str, List[str]] = {}
    for ac in ac_ids:
        if ac not in covered:
            by_reason.setdefault(reasons.get(ac) or "no reason given", []).append(ac)
    return ["%s: %s" % (", ".join(acs), why) for why, acs in by_reason.items()]


def _counts(line: str, pattern: re.Pattern) -> bool:
    """Whether a line holds the pattern outside a string, and not in an import."""
    if re.match(r"\s*(from|import)\s", line):
        return pattern is SUPPRESSION and bool(pattern.search(line))
    return bool(pattern.search(re.sub(r"'[^']*'|\"[^\"]*\"", "''", line)))


def added(diff: str) -> List[str]:
    """`2 skips`, `1 lint suppression`: what the lines of the diff add, without what they only
    move, and without documents."""
    found = {SKIP: [Counter(), Counter()], SUPPRESSION: [Counter(), Counter()]}
    path, in_hunk = "", False
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            path, in_hunk = line, False
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line[:1] in "+-" and line:
            if gitops.matches_any(path.rsplit("/", 1)[-1].rstrip('"'), list(PROSE)):
                continue
            for pattern, (plus, minus) in found.items():
                if _counts(line[1:], pattern):
                    (plus if line[0] == "+" else minus)[line[1:].strip()] += 1
    out = []
    for pattern, word in ((SKIP, "skip"), (SUPPRESSION, "lint suppression")):
        count = sum((found[pattern][0] - found[pattern][1]).values())
        if count:
            out.append("%d %s%s" % (count, word, "" if count == 1 else "s"))
    return out


def _tables(path: str, text: str) -> object:
    """The lint settings in a file that holds other settings too."""
    if path.endswith(".toml"):
        data = tomllib.loads(text)
        project = data.get("project") if path.rsplit("/", 1)[-1] == "revali.toml" else {}
        own = {k: project.get(k) for k in ("lint", "format")} if isinstance(project, dict) else {}
        return own, {k: v for k, v in data.get("tool", {}).items() if TOOLS.match(k)}
    parser = configparser.RawConfigParser(strict=False)
    parser.read_string(text)
    return {
        name: dict(parser[name])
        for name in parser.sections()
        if TOOLS.match(name.removeprefix("tool:"))
    }


def _lint_differs(base: str, head: str, names: Sequence[str], cwd: str) -> bool:
    versions = []
    fork = gitops.merge_base(base, head, cwd)
    for ref, path in ((fork, names[0]), (head, names[-1])):
        try:
            text = gitops.file_at(ref, path, cwd)
        except gitops.GitError:
            text = ""  # added or deleted
        try:
            versions.append(_tables(path, text))
        except (ValueError, configparser.Error, AttributeError):
            return True  # cannot tell, so it is named
    return versions[0] != versions[1]


def configuration(base: str, cwd: str, head: str = "HEAD") -> List[str]:
    """The CI workflow and lint configuration files the branch adds, changes or deletes."""
    out = []
    for _, names in gitops.name_status(base, head, cwd):
        shared = names[-1].rsplit("/", 1)[-1] in (
            "pyproject.toml",
            "setup.cfg",
            "tox.ini",
            "revali.toml",
        )
        if any(CI.search(n) or LINT.search(n) for n in names) or (
            shared and _lint_differs(base, head, names, cwd)
        ):
            out.append(names[-1])
    return sorted(out)


def lines(data: dict, ac_ids: Sequence[str], base: str, cwd: str, head: str = "HEAD") -> List[str]:
    """The lines of the summary, [] when there is nothing to say."""
    out = []
    left = uncovered(data, ac_ids)
    if left:
        out += ["acceptance criteria no test covers:"] + ["  - " + line for line in left]
    try:
        more = added(gitops.diff_text(base, head, cwd))
        files = configuration(base, cwd, head)
    except (gitops.GitError, ProcError) as exc:  # the branch is ready all the same
        why = gitops.first_line(str(exc))
        return out + ["what the branch changes was not read this time: %s" % why]
    if more:
        out.append("added by the branch: " + ", ".join(more))
    if files:
        out.append("changed CI workflow and lint configuration: " + ", ".join(files))
    return out
