"""Two things reviews kept finding missing from the documents: a git or GitHub command that
docs/side-effects.md does not list (#203, #213), and a preflight reminder that the workflow page
or the skill does not list (#193, #196, #214). Both are read from the code. Commands are read in
the few forms that `Code` names; one written in any other way fails too, so that none is passed
over, and is to be written in one of those forms."""

import ast
import functools
import glob
import os
import re
import unittest

from tests.helpers import ROOT

PAGE, PARTS = "docs/side-effects.md", "docs/side-effects/"
TOOLS = ("git", "gh")
# git commands whose second word says what they do
TWO_WORDS = {"branch", "bundle", "config", "notes", "remote", "stash", "submodule", "tag"}
TWO_WORDS |= {"worktree"}
API_METHOD = ("-X", "--method")
API_FIELDS = ("-f", "--raw-field", "-F", "--field", "--input")  # gh then sends a POST
API_VALUES = ("-q", "--jq", "-t", "--template", "-H", "--header", "--cache", "--hostname")
API_VALUES += ("-p", "--preview")
RUN = ("run", "run_retry")  # what starts a command, in revali/procs.py
# Functions that leave a list they are given as it is; so do the ones that run it.
LEAVE = RUN + ("join", "len", "list", "tuple")
# Commands that change neither the repository nor anything on GitHub. `git status` and `git diff`
# may refresh the index, as `git describe --dirty` does, which has a row because it does so in
# another checkout than the one under review.
READS = {
    "gh api",
    "gh api -X POST <GENERATE_NOTES>",  # GitHub writes the text of the notes and stores nothing
    "gh auth status",
    "gh issue list",
    "gh label list",
    "gh pr checks",
    "gh pr list",
    "gh pr view",
    "gh release view",
    "gh repo view",
    "git bundle create",  # a file in a temporary directory
    "git cat-file",
    "git check-ignore",
    "git diff",
    "git diff-tree",
    "git for-each-ref",
    "git log",
    "git ls-files",
    "git ls-remote",
    "git ls-tree",
    "git merge-base",
    "git remote get-url",
    "git rev-list",
    "git rev-parse",
    "git show",
    "git status",
    "git worktree list",
}

WORKFLOW, SKILL = "docs/workflow/change.md", "skill/SKILL.md"
# Each reminder of preflight: how its rows in the table of WORKFLOW and its items in SKILL begin.
REMINDERS = {
    "remind_test_edits": (
        ["edits to a Reviewer's tests"],
        ["`edits to an earlier Reviewer's test files`"],
    ),
    "remind_pr_text": (["the PR's text", "`Related`"], ["A title, or a `What`"]),
    "remind_doc_length": (["long text"], ["New text in Markdown files that is too long"]),
    "remind_long_lines": (["long lines"], ["Lines of prose you left longer"]),
    "remind_related_docs": (["related documents"], ["Documents of `[review] doc_roots`"]),
    "remind_badges": (["badges"], ["With `[badges] check = true`, README badges"]),
}


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


class Unread(Exception):
    """An argument list whose words the code does not show."""


REST = "<...>"  # in a command's words: more follows that the code does not show here


def called(node):
    """The name of the function that a call, or the name or attribute called, stands for."""
    node = node.func if isinstance(node, ast.Call) else node
    return node.id if isinstance(node, ast.Name) else getattr(node, "attr", "")


