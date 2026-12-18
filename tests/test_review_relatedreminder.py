"""Acceptance tests for feature/preflight-related-docs, AC-1 to AC-5: a preflight that passes
lists the related documents the change leaves as they are (the entries of the Reviewer
prompt's list that carry no "changed in this diff" mark), at most ten of them, and nothing
about them stops it; the prompt's own section is the text it was before.

The documents live on the base branch (pushed), so a document is in the diff only when a
test changes it on feature/mul. A line of preflight lists a document when the document's
path leads it (after indentation and a list marker); the other lines the reminder may print
are found by the word "document" or by "<n> more", which no other line of preflight carries.
"""

import os
import re
from unittest import mock

from revali import EXIT_OK, docgraph
from revali.gitops import GitError
from revali.preflight import Stop, preflight
from revali.procs import ProcTimeout
from revali.review import build_prompt
from revali.state import State
from tests.fixtures.make_sample_repo import CALC_WITH_MUL
from tests.helpers import RepoCase, claude_entry, git, run_cli

README = "# sample\n\n[usage](docs/usage.md), [guide](docs/guide.md), [plain](docs/plain.md)\n"
USAGE = "# usage\n\nThe code is in [calc](../src/calc.py).\n"
GUIDE = "# guide\n\nSet `retry_limit` to choose how often a call is retried.\n"
PLAIN = "# plain\n\nNothing here names the code.\n"
MANY = "# many\n\nThe key `retry_limit` again.\n"
CODE = CALC_WITH_MUL + "\n\nretry_limit = 3\n"

# the Reviewer prompt's section as the base branch renders it for this fixture (AC-5)
HEADING = "## Documents related to this change\n\n"
INTRO = (
    "Documents reachable by relative links from %s that link to a file this diff "
    "changes, or name in a code span something it adds or removes outside `%s/` (what "
    "it adds or removes there is not counted as a name; a link to a file there, or its "
    "path, still counts). They are not in the diff unless marked; read each one and "
    "compare it with the new behaviour.\n\n"
) % ("README.md, CONVENTIONS.md, AGENTS.md, CLAUDE.md", "tests")
MAP = (
    "\nMap of the documentation (depth = links from the nearest root):\n\n"
    "- `README.md` (depth 0)\n"
    "- `CONVENTIONS.md` (depth 0)\n"
    "- `docs/usage.md` (depth 1)\n"
    "- `docs/guide.md` (depth 1)\n"
    "- `docs/plain.md` (depth 1)\n"
)
USAGE_ENTRY = "- `docs/usage.md`: links to `src/calc.py` (line 3)\n"
GUIDE_ENTRY = "- `docs/guide.md`: mentions `retry_limit` (line 3)\n"
NONE_ENTRY = "No document in the graph links to a changed file or names a changed name.\n"

ENTRY = re.compile(r"^\s*(?:[-*]\s+)?`?([^`\s:]+\.md)`?")
PROMPT_ENTRY = re.compile(r"^- `([^`]+)`( \(changed in this diff\))?: (.*)$")
REASON = re.compile(r"`([^`]+)` \(line (\d+)\)")
MORE = re.compile(r"\b\d+ more\b")
CLI_LINE = re.compile(r"(?m)^\[\d\d:\d\d:\d\d\] preflight: (.*)$")


class ListLog:
    """What preflight is given as its log: the stage lines, in order."""

    def __init__(self):
        self.lines = []

    def stage(self, stage, msg):
        self.lines.append((stage, msg))

    def detail(self, msg):
        pass

    def wsl_retry(self, msg):
        pass


def said(log):
    return [msg for stage, msg in log.lines if stage == "preflight"]


def entries(msgs):
    """(page, line) of the lines that list a document, in order."""
    found = []
    for msg in msgs:
        m = ENTRY.match(msg)
        if m:
            found.append((m.group(1), msg))
    return found


def pages(msgs):
    return [page for page, _ in entries(msgs)]


def about_documents(msgs):
    """Every line the reminder may print: an entry, a line on the documents, the count."""
    return [
        msg
        for msg in msgs
        if ENTRY.match(msg) or re.search(r"(?i)\bdocument", msg) or MORE.search(msg)
    ]


def ok_lines(msgs):
    return [msg for msg in msgs if msg.startswith("ok: ")]


