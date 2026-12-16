"""feature/bench-scoring (M3.49.9): the wider score of tools/review_bench.py, kept beside the
existing one, and `--rescore`, which scores the answers an earlier run kept."""

import contextlib
import io
import json
import os
import unittest

from tests.helpers import claude_entry
from tests.test_bench_tool import EXPECTED_LINE, BenchCase, answer, bench, finding

FAR = 500  # a line of the finding itself outside every widened range


def a_case(file="pkg/a.py", lines=(40, 50)):
    return bench.Case(
        name="x",
        path="",
        repo="",
        fetch=[],
        base="",
        head="",
        branch="",
        file=file,
        lines=list(lines),
        description="",
        pr=1,
        round=1,
        finding="F1",
        change_md="",
    )


def says(text, fid="F1", file="pkg/a.py", line=FAR, **kw):
    return dict(finding(fid, file=file, line=line, **kw), text=text)


class WiderUnit(unittest.TestCase):
    """AC-1 to AC-4"""

    def test_any_kind_counts_inside_the_margin(self):
        for kind in ("convention", "correctness", "security"):
            for line, wide in ((25, "caught-strict"), (24, "missed"), (65, "caught-strict")):
                with self.subTest(kind=kind, line=line):
                    r = bench.score(
                        a_case(), answer(finding(file="pkg/a.py", line=line, kind=kind)), 15
                    )
                    self.assertEqual(r.wider_outcome, wide)
                    expected = "missed" if kind == "convention" else wide
                    self.assertEqual(r.outcome, expected)

    def test_the_existing_score_is_unchanged_by_a_wider_match(self):
        data = answer(
            finding("F1", file="pkg/a.py", line=45, severity="low"),
            finding("F2", file="pkg/a.py", line=45, severity="high", kind="convention"),
            says("the same at line 45", "F3", severity="medium"),
        )
        r = bench.score(a_case(), data, 15)
        self.assertEqual((r.outcome, r.finding, r.severity), ("caught-loose", "F1", "low"))
        self.assertEqual(r.other_findings, ["F2 high pkg/a.py:45", "F3 medium pkg/a.py:500"])
        self.assertEqual((r.wider_outcome, r.wider_finding), ("caught-strict", "F2"))

    def test_strict_needs_the_severity_and_the_verdict(self):
        for severity, verdict, wide in (
            ("medium", "CHANGES_REQUESTED", "caught-strict"),
            ("low", "CHANGES_REQUESTED", "caught-loose"),
            ("high", "APPROVE", "caught-loose"),
        ):
            with self.subTest(severity=severity, verdict=verdict):
                data = answer(says("also at line 45", severity=severity), verdict=verdict)
                r = bench.score(a_case(), data, 15)
                self.assertEqual((r.outcome, r.wider_outcome), ("missed", wide))

    def test_a_text_that_names_an_expected_line(self):
        for text in (
            "silent too at line 40.",
            "two places (line 552; and `LocalRunner.run`, line 50, where `log` is at hand)",
            "`LocalRunner.run` (line 45) drops it",
            "Line 45 drops it",
            "see lines 38-40",
            "see lines 38 \N{EN DASH} 41",
            "see lines 12, 45 and 300",
            "see lines 12 and 45",
            "see lines 12, 13, and 45",
            "a wrapped line\n45",
            "a.py line 45",
            "`pkg/a.py` (lines 44-46)",
            "line 45 of `a.py`",
            "it is like b.py. Line 45 drops it",
            "b.py line 300, and here line 45",
            "b.py and line 45",
            "lines 30 to 60",
            "see `pkg/a.py`: line 45",
            "a.py line 12 and line 45",
            "a.py:12 and line 45",
            "a.py line 45 and line 12 of b.py",
            "b.py line 12 and line 45 of a.py",
            "unlike b.py, line 45 of a.py",
            "pkg/a.py:45",
            "`a.py`:45",
            "a.py:30-41",
        ):
            with self.subTest(text=text):
                r = bench.score(a_case(), answer(says(text)), 15)
                self.assertEqual((r.outcome, r.wider_outcome), ("missed", "caught-strict"))

    def test_a_text_that_does_not(self):
        for text in (
            "at line 39",  # inside the margin, outside the range
            "at line 51",
            "lines 51-60",
            "at line 450",
            "at line 4",
            "a timeout of 45 seconds, 45 lines",  # a bare number
            "deadline 45",
            "b.py line 45",
            "`docs/b.md` (lines 44-46)",
            "b.py's line 45",
            "line 45 of b.py",
            "`docs/b.md`: line 45 still says so",
            "b.py line 12 and line 45",
            "b.py line 12, lines 44-46",
            "b.py:12 and line 45",
            "`b.py:12`, line 45",
            "line 45 and line 12 of b.py",
            "b.py line 45 and line 12 of a.py",
            "a.py line 12 and line 45 of b.py",
            "Makefile line 45",
            "lines 51 to 60",
            "line 45 in `pkg/b.py`",
            "b.py:45",
            "other/a.py:45",
            "aa.py:45",
            "a.py:450",
            "",
        ):
            with self.subTest(text=text):
                self.assertEqual(
                    bench.score(a_case(), answer(says(text)), 15).wider_outcome, "missed"
                )

    def test_a_finding_on_another_file_has_to_name_the_path(self):
        for text, wide in (
            ("the code at pkg/a.py:45 says otherwise", "caught-strict"),
            ("the code at a.py:45 says otherwise", "caught-strict"),
            ("line 45 says otherwise", "missed"),
            ("pkg/b.py:45 says otherwise", "missed"),
        ):
            with self.subTest(text=text):
                data = answer(says(text, file="docs/b.md", line=45))
                self.assertEqual(bench.score(a_case(), data, 15).wider_outcome, wide)

    def test_a_file_without_a_known_extension(self):
        data = answer(says("see Makefile:45", file="docs/b.md"))
        self.assertEqual(
            bench.score(a_case(file="Makefile"), data, 15).wider_outcome, "caught-strict"
        )


