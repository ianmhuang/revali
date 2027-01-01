"""Which edits to an earlier Reviewer's test files can change what the tests check. An edit of
comments, formatting, imports or names, and an added test, cannot; for everything else the author
asks the user. Python only, compared as syntax trees."""

import ast
import builtins
import re
import unittest
from typing import Dict, Iterator, List, Optional, Set, Tuple

from revali import gitops

Defs = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
Functions = (ast.FunctionDef, ast.AsyncFunctionDef)
Imports = (ast.Import, ast.ImportFrom)
_CHECK = re.compile(r"^_*(assert|fail$|fail[A-Z_]|raises$|warns$)")
_SKIP = re.compile(r"^([sS]kip([iI]f|Unless|Test)?|importorskip|xfail|expectedFailure)$")
# a new function of one of these names, or a new method unittest knows, runs around old tests
_HOOK = re.compile(
    r"^(setup|teardown|setUp|tearDown|load_tests$|pytest|__|maxDiff$|longMessage$|failureException$)"
)
_TESTCASE = frozenset(dir(unittest.TestCase))
_BUILTINS = frozenset(dir(builtins))
_SELF = ("self", "cls")
_FIELDS_OF_NAMES = {  # node -> its fields that hold a name as plain text
    ast.arg: ("arg",),
    ast.FunctionDef: ("name",),
    ast.AsyncFunctionDef: ("name",),
    ast.ClassDef: ("name",),
    ast.ExceptHandler: ("name",),
    ast.MatchAs: ("name",),
    ast.MatchStar: ("name",),
    ast.MatchMapping: ("rest",),
    ast.Global: ("names",),
    ast.Nonlocal: ("names",),
}


# ---- what a file binds ------------------------------------------------------


def _tail(node: Optional[ast.AST]) -> str:
    """The last name of `a.b.c`, or of a call of it."""
    while isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _names_in(node: ast.AST) -> List[str]:
    """The names a node holds as plain text."""
    out: List[str] = []
    for field in _FIELDS_OF_NAMES.get(type(node), ()):
        value = getattr(node, field)
        out += value if isinstance(value, list) else [value] if value else []
    return out


def _bound(node: ast.AST) -> Set[str]:
    """Every name that is assigned, defined or taken as a parameter below `node`."""
    out: Set[str] = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
            out.add(n.id)
        elif n is not node:
            out.update(_names_in(n))
    return out


def _own_attributes(tree: ast.AST) -> Set[str]:
    """The attributes the file itself gives its test objects: `self.x = `, methods, and what
    a class body assigns."""
    out: Set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and not isinstance(n.ctx, ast.Load) and _of_self(n):
            out.add(n.attr)
        elif isinstance(n, ast.ClassDef):
            for s in n.body:
                if isinstance(s, Defs):
                    out.add(s.name)
                else:
                    out.update(x.id for x in ast.walk(s) if _stored(x))
    return out


def _stored(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)


def _of_self(node: ast.Attribute) -> bool:
    return isinstance(node.value, ast.Name) and node.value.id in _SELF


def _is_test(node: ast.AST) -> bool:
    return isinstance(node, Functions) and node.name.startswith("test")


class _File:
    """One version of a test file, without its imports and docstrings."""

    def __init__(self, source: str):
        # a CRLF file compares as the LF one, also inside a string over several lines
        self.tree = ast.parse(source.replace("\r\n", "\n"))
        self.imported: Set[str] = set()
        for node in ast.walk(self.tree):
            if isinstance(node, Imports):
                self.imported |= {(a.asname or a.name).split(".")[0] for a in node.names}
        _Strip().visit(self.tree)
        self.bound = _bound(self.tree) | self.imported
        self.attributes = _own_attributes(self.tree)
        nodes = list(ast.walk(self.tree))
        self.used = {n.id for n in nodes if isinstance(n, ast.Name)}
        self.names = self.bound | self.used
        self.all_attributes = self.attributes | {
            n.attr for n in nodes if isinstance(n, ast.Attribute)
        }
        self.keywords = {n.arg for n in nodes if isinstance(n, ast.keyword) and n.arg}
        self.checkers = {
            n.name
            for n in ast.walk(self.tree)
            if isinstance(n, Functions) and not _is_test(n) and any(_assertions(n, frozenset()))
        }


class _Strip(ast.NodeTransformer):
    """Without imports and docstrings, which the comparison does not look at."""

    def generic_visit(self, node):
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module,) + Defs) and body:
            first = body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                del body[0]
        super().generic_visit(node)
        for field in ("body", "orelse", "finalbody"):
            if isinstance(getattr(node, field, None), list):
                left = [s for s in getattr(node, field) if not isinstance(s, ast.Pass)]
                setattr(node, field, left)  # `pass` says nothing once an import is gone
        return node

    def visit_Import(self, node):
        return None

    visit_ImportFrom = visit_Import