def prompt_entries(prompt):
    """(page, marked as changed, reasons) of the prompt's related list, in order."""
    found = []
    for line in prompt.splitlines():
        m = PROMPT_ENTRY.match(line)
        if m and ("links to " in m.group(3) or "mentions " in m.group(3)):
            found.append((m.group(1), bool(m.group(2)), m.group(3)))
    return found


class ReminderCase(RepoCase):
    """main (pushed) carries the documents; feature/mul restarts from it."""

    many = 0  # further documents on the base that name `retry_limit`

    def setUp(self):
        super().setUp()
        git(["checkout", "-q", "main"], self.repo)
        names = ["docs/many%02d.md" % n for n in range(1, self.many + 1)]
        links = "".join("[m%d](%s)\n" % (n, path) for n, path in enumerate(names, 1))
        self.write("README.md", README + links)
        self.write("docs/usage.md", USAGE)
        self.write("docs/guide.md", GUIDE)
        self.write("docs/plain.md", PLAIN)
        for path in names:
            self.write(path, MANY)
        self.commit_all("documents on the base")
        git(["push", "-q", "origin", "main"], self.repo)
        git(["checkout", "-q", "-B", "feature/mul", "main"], self.repo)

    def set_review(self, lines):
        toml = self.read("revali.toml")
        self.assertIn("[review]\n", toml)
        self.write("revali.toml", toml.replace("[review]\n", "[review]\n" + lines, 1))

    def lines(self, **kw):
        """Run preflight on the committed branch: (its context, what it said)."""
        log = ListLog()
        ctx = preflight(self.repo, log=log, **kw)
        return ctx, said(log)

    def prompt(self, ctx):
        return build_prompt(ctx, State(), self.rdir(), 1)

    def assert_same_as_prompt(self, msgs, prompt):
        """The lines list the prompt's unmarked documents, in its order, with its reasons."""
        listed = entries(msgs)
        want = [(page, why) for page, marked, why in prompt_entries(prompt) if not marked]
        self.assertEqual([page for page, _ in listed], [page for page, _ in want], msgs)
        for (page, line), (_, why) in zip(listed, want, strict=True):
            reasons = REASON.findall(why)
            self.assertTrue(reasons, why)
            for name, number in reasons:
                self.assertRegex(line, r"%s\D*%s\b" % (re.escape(name), number), page)


