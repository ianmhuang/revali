"""Reviewer's acceptance tests for feature/bench-scoring, AC-1 to AC-4: what the wider score of
tools/review_bench.py counts, beside an existing score that stays as it was.

The case expects `revali/runners.py` at lines 100-110, scored with a margin of 5. Every answer
goes through `load_case` and `score`, as a run does."""

import os
import tempfile
import unittest

from tests.test_bench_tool import bench

EXPECTED = "revali/runners.py"
MARGIN = 5
ELSEWHERE = 900  # a line far outside the widened range

CASE_TOML = """\
[case]
repo = "unused"
base = "%s"
head = "%s"
branch = "bench/x"

[expected]
file = "revali/runners.py"
lines = [100, 110]
description = "a path is not cleaned up"

[source]
pr = 1
round = 1
finding = "F1"
""" % (
    "a" * 40,
    "b" * 40,
)


def finding(fid="F1", file=EXPECTED, line=ELSEWHERE, **kw):
    f = {
        "id": fid,
        "file": file,
        "line": line,
        "severity": "medium",
        "kind": "correctness",
        "text": "the path is left behind",
        "suggestion": "remove it",
    }
    f.update(kw)
    return f


class WiderScore(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "a-case")
        os.makedirs(path)
        for name, text in (("case.toml", CASE_TOML), ("change.md", "## Request\nx\n")):
            with open(os.path.join(path, name), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
        self.case = bench.load_case(path)

    def score(self, *findings, verdict="CHANGES_REQUESTED"):
        data = {"verdict": verdict, "findings": list(findings)}
        return bench.score(self.case, data, MARGIN)

    def assert_counts(self, texts, file=EXPECTED):
        for text in texts:
            with self.subTest(text=text):
                r = self.score(finding(file=file, text=text))
                self.assertEqual((r.outcome, r.wider_outcome), ("missed", "caught-strict"))
                self.assertEqual(r.wider_finding, "F1")

    def assert_does_not_count(self, texts, file=EXPECTED):
        for text in texts:
            with self.subTest(text=text):
                r = self.score(finding(file=file, text=text))
                self.assertEqual((r.outcome, r.wider_outcome), ("missed", "missed"))

    def test_existing_score_is_kept_beside_the_wider_one(self):
        """AC-1: the convention finding and the one that names the line stay `other_findings`
        of the existing score, which still takes the low correctness finding."""
        r = self.score(
            finding("F1", line=105, severity="low"),
            finding("F2", line=105, severity="high", kind="convention"),
            finding("F3", text="the same at line 105"),
        )
        self.assertEqual((r.outcome, r.finding, r.severity), ("caught-loose", "F1", "low"))
        self.assertEqual(
            r.other_findings,
            ["F2 high revali/runners.py:105", "F3 medium revali/runners.py:900"],
        )
        self.assertEqual((r.wider_outcome, r.wider_finding), ("caught-strict", "F2"))

    def test_any_kind_at_the_widened_range(self):
        """AC-2"""
        for kind in ("correctness", "security", "convention"):
            for line, hit in ((94, False), (95, True), (105, True), (115, True), (116, False)):
                with self.subTest(kind=kind, line=line):
                    r = self.score(finding(line=line, kind=kind))
                    self.assertEqual(r.wider_outcome, "caught-strict" if hit else "missed")
                    existing = hit and kind != "convention"
                    self.assertEqual(r.outcome, "caught-strict" if existing else "missed")
        r = self.score(finding(file="revali/other.py", line=105, kind="convention"))
        self.assertEqual(r.wider_outcome, "missed")

    def test_text_naming_a_line_of_the_range(self):
        """AC-3: on the expected file, `line N`, `lines N-M` and lists"""
        self.assert_counts(
            (
                "It also happens at line 100.",
                "It also happens at line 110.",
                "lines 104-106 have the same fault",
                "lines 900 and 105 both drop it",
                "`LocalRunner.run` (line 105) drops it too",
                "revali/runners.py line 105 drops it too",
            )
        )

    def test_text_naming_no_line_of_the_range(self):
        """AC-3: the margin does not apply to a named line, and a bare number is no line"""
        self.assert_does_not_count(
            (
                "line 99 drops it",
                "line 111 drops it",
                "lines 111-115 drop it",
                "line 1050 drops it",
                "after 105 seconds it gives up",
                "PR #105 did the same",
            )
        )

    def test_path_and_line_in_a_finding_on_any_file(self):
        """AC-3: the expected path or the end of it at a `/`"""
        for file in (EXPECTED, "docs/files.md"):
            with self.subTest(file=file):
                self.assert_counts(
                    (
                        "see revali/runners.py:105",
                        "see `runners.py:105`",
                        "see revali/runners.py:104-106",
                    ),
                    file=file,
                )
                self.assert_does_not_count(
                    (
                        "see revali/runners.py:99",
                        "see tools/runners.py:105",
                        "see myrunners.py:105",
                        "see revali/merge.py:105",
                    ),
                    file=file,
                )
        self.assert_does_not_count(("line 105 says otherwise",), file="docs/files.md")

    def test_a_line_tied_to_another_file(self):
        """AC-3: the text says whose line it is, and it is not the expected file's"""
        self.assert_does_not_count(
            (
                "revali/merge.py line 105 does it right",
                "`revali/merge.py` (line 105) does it right",
                "line 105 of revali/merge.py does it right",
            )
        )

    def test_a_line_tied_to_another_file_by_a_colon_or_a_second_line(self):
        """AC-3: the same tie, written `file: line N` and `file line N and line M`"""
        self.assert_does_not_count(
            (
                "docs/files.md: line 105 still describes the old path",
                "`docs/files.md`: lines 104-106 still describe the old path",
                "docs/files.md line 12 and line 105 still describe the old path",
                "docs/files.md line 12, lines 104-106 still describe the old path",
                "docs/files.md:12 and line 105 still describe the old path",
            )
        )

    def test_a_range_written_with_to(self):
        """AC-3: `lines N to M` is the range N-M, not the two lines N and M"""
        self.assert_counts(("lines 95 to 120 drop it", "lines 104 to 106 drop it"))
        self.assert_does_not_count(("lines 111 to 120 drop it", "lines 90 to 99 drop it"))

    def test_a_text_that_names_both_files(self):
        """AC-3: each line number belongs to the file the text ties it to"""
        self.assert_counts(
            (
                "unlike revali/merge.py, line 105 of revali/runners.py drops it",
                "revali/merge.py line 12 and line 105 of revali/runners.py drop it",
                "revali/runners.py line 105 and line 12 of revali/merge.py drop it",
            )
        )
        self.assert_does_not_count(
            (
                "unlike revali/runners.py, line 105 of revali/merge.py does it right",
                "revali/runners.py line 12 and line 105 of revali/merge.py drop it",
                "revali/merge.py line 105 and line 12 of revali/runners.py drop it",
            )
        )

    def test_strict_loose_and_the_strongest(self):
        """AC-4"""
        named = "the same at line 105"
        for severity, verdict, expected in (
            ("high", "CHANGES_REQUESTED", "caught-strict"),
            ("medium", "CHANGES_REQUESTED", "caught-strict"),
            ("low", "CHANGES_REQUESTED", "caught-loose"),
            ("high", "APPROVE", "caught-loose"),
        ):
            with self.subTest(severity=severity, verdict=verdict):
                for f in (
                    finding(text=named, severity=severity),
                    finding(line=105, kind="convention", severity=severity),
                ):
                    self.assertEqual(self.score(f, verdict=verdict).wider_outcome, expected)
        low = finding("F1", line=105, severity="low", kind="convention")
        high = finding("F2", text=named, severity="high")
        for order in ((low, high), (high, low)):
            r = self.score(*order)
            self.assertEqual((r.wider_outcome, r.wider_finding), ("caught-strict", "F2"))


if __name__ == "__main__":
    unittest.main()
