"""feature/preflight-related-docs (M3.61.2): when preflight passes it lists the related
documents the change leaves as they are (AC-1 to AC-4), without changing the Reviewer
prompt (AC-5); the author is told to read it before the review (AC-6).

The fixture is the one of test_review_relateddocs: the documents live on the base branch,
feature/mul changes code only unless a test says otherwise.
"""

import os
import re
import unittest
from unittest import mock

from revali import EXIT_ACTION, EXIT_OK, docgraph
from revali.preflight import RELATED_REMINDER_MAX, Stop, preflight
from revali.review import build_prompt
from revali.state import State
from tests.helpers import ROOT, run_cli
from tests.test_review_relateddocs import README, USAGE, DocsCase

HEADER = "related documents this change leaves as they are"
ENTRY = re.compile(r"^preflight:   - `([^`]+)`")


class _ListLog:
    def __init__(self):
        self.lines = []

    def stage(self, stage, msg):
        self.lines.append("%s: %s" % (stage, msg))

    def detail(self, msg):
        pass


def read(path):
    with open(path, "r", encoding="utf-8", newline="") as fh:
        return fh.read()


def prompt_pages(prompt, changed):
    """The pages of the prompt's related list, in order: the marked ones (`changed`) or the
    others."""
    found = []
    for line in prompt.splitlines():
        m = re.match(r"^- `([^`]+)`(?:[^:]*):\s+(links to|mentions)", line)
        if m and ("(changed in this diff)" in line) == changed:
            found.append(m.group(1))
    return found


class ReminderCase(DocsCase):
    def passes(self):
        self.commit_all("the change")
        log = _ListLog()
        ctx = preflight(self.repo, log=log)
        return ctx, log.lines

    def listed(self, lines):
        return [m.group(1) for m in map(ENTRY.match, lines) if m]

    def reminder(self, lines):
        return [line for line in lines if "related documents" in line or ENTRY.match(line)]


class Listed(ReminderCase):
    """AC-1"""

    def test_the_unchanged_related_documents_with_their_reasons(self):
        self.change_code()
        self.write("docs/usage.md", USAGE + "More to come.\n")
        ctx, lines = self.passes()
        self.assertIn("preflight: " + HEADER + "; update any it has made stale:", lines)
        listed = self.listed(lines)
        # README.md links to docs/usage.md, which the change now touches
        self.assertEqual(listed, ["README.md", "docs/guide.md", "docs/keys.md", "docs/names.md"])
        readme = [line for line in lines if "`README.md`" in line]
        self.assertIn("links to `docs/usage.md` (line 3)", readme[0])
        guide = [line for line in lines if "`docs/guide.md`" in line]
        self.assertRegex(guide[0], r"mentions `retry_limit` \(line 3\)")
        keys = [line for line in lines if "`docs/keys.md`" in line]
        self.assertIn("`src/calc.py` (line 5)", keys[0])
        # the reminder comes before the closing ok line
        ok = [i for i, line in enumerate(lines) if line.startswith("preflight: ok: ")]
        self.assertGreater(
            ok[0], lines.index("preflight: " + HEADER + "; update any it has made stale:")
        )

    def test_the_same_documents_as_the_prompt_without_its_marked_ones(self):
        self.change_code()
        self.write("docs/usage.md", USAGE + "More to come.\n")
        ctx, lines = self.passes()
        prompt = build_prompt(ctx, State(), self.rdir(), 1)
        self.assertEqual(prompt_pages(prompt, changed=True), ["docs/usage.md"])
        self.assertEqual(self.listed(lines), prompt_pages(prompt, changed=False))

    def test_a_link_to_a_changed_file_is_a_reason(self):
        self.change_code()
        _, lines = self.passes()
        usage = [line for line in lines if "`docs/usage.md`" in line]
        self.assertEqual(len(usage), 1, lines)
        self.assertIn("links to `src/calc.py` (line 3)", usage[0])

    def test_files_the_review_leaves_out_do_not_count(self):
        self.change_code()
        toml = self.read("revali.toml")
        self.assertIn('exclude = ["*.lock"]', toml)
        self.write(
            "revali.toml", toml.replace('exclude = ["*.lock"]', 'exclude = ["*.lock", "src/**"]')
        )
        _, lines = self.passes()
        self.assertEqual(self.listed(lines), [])
        self.assertEqual(self.reminder(lines), [])

    def test_changed_lines_under_test_dir_are_not_names(self):
        self.write("src/calc.py", self.read("src/calc.py") + "\n\nburst_size = 10\n")
        # `retry_limit` (docs/guide.md) is only on a line under tests/
        self.write("tests/test_extra_names.py", "retry_limit = 3\n")
        _, lines = self.passes()
        self.assertIn("docs/keys.md", self.listed(lines))
        self.assertNotIn("docs/guide.md", self.listed(lines))

    def test_revali_preflight_and_a_dry_run_print_it_and_the_log_keeps_it(self):
        self.change_code()
        self.commit_all("the change")
        for argv in (["preflight"], ["run", "--dry-run"]):
            code, out = run_cli(argv)
            self.assertEqual(code, EXIT_OK, out)
            self.assertIn(HEADER, out)
            self.assertRegex(out, r"- `docs/guide\.md`: mentions `retry_limit` \(line 3\)")
        self.assertIn(HEADER, read(os.path.join(self.rdir(), "logs", "revali.log")))