class Listed(ReminderCase):
    """AC-1"""

    def test_the_documents_the_change_leaves_with_their_reasons(self):
        self.write("src/calc.py", CODE)
        self.write("docs/guide.md", GUIDE + "More to come.\n")
        self.commit_all("the change")
        ctx, msgs = self.lines()
        listed = entries(msgs)
        # docs/guide.md names `retry_limit`, but the change touches it: it is not listed, and
        # README.md is, for its link to it
        self.assertEqual([page for page, _ in listed], ["README.md", "docs/usage.md"], msgs)
        self.assertRegex(listed[0][1], r"docs/guide\.md\D*3\b")
        self.assertRegex(listed[1][1], r"src/calc\.py\D*3\b")
        # a header line, then one line per document
        first = msgs.index(listed[0][1])
        self.assertGreater(first, 0, msgs)
        self.assertIsNone(ENTRY.match(msgs[first - 1]), msgs[first - 1])
        self.assertRegex(msgs[first - 1], r"(?i)\bdocument")
        self.assertEqual(msgs[first + 1], listed[1][1])
        self.assertEqual(len(ok_lines(msgs)), 1, msgs)
        prompt = self.prompt(ctx)
        marked = [page for page, changed, _ in prompt_entries(prompt) if changed]
        self.assertEqual(marked, ["docs/guide.md"])
        self.assert_same_as_prompt(msgs, prompt)

    def test_a_name_the_change_adds_is_a_reason(self):
        self.write("src/calc.py", CODE)
        self.commit_all("the change")
        ctx, msgs = self.lines()
        listed = entries(msgs)
        self.assertEqual([page for page, _ in listed], ["docs/usage.md", "docs/guide.md"], msgs)
        self.assertRegex(listed[1][1], r"retry_limit\D*3\b")
        self.assert_same_as_prompt(msgs, self.prompt(ctx))

    def test_files_the_review_leaves_out_do_not_count(self):
        self.write("src/calc.py", CODE)
        toml = self.read("revali.toml")
        self.assertIn('exclude = ["*.lock"]', toml)
        self.write(
            "revali.toml", toml.replace('exclude = ["*.lock"]', 'exclude = ["*.lock", "src/**"]')
        )
        self.commit_all("the change")
        ctx, msgs = self.lines()
        self.assertEqual(pages(msgs), [], msgs)
        self.assertEqual(prompt_entries(self.prompt(ctx)), [])
        self.assertEqual(about_documents(msgs), [])

    def test_changed_lines_under_test_dir_are_not_names(self):
        self.write("src/calc.py", CALC_WITH_MUL)
        # `retry_limit` (docs/guide.md) is only on a line under tests/
        self.write("tests/test_extra_names.py", "retry_limit = 3\n")
        self.commit_all("the change")
        ctx, msgs = self.lines()
        self.assertEqual(pages(msgs), ["docs/usage.md"], msgs)
        self.assert_same_as_prompt(msgs, self.prompt(ctx))

    def test_revali_preflight_and_a_dry_run_print_the_list(self):
        self.write("src/calc.py", CODE)
        self.commit_all("the change")
        for argv in (["preflight"], ["run", "--dry-run"]):
            with self.subTest(argv=argv):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_OK, out)
                listed = entries(CLI_LINE.findall(out))
                self.assertEqual(
                    [page for page, _ in listed], ["docs/usage.md", "docs/guide.md"], out
                )
                self.assertRegex(listed[0][1], r"src/calc\.py\D*3\b")
                self.assertRegex(listed[1][1], r"retry_limit\D*3\b")

    def test_the_preflight_of_a_run_keeps_the_list_in_the_run_log(self):
        self.write("src/calc.py", CODE)
        self.commit_all("the change")
        self.claude(claude_entry())
        _, out = run_cli(["run", "--foreground"])
        log = self.read(".revali/feature__mul/logs/revali.log")
        listed = pages(CLI_LINE.findall(log))
        self.assertEqual(sorted(set(listed)), ["docs/guide.md", "docs/usage.md"], out)


class OverTheLimit(ReminderCase):
    """AC-2: fourteen related documents"""

    many = 12

    def test_ten_in_the_prompt_order_then_how_many_more(self):
        self.write("src/calc.py", CODE)
        self.commit_all("the change")
        ctx, msgs = self.lines()
        order = [page for page, marked, _ in prompt_entries(self.prompt(ctx)) if not marked]
        self.assertEqual(len(order), 14, order)
        self.assertEqual(order[:3], ["docs/usage.md", "docs/guide.md", "docs/many01.md"])
        listed = entries(msgs)
        self.assertEqual([page for page, _ in listed], order[:10], msgs)
        more = [msg for msg in msgs if MORE.search(msg)]
        self.assertEqual(len(more), 1, msgs)
        self.assertRegex(more[0], r"\b4 more\b")
        self.assertRegex(more[0], r"(?i)\bprompt\b")
        # it closes the list
        self.assertEqual(msgs.index(more[0]), msgs.index(listed[-1][1]) + 1, msgs)
        self.assertEqual(len(ok_lines(msgs)), 1, msgs)


class ExactlyTheLimit(ReminderCase):
    """AC-2: ten related documents"""

    many = 8

    def test_ten_documents_and_no_line_for_more(self):
        self.write("src/calc.py", CODE)
        self.commit_all("the change")
        ctx, msgs = self.lines()
        order = [page for page, marked, _ in prompt_entries(self.prompt(ctx)) if not marked]
        self.assertEqual(len(order), 10, order)
        self.assertEqual(pages(msgs), order, msgs)
        self.assertEqual([msg for msg in msgs if MORE.search(msg)], [])


