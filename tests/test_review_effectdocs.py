"""Acceptance tests: a git or gh command that the side-effects documents do not name is found."""

import glob
import os
import re
import unittest
from unittest import mock

from tests import test_docs_complete as docs
from tests.helpers import ROOT

PROBLEM = re.compile(r"^(\S+):(\d+): `([^`]+)`")
GH_WRITES = {
    ("revali/cijobs.py", "gh run rerun"),
    ("revali/gitops.py", "gh issue comment"),
    ("revali/gitops.py", "gh issue create"),
    ("revali/merge.py", "gh pr merge"),
    ("revali/pr.py", "gh label create"),
    ("revali/pr.py", "gh pr comment"),
    ("revali/pr.py", "gh pr create"),
    ("revali/pr.py", "gh pr edit"),
    ("revali/pr.py", "gh pr ready"),
    ("revali/release.py", "gh release create"),
}
GIT_WRITES = {
    ("revali/gitops.py", "git fetch"),
    ("revali/gitops.py", "git push"),
    ("revali/merge.py", "git branch -D"),
    ("revali/merge.py", "git pull"),
    ("revali/merge.py", "git push --delete"),
    ("revali/pr.py", "git add"),
    ("revali/pr.py", "git commit"),
    ("revali/release.py", "git tag -a"),
    ("revali/review.py", "git checkout"),
    ("revali/review.py", "git reset"),
    ("revali/review.py", "git rm"),
    ("revali/runners.py", "git worktree add"),
    ("revali/runners.py", "git worktree prune"),
    ("revali/runners.py", "git worktree remove"),
}


def named(problems):
    """(file, command) of each problem that names a command."""
    found = (PROBLEM.match(problem) for problem in problems)
    return {(m.group(1), m.group(3)) for m in found if m}


class RealCode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = {}
        for path in glob.glob(os.path.join(ROOT, "revali", "**", "*.py"), recursive=True):
            rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
            cls.sources[rel] = docs.read(rel)
        cls.page = docs.read("docs/side-effects.md")
        folder = os.path.join(ROOT, "docs", "side-effects")
        cls.parts = "\n".join(docs.read("docs/side-effects/" + n) for n in os.listdir(folder))

    def test_every_write_is_seen_when_nothing_is_documented(self):
        found = named(docs.undocumented(self.sources, "", ""))
        self.assertEqual((GH_WRITES | GIT_WRITES) - found, set())

    def test_the_pages_below_count_for_git_only(self):
        found = named(docs.undocumented(self.sources, "", self.parts))
        self.assertEqual(GH_WRITES - found, set())
        for command in ("git rm", "git pull", "git worktree prune", "git push --delete"):
            with self.subTest(command):
                self.assertNotIn(command, {name for _, name in found})

    def test_the_two_omissions_of_the_past(self):
        # the rest of each row stays, so a plain `git push` is still documented
        old, new = "`git push origin --delete <branch>`", "`git push origin <branch>`"
        page = self.page.replace("`gh run rerun <id> --failed`", "a command").replace(old, new)
        parts = self.parts.replace(old, new)
        self.assertEqual(
            named(docs.undocumented(self.sources, page, parts)),
            {("revali/cijobs.py", "gh run rerun"), ("revali/merge.py", "git push --delete")},
        )


