"""What READY TO MERGE says the tests and checks did not cover: the acceptance criteria without a
test, the skips and lint suppressions the branch adds, and the CI workflow and lint configuration
files it changes. It only names them; nothing is stopped."""

import configparser
import re
import tomllib
from collections import Counter
from typing import Dict, List, Sequence

from revali import gitops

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


def _count(lines: Sequence[str], pattern: re.Pattern) -> Counter:
    return Counter(line.strip() for line in lines if pattern.search(line))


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
                side = plus if line[0] == "+" else minus
                side.update(_count([line[1:]], pattern))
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


def _lint_differs(base: str, names: Sequence[str], cwd: str) -> bool:
    versions = []
    for ref, path in ((base, names[0]), ("HEAD", names[-1])):
        try:
            text = gitops.file_at(ref, path, cwd)
        except gitops.GitError:
            text = ""  # added or deleted
        try:
            versions.append(_tables(path, text))
        except (ValueError, configparser.Error, AttributeError):
            return True  # cannot tell, so it is named
    return versions[0] != versions[1]


def configuration(base: str, cwd: str) -> List[str]:
    """The CI workflow and lint configuration files the branch adds, changes or deletes."""
    fork = gitops.git_ok(["merge-base", base, "HEAD"], cwd).stdout.strip()
    out = []
    for _, names in gitops.name_status(base, "HEAD", cwd):
        shared = names[-1].rsplit("/", 1)[-1] in (
            "pyproject.toml",
            "setup.cfg",
            "tox.ini",
            "revali.toml",
        )
        if any(CI.search(n) or LINT.search(n) for n in names) or (
            shared and _lint_differs(fork, names, cwd)
        ):
            out.append(names[-1])
    return sorted(out)


def lines(data: dict, ac_ids: Sequence[str], base: str, cwd: str) -> List[str]:
    """The lines of the summary, [] when there is nothing to say."""
    out = []
    left = uncovered(data, ac_ids)
    if left:
        out += ["acceptance criteria no test covers:"] + ["  - " + line for line in left]
    try:
        diff = gitops.git_ok(["diff", "-M", "--no-color", "%s...HEAD" % base], cwd).stdout
        more, files = added(diff), configuration(base, cwd)
    except gitops.GitError as exc:  # the branch is ready all the same
        return out + ["could not read what the branch changes: %s" % exc]
    if more:
        out.append("added by the branch: " + ", ".join(more))
    if files:
        out.append("changed CI workflow and lint configuration: " + ", ".join(files))
    return out