def _is_assertion(node: ast.AST, checkers) -> bool:
    if isinstance(node, ast.Assert):
        return True
    return isinstance(node, ast.Call) and bool(
        _CHECK.match(_tail(node.func)) or _tail(node.func) in checkers
    )


def _assertions(node: ast.AST, checkers) -> Iterator[ast.AST]:
    """The assertions below `node` in the order they are written, each one whole."""
    if _is_assertion(node, checkers):
        yield node
        return
    for child in ast.iter_child_nodes(node):
        yield from _assertions(child, checkers)


# ---- one version against the other -------------------------------------------


class _Names:
    """Which name became which. A rename is one to one, and neither the old name is still in
    the new version nor the new one already in the old: otherwise it is another known name."""

    def __init__(self, old: Set[str], new: Set[str]):
        self.old, self.new = old, new
        self.to: Dict[str, str] = {}
        self.back: Dict[str, str] = {}

    def same(self, old: str, new: str) -> bool:
        if old != new and (old in self.new or new in self.old):
            return False
        return self.to.setdefault(old, new) == new and self.back.setdefault(new, old) == old


class _Compare:
    def __init__(self, old: _File, new: _File):
        self.old, self.new = old, new
        self.globals = _Names(old.names, new.names)
        self.attributes = _Names(old.all_attributes, new.all_attributes)
        self.keywords = _Names(old.keywords, new.keywords)
        self.locals: List[_Names] = []

    def name(self, old: str, new: str, checked: bool) -> bool:
        if old != new and (_HOOK.match(old) or _HOOK.match(new) or {old, new} & _BUILTINS):
            return False
        for scope in reversed(self.locals):
            if old in scope.old or new in scope.new:
                return old in scope.old and new in scope.new and scope.same(old, new)
        # in an assertion a name the file does not define may not become another
        known = old == new or not checked or (old in self.old.bound and new in self.new.bound)
        return known and self.globals.same(old, new)

    def attribute(self, old: ast.Attribute, new: ast.Attribute, checked: bool) -> bool:
        if old.attr == new.attr:
            return self.attributes.same(old.attr, new.attr)
        if any(r.search(n.attr) for r in (_CHECK, _SKIP) for n in (old, new)):
            return False
        own = _of_self(old) and _of_self(new)
        if own and (_hook(old.attr) or _hook(new.attr)):
            return False
        if checked and not (
            own and old.attr in self.old.attributes and new.attr in self.new.attributes
        ):
            return False
        return self.attributes.same(old.attr, new.attr)

    def parameters(self, old: ast.AST, new: ast.AST) -> bool:
        """pytest hands a test or a fixture what its parameters are called: such a name changes
        only with the file's own fixture."""
        if not (_is_test(old) or _fixture(old)):
            return True
        names = [[a.arg for a in ast.walk(n.args) if isinstance(a, ast.arg)] for n in (old, new)]
        return len(names[0]) == len(names[1]) and all(
            a == b or self.globals.to.get(a) == b for a, b in zip(*names, strict=True)
        )

    def scope(self, old: ast.AST, new: ast.AST, checked: bool) -> bool:
        """A function or lambda: its parameters and assignments are names of its own."""
        self.locals.append(_Names(_bound(old), _bound(new)))
        try:
            return self.fields(old, new, checked)
        finally:
            self.locals.pop()

    def same(self, old, new, checked: bool = False) -> bool:
        if isinstance(old, list) and isinstance(new, list):
            return len(old) == len(new) and all(
                self.same(a, b, checked) for a, b in zip(old, new, strict=True)
            )
        if not isinstance(old, ast.AST) or not isinstance(new, ast.AST):
            return type(old) is type(new) and old == new
        if isinstance(old, (ast.Name, ast.Attribute)) and isinstance(
            new, (ast.Name, ast.Attribute)
        ):
            if type(old) is not type(new):  # `f` against `module.f`
                return not checked and self.qualified(old, new)
        if type(old) is not type(new):
            return False
        checked = checked or _is_assertion(old, self.old.checkers)
        if isinstance(old, ast.Constant):
            return type(old.value) is type(new.value) and repr(old.value) == repr(new.value)
        if isinstance(old, ast.Name):
            return self.name(old.id, new.id, checked)
        if isinstance(old, ast.Attribute):
            return self.attribute(old, new, checked) and self.same(old.value, new.value, checked)
        if isinstance(old, ast.keyword):
            named = old.arg == new.arg or (not checked and bool(old.arg and new.arg))
            return (
                named
                and self.keywords.same(old.arg or "", new.arg or "")
                and self.same(old.value, new.value, checked)
            )
        if isinstance(old, Defs) and not self.name(old.name, new.name, False):
            return False
        if isinstance(old, Functions + (ast.Lambda,)):
            if isinstance(old, Functions) and not self.parameters(old, new):
                return False
            return self.scope(old, new, checked)
        if isinstance(old, ast.Call) and _tail(old.func) == "dict":  # its keywords are data
            if [k.arg for k in old.keywords] != [k.arg for k in new.keywords]:
                return False
        return self.fields(old, new, checked)

    def qualified(self, old: ast.AST, new: ast.AST) -> bool:
        """An imported name that is now read from a module imported for it, or the other way
        round: the last name stays, and what it was read from is gone from the new version."""
        roots = _root(old), _root(new)
        return (
            _tail(old) == _tail(new)
            and all(isinstance(n.ctx, ast.Load) for n in (old, new))
            and roots[0] in self.old.imported
            and roots[1] in self.new.imported
            and roots[0] not in self.new.names
            and roots[1] not in self.old.names
        )

    def fields(self, old: ast.AST, new: ast.AST, checked: bool) -> bool:
        names = _FIELDS_OF_NAMES.get(type(old), ())
        if not isinstance(old, Defs):
            before, after = _names_in(old), _names_in(new)
            if len(before) != len(after) or not all(
                self.name(a, b, checked) for a, b in zip(before, after, strict=True)
            ):
                return False
        return all(
            self.same(getattr(old, f, None), getattr(new, f, None), checked)
            for f in old._fields
            if f not in names and f not in ("kind", "type_comment", "type_ignores")
        )