class NewCode(unittest.TestCase):
    def check(self, source, page=""):
        return docs.undocumented({"revali/new.py": source}, page, "")

    def test_an_unknown_reading_command_fails_until_it_is_listed(self):
        for tool, words in (("git", '["shortlog", "-s"]'), ("gh", '["pr", "diff", number]')):
            source = 'run(resolve("%s") + %s)\n' % (tool, words)
            with self.subTest(source):
                problems = self.check(source)
                self.assertEqual(len(problems), 1, problems)
                command = PROBLEM.match(problems[0]).group(3)
                with mock.patch.object(docs, "READS", docs.READS | {command}):
                    self.assertEqual(self.check(source), [])

    def test_a_listed_read_passes(self):
        self.assertEqual(self.check('run(resolve("git") + ["rev-parse", "HEAD"])\n'), [])
        self.assertEqual(self.check('run(resolve("gh") + ["pr", "view", number])\n'), [])

    def test_the_failure_names_the_line_of_the_caller_and_the_way_out(self):
        source = (
            "def _gh(args):\n"
            '    return run(resolve("gh") + args)\n'
            "\n"
            "def close(number):\n"
            '    return _gh(["pr", "close", str(number)])\n'
        )
        problems = self.check(source)
        self.assertEqual(len(problems), 1, problems)
        self.assertEqual(PROBLEM.match(problems[0]).groups(), ("revali/new.py", "5", "gh pr close"))
        self.assertIn("docs/side-effects.md", problems[0])
        self.assertRegex(problems[0], r"add a row")
        self.assertRegex(problems[0], r"only\s+reads")

    def test_a_command_built_another_way_does_not_pass_unseen(self):
        for source in (
            'def f(n):\n    cmd = resolve("gh")\n    cmd += ["pr", "close", n]\n    run(cmd)\n',
            'def f(n):\n    cmd = resolve("gh")\n    cmd.extend(["pr", "close", n])\n',
            'def f(n):\n    run([*resolve("gh"), "pr", "close", n])\n',
            'def f(b):\n    cmd = resolve("git")\n    cmd += ["branch", "-D", b]\n    run(cmd)\n',
        ):
            with self.subTest(source):
                problems = self.check(source)
                self.assertNotEqual(problems, [])
                self.assertRegex(problems[0], r"^revali/new\.py:\d+: ")

    def test_words_added_after_the_command_has_a_name_do_not_pass_unseen(self):
        # the plain `git push` and `gh api` are documented or listed, so only what follows tells
        page = "| `git push origin <branch>` |\n"
        for source in (
            'def f(p):\n    cmd = resolve("gh") + ["api", p]\n'
            '    cmd += ["-X", "DELETE"]\n    run(cmd)\n',
            'def f(b):\n    cmd = resolve("git") + ["push", "origin"]\n'
            '    cmd += ["--delete", b]\n    run(cmd)\n',
            'def f(p):\n    run(["gh", "api", p] + ["-X", "DELETE"])\n',
            'def f(n):\n    gh = resolve("gh")\n    exe = gh\n    run(exe + ["pr", "close", n])\n',
        ):
            with self.subTest(source):
                problems = self.check(source, page)
                self.assertNotEqual(problems, [])
                self.assertRegex(problems[0], r"^revali/new\.py:\d+: ")

    def test_a_list_that_grows_before_it_is_run_is_read(self):
        source = (
            "def push(branch, more):\n"
            '    args = ["push", "-u"]\n'
            "    if more:\n"
            '        args.append("%s")\n'
            '    return run_retry(resolve("git") + args + ["origin", branch])\n'
        )
        page = "| `git push origin <branch>` |\n"
        self.assertEqual(self.check(source % "--force-with-lease", page), [])
        problems = self.check(source % "--delete", page)
        self.assertEqual([name for _, name in named(problems)], ["git push --delete"])

    def test_an_api_call_that_writes_is_not_the_listed_read(self):
        for words in (
            '"--method=DELETE", path',
            '"-XDELETE", path',
            'path, "--method", "DELETE"',
            'path, "--field=a=b"',
            'path, "-fa=b"',
        ):
            with self.subTest(words):
                problems = self.check('run(resolve("gh") + ["api", %s])\n' % words)
                self.assertEqual(len(problems), 1, problems)
        self.assertEqual(self.check('run(resolve("gh") + ["api", path, "--jq", ".id"])\n'), [])

    def test_the_method_a_caller_passes_to_gh_api_counts(self):
        helper = 'def ask(path, extra):\n    return run(resolve("gh") + ["api", path] + extra)\n'
        self.assertEqual(self.check(helper + 'ask("user", ["--jq", ".login"])\n'), [])
        problems = self.check(helper + 'ask("repos/x", ["-X", "DELETE"])\n')
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("revali/new.py:3: "), problems)
        self.assertIn("DELETE", problems[0])


class NoProcess(unittest.TestCase):
    def test_the_new_tests_start_no_process(self):
        suite = unittest.defaultTestLoader.loadTestsFromModule(docs)
        result = unittest.TestResult()
        with mock.patch("subprocess.Popen", side_effect=AssertionError("a process")) as popen:
            suite.run(result)
        self.assertGreater(result.testsRun, 0)
        self.assertEqual(result.errors + result.failures, [])
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
