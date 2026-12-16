"""Reviewer's acceptance tests for feature/bench-scoring, AC-5 to AC-7: what a run of
tools/review_bench.py records and prints about the wider score, `--rescore DIR`, and a resume
of a results.json written before the wider score.

Offline: the fixture repository is every case's repository (expected place src/calc.py:13-14)
and the fake claude answers; a session costs $0.50 under a cap of $1.00."""

import contextlib
import io
import json
import os
import unittest

from tests.helpers import claude_entry
from tests.test_bench_tool import BenchCase, answer, bench, finding

WIDER_CASE = ("wider_outcome", "wider_finding")
WIDER_SUMMARY = ("wider_scored", "wider_strict", "wider_loose")


class Rescore(BenchCase):
    def three_cases(self):
        """Caught by both scores, by the wider one only (a low convention), and by neither."""
        for name in ("a-both", "b-wider", "c-neither"):
            self.make_case(name)
        self.claude(
            claude_entry(answer(finding())),
            claude_entry(answer(finding("F7", kind="convention", severity="low"))),
            claude_entry(answer(finding(file="src/other.py"))),
        )
        return self.run_bench()

    def main(self, *argv):
        """(exit code, stdout, stderr), a usage error included"""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = bench.main(list(argv))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def load(self):
        with open(os.path.join(self.out, "results.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def make_old(self):
        """results.json as the tool wrote it before this change"""
        data = self.load()
        for case in data["cases"]:
            for key in WIDER_CASE:
                del case[key]
        for key in WIDER_SUMMARY:
            del data["summary"][key]
        path = os.path.join(self.out, "results.json")
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh)

    def files(self):
        found = {}
        for root, _, names in os.walk(self.out):
            for name in names:
                path = os.path.join(root, name)
                with open(path, "rb") as fh:
                    found[os.path.relpath(path, self.out)] = fh.read()
        return found

    def line(self, out, start):
        lines = [ln for ln in out.splitlines() if ln.startswith(start)]
        self.assertEqual(len(lines), 1, out)
        return lines[0]

    def assert_three_printed(self, out):
        wider = self.line(out, "wider")
        self.assertIn("strict 1/3", wider)
        self.assertIn("loose 2/3", wider)
        self.assertIn("strict 1/3 (33%), loose 1/3 (33%)", self.line(out, "caught:"))
        differing = [ln for ln in out.splitlines() if "wider caught" in ln or "wider missed" in ln]
        self.assertEqual(len(differing), 1, out)
        for part in ("b-wider", "missed", "caught-loose", "F7"):
            self.assertIn(part, differing[0])

    def test_a_run_records_and_prints_both(self):
        """AC-5"""
        code, out, cases, results = self.three_cases()
        self.assertEqual(code, 0, out)
        self.assertEqual(
            {n: (c["outcome"], c["wider_outcome"], c["wider_finding"]) for n, c in cases.items()},
            {
                "a-both": ("caught-strict", "caught-strict", "F1"),
                "b-wider": ("missed", "caught-loose", "F7"),
                "c-neither": ("missed", "missed", ""),
            },
        )
        summary = results["summary"]
        self.assertEqual([summary[k] for k in ("scored", "strict", "loose")], [3, 1, 1])
        self.assertEqual([summary[k] for k in WIDER_SUMMARY], [3, 1, 2])
        self.assert_three_printed(out)

    def test_rescore_an_old_run(self):
        """AC-6: both scores from the kept answers, no budget, no session, nothing written"""
        self.three_cases()
        self.make_old()
        before, sessions = self.files(), len(self.fake_calls("claude"))
        code, out, err = self.main("--rescore", self.out)
        self.assertEqual(code, 0, out + err)
        self.assert_three_printed(out)
        self.assertEqual(self.files(), before)
        self.assertEqual(len(self.fake_calls("claude")), sessions)
        self.assert_nothing_pushed()

    def test_rescore_names_a_missing_answer_and_a_missing_case(self):
        """AC-6: exit 1, and the case that can be scored still is"""
        self.three_cases()
        os.remove(os.path.join(self.out, "b-wider", "answer.json"))
        os.rename(os.path.join(self.cases, "c-neither"), os.path.join(self.tmp, "moved"))
        code, out, err = self.main("--rescore", self.out)
        self.assertEqual(code, 1, out + err)
        for name in ("b-wider", "c-neither"):
            self.assertIn("error", self.line(out, name))
        self.assertIn("strict 1/1", self.line(out, "caught:"))
        self.assertIn("strict 1/1", self.line(out, "wider"))

    def test_rescore_is_refused_with_the_other_modes(self):
        """AC-6: alone it works, with --resume, --dry-run or --out it does nothing"""
        self.three_cases()
        self.assertEqual(self.main("--rescore", self.out)[0], 0)
        before, sessions = self.files(), len(self.fake_calls("claude"))
        new = os.path.join(self.tmp, "new out")
        for extra in (["--resume", self.out], ["--dry-run"], ["--out", new]):
            with self.subTest(extra=extra):
                code, out, err = self.main("--rescore", self.out, *extra)
                self.assertNotEqual(code, 0)
                self.assertIn("--rescore", err)
                self.assertNotIn("caught:", out)
        self.assertFalse(os.path.exists(new))
        self.assertEqual(self.files(), before)
        self.assertEqual(len(self.fake_calls("claude")), sessions)

    def test_resume_of_an_old_run(self):
        """AC-7: the kept case has no wider score and is left out of the wider rates"""
        self.make_case("a-kept")
        self.make_case("b-new")
        self.claude(
            claude_entry(answer(finding())),
            claude_entry(answer(finding(kind="convention"))),
        )
        _, out, cases, _ = self.run_bench(budget="1.2")  # $0.50 spent + the $1.00 cap: no
        self.assertEqual(cases["b-new"]["outcome"], "not-run", out)
        self.make_old()
        code, out, err = self.main("--resume", self.out, "--budget-usd", "10")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(self.fake_calls("claude")), 2)  # the kept case did not run again
        summary = self.load()["summary"]
        self.assertEqual([summary[k] for k in ("scored", "strict", "loose")], [2, 1, 1])
        self.assertEqual([summary[k] for k in WIDER_SUMMARY], [1, 1, 1])
        wider = self.line(out, "wider")
        self.assertIn("strict 1/1", wider)
        self.assertIn("1 of 2", wider)


if __name__ == "__main__":
    unittest.main()