def _root(node: ast.AST) -> str:
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else ""


def _tests(body: list, prefix: str = "") -> List[str]:
    """`Class.test_x` of every test, in order, one entry per definition."""
    out = []
    for node in body:
        if _is_test(node):
            out.append(prefix + node.name)
        elif isinstance(node, ast.ClassDef):
            out += _tests(node.body, prefix + node.name + ".")
        elif not isinstance(node, Functions):
            for field in ("body", "orelse", "finalbody"):
                out += _tests(getattr(node, field, None) or [], prefix)
    return out


def _skips(tree: ast.AST) -> int:
    words = [_tail(n) for n in ast.walk(tree) if isinstance(n, (ast.Name, ast.Attribute))]
    return sum(bool(_SKIP.search(w)) for w in words)


def _why(compare: _Compare, old: ast.AST, new: ast.AST, where: str) -> str:
    """What differs between two versions of one definition that do not compare as the same."""
    before = list(_assertions(old, compare.old.checkers))
    after = list(_assertions(new, compare.new.checkers))
    asked = _Compare(compare.old, compare.new)
    asked.locals = [_Names(_bound(old), _bound(new))] if isinstance(old, Functions) else []
    if not asked.same(before, after, True):
        return "an assertion%s is changed, added, removed or moved" % where
    if _literals(old) != _literals(new):
        return "a literal%s is changed, and an assertion may compare with it" % where
    return "code%s is changed" % where


def _literals(node: ast.AST) -> List[str]:
    return [repr(n.value) for n in ast.walk(node) if isinstance(n, ast.Constant)]


def _hook(name: str) -> bool:
    """A method the test framework calls or reads by this name."""
    return bool(_HOOK.match(name)) or name in _TESTCASE


def _definitions(body: list) -> Dict[Tuple[str, int], ast.AST]:
    """The definitions by name and, for a name defined again (a property and its setter), by
    which of them it is."""
    out: Dict[Tuple[str, int], ast.AST] = {}
    for node in body:
        if isinstance(node, Defs):
            out[(node.name, sum(name == node.name for name, _ in out))] = node
    return out


