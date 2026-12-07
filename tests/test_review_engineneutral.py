"""Acceptance tests for feature/engine-groundwork, AC-1, AC-5 and AC-6: what revali hands a
session and what it writes after one no longer assume the claude engine.

- AC-1: the prompts as revali renders them (the copies under `logs/`) name no engine's tools.
- AC-5: the reviewer's test commit ends with `Revali-Engine` and `Revali-Model` after the
  trailers it had, the co-author is the engine's, and review.md's header names the engine.
- AC-6: `tools/review_bench.py` takes the `--effort` levels from the review engine.

Black box through `revali run --foreground` and the bench tool's `main`, with the fake gh,
claude and runner and real git. Where a test needs an engine that differs from claude (no
co-author, no reported model, other effort levels), the claude engine's attribute is replaced
for the test; the bench tool is then loaded again, as a new process would load it.
"""

import ast
import contextlib
import glob
import importlib.util
import io
import os
import unittest
from unittest import mock

from revali import EXIT_ACTION, EXIT_OK, PROMPT_VERSION
from revali.engines import ENGINES
from revali.engines.claude import ClaudeEngine
from revali.state import State
from tests.helpers import ROOT, RepoCase, claude_entry, git, run_cli
from tests.test_bench_tool import BenchCase, answer, bench, finding

ORIGINAL_RUN = ClaudeEngine.run
BENCH_PATH = os.path.join(ROOT, "tools", "review_bench.py")
CLAUDE_LEVELS = ("low", "medium", "high", "xhigh", "max")