class Nothing(ReminderCase):
    """AC-3"""

    def test_nothing_when_every_related_document_is_changed(self):
        self.write("src/calc.py", CODE)
        self.write("docs/usage.md", USAGE + "More.\n")
        self.write("docs/guide.md", GUIDE + "More.\n")
        self.write("README.md", README + "\nMore.\n")  # it links to the two above
        self.commit_all("the change")
        ctx, msgs = self.lines()
        found = prompt_entries(self.prompt(ctx))
        self.assertEqual(
            [(page, marked) for page, marked, _ in found],
            [("README.md", True), ("docs/usage.md", True), ("docs/guide.md", True)],
        )
        self.assertEqual(about_documents(msgs), [])
        self.assertEqual(len(ok_lines(msgs)), 1, msgs)

    def test_nothing_when_no_document_is_related(self):
        self.write("src/other_mod.py", "x_value = 1\n")
        self.commit_all("the change")
        ctx, msgs = self.lines()
        self.assertEqual(prompt_entries(self.prompt(ctx)), [])
        self.assertEqual(about_documents(msgs), [])
        self.assertEqual(len(ok_lines(msgs)), 1, msgs)

    def test_empty_roots_print_nothing_and_build_no_graph(self):
        self.write("src/calc.py", CODE)
        self.set_review("doc_roots = []\n")
        self.commit_all("the change")
        with mock.patch.object(docgraph, "build", side_effect=AssertionError("built")) as build:
            _, msgs = self.lines()
            code, out = run_cli(["preflight"])
        build.assert_not_called()
        self.assertEqual(about_documents(msgs), [])
        self.assertEqual(len(ok_lines(msgs)), 1, msgs)
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(about_documents(CLI_LINE.findall(out)), [])


class NeverStops(ReminderCase):
    """AC-4"""

    def unreadable(self, path):
        """Preflight, as a function and as the command, while the graph cannot be read."""
        self.write("src/calc.py", CODE)
        self.commit_all("the change")
        _, plain = self.lines()
        self.assertEqual(pages(plain), ["docs/usage.md", "docs/guide.md"], plain)
        err = PermissionError(13, "Permission denied", path)
        with mock.patch.object(docgraph, "build", side_effect=err):
            _, msgs = self.lines()
            code, out = run_cli(["preflight"])
        # it ends as it does without the reminder
        self.assertEqual(len(ok_lines(msgs)), 1, msgs)
        self.assertEqual(ok_lines(msgs), ok_lines(plain))
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(pages(msgs), [])
        about = about_documents(msgs)
        self.assertEqual(len(about), 1, msgs)
        self.assertRegex(about[0], r"(?i)unavailable")
        self.assertIn("Permission denied", about[0])
        self.assertNotIn(self.tmp, about[0])
        self.assertNotIn(self.home, about[0])
        self.assertEqual(len(about_documents(CLI_LINE.findall(out))), 1, out)
        self.assertNotIn(self.home, "\n".join(about_documents(CLI_LINE.findall(out))))
        return about[0]

    def test_an_unreadable_graph_is_one_line_and_preflight_passes(self):
        line = self.unreadable(os.path.join(self.repo, "docs", "guide.md"))
        self.assertIn("docs/guide.md", line)

    def test_the_line_carries_no_home_directory(self):
        line = self.unreadable(os.path.join(self.home, "notes", "b.md"))
        self.assertIn("b.md", line)
        self.assertNotIn("notes", line)

    def test_a_git_failure_or_a_timeout_while_the_list_is_made_does_not_stop_it(self):
        """Round 1, F3: the list needs git as well as the graph. The error is raised where
        the graph is built, the one step of the list the criteria name, so the test does not
        depend on which git call the list makes."""
        self.write("src/calc.py", CODE)
        self.commit_all("the change")
        _, plain = self.lines()
        self.assertEqual(pages(plain), ["docs/usage.md", "docs/guide.md"], plain)
        for err in (
            GitError("git diff failed: fatal: bad object\nits second line"),
            ProcTimeout("git diff timed out after 120s"),
        ):
            with self.subTest(error=type(err).__name__):
                with mock.patch.object(docgraph, "build", side_effect=err):
                    _, msgs = self.lines()
                    code, out = run_cli(["preflight"])
                # it ends as it does without the reminder
                self.assertEqual(ok_lines(msgs), ok_lines(plain))
                self.assertEqual(len(ok_lines(msgs)), 1, msgs)
                self.assertEqual(code, EXIT_OK, out)
                self.assertEqual(pages(msgs), [])
                about = about_documents(msgs)
                self.assertEqual(len(about), 1, msgs)
                self.assertRegex(about[0], r"(?i)unavailable")
                self.assertIn(str(err).splitlines()[0], about[0])
                self.assertNotIn("its second line", "\n".join(msgs))
                self.assertEqual(len(about_documents(CLI_LINE.findall(out))), 1, out)

    def test_roots_that_do_not_exist_are_named_in_one_line(self):
        self.write("src/calc.py", CODE)
        self.set_review('doc_roots = ["NOPE.md", "docs/ALSO-NOPE.md"]\n')
        self.commit_all("the change")
        _, msgs = self.lines()
        about = about_documents(msgs)
        self.assertEqual(len(about), 1, msgs)
        self.assertIn("NOPE.md", about[0])
        self.assertIn("docs/ALSO-NOPE.md", about[0])
        self.assertEqual(pages(msgs), [])
        self.assertEqual(len(ok_lines(msgs)), 1, msgs)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)

    def test_a_preflight_that_stops_on_the_diff_size_prints_no_list(self):
        self.write("src/calc.py", CODE)
        toml = self.read("revali.toml")
        self.assertIn("max_diff_lines = 800\n", toml)
        self.write("revali.toml", toml.replace("max_diff_lines = 800\n", "max_diff_lines = 3\n"))
        self.commit_all("the change")
        log = ListLog()
        with self.assertRaises(Stop):
            preflight(self.repo, log=log)
        self.assertEqual(about_documents(said(log)), [])
        self.assertEqual(ok_lines(said(log)), [])

    def test_a_stop_from_the_baseline_prints_no_list(self):
        self.write("src/calc.py", CODE)
        self.commit_all("the change")

        def red(ctx):
            raise Stop(1, "baseline red")

        log = ListLog()
        with self.assertRaises(Stop):
            preflight(self.repo, log=log, baseline=red)
        self.assertEqual(about_documents(said(log)), [])
        self.assertEqual(ok_lines(said(log)), [])