class WiderRun(BenchCase):
    """AC-5 to AC-7"""

    def rescore(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = bench.main(["--rescore", self.out] + list(extra))
        self.assert_nothing_pushed()
        return code, out.getvalue(), err.getvalue()

    def three(self):
        """One case both scores catch, one only the wider one, one neither."""
        for name in ("a-caught", "b-convention", "c-missed"):
            self.make_case(name)
        self.claude(
            claude_entry(answer(finding())),
            claude_entry(answer(finding(kind="convention", severity="low"))),
            claude_entry(answer(finding(file="src/other.py"))),
        )
        return self.run_bench()

    def results_path(self):
        return os.path.join(self.out, "results.json")

    def edit_results(self, change):
        with open(self.results_path(), encoding="utf-8") as fh:
            data = json.load(fh)
        change(data)
        with open(self.results_path(), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh)

    def as_before(self):
        """The file as a revali without the wider score wrote it."""

        def change(data):
            for c in data["cases"]:
                del c["wider_outcome"], c["wider_finding"]
            for key in ("wider_scored", "wider_strict", "wider_loose"):
                del data["summary"][key]

        self.edit_results(change)

    def snapshot(self):
        found = {}
        for root, _, names in os.walk(self.out):
            for name in names:
                with open(os.path.join(root, name), "rb") as fh:
                    found[os.path.join(root, name)] = fh.read()
        return found

    def test_both_scores_are_recorded_and_printed(self):
        code, out, cases, results = self.three()
        self.assertEqual(code, 0, out)
        self.assertEqual(
            {n: (c["outcome"], c["wider_outcome"], c["wider_finding"]) for n, c in cases.items()},
            {
                "a-caught": ("caught-strict", "caught-strict", "F1"),
                "b-convention": ("missed", "caught-loose", "F1"),
                "c-missed": ("missed", "missed", ""),
            },
        )
        s = results["summary"]
        self.assertEqual((s["scored"], s["strict"], s["loose"]), (3, 1, 1))
        self.assertEqual((s["wider_scored"], s["wider_strict"], s["wider_loose"]), (3, 1, 2))
        self.assertIn(
            "wider:  strict 1/3 (33%), loose 2/3 (67%); covers 3 of 3 scored cases\n"
            "  b-convention: missed, wider caught-loose (F1)\n"
            "caught: strict 1/3 (33%), loose 1/3 (33%); cost $1.50",
            out,
        )
        self.assertNotIn("a-caught: ", out)
        self.assertNotIn("c-missed: ", out)

    def test_a_case_that_was_not_scored_has_no_wider_score(self):
        self.make_case("a-fails")
        self.claude(claude_entry(is_error=True, cost=0.25, write_tests=False))
        code, out, cases, _ = self.run_bench()
        self.assertEqual(code, 1, out)
        self.assertEqual(cases["a-fails"]["wider_outcome"], "")
        self.assertIn("wider:  strict 0/0 (n/a), loose 0/0 (n/a); covers 0 of 0", out)

    def test_rescore_an_older_run(self):
        _, first, _, _ = self.three()
        self.as_before()
        before, calls = self.snapshot(), len(self.fake_calls("claude"))
        code, out, err = self.rescore()  # no budget given
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(self.fake_calls("claude")), calls)
        # the same rates, differences and costs as the run itself printed
        self.assertEqual(out[out.index("wider: ") :], first[first.index("wider: ") :])
        self.assertNotIn("recorded as", out)

    def test_rescore_takes_the_margin_of_the_run_or_the_one_given(self):
        self.make_case("a-far")
        self.claude(claude_entry(answer(finding(line=EXPECTED_LINE + 25))))
        self.run_bench("--line-margin", "30")
        code, out, _ = self.rescore()
        self.assertEqual(code, 0, out)
        self.assertIn("caught: strict 1/1", out)
        code, out, _ = self.rescore("--line-margin", "15")
        self.assertEqual(code, 0, out)
        self.assertIn("caught: strict 0/1", out)
        self.assertIn("recorded as caught-strict", out)

    def test_rescore_names_what_it_cannot_score(self):
        self.three()
        os.remove(os.path.join(self.out, "a-caught", "answer.json"))
        with open(
            os.path.join(self.out, "b-convention", "answer.json"), "w", encoding="utf-8"
        ) as fh:
            fh.write('{"findings": ["F1"]}')
        os.rename(os.path.join(self.cases, "c-missed"), os.path.join(self.tmp, "c-missed"))
        code, out, _ = self.rescore()
        self.assertEqual(code, 1, out)
        rows = {
            line.split()[0]: line for line in out.splitlines() if line[:2] in ("a-", "b-", "c-")
        }
        self.assertIn("not rescored: cannot read", rows["a-caught"])
        self.assertIn("is not a reviewer's answer", rows["b-convention"])
        self.assertIn("no case directory c-missed", rows["c-missed"])
        self.assertIn("covers 0 of 0 scored cases", out)
        # the case directory given now is used instead of the recorded one
        code, out, _ = self.rescore("--cases", self.tmp)
        self.assertNotIn("no case directory c-missed", out)

    def test_rescore_finds_a_case_run_by_its_directory(self):
        path = self.make_case("a-caught")
        elsewhere = os.path.join(self.tmp, "elsewhere", "a-caught")
        os.makedirs(os.path.dirname(elsewhere))
        os.rename(path, elsewhere)
        self.claude(claude_entry(answer(finding())))
        self.run_bench(elsewhere)
        code, out, _ = self.rescore()
        self.assertEqual(code, 0, out)
        self.assertIn("caught: strict 1/1", out)

    def test_rescore_leaves_an_unscored_case_as_it_was(self):
        self.make_case("a-caught")
        self.make_case("b-fails")
        self.claude(
            claude_entry(answer(finding())),
            claude_entry(is_error=True, cost=0.25, write_tests=False),
        )
        self.run_bench()
        code, out, _ = self.rescore()
        self.assertEqual(code, 0, out)
        self.assertIn("covers 1 of 1 scored cases", out)
        self.assertRegex(out, r"(?m)^b-fails +error ")

    def test_rescore_refusals(self):
        for extra in (
            ["--resume", self.out],
            ["--dry-run"],
            ["--out", self.tmp],
            ["--budget-usd", "5"],
            ["--no-user-context"],
            ["a-caught"],
        ):
            with self.subTest(extra=extra):
                err = io.StringIO()
                with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
                    bench.main(["--rescore", self.out] + extra)
                self.assertEqual(stop.exception.code, 2)
                self.assertIn("--rescore takes --cases and --line-margin only", err.getvalue())
        code, _, err = self.rescore()
        self.assertEqual(code, 1)
        self.assertIn("nothing to rescore", err)

    def test_resume_a_file_from_before_the_wider_score(self):
        self.make_case("a-caught")
        self.make_case("b-convention")
        self.claude(
            claude_entry(answer(finding())),
            claude_entry(answer(finding(kind="convention"))),
        )
        self.run_bench(budget="1.2")  # the second case does not fit
        self.as_before()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = bench.main(["--resume", self.out, "--budget-usd", "10"])
        out = out.getvalue()
        self.assertEqual(code, 0, out)
        self.assertIn("caught: strict 1/2 (50%), loose 1/2 (50%)", out)
        self.assertIn("wider:  strict 1/1 (100%), loose 1/1 (100%); covers 1 of 2 scored", out)
        self.assertIn("  b-convention: missed, wider caught-strict (F1)", out)

    def test_a_wider_field_that_is_not_text_is_refused(self):
        self.three()
        self.edit_results(lambda data: data["cases"][0].update(wider_outcome=1))
        code, _, err = self.rescore()
        self.assertEqual(code, 1)
        self.assertIn("is not a benchmark results.json", err)


if __name__ == "__main__":
    unittest.main()