def load_bench():
    """tools/review_bench.py as a new process would import it."""
    spec = importlib.util.spec_from_file_location("review_bench", BENCH_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def squeezed(text):
    return " ".join(text.split())


class Case(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def ready(self):
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        return out

    def log_file(self, pattern):
        paths = sorted(glob.glob(os.path.join(self.rdir(), "logs", pattern)))
        self.assertTrue(paths, "no logs/%s" % pattern)
        with open(paths[0], encoding="utf-8") as fh:
            return fh.read()

    def reviewer_commit(self):
        commits = State.load(self.rdir()).test_commits
        self.assertEqual(len(commits), 1, commits)
        return commits[0]

    def message_lines(self):
        body = git(["show", "-s", "--format=%B", self.reviewer_commit()], self.repo)
        return [ln for ln in body.splitlines() if ln.strip()]

    def trailer(self, key):
        """The value git itself reads for the trailer `key` of the test commit."""
        fmt = "--format=%(trailers:key=" + key + ",valueonly)"
        return git(["show", "-s", fmt, self.reviewer_commit()], self.repo).strip()

    def header(self):
        """review-1.md's header: `key: value` lines up to the first heading."""
        with open(os.path.join(self.rdir(), "review-1.md"), encoding="utf-8") as fh:
            head = fh.read().split("\n# ", 1)[0]
        return dict(ln.split(": ", 1) for ln in head.splitlines() if ": " in ln)


class PromptsNameNoEnginesTools(Case):
    """AC-1"""

    def test_the_reviewer_prompt(self):
        self.ready()
        prompt = squeezed(self.log_file("prompt-r1-1.md"))
        self.assertNotIn("Read tool", prompt)
        self.assertNotIn("(Read, Grep, Glob)", prompt)
        self.assertIn("your file tools", prompt)
        self.assertGreaterEqual(int(PROMPT_VERSION), 24)
        self.assertEqual(self.header()["prompt_version"], PROMPT_VERSION)

    def test_the_diagnosis_prompt(self):
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        answer_ = {
            "summary": "mul returns a + b instead of a * b.",
            "cause": "code",
            "failures": [
                {
                    "test": "tests/test_review_mul.py::MulTests::test_product",
                    "cause": "code",
                    "note": "expected 12, got 7",
                }
            ],
            "introduced_by": "branch",
            "recommendation": "return a * b",
        }
        self.claude(claude_entry(), claude_entry(answer_, write_tests=False))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)
        prompt = squeezed(self.log_file("prompt-diagnose-*.md"))
        self.assertNotIn("Read tool", prompt)
        self.assertNotIn("(Read, Grep, Glob)", prompt)
        self.assertIn("your file tools", prompt)


class TestCommitTrailers(Case):
    """AC-5"""

    def test_engine_and_model_follow_the_trailers_it_had(self):
        self.ready()
        self.assertEqual(
            self.message_lines()[-4:],
            [
                "Co-Authored-By: Claude <noreply@anthropic.com>",
                "Revali-Round: 1",
                "Revali-Engine: claude",
                "Revali-Model: claude-fable-5",  # what the fake claude's session reported
            ],
        )
        # git reads all of them as trailers, the one that marks the reviewer's files included
        self.assertEqual(self.trailer("Revali-Round"), "1")
        self.assertEqual(self.trailer("Revali-Engine"), "claude")
        self.assertEqual(self.trailer("Revali-Model"), "claude-fable-5")
        self.assertEqual(self.trailer("Co-Authored-By"), "Claude <noreply@anthropic.com>")

    def test_the_header_of_review_md_names_the_engine(self):
        self.ready()
        header = self.header()
        self.assertEqual(header.get("engine"), "claude")
        self.assertEqual(header.get("round"), "1")  # the lines it had are still there
        self.assertEqual(header.get("model_actual"), "claude-fable-5")

    def test_the_requested_model_when_the_engine_reports_none(self):
        def run(engine, request, log=None):
            result = ORIGINAL_RUN(engine, request, log)
            result.model_actual = ""
            return result

        self.claude(claude_entry())
        with mock.patch.object(ClaudeEngine, "run", run):
            code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        requested = self.header()["model_requested"]
        self.assertTrue(requested.strip())
        self.assertEqual(self.message_lines()[-1], "Revali-Model: " + requested)
        self.assertEqual(self.trailer("Revali-Engine"), "claude")

    def test_an_engine_that_names_no_co_author(self):
        with mock.patch.object(ClaudeEngine, "co_author", ""):
            self.ready()
        lines = self.message_lines()
        self.assertFalse([ln for ln in lines if ln.lower().startswith("co-authored-by")], lines)
        self.assertEqual(
            lines[-3:],
            ["Revali-Round: 1", "Revali-Engine: claude", "Revali-Model: claude-fable-5"],
        )
        self.assertEqual(self.trailer("Revali-Round"), "1")

    def test_the_co_author_is_the_engine_s(self):
        with mock.patch.object(ClaudeEngine, "co_author", "Probe <probe@example.invalid>"):
            self.ready()
        self.assertEqual(self.trailer("Co-Authored-By"), "Probe <probe@example.invalid>")
        self.assertEqual(self.message_lines()[-3], "Revali-Round: 1")


class BenchEffortLevels(BenchCase):
    """AC-6"""

    def run_main(self, module, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def efforts_passed(self):
        passed = []
        for call in self.fake_calls("claude"):
            argv = call["argv"]
            passed.append(argv[argv.index("--effort") + 1])
        return passed

    def test_nothing_is_imported_from_the_claude_engine(self):
        with open(BENCH_PATH, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                self.assertNotEqual(node.module, "revali.engines.claude")
                if node.module == "revali.engines":
                    self.assertNotIn("claude", [a.name for a in node.names])
            elif isinstance(node, ast.Import):
                self.assertNotIn("revali.engines.claude", [a.name for a in node.names])

    def test_with_the_claude_engine_the_levels_are_the_ones_it_takes(self):
        self.assertEqual(tuple(ClaudeEngine.efforts), CLAUDE_LEVELS)
        self.make_case("a-one")
        for level in CLAUDE_LEVELS:
            with self.subTest(level=level):
                code, out, cases, results = self.run_bench("--dry-run", "--effort", level)
                self.assertEqual(code, 0, out)
                self.assertEqual(results["effort"], level)
        self.assertEqual(self.fake_calls("claude"), [])

    def test_the_choices_follow_the_engine(self):
        self.make_case("a-one")
        self.claude(claude_entry(answer(finding())))
        args = ["--cases", self.cases, "--out", self.out, "--budget-usd", "10", "--effort"]
        # the choices are every registered engine's levels; with claude the only one
        # registered here, they are exactly its levels
        only_claude = {ClaudeEngine.name: ClaudeEngine}
        with (
            mock.patch.object(ClaudeEngine, "efforts", ("low", "deep")),
            mock.patch.dict(ENGINES, only_claude, clear=True),
        ):
            module = load_bench()
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    module.main(args + ["max"])  # a claude level this engine does not take
            self.assertEqual(raised.exception.code, 2)
            self.assertIn("--effort", err.getvalue())
            self.assertEqual(self.fake_calls("claude"), [])
            code, out = self.run_main(module, *args, "deep")
        self.assertEqual(self.efforts_passed(), ["deep"], out)
        self.assert_nothing_pushed()

    def test_a_level_the_case_s_engine_does_not_take_stops_the_run_there(self):
        self.make_case("a-one")
        self.make_case("b-two")
        self.claude(claude_entry(answer(finding())))
        # the tool was loaded with the claude levels, so `high` is among its choices; the
        # engine of the cases then takes fewer, as the case of another engine would
        with mock.patch.object(ClaudeEngine, "efforts", ("low",)):
            code, out, cases, results = self.run_bench("--effort", "high")
        self.assertNotEqual(code, 0, out)
        self.assertEqual(self.fake_calls("claude"), [])  # nothing was spent on either case
        self.assertEqual([cases[n]["outcome"] for n in ("a-one", "b-two")], ["not-run"] * 2)
        self.assertEqual(cases["a-one"]["effort"], "high")  # the level it was given
        refusal = [ln for ln in out.splitlines() if ln.startswith("a-one") and "--effort" in ln]
        self.assertTrue(refusal, out)
        for part in ("--effort high", "claude", "low"):
            self.assertIn(part, refusal[0])

    def test_the_resume_check_follows_the_engine(self):
        self.make_case("a-one")
        self.make_case("b-two")
        self.claude(claude_entry(answer(finding())))
        # $0.50 a session, a $1.00 cap: the second case does not fit and is left for a resume
        code, out, cases, results = self.run_bench("--effort", "max", budget="1.2")
        self.assertEqual(cases["b-two"]["outcome"], "not-run", out)
        self.assertEqual(results["effort"], "max")
        self.assertEqual(self.efforts_passed(), ["max"])
        with mock.patch.object(ClaudeEngine, "efforts", ("low", "deep")):
            module = load_bench()
            code, said = self.run_main(module, "--resume", self.out, "--budget-usd", "10")
        self.assertNotEqual(code, 0, said)
        self.assertIn("max", said)
        self.assertIn("effort", said)
        self.assertEqual(self.efforts_passed(), ["max"])  # no session was started
        # with the claude engine as it is, the same resume runs the case at the recorded level
        code, said = self.run_main(bench, "--resume", self.out, "--budget-usd", "10")
        self.assertEqual(self.efforts_passed(), ["max", "max"], said)
        self.assert_nothing_pushed()


if __name__ == "__main__":
    unittest.main()