class PromptUnchanged(ReminderCase):
    """AC-5: the section of the Reviewer prompt, for the fixtures above"""

    def test_the_list_and_the_map(self):
        self.write("src/calc.py", CODE)
        self.commit_all("the change")
        ctx, _ = self.lines()
        self.assertIn(HEADING + INTRO + USAGE_ENTRY + GUIDE_ENTRY + MAP, self.prompt(ctx))

    def test_a_changed_document_is_marked(self):
        self.write("src/calc.py", CODE)
        self.write("docs/guide.md", GUIDE + "More to come.\n")
        self.commit_all("the change")
        ctx, _ = self.lines()
        listed = (
            "- `README.md`: links to `docs/guide.md` (line 3)\n"
            + USAGE_ENTRY
            + "- `docs/guide.md` (changed in this diff): mentions `retry_limit` (line 3)\n"
        )
        self.assertIn(HEADING + INTRO + listed + MAP, self.prompt(ctx))

    def test_no_related_document(self):
        self.write("src/other_mod.py", "x_value = 1\n")
        self.commit_all("the change")
        ctx, _ = self.lines()
        self.assertIn(HEADING + INTRO + NONE_ENTRY + MAP, self.prompt(ctx))

    def test_an_unreadable_graph(self):
        self.write("src/calc.py", CODE)
        self.commit_all("the change")
        err = PermissionError(13, "Permission denied", os.path.join(self.repo, "docs", "guide.md"))
        with mock.patch.object(docgraph, "build", side_effect=err):
            ctx, _ = self.lines()
            prompt = self.prompt(ctx)
        self.assertIn(
            HEADING
            + "This round the related documents are unavailable: "
            + "Permission denied: docs/guide.md\n",
            prompt,
        )
        self.assertNotIn("Map of the documentation", prompt)

    def test_roots_that_do_not_exist_and_no_roots(self):
        self.write("src/calc.py", CODE)
        self.set_review('doc_roots = ["NOPE.md", "docs/ALSO-NOPE.md"]\n')
        self.commit_all("the change")
        ctx, _ = self.lines()
        self.assertIn(
            HEADING
            + "There is no documentation graph: none of the documentation roots exists "
            + "(NOPE.md, docs/ALSO-NOPE.md).\n",
            self.prompt(ctx),
        )
        toml = self.read("revali.toml")
        self.write("revali.toml", toml.replace('["NOPE.md", "docs/ALSO-NOPE.md"]', "[]"))
        self.commit_all("no roots")
        ctx, _ = self.lines()
        self.assertNotIn(HEADING.strip(), self.prompt(ctx))