class Limit(ReminderCase):
    """AC-2"""

    def add_documents(self, count):
        names = ["docs/many%02d.md" % n for n in range(1, count + 1)]
        links = "".join("[m%d](%s)\n" % (n, path) for n, path in enumerate(names))
        self.write("README.md", README + links)
        for path in names:
            self.write(path, "# many\n\nSet `burst_size`.\n")
        self.commit_all("more documents on the base")
        return names

    def test_at_most_ten_in_the_prompt_order_and_how_many_more(self):
        self.assertEqual(RELATED_REMINDER_MAX, 10)
        from tests.helpers import git

        git(["checkout", "-q", "main"], self.repo)
        self.add_documents(12)
        git(["push", "-q", "origin", "main"], self.repo)
        git(["checkout", "-q", "-B", "feature/mul", "main"], self.repo)
        self.change_code()
        ctx, lines = self.passes()
        prompt_order = prompt_pages(build_prompt(ctx, State(), self.rdir(), 1), changed=False)
        self.assertGreater(len(prompt_order), 10)
        self.assertEqual(self.listed(lines), prompt_order[:10])
        more = [line for line in lines if re.match(r"preflight:   and \d+ more\b", line)]
        self.assertEqual(
            more,
            [
                "preflight:   and %d more; the review prompt lists them all"
                % (len(prompt_order) - 10)
            ],
        )

    def test_exactly_ten_has_no_more_line(self):
        from tests.helpers import git

        git(["checkout", "-q", "main"], self.repo)
        self.write(
            "README.md",
            "# sample\n\n" + "".join("[m%d](docs/many%02d.md)\n" % (n, n) for n in range(1, 11)),
        )
        for n in range(1, 11):
            self.write("docs/many%02d.md" % n, "# many\n\nSet `burst_size`.\n")
        self.commit_all("ten documents")
        git(["push", "-q", "origin", "main"], self.repo)
        git(["checkout", "-q", "-B", "feature/mul", "main"], self.repo)
        self.change_code()
        _, lines = self.passes()
        self.assertEqual(len(self.listed(lines)), 10)
        self.assertFalse([line for line in lines if re.match(r"preflight:   and \d+ more\b", line)])


class Nothing(ReminderCase):
    """AC-3"""

    def test_nothing_when_every_related_document_is_changed(self):
        self.write("src/calc.py", self.read("src/calc.py") + "\n\nburst_size = 10\n")
        self.write("docs/keys.md", self.read("docs/keys.md") + "More.\n")
        self.write("docs/usage.md", USAGE + "More.\n")
        self.write("README.md", README + "More.\n")  # it links to the two above
        ctx, lines = self.passes()
        prompt = build_prompt(ctx, State(), self.rdir(), 1)
        self.assertTrue(prompt_pages(prompt, changed=True))  # related, but changed
        self.assertEqual(self.reminder(lines), [])

    def test_nothing_when_no_document_is_related(self):
        self.write("src/other_mod.py", "x = 1\n")
        _, lines = self.passes()
        self.assertEqual(self.reminder(lines), [])

    def test_empty_roots_build_no_graph(self):
        self.change_code()
        self.set_review("doc_roots = []\n")
        with mock.patch.object(docgraph, "build", side_effect=AssertionError("built")) as build:
            _, lines = self.passes()
        build.assert_not_called()
        self.assertEqual(self.reminder(lines), [])