def _body(compare: _Compare, old: list, new: list, prefix: str) -> str:
    """Why the statements of a module or a class differ, or "". Definitions are matched by name,
    wherever they stand; the other statements in their order."""
    where = " in %s" % prefix.rstrip(".") if prefix else ""
    before, now = _definitions(old), _definitions(new)
    for name, count in now:
        if count and (name, count) not in before:
            return "code is changed: %s%s is defined more than once" % (prefix, name)
    added = [n for key, n in now.items() if key not in before]
    renamed = [n for n in added if not _is_test(n)]
    for key, node in before.items():  # only helpers: a test that is gone was reported before
        if key in now:
            continue
        after = renamed.pop(0) if renamed else None
        names = compare.attributes if prefix else compare.globals
        if (
            type(after) is not type(node)
            or _hook(node.name)
            or _hook(after.name)
            or not names.same(node.name, after.name)
        ):
            return "code%s is changed: %s is gone" % (where, node.name)
        added.remove(after)
        now[key] = after
    for node in added:
        if prefix and not _is_test(node):
            return "code%s is changed: %s is added" % (where, node.name)
        if prefix and node.name in compare.old.attributes and _heirs(compare.old, prefix):
            return "code%s is changed: %s may replace an inherited test" % (where, node.name)
        hides = node.name in compare.old.used or node.name in compare.old.bound
        if not prefix and (hides or _HOOK.match(node.name) or _fixture(node)):
            return "code is changed: the new %s can act on the tests that were there" % node.name
    for key, node in before.items():
        after, inside = now[key], prefix + node.name
        if isinstance(node, ast.ClassDef) and isinstance(after, ast.ClassDef):
            for field in ("bases", "keywords", "decorator_list"):
                if not compare.same(getattr(node, field), getattr(after, field)):
                    return "code is changed: the head of class %s" % inside
            why = _body(compare, node.body, after.body, inside + ".")
            if why:
                return why
        elif (
            type(node) is not type(after)
            or not compare.parameters(node, after)
            or not compare.scope(node, after, False)
        ):
            return _why(compare, node, after, " in " + inside)
    rest = [[n for n in body if not isinstance(n, Defs)] for body in (old, new)]
    if not prefix and len(rest[1]) > len(rest[0]):
        rest[1] = [n for n in rest[1] if not _new_constant(n, compare)]
    if not compare.same(*rest):
        modules = [ast.Module(body=r, type_ignores=[]) for r in rest]
        return _why(compare, modules[0], modules[1], where)
    return ""


def _heirs(old: _File, prefix: str) -> bool:
    """Whether the class has a base that the file defines."""
    classes = {n.name: n for n in ast.walk(old.tree) if isinstance(n, ast.ClassDef)}
    node = classes.get(prefix.rstrip(".").split(".")[-1])
    return node is not None and any(_tail(b) in classes for b in node.bases)


def _new_constant(node: ast.AST, compare: _Compare) -> bool:
    """`NAME = <value>` without a call, for a name that nothing used before."""
    return (
        isinstance(node, ast.Assign)
        and all(isinstance(t, ast.Name) for t in node.targets)
        and not any(isinstance(n, (ast.Call, ast.NamedExpr)) for n in ast.walk(node.value))
        and not any(
            t.id in compare.old.used
            or t.id in compare.old.bound
            or t.id in compare.globals.back
            or _HOOK.match(t.id)
            for t in node.targets
        )
    )


def _fixture(node: ast.AST) -> bool:
    return any("fixture" in _tail(d) for d in node.decorator_list)


def reason(old: str, new: str) -> str:
    """Why an edit from `old` to `new` needs the user's approval, "" when it does not."""
    try:
        before, after = _File(old), _File(new)
        left = _tests(after.tree.body)
        for test in _tests(before.tree.body):
            if test not in left:
                return "the test %s is removed or renamed" % test
        if _skips(after.tree) > _skips(before.tree):
            return "a skip or an expected failure is added"
        return _body(_Compare(before, after), before.tree.body, after.tree.body, "")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return "the file cannot be read as Python"


def edited(base: str, pattern: str, trailer: str, cwd: str) -> List[Tuple[str, str]]:
    """(path, `reason`) of each test file of an earlier Reviewer that the branch changes or
    deletes: a file on the base that matches `pattern`, against the base, and a file a round on
    this branch committed (its commit carries `trailer`), against the last such commit."""
    before: Dict[str, str] = {}
    for sha, _ in gitops.trailer_commits(base, "HEAD", trailer, cwd):
        before.update({p: sha for p in gitops.commit_paths(sha, cwd)})
        for path in gitops.commit_paths(sha, cwd, "D"):
            before.pop(path, None)
    fork = gitops.git_ok(["merge-base", base, "HEAD"], cwd).stdout.strip()
    for status, names in gitops.name_status(base, "HEAD", cwd):
        if status not in ("A", "C") and gitops.matches_any(names[0], [pattern]):
            before.setdefault(names[0], fork)
    out = []
    for path in sorted(before):
        old = gitops.file_at(before[path], path, cwd)
        if not gitops.committed_under(cwd, path):
            out.append((path, "the file is deleted or renamed"))
            continue
        new = gitops.file_at("HEAD", path, cwd)
        if new == old:
            continue
        out.append((path, reason(old, new) if path.endswith(".py") else "the file is not Python"))
    return out
