"""Two things reviews kept finding missing from the documents: a git or GitHub command that
docs/side-effects.md does not list (#203, #213), and a preflight reminder that the workflow page
or the skill does not list (#193, #196, #214). Both are read from the code. A command put
together from values the code does not show is reported too, as one that cannot be read."""

import ast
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
# Commands that change neither the repository nor anything on GitHub.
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


class Code:
    """The git and gh commands in Python sources ({file name: text}).

    A command is what is added to `resolve("git")`, or a list that starts with "git". When a
    function adds one of its own parameters, its callers are read in its place."""

    def __init__(self, sources):
        self.found = []  # (command, "file:line")
        self.unread = []  # "file:line"
        self.wrappers = {}  # function name: (place and name of the parameter, tool, words before)
        self.nodes = []  # (file name, node, the functions around it, the innermost last)
        for name, text in sources.items():
            self._collect(name, ast.parse(text), ())
        for name, node, around in self.nodes:
            if hasattr(node, "_whole") and self._tool(node.left, around):
                self._command(name, node, around, self._tool(node.left, around), [])
            elif isinstance(node, ast.List) and self._words(node)[:1] in (["git"], ["gh"]):
                words = self._words(node)
                self._add(words[0], words[1:], name, node)
        done = set()
        while set(self.wrappers) - done:
            wrapper = min(set(self.wrappers) - done)
            done.add(wrapper)
            self._calls(wrapper)

    def _collect(self, name, node, around):
        self.nodes.append((name, node, around))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            # `a + b + c` is `(a + b) + c`: `a + b` has to know what follows it
            if not hasattr(node, "_whole"):
                node._whole = self._parts(node)
            if isinstance(node.left, ast.BinOp):
                node.left._whole = node._whole
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            around = around + (node,)
        for child in ast.iter_child_nodes(node):
            self._collect(name, child, around)

    @staticmethod
    def _parts(node):
        parts = []
        while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            parts.insert(0, node.right)
            node = node.left
        return [node] + parts

    @staticmethod
    def _words(node):
        """The words of a list; `<name>` or `<>` for what is not written out."""
        out = []
        for item in node.elts:
            if isinstance(item, ast.Constant) and isinstance(item.value, str):
                out.append(item.value)
            else:
                out.append("<%s>" % (item.id if isinstance(item, ast.Name) else ""))
        return out

    @staticmethod
    def _values(name, around):
        """What the innermost function that assigns `name` gives it, and what it adds later."""
        for function in reversed(around):
            given, added = [], []
            for node in ast.walk(function):
                if isinstance(node, ast.Assign):
                    if any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
                        given.append(node.value)
                elif isinstance(node, ast.AugAssign):
                    if isinstance(node.target, ast.Name) and node.target.id == name:
                        added.append(node.value)
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    of = node.func.value
                    if node.func.attr in ("append", "extend") and isinstance(of, ast.Name):
                        if of.id == name:
                            added.append(
                                ast.List(elts=node.args, ctx=ast.Load())
                                if node.func.attr == "append"
                                else node.args[0]
                            )
            if given:
                return given, added
        return [], []

    def _tool(self, node, around):
        """ "git" or "gh" when `node` is `resolve("<tool>")` or a name for it, else ""."""
        if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            func = node.func
            called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            return node.args[0].value if called == "resolve" and node.args[0].value in TOOLS else ""
        if isinstance(node, ast.Name):
            for value in self._values(node.id, around)[0]:
                if isinstance(value, ast.Call) and self._tool(value, around):
                    return self._tool(value, around)
            if node.id in TOOLS and self._parameter(node.id, around):
                return node.id
        return ""

    @staticmethod
    def _parameter(name, around):
        """(function, place of the parameter) when `name` is one of the function around it."""
        for function in reversed(around):
            names = [a.arg for a in function.args.posonlyargs + function.args.args]
            if name in names:
                return function.name, names.index(name)
        return None

    def _command(self, name, node, around, tool, before, parts=None):
        """Note the command that `parts` (or what `node` adds to the tool) make after the words
        `before`; a parameter among them makes the function one whose callers are read."""
        readings = [list(before)]
        for part in node._whole[1:] if parts is None else parts:
            try:
                more = self._read(part, around)
            except Unread:
                if any(self._enough(tool, words) for words in readings):
                    break
                inner = part
                while isinstance(inner, ast.Call) and inner.args:  # list(args)
                    inner = inner.args[0]
                at = self._parameter(inner.id, around) if isinstance(inner, ast.Name) else None
                if at is None:
                    self.unread.append("%s:%d" % (name, node.lineno))
                else:
                    self.wrappers[at[0]] = (at[1], inner.id, tool, readings[0])
                return
            readings = [words + extra for words in readings for extra in more]
        for words in readings:
            self._add(tool, words, name, node)

    def _read(self, node, around):
        """The word lists `node` can stand for. Raises Unread."""
        if isinstance(node, ast.List):
            return [self._words(node)]
        if isinstance(node, ast.IfExp):
            return self._read(node.body, around) + self._read(node.orelse, around)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left = self._read(node.left, around)
            try:
                right = self._read(node.right, around)
            except Unread:  # the files, say: the words that name the command come first
                return left
            return [a + b for a in left for b in right]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.args:
            if node.func.id in ("list", "tuple"):
                return self._read(node.args[0], around)
        if isinstance(node, ast.Name):
            given, added = self._values(node.id, around)
            if given:
                later = []
                for value in added:
                    try:
                        later += self._read(value, around)[0]
                    except Unread:
                        continue
                return [words + later for value in given for words in self._read(value, around)]
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Call):
            func = node.value.func  # `plan.release_create_args(...)[1:]`: that list names its tool
            for _, made, _ in self.nodes:
                if isinstance(made, ast.FunctionDef) and made.name == getattr(func, "attr", ""):
                    lists = [r.value for r in ast.walk(made) if isinstance(r, ast.Return)]
                    return [self._words(x)[1:] for x in lists if isinstance(x, ast.List)]
        raise Unread

    @staticmethod
    def _enough(tool, words):
        return len(words) >= (2 if tool == "gh" or words[:1] and words[0] in TWO_WORDS else 1)

    def _calls(self, wrapper):
        place, parameter, tool, before = self.wrappers[wrapper]
        for name, node, around in self.nodes:
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if wrapper != (func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")):
                continue
            named = [k.value for k in node.keywords if k.arg == parameter]
            given = named or node.args[place : place + 1]
            self._command(name, node, around, tool, before, given)

    @staticmethod
    def _request(words):
        """["-X", method, path] for a `gh api` call that is not a plain GET, else []."""
        method, path, words = "", "", list(words)
        while words:
            word = words.pop(0)
            if word in API_METHOD:
                method = words.pop(0) if words else "<>"
            elif word in API_FIELDS:
                method, words = method or "POST", words[1:]
            elif not word.startswith("-"):
                path = path or word
        return ["-X", method, path or "<>"] if method not in ("", "GET") else []

    def _add(self, tool, words, name, node):
        while tool == "git" and words[:1] in (["-c"], ["-C"]):
            words = words[2:]
        where = "%s:%d" % (name, node.lineno)
        if not self._enough(tool, words) or words[0].startswith("<"):
            self.unread.append(where)
            return
        command = words[: 2 if tool == "gh" or words[0] in TWO_WORDS else 1]
        if words[0] == "api":
            command = ["api"] + self._request(words[1:])
        elif words[0] == "push" and "--delete" in words:
            command = ["push", "--delete"]
        self.found.append((" ".join([tool] + command), where))


def undocumented(sources, page, parts):
    """What is wrong, one line each: a command of `sources` that neither READS nor the documents
    name. `page` is docs/side-effects.md, `parts` the text of the pages under it."""
    table = "\n".join(line for line in page.splitlines() if line.startswith("|"))
    code = Code(sources)
    out = [
        "%s: the git or gh command here cannot be read; write its first words as a list of strings"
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
            'def f():\n    gh = resolve("gh")\n    run(gh + ["pr", "close", n])\n',
            'run(resolve("gh") + (["pr", "close"] if x else ["pr", "view"]))\n',
        ):
            with self.subTest(source):
                problems = self.check(source)
                self.assertEqual(len(problems), 1, problems)
                self.assertIn("`gh pr close`", problems[0])

    def test_a_request_that_writes_is_not_a_read(self):
        self.assertEqual(self.check('run(resolve("gh") + ["api", path])\n'), [])
        for more, method in (('"-X", "DELETE", ', "DELETE"), ('"-f", "a=b", ', "POST")):
            problem = self.check('run(resolve("gh") + ["api", %spath])\n' % more)[0]
            self.assertIn("`gh api -X %s <path>`" % method, problem)

    def test_a_command_that_cannot_be_read_is_reported(self):
        for source in (
            'run(resolve("gh") + words())\n',
            'run(resolve("git") + [verb, "x"])\n',
            'def f(args):\n    run(resolve("git") + args)\nf(make())\n',
        ):
            with self.subTest(source):
                self.assertIn("cannot be read", self.check(source)[0])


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