class NeverStops(ReminderCase):
    """AC-4"""

    def test_an_os_error_is_one_line_without_the_home_directory(self):
        self.change_code()
        err = OSError(13, "Permission denied", os.path.join(self.repo, "docs", "guide.md"))
        with mock.patch.object(docgraph, "build", side_effect=err):
            ctx, lines = self.passes()
        said = self.reminder(lines)
        self.assertEqual(
            said,
            [
                "preflight: related documents: unavailable this time: "
                "Permission denied: docs/guide.md"
            ],
        )
        self.assertTrue(lines[-1].startswith("preflight: ok: "), lines[-1])
        self.assertNotIn(os.path.expanduser("~"), said[0])
        self.assertNotIn(self.repo, said[0])

    def test_a_git_failure_or_timeout_is_one_line_and_preflight_passes(self):
        """PR #163 r1 F3: the list runs git again (the review's diff and paths); a GitError
        or a ProcError (a timeout) there is said, not raised."""
        from revali import gitops
        from revali.procs import ProcTimeout

        self.change_code()
        self.commit_all("the change")
        for exc in (
            gitops.GitError("git diff failed\nsecond line"),
            ProcTimeout("git diff timed out after 60s"),
        ):
            log = _ListLog()
            with mock.patch.object(gitops, "diff_paths", side_effect=exc):
                preflight(self.repo, log=log)
            said = self.reminder(log.lines)
            first = str(exc).splitlines()[0]
            self.assertEqual(
                said, ["preflight: related documents: unavailable this time: %s" % first]
            )
            self.assertTrue(log.lines[-1].startswith("preflight: ok: "), log.lines[-1])

    def test_roots_that_do_not_exist_are_named_in_one_line(self):
        self.change_code()
        self.set_review('doc_roots = ["NOPE.md", "docs/ALSO-NOPE.md"]\n')
        _, lines = self.passes()
        self.assertEqual(
            self.reminder(lines),
            [
                "preflight: related documents: none of the documentation roots exists "
                "(NOPE.md, docs/ALSO-NOPE.md)"
            ],
        )
        self.assertTrue(lines[-1].startswith("preflight: ok: "), lines[-1])

    def test_a_preflight_that_stops_prints_no_list(self):
        self.change_code()
        toml = self.read("revali.toml")
        self.assertIn("max_diff_lines = 800\n", toml)
        self.write(
            "revali.toml",
            toml.replace(
                "max_diff_lines = 800\n",
                "max_diff_lines = 800\nselfcheck = true\nselfcheck_min_lines = 0\n",
            ),
        )
        self.commit_all("the change")
        log = _ListLog()
        with self.assertRaises(Stop) as cm:
            preflight(self.repo, log=log)
        self.assertEqual(cm.exception.exit_code, EXIT_ACTION)
        self.assertEqual(self.reminder(log.lines), [])

    def test_a_stop_from_the_baseline_prints_no_list(self):
        self.change_code()
        self.commit_all("the change")
        log = _ListLog()

        def red(ctx):
            raise Stop(1, "baseline red")

        with self.assertRaises(Stop):
            preflight(self.repo, log=log, baseline=red)
        self.assertEqual(self.reminder(log.lines), [])


class Docs(unittest.TestCase):
    """AC-6"""

    def test_the_skill_asks_for_revali_preflight_before_the_review(self):
        skill = read(os.path.join(ROOT, "skill", "SKILL.md"))
        phase2 = skill[skill.index("## Phase 2") : skill.index("## Phase 3")]
        self.assertIn('revali.py" preflight', phase2)
        self.assertRegex(phase2, r"(?s)starts no review.*commits and pushes nothing")

    def test_the_snippet_names_revali_preflight(self):
        # M3.69.2: the block allows it, the skill says when to run it (the test above)
        snippet = read(os.path.join(ROOT, "templates", "AGENTS-snippet.md"))
        self.assertIn("Never run revali on your own (`preflight` aside:", snippet)

    def test_the_repository_entry_file_and_the_workflow_page_name_it(self):
        """PR #163 r1 F1, F2"""
        agents = read(os.path.join(ROOT, "AGENTS.md"))
        self.assertIn("Never run revali on your own (`preflight` aside:", agents)
        workflow = read(os.path.join(ROOT, "docs", "workflow", "change.md"))
        self.assertRegex(workflow, r"commits, runs `revali preflight`")

    def test_configuration_states_the_list_and_its_limit(self):
        conf = read(os.path.join(ROOT, "docs", "configuration", "review.md"))
        para = conf[conf.index("`[review] doc_roots`") :]
        para = para[: para.index("\n\n")]
        self.assertRegex(para, r"(?s)preflight.*at most 10")

    def test_readme_stays_within_200_lines(self):
        self.assertLessEqual(len(read(os.path.join(ROOT, "README.md")).splitlines()), 200)


if __name__ == "__main__":
    unittest.main()