def word(node):
    """A word of a command as the code shows it: `<name>` or `<>` for what it does not."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):  # "refs/tags/%s" % tag
        text = word(node.left)
        return "<>" if text.startswith("%") else text
    if isinstance(node, ast.JoinedStr):
        return "".join(word(part) for part in node.values)
    if isinstance(node, ast.Starred):
        return REST
    return "<%s>" % (node.id if isinstance(node, ast.Name) else "")


class Code:
    """The git and gh commands in Python sources ({file name: text}), read in these forms:

    - `run(resolve("git") + words)`, where `git = resolve("git")` may come first, and a list that
      starts with "git" or "gh"
    - `words` is a list, a sum of lists, one of two lists (`a if x else b`), or a name that is
      given one and gets more with `+=`, `append` or `extend`
    - `words` is a parameter: then every call of that function is read in its place

    Whatever else is done with a tool, or with a function that takes `words`, is `unread`. So are
    words the code does not show, unless the first ones name the command. For `gh api` and `git
    push` those never do: every word counts, and the whole command has to go straight into `run`
    or a list of commands."""

    def __init__(self, sources):
        self.found = []  # (command, "file:line")
        self.unread = []  # "file:line"
        self.wrappers = []  # (function, place and name of its parameter, tool, words before, after)
        self.nodes = []  # (file name, node, the module and functions around it, innermost last)
        self.functions = {}  # name: the definitions
        for name, text in sources.items():
            module = ast.parse(text)
            module.names, module.uses = {}, {}
            self._collect(name, module, (module,))
        for name, node, around in self.nodes:
            tool = self._tool(node, around)
            if tool and self._added_to(node):
                parts, whole = self._after(node)
                self._command(name, node, around, tool, [], parts, self._end(whole))
            elif tool and not self._harmless(node, tool, around) or self._hidden(node):
                self.unread.append("%s:%d" % (name, node.lineno))
            elif isinstance(node, (ast.List, ast.Tuple)) and node.elts:
                words = [word(x) for x in node.elts]
                if words[0] in TOOLS and tuple(words) != TOOLS:
                    self._add(words[0], words[1:] + self._end(node), name, node)
        for wrapper in self.wrappers:  # grows while it is read
            self._calls(*wrapper)

    def _collect(self, name, node, around):
        self.nodes.append((name, node, around))
        self._note(node, around)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node.names, node.uses = {}, {}
            self.functions.setdefault(node.name, []).append(node)
            around = around + (node,)
        for child in ast.iter_child_nodes(node):
            child.parent = node
            self._collect(name, child, around)

    @staticmethod
    def _added_to(node):
        up = node.parent
        return isinstance(up, ast.BinOp) and isinstance(up.op, ast.Add) and up.left is node

    def _after(self, node):
        """What is added to `node`, and the whole sum: [b, c] and `node + b + c`."""
        parts = []
        while self._added_to(node):
            node = node.parent
            parts.append(node.right)
        return parts, node

    @staticmethod
    def _end(node):
        """[] when the command `node` is complete: it is run, or put into a list of commands."""
        up = node.parent
        if isinstance(up, ast.Call) and up.args[:1] == [node] and called(up) in RUN + ("append",):
            return []
        return [REST]

    def _harmless(self, node, tool, around):
        """Whether a use of a tool runs nothing by itself: one name given to it (whose own uses
        are looked at), a probe whose result is dropped, a comparison, or an argument for a
        parameter that is called after the tool."""
        up = node.parent
        if isinstance(up, ast.Assign) and isinstance(node, ast.Call):
            (target,) = up.targets if len(up.targets) == 1 else (None,)
            return isinstance(target, ast.Name) and all(
                self._tool(value, around) == tool or ast.unparse(value) == "None"
                for value in self._values(target.id, around)[0]
            )
        if isinstance(up, ast.Call) and node in up.args:
            if any(isinstance(x, ast.Starred) for x in up.args):
                return False
            made = self.functions.get(called(up), [])
            names = [self._parameters(f)[up.args.index(node) :][:1] for f in made]
            return bool(names) and all(n == [tool] for n in names)
        return isinstance(up, (ast.Expr, ast.Compare))

    def _hidden(self, node):
        """Whether `node` keeps a tool out of sight: `resolve` under another name, or given a
        name that the code does not show, or a line for the shell. (An engine's `self.name` is
        its own program.)"""
        if isinstance(node, ast.alias):
            return node.name == "resolve" and node.asname is not None
        if isinstance(node, ast.Call) and called(node) == "run_shell" and node.args:
            return re.match(r"\s*(git|gh)\b", word(node.args[0])) is not None
        if not isinstance(node, (ast.Name, ast.Attribute)) or called(node) != "resolve":
            return False
        if isinstance(node, ast.Attribute) and called(node.value) != "procs":
            return False
        up = node.parent
        if not isinstance(up, ast.Call) or up.func is not node or len(up.args) != 1:
            return True
        return word(up.args[0]).startswith("<") and ast.unparse(up.args[0]) != "self.name"

    @staticmethod
    def _parameters(function):
        if isinstance(function, ast.Module):
            return []
        return [a.arg for a in function.args.posonlyargs + function.args.args]

    @staticmethod
    def _note(node, around):
        """Keep what `node` gives a name, with the function it is in, or adds to it, with every
        function around it: the list may be one of theirs. A name itself is kept as a use."""
        given, added = [], []  # (name, value)
        if isinstance(node, ast.Name):
            for scope in around:
                scope.uses.setdefault(node.id, []).append(node)
        if isinstance(node, ast.Assign):
            given = [(t.id, node.value) for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            added = [(node.target.id, node.value)]
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if isinstance(node.func.value, ast.Name) and node.args:
                value = {
                    "append": ast.List(elts=node.args, ctx=ast.Load()),
                    "extend": node.args[0],
                }.get(node.func.attr)
                added = [(node.func.value.id, value)] if value else []
        for place, scopes, pairs in ((0, around[-1:], given), (1, around, added)):
            for scope in scopes:
                for name, value in pairs:
                    scope.names.setdefault(name, ([], []))[place].append(value)

    def _scope(self, name, around):
        """The function or module that `name` is of, None when nothing there gives it a value."""
        for scope in reversed(around):
            if scope.names.get(name, ([], []))[0] or name in self._parameters(scope):
                return scope
        return None

    def _values(self, name, around):
        """What `name` is given, and what is added to it."""
        scope = self._scope(name, around)
        return scope.names.get(name, ([], [])) if scope else ([], [])

    def _changes(self, name, around):
        """[] when every use of the list `name` is one that `_values` shows or that leaves it as it
        is, [REST] when one may add to it out of sight. Raises Unread for one that may change the
        words that are there."""
        leave = LEAVE + tuple(w[0] for w in self.wrappers)
        out = []
        for use in self._scope(name, around).uses.get(name, []):
            up = use.parent
            if isinstance(up, ast.Attribute):
                known = up.attr in ("append", "extend") and isinstance(up.parent, ast.Call)
                known = known and up.parent.func is up
            elif isinstance(up, ast.Subscript):
                known = isinstance(up.ctx, ast.Load)
            elif isinstance(use.ctx, ast.Store):
                known = isinstance(up, (ast.Assign, ast.AugAssign))
            else:
                known = True
                adds = isinstance(up, ast.BinOp) or isinstance(up, ast.AugAssign)
                if not adds and not (isinstance(up, ast.Call) and called(up) in leave):
                    out = [REST]
            if not known:
                raise Unread
        return out

    def _tool(self, node, around):
        """ "git" or "gh" when `node` is `resolve("<tool>")` or a name for it, else ""."""
        if isinstance(node, ast.Call):
            first = word(node.args[0]) if node.args else ""
            return first if called(node) == "resolve" and first in TOOLS else ""
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Store) and not isinstance(node.parent, ast.AugAssign):
                return ""
            for value in self._values(node.id, around)[0]:
                if isinstance(value, ast.Call) and self._tool(value, around):
                    return self._tool(value, around)
            if node.id in TOOLS and self._parameter(node.id, around):
                return node.id
        return ""

    def _parameter(self, name, around):
        """(function, place of the parameter) when `name` is one of a function around it."""
        for function in reversed(around):
            if name in self._parameters(function):
                return function.name, self._parameters(function).index(name)
        return None

    def _command(self, name, node, around, tool, before, parts, after=()):
        """Note the command that `parts` make between the words `before` and `after`; a parameter
        among them makes the function one whose callers are read."""
        readings = [list(before)]
        for place, part in enumerate(parts):
            try:
                more = self._read(part, around)
            except Unread:
                if all(self._enough(tool, words) for words in readings):
                    more = [[REST]]
                else:
                    left = [self._rest(x, around, ()) for x in parts[place + 1 :]]
                    after = [w for lists in left for words in lists for w in words] + list(after)
                    self._wrap(name, node, around, tool, readings, part, after)
                    return
            readings = [words + extra for words in readings for extra in more]
        for words in readings:
            self._add(tool, words + list(after), name, node)

    def _wrap(self, name, node, around, tool, readings, part, after):
        while isinstance(part, ast.Call) and called(part) in ("list", "tuple") and part.args:
            part = part.args[0]
        at = self._parameter(part.id, around) if isinstance(part, ast.Name) else None
        try:
            if at is None or any(self._values(part.id, around)):
                raise Unread
            after = self._changes(part.id, around) + after
        except Unread:
            self.unread.append("%s:%d" % (name, node.lineno))
            return
        for words in readings:
            wrapper = (at[0], at[1], part.id, tool, words, after)
            if wrapper not in self.wrappers:
                self.wrappers.append(wrapper)

    def _read(self, node, around, seen=()):
        """The word lists `node` can stand for. Raises Unread."""
        if isinstance(node, ast.List):
            return [[word(x) for x in node.elts]]
        if isinstance(node, ast.IfExp):
            return self._read(node.body, around, seen) + self._read(node.orelse, around, seen)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left = self._read(node.left, around, seen)
            right = self._rest(node.right, around, seen)
            return [a + b for a in left for b in right]
        if isinstance(node, ast.Call) and called(node) in ("list", "tuple") and node.args:
            return self._read(node.args[0], around, seen)
        if isinstance(node, ast.Name) and node.id not in seen:
            given, added = self._values(node.id, around)
            seen = seen + (node.id,)
            later = self._changes(node.id, around) if given else []
            for value in added:
                later += [w for words in self._rest(value, around, seen) for w in words]
            if given:
                return [words + later for v in given for words in self._read(v, around, seen)]
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Call):
            # `plan.release_create_args(...)[1:]`: the list that function returns names its tool
            for made in self.functions.get(called(node.value), []):
                lists = [r.value for r in ast.walk(made) if isinstance(r, ast.Return)]
                if lists and all(isinstance(x, ast.List) for x in lists):
                    return [[word(w) for w in x.elts][1:] for x in lists]
        raise Unread

    def _rest(self, node, around, seen):
        """`_read` for words after the first ones: REST when they cannot be read."""
        try:
            return self._read(node, around, seen)
        except Unread:
            return [[REST]]

    @staticmethod
    def _enough(tool, words):
        """Whether `words` name the command whatever follows. What follows `gh api` and `git
        push` decides what they do."""
        if words[:1] in (["api"], ["push"]):
            return False
        return len(words) >= (2 if tool == "gh" or words[:1] and words[0] in TWO_WORDS else 1)

    def _calls(self, wrapper, place, parameter, tool, before, after):
        method = any(self._parameters(f)[:1] == ["self"] for f in self.functions[wrapper])
        for name, node, around in self.nodes:
            if isinstance(node, ast.alias) and node.name == wrapper and node.asname:
                self.unread.append("%s:%d" % (name, node.lineno))
            if not isinstance(node, (ast.Name, ast.Attribute)) or called(node) != wrapper:
                continue
            call = node.parent
            if not isinstance(call, ast.Call) or call.func is not node:
                self.unread.append("%s:%d" % (name, node.lineno))  # handed on, or renamed
                continue
            named = [k.value for k in call.keywords if k.arg == parameter]
            at = place - (method and isinstance(node, ast.Attribute))  # `self` is not in the call
            given = named or call.args[at : at + 1]
            self._command(name, call, around, tool, before, given, after)

    @staticmethod
    def _request(words):
        """["-X", method, path] for a `gh api` call that is not a plain GET, [] for one that is.
        Raises Unread when a word may be an option that the code does not show."""
        method, paths, words = "", [], list(words)
        while words:
            text = words.pop(0)
            option = text.split("=")[0] if text.startswith("--") else text[:2]
            joined = text[len(option) :].lstrip("=")
            if text == REST:
                raise Unread
            if not text.startswith("-"):
                paths.append(text)
                continue
            if option not in API_METHOD + API_FIELDS + API_VALUES:
                if len(text) > len(option) and not text.startswith("--"):  # `-iXDELETE`
                    raise Unread
                continue
            value = joined or (words.pop(0) if words else "")
            if option in API_METHOD:
                method = value
            elif option in API_FIELDS:
                method = method or "POST"
        if len(paths) != 1:
            raise Unread
        return ["-X", method, paths[0]] if method not in ("", "GET") else []

    def _add(self, tool, words, name, node):
        where = "%s:%d" % (name, node.lineno)
        while tool == "git" and words[:1] in (["-c"], ["-C"]):
            words = words[2:]
        size = 2 if tool == "gh" or words[:1] and words[0] in TWO_WORDS else 1
        command = words[:size]
        try:
            if len(command) < size or any(w.startswith("<") for w in command[: size - 1 or 1]):
                raise Unread
            if command[-1].startswith("<") and words[0] != "api":
                raise Unread
            if (tool, words[0]) == ("gh", "api"):
                command = ["api"] + self._request(words[1:])
            elif (tool, words[0]) == ("git", "push"):
                if REST in words or sum(w.startswith("<") for w in words) > 1:
                    raise Unread  # one is the branch; another could be an option
                if any(re.match(r":|--de|-[a-z]*d|--mirror$|--prune$", w) for w in words):
                    command = ["push", "--delete"]
        except Unread:
            self.unread.append(where)
            return
        self.found.append((" ".join([tool] + command), where))


@functools.lru_cache(maxsize=None)
def commands_of(sources):
    return Code(dict(sources))


def undocumented(sources, page, parts):
    """What is wrong, one line each: a command of `sources` that neither READS nor the documents
    name. `page` is docs/side-effects.md, `parts` the text of the pages under it."""
    table = "\n".join(line for line in page.splitlines() if line.startswith("|"))
    code = commands_of(tuple(sources.items()))
    out = [
        "%s: the git or gh command here cannot be read; write it in one of the forms that Code in "
        'tests/test_docs_complete.py names, such as `run(resolve("gh") + ["pr", "view", n])`'
        % where
        for where in code.unread
    ]
    for command, where in code.found:
        words = command.split()
        pattern = r"`%s\b" % " ".join(map(re.escape, words[:2]))
        pattern += "".join(r"[^`]*(?<=[ `])%s(?![\w-])" % re.escape(w) for w in words[2:])
        text = table if words[0] == "gh" else table + "\n" + parts
        if command in READS or re.search(pattern, text):
            continue
        out.append(
            "%s: `%s` is not in %s: add a row with the command to one of its tables%s; if it only "
            "reads, add it to READS in tests/test_docs_complete.py"
            % (where, command, PAGE, "" if words[0] == "gh" else " or to a page under " + PARTS)
        )
    return out


def called_reminders(source):
    """The remind_* functions that `preflight` calls."""
    function = next(
        n
        for n in ast.parse(source).body
        if isinstance(n, ast.FunctionDef) and n.name == "preflight"
    )
    calls = [n.func for n in ast.walk(function) if isinstance(n, ast.Call)]
    return [f.id for f in calls if isinstance(f, ast.Name) and f.id.startswith("remind_")]


def unlisted(names, page, skill):
    """What is wrong, one line each: a reminder without its row in `page` or its item in
    `skill`."""
    table = page.split("\n## Preflight's reminders\n")[1].split("\n#")[0]
    items = skill.split("it may print reminders")[1].split("\nRun preflight again")[0]
    out = []
    for name in names:
        if name not in REMINDERS:
            out.append(
                "%s: describe it in %s (the table under Preflight's reminders) and in %s (the "
                "list of what preflight may print), then add both to REMINDERS in "
                "tests/test_docs_complete.py" % (name, WORKFLOW, SKILL)
            )
            continue
        for rel, text, mark, begins in (
            (WORKFLOW, table, "| ", REMINDERS[name][0]),
            (SKILL, items, "- ", REMINDERS[name][1]),
        ):
            out += [
                "%s: %s does not list it (nothing begins with %r)" % (name, rel, mark + begin)
                for begin in begins
                if "\n" + mark + begin not in text
            ]
    return out


class SideEffects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = {}
        for path in sorted(glob.glob(os.path.join(ROOT, "revali", "**", "*.py"), recursive=True)):
            rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
            cls.sources[rel] = read(rel)
        cls.page = read(PAGE)
        cls.parts = "\n".join(
            read(PARTS + n) for n in sorted(os.listdir(os.path.join(ROOT, PARTS)))
        )

    def check(self, source, page=None, parts=""):
        return undocumented({"revali/new.py": source}, self.page if page is None else page, parts)

    def test_every_command_is_documented(self):
        problems = undocumented(self.sources, self.page, self.parts)
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_commands_left_out_before_are_found(self):
        for command, name, where in (
            ("`gh run rerun <id> --failed`", "`gh run rerun`", "revali/cijobs.py:"),
            ("`git push origin --delete <branch>`", "`git push --delete`", "revali/merge.py:"),
        ):
            with self.subTest(command):
                self.assertIn(command, self.page)
                parts = self.parts.replace(command, "") if name.startswith("`git") else self.parts
                problems = undocumented(self.sources, self.page.replace(command, ""), parts)
                self.assertEqual(len(problems), 1, problems)
                self.assertTrue(problems[0].startswith(where), problems)
                self.assertIn(name + " is not in", problems[0])

    def test_the_message_says_where_and_what_to_do(self):
        problem = self.check('x = 1\nrun(resolve("gh") + ["pr", "close", number])\n')[0]
        self.assertTrue(problem.startswith("revali/new.py:2: `gh pr close`"), problem)
        self.assertIn("add a row", problem)
        self.assertIn("READS", problem)

    def test_gh_has_to_be_in_a_table(self):
        source = 'run(resolve("gh") + ["pr", "close", number])\n'
        self.assertTrue(self.check(source, "Text with `gh pr close`.\n", "| `gh pr close` |"))
        self.assertEqual(self.check(source, "| x | `gh pr close <n>` |\n"), [])
        self.assertTrue(self.check(source, "| x | `gh pr closed` |\n"))

    def test_git_may_be_on_a_page_below(self):
        source = 'git_x(["gc"])\ndef git_x(args):\n    run(resolve("git") + list(args))\n'
        self.assertIn("revali/new.py:1: `git gc`", self.check(source)[0])
        self.assertEqual(self.check(source, parts="It runs `git gc`."), [])

    def test_every_way_to_delete_with_a_push(self):
        for words in ('"-d", b', '"-fd", b', '"--del", b', '":%s" % b', '"--mirror"', '"--prune"'):
            with self.subTest(words):
                source = 'run(resolve("git") + ["push", "origin", %s])\n' % words
                problem = self.check(source, "| `git push origin <branch>` |\n")[0]
                self.assertIn("`git push --delete`", problem)

    def test_a_deleting_push_is_its_own_command(self):
        source = 'run(resolve("git") + ["push", "origin", "--delete", branch])\n'
        self.assertTrue(self.check(source, "| `git push origin <branch>` |\n"))
        self.assertEqual(self.check(source, "| `git push origin --delete <branch>` |\n"), [])

    def test_the_ways_a_command_is_written(self):
        for source in (
            'def f():\n    a = ["pr", "close"]\n    a += [n]\n    run(resolve("gh") + a)\n',
            'def f(args):\n    run(resolve("gh") + args)\ndef g():\n    f(args=["pr", "close"])\n',
            'def f(a):\n    run(resolve("gh") + ["pr"] + a)\ndef g():\n    m.f(["close", n])\n',
            'def f(a):\n    h(a)\ndef h(a):\n    run(resolve("gh") + a)\nf(["pr", "close"])\n',
            'commands.append(["gh", "pr", "close", n])\n',
            'args = ["x"]\ndef f(args):\n    run(resolve("gh") + args)\nf(["pr", "close"])\n',
            'GH = resolve("gh")\ndef f():\n    run(GH + ["pr", "close", n])\n',
            'def f():\n    gh = resolve("gh")\n    run(gh + ["pr", "close", n])\n',
            'class A:\n    def f(self, a, b):\n        run(resolve("gh") + a)\n'
            'x.f(["pr", "close"], [n])\n',
            'run(resolve("gh") + (["pr", "close"] if x else ["pr", "view"]))\n',
        ):
            with self.subTest(source):
                problems = self.check(source)
                self.assertEqual(len(problems), 1, problems)
                self.assertIn("`gh pr close`", problems[0])

    def test_a_request_that_writes_is_not_a_read(self):
        for read_only in ("path", 'path, "--jq", field', '"--method=GET", path', '"-i", path'):
            self.assertEqual(self.check('run(resolve("gh") + ["api", %s])\n' % read_only), [])
        for more, method in (
            ('"-X", "DELETE"', "DELETE"),
            ('"-XDELETE"', "DELETE"),
            ('"--method=DELETE"', "DELETE"),
            ('"-f", "a=b"', "POST"),
            ('"-fa=b"', "POST"),
            ('"-F", "a=b"', "POST"),
            ('"--field=a=b"', "POST"),
            ('"--raw-field=a=b"', "POST"),
            ('"--input=file"', "POST"),
        ):
            for words in ("%s, path" % more, "path, %s" % more):
                with self.subTest(words):
                    problem = self.check('run(resolve("gh") + ["api", %s])\n' % words)[0]
                    self.assertIn("`gh api -X %s <path>`" % method, problem)

    def test_what_follows_gh_api_and_git_push_is_read_too(self):
        for call, name in (
            (
                '["api", path] + extra)\ndef g():\n    f(["-X", "DELETE"])\n',
                "gh api -X DELETE <path>",
            ),
            (
                'extra + ["-X", "DELETE"])\ndef g():\n    f(["api", path])\n',
                "gh api -X DELETE <path>",
            ),
            (
                '["push", "origin"] + extra)\ndef g():\n    f(["--delete", b])\n',
                "git push --delete",
            ),
            ('["push", "origin"] + extra)\ndef g():\n    f([":%s" % b])\n', "git push --delete"),
        ):
            with self.subTest(call):
                source = 'def f(extra):\n    run(resolve("%s") + %s' % (name.split()[0], call)
                problems = self.check(source, "| `git push origin <branch>` |\n")
                self.assertEqual(len(problems), 1, problems)
                self.assertIn("`%s`" % name, problems[0])

    def test_a_command_that_cannot_be_read_is_reported(self):
        for source in (
            'run(resolve("gh") + words())\n',
            'run(resolve("git") + [verb, "x"])\n',
            'run(resolve("gh") + ["pr", verb])\n',
            'run(resolve("gh") + ["api", path] + words())\n',
            'run(resolve("gh") + ["api", path, *words])\n',
            'run(resolve("gh") + ["api", option, path])\n',
            'run(resolve("git") + ["push", "origin"] + words())\n',
            'def f(args):\n    run(resolve("git") + args)\nf(make())\n',
            'def f(args):\n    args.append("x")\n    run(resolve("git") + args)\n',
            'def f(a):\n    def g():\n        a.append("x")\n    run(resolve("git") + a)\n',
            'def f(args):\n    args = args + ["x"]\n    run(resolve("git") + args)\n',
            # the tool used in another way than `resolve(...) + ...`
            'def f():\n    cmd = resolve("gh")\n    cmd += ["pr", "close", n]\n    run(cmd)\n',
            'def f():\n    cmd = resolve("gh")\n    cmd.extend(["pr", "close", n])\n',
            'run([*resolve("gh"), "pr", "close", n])\n',
            'run(resolve("gh"))\n',
            'cmd = resolve("gh")\ncmd += ["pr", "close", n]\nrun(cmd)\n',
            'def f():\n    return procs.resolve("git")\n',
            'def f():\n    gh = resolve("gh")\n    exe = gh\n    run(exe + ["pr", "close", n])\n',
            'def f():\n    a = b = resolve("gh")\n',
            "from revali.procs import resolve as find\n",
            "find = resolve\n",
            'run_shell("git push origin --delete %s" % branch)\n',
            'def f(tool):\n    run(resolve(tool) + ["pr", "close", n])\n',
            # `gh api` and `git push` with words that come after the command is put together
            'def f():\n    cmd = resolve("gh") + ["api", path]\n    cmd += ["-X", "DELETE"]\n',
            'def f():\n    cmd = resolve("git") + ["push", "origin"]\n    cmd += ["--delete", b]\n',
            'def f():\n    cmd = resolve("gh") + ["api", path]\n    run(cmd + ["-X", "DELETE"])\n',
            'run(["gh", "api", path] + ["-X", "DELETE"])\n',
            'def f():\n    cmd = ["gh", "api", path]\n    cmd += ["-X", "DELETE"]\n    run(cmd)\n',
            'def f(a):\n    cmd = resolve("gh") + a\n    cmd += ["-X", "PUT"]\nf(["api", path])\n',
            'def f(a):\n    b = a\n    b += ["-XPUT"]\n    run(resolve("gh") + a)\nf(["api", p])\n',
            'def f():\n    a = ["api", p]\n    more(a)\n    run(resolve("gh") + a)\n',
            'def f():\n    a = ["pr", "view"]\n    a[1] = "close"\n    run(resolve("gh") + a)\n',
            'def f():\n    a = ["pr", "view"]\n    a.insert(0, "-R")\n    run(resolve("gh") + a)\n',
            'run(resolve("gh") + ["api", "-iXDELETE", path])\n',
            'run(resolve("git") + ["push", "origin", option, branch])\n',
            'def f(exe, args):\n    run(exe + args)\nf(resolve("gh"), ["pr", "close"])\n',
            # a function that runs what it is given, handed on under another name
            'def f(args):\n    run(resolve("gh") + args)\ng = f\ng(["pr", "close"])\n',
        ):
            with self.subTest(source):
                self.assertIn("cannot be read", "\n".join(self.check(source)))

    def test_looking_for_a_tool_is_not_a_command(self):
        for source in (
            'def f():\n    resolve("gh")\n',
            'def f():\n    git = None\n    git = resolve("git")\n    return git is not None\n',
        ):
            self.assertEqual(self.check(source), [])


class Reminders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.names = called_reminders(read("revali/preflight.py"))
        cls.page, cls.skill = read(WORKFLOW), read(SKILL)

    def test_every_reminder_is_listed(self):
        self.assertEqual(sorted(self.names), sorted(REMINDERS))
        problems = unlisted(self.names, self.page, self.skill)
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_reminders_left_out_before_are_found(self):
        for name in ("remind_badges", "remind_doc_length", "remind_test_edits"):
            (row,), (item,) = REMINDERS[name]
            for page, skill, rel in (
                (self.page.replace("\n| " + row, "\n| x"), self.skill, WORKFLOW),
                (self.page, self.skill.replace("\n- " + item, "\n- x"), SKILL),
            ):
                with self.subTest(name, file=rel):
                    problems = unlisted(self.names, page, skill)
                    self.assertEqual(len(problems), 1, problems)
                    self.assertTrue(problems[0].startswith("%s: %s " % (name, rel)), problems)

    def test_a_new_reminder_names_both_files(self):
        names = called_reminders("def preflight(ctx):\n    remind_new(ctx)\n    check(ctx)\n")
        self.assertEqual(names, ["remind_new"])
        problem = unlisted(names, self.page, self.skill)[0]
        for word in ("remind_new", WORKFLOW, SKILL):
            self.assertIn(word, problem)


if __name__ == "__main__":
    unittest.main()
