"""`revali stats --quality`, `--by model|kind` and what a run records for them (M3.96.1)."""

import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from revali import changedoc, gitops, procs, quality
from revali.state import read_history
from revali.stats import since_date, summarise
from tests.helpers import RepoCase, approve_response, claude_entry, run_cli
from tests.test_every_platform import PlatformCase, diagnosis
from tests.test_stats_trend import row, table

COLUMNS = [
    "runs",
    "passed in one round",
    "failed validations by cause",
    "criteria without a test",
    "test lines per code line",
    "reviewer test lines per criterion",
    "escaped bugs",
]


def ready(branch="a", pr=1, **fields):
    """The row of a run of this version that reached ready to merge."""
    values = {
        "stage": "ready_to_merge",
        "kind": "feature",
        "acs": 10,
        "acs_untested": 2,
        "code_lines": 100,
        "test_lines": 150,
        "reviewer_test_lines": 50,
    }
    return row(branch, pr, **{**values, **fields})


def cells(rows, label, **options):
    """{column: cell} of one group."""
    found = table(summarise(rows, quality=True, **options))
    return dict(zip(COLUMNS, found[label], strict=True))


class QualityTable(unittest.TestCase):
    def test_header_and_figures_of_one_repository(self):
        rows = [
            row("a", 1, verdict="FAIL", kind="feature", failed_causes=["test", "env"]),
            ready("a", 1, rounds=2, fixes=1),
            row("a", 1, rounds=2, fixes=1),  # merged: this row holds none of the figures
            ready("b", 2, acs=5, acs_untested=5, code_lines=50, test_lines=0),
        ]
        text = summarise(rows, quality=True)
        header = [c.strip() for c in text.splitlines()[2].strip("|").split("|")]
        self.assertEqual(header, ["repo"] + COLUMNS)
        self.assertEqual(
            cells(rows, "o/r"),
            {
                "runs": "2",
                "passed in one round": "1/2",
                "failed validations by cause": "test 1, code 0, env 1, unknown 0 (3 rounds)",
                "criteria without a test": "7/15",
                "test lines per code line": "1.0",
                "reviewer test lines per criterion": "6.7",
                "escaped bugs": "0/1",
            },
        )

    def test_old_rows_give_the_one_round_rate_and_dashes(self):
        rows = [row("a", 1), row("b", 2, rounds=3), row("c", 3, "x", "FAIL")]
        self.assertEqual(
            list(table(summarise(rows, quality=True))["o/r"]), ["3", "1/2"] + ["-"] * 5
        )

    def test_one_round_counts_what_reached_ready_to_merge(self):
        rows = [
            ready("a", 1),  # ready after round 1, then run again for a low finding
            row("a", 1, verdict="CHANGES_REQUESTED", rounds=2),
            ready("b", 2),
            row("b", 2, stage="closed"),  # passed in one round, then closed
            row("c", 3, verdict="CHANGES_REQUESTED"),  # never got there
        ]
        self.assertEqual(cells(rows, "o/r")["passed in one round"], "1/2")

    def test_rounds_before_a_restart_count(self):
        sent_back = row("a", 1, verdict="CHANGES_REQUESTED", kind="feature")
        for name, rows, rounds in [
            ("sent back, rebased, passed", [sent_back, ready()], 2),
            ("sent back twice", [sent_back, {**sent_back, "cost_usd": 2.0}, ready(rounds=2)], 3),
            ("ready twice", [ready(exit=0), ready(exit=0)], 2),
            ("fewer than before", [ready(rounds=3), row(rounds=1)], 4),
            ("dropped to none", [sent_back, row(verdict="", rounds=0), ready()], 2),
            (
                "approved, not validated, rebased",
                [row(verdict="APPROVE", stage="error"), ready(cost_usd=2.0)],
                2,
            ),
            (
                "the Reviewer stopped twice, then a second round",
                [
                    sent_back,
                    {**sent_back, "stage": "error", "cost_usd": 1.4},
                    {**sent_back, "stage": "error", "cost_usd": 1.8},
                    {**sent_back, "cost_usd": 1.8},  # preflight asked for something
                    ready(rounds=2, cost_usd=2.8),
                ],
                2,
            ),
            ("a run refused, then a second round", [sent_back, sent_back, ready(rounds=2)], 2),
        ]:
            with self.subTest(name):
                found = cells(rows, "o/r")
                self.assertEqual(found["passed in one round"], "0/1")
                self.assertIn("(%d rounds)" % rounds, found["failed validations by cause"])
        for name, rows in [
            ("merged", [ready(exit=0), row()]),
            (
                "merged after a Reviewer session that stopped",
                [ready(exit=0), ready(stage="error", cost_usd=1.4), row(cost_usd=1.4)],
            ),
            ("merge stopped once", [ready(exit=0), ready(exit=1), row()]),
            (
                "validated by a later run",
                [row(verdict="APPROVE", stage="error"), ready()],
            ),
        ]:
            with self.subTest(name):
                self.assertEqual(cells(rows, "o/r")["passed in one round"], "1/1")

    def test_the_last_ready_row_of_a_change_counts_once(self):
        rows = [ready("a", 1, acs=4, acs_untested=1), ready("a", 1, acs=6, acs_untested=3)]
        self.assertEqual(cells(rows, "o/r")["criteria without a test"], "3/6")

    def test_no_code_lines_is_no_ratio(self):
        rows = [ready(kind="docs", code_lines=0, test_lines=0, reviewer_test_lines=0)]
        found = cells(rows, "o/r")
        self.assertEqual(found["test lines per code line"], "-")
        self.assertEqual(found["reviewer test lines per criterion"], "0.0")

    def test_values_of_the_wrong_type_print_as_no_data(self):
        for bad in (None, "many", -1, 1.5, True, [3], {}):
            with self.subTest(bad=bad):
                wrong = dict.fromkeys(
                    ["acs", "acs_untested", "code_lines", "test_lines", "reviewer_test_lines"], bad
                )
                rows = [ready(kind=bad, failed_causes=bad, escaped_from=bad, **wrong)]
                for by in ("", "model", "kind"):
                    found = list(table(summarise(rows, by=by, quality=True)).values())
                    if bad != "many":  # a kind is free text
                        self.assertEqual(found, [["1", "1/1"] + ["-"] * 5])

    def test_an_unknown_cause_counts_as_unknown(self):
        rows = [row(verdict="FAIL", kind="fix", failed_causes=["test", "gremlins", ["x"], None])]
        self.assertEqual(
            cells(rows, "o/r")["failed validations by cause"],
            "test 1, code 0, env 0, unknown 3 (1 round)",
        )

    def test_nothing_recorded_and_nothing_left(self):
        self.assertEqual(summarise([], quality=True), "no runs recorded yet")
        self.assertIn("no runs match", summarise([ready()], repo="o/none", quality=True))


class Escaped(unittest.TestCase):
    def fix(self, pr, target, **fields):
        fields.setdefault("at", "2026-12-01T00:00:00+0800")
        return [
            ready("fix%d" % pr, pr, kind="fix", escaped_from=target, **fields),
            row("fix%d" % pr, pr, **{k: v for k, v in fields.items() if k in ("at", "repo")}),
        ]

    def test_counts_where_the_bug_came_in(self):
        rows = [row("a", 1), row("b", 2)] + self.fix(3, 1) + self.fix(4, 1)
        found = table(summarise(rows, by="month", quality=True))
        self.assertEqual(found["2026-10"][-1], "2/2")
        self.assertEqual(found["2026-12"][-1], "0/2")

    def test_only_a_merged_fix_counts(self):
        rows = [row("a", 1)] + self.fix(3, 1)[:1]
        self.assertEqual(table(summarise(rows, by="month", quality=True))["2026-10"][-1], "-")

    def test_one_outside_the_table_is_counted_below(self):
        rows = [row("a", 1)] + self.fix(3, 99) + self.fix(4, 1, repo="o/other")
        text = summarise(rows, quality=True)
        self.assertIn("escaped bugs from a pull request that is not in the table: 2", text)
        self.assertEqual(table(text)["o/r"][-1], "0/2")
        self.assertNotIn("not in the table", summarise([row("a", 1)], quality=True))

    def test_filters_keep_the_pair_together(self):
        rows = [row("a", 1)] + self.fix(3, 1)
        text = summarise(rows, since=since_date("2026-11-01"), quality=True)
        self.assertIn("not in the table: 1", text)
        rows = [row("a", 1, repo="O/R")] + self.fix(3, 1)  # upper and lower case are the same
        self.assertEqual(cells(rows, "O/R")["escaped bugs"], "1/1")

    def test_a_field_taken_out_again_no_longer_counts(self):
        fix = self.fix(3, 1)
        again = {k: v for k, v in fix[0].items() if k != "escaped_from"}
        rows = [row("a", 1), fix[0], again, fix[1]]
        self.assertEqual(cells(rows, "o/r")["escaped bugs"], "0/2")

    def test_how_they_were_found(self):
        rows = [row("a", 1)]
        rows += self.fix(3, 1, found_by="user", ac_gap=True)
        rows += self.fix(4, 1, found_by="ci", ac_gap=False)
        rows += self.fix(5, 1)
        self.assertIn(
            "escaped bugs found by: ci 1, user 1, not given 1; a criterion was wrong or missing: "
            "1 of 2",
            summarise(rows, quality=True),
        )


class ByModelAndKind(unittest.TestCase):
    ROWS = [
        row("a", 1, verdict="CHANGES_REQUESTED", models=["opus"]),
        row("a", 1, rounds=2, fixes=1, models=["opus", "sonnet"], kind="fix"),
        row("b", 2, models=["fable"], kind="docs"),
        row("c", 3, models=[]),
        row("d", 4, models=None),
        row("e", 5, models="opus"),
    ]

    def test_first_review_model(self):
        found = table(summarise(self.ROWS, by="model"))
        self.assertEqual(list(found), ["fable", "opus", "(unknown)"])
        self.assertEqual(found["opus"], ["1", "1/1", "0/1", "0/1", "2.0", "$1.00"])
        self.assertEqual(cells(self.ROWS, "opus", by="model")["passed in one round"], "0/1")

    def test_kind(self):
        self.assertEqual(list(table(summarise(self.ROWS, by="kind"))), ["docs", "fix", "(unknown)"])
        self.assertEqual(cells(self.ROWS, "(unknown)", by="kind")["runs"], "3")


class FrontMatter(unittest.TestCase):
    def doc(self, *lines, kind="fix"):
        return changedoc.parse(
            "---\ntitle: t\nkind: %s\n%s---\n\n## Request\nr\n\n## Goal\ng\n\n"
            "## Acceptance criteria\n- AC-1: it behaves as asked\n"
            % (kind, "".join(line + "\n" for line in lines))
        )

    def test_values_for_the_row(self):
        doc = self.doc("escaped_from: #12", "found_by: User", "ac_gap: yes")
        self.assertEqual(changedoc.escape_problems(doc), [])
        self.assertEqual(
            doc.escape_fields(), {"escaped_from": 12, "found_by": "user", "ac_gap": True}
        )
        self.assertEqual(self.doc("ac_gap: NO").escape_fields(), {"ac_gap": False})
        self.assertEqual(self.doc().escape_fields(), {})
        self.assertEqual(changedoc.escape_problems(self.doc(kind="docs")), [])

    def test_another_value_is_refused_with_its_line(self):
        for line, accepted in [
            ("escaped_from: 12", "#<number>"),
            ("escaped_from: #0", "#<number>"),
            ("escaped_from: #12 and #13", "#<number>"),
            ("escaped_from: #\u0661", "#<number>"),
            ("escaped_from:", "#<number>"),
            ("found_by: me", "user, author, ci, review, audit, other"),
            ("ac_gap: maybe", "yes, no"),
        ]:
            with self.subTest(line=line):
                doc = self.doc(line)
                (problem,) = changedoc.escape_problems(doc)
                self.assertIn("line 4", problem)
                self.assertIn(line.split(":")[0], problem)
                self.assertIn(accepted, problem)
                self.assertEqual(doc.escape_fields(), {})

    def test_another_kind_is_refused(self):
        doc = self.doc("found_by: ci", kind="feature")
        (problem,) = changedoc.escape_problems(doc)
        for part in ("line 4", "found_by", "kind: fix", "user, author, ci"):
            self.assertIn(part, problem)
        self.assertEqual(doc.escape_fields(), {})


class TestFiles(unittest.TestCase):
    def test_what_counts_as_a_test(self):
        for path in (
            "tests/unit/helpers.py",
            "src/test/java/Foo.java",
            "pkg/foo_test.go",
            "web/app.spec.ts",
            "web/app.test.js",
            "test_one.py",
            "spec/quality/check.rb",
        ):
            self.assertTrue(quality.is_test(path, "spec/quality"), path)
        for path in ("src/latest.py", "src/contest/a.py", "attest.go", "specs.py", "testing.md"):
            self.assertFalse(quality.is_test(path, "spec/quality"), path)


class RecordedRows(RepoCase):
    def last(self):
        return read_history(os.path.join(self.home, "history.jsonl"))[-1]

    def test_a_run_that_is_ready(self):
        self.write("NOTES.md", "one\ntwo\n")
        self.write("tests/test_author.py", "import unittest\n\n\nclass T(unittest.TestCase):\n")
        self.write("more.py", "A = 1\nB = 2\n")
        self.commit_all("more files")
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, 0, out)
        found = self.last()
        written = len(self.read("tests/test_review_mul.py").splitlines())
        self.assertEqual(found["kind"], "feature")
        self.assertEqual((found["acs"], found["acs_untested"]), (2, 0))
        self.assertEqual(found["reviewer_test_lines"], written)
        self.assertEqual(found["test_lines"], written + 4)
        self.assertEqual(found["code_lines"], self.code_lines() + 2)
        self.assertNotIn("failed_causes", found)
        self.assertNotIn("escaped_from", found)
        code, out = run_cli(["stats", "--quality"])
        self.assertEqual(code, 0, out)
        self.assertEqual(list(table(out).values())[0][1], "1/1")

    def code_lines(self):
        """Added by the sample branch itself: its one code file, without NOTES.md or tests."""
        return sum(
            added
            for added, _, names in gitops.diff_numstat("origin/main", "HEAD", self.repo)
            if names[-1].endswith(".py")
            and not names[-1].startswith("tests/")
            and names[-1] != "more.py"
        )

    def test_lines_that_cannot_be_counted_do_not_stop_the_run(self):
        for error in (
            procs.ProcTimeout("git took too long"),
            gitops.GitError("no"),
            UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
        ):
            with self.subTest(error=type(error).__name__):
                with mock.patch.object(quality, "added_lines", side_effect=error):
                    ctx = SimpleNamespace(
                        doc=changedoc.ChangeDoc(kind="docs", acs=[("AC-1", "one")])
                    )
                    found = quality.ready_fields(ctx, None, "", {})
                self.assertEqual(found, {"kind": "docs", "acs": 1, "acs_untested": 1})

    def test_archive_mode_counts_the_reviewers_tests(self):
        toml = self.read("revali.toml")
        self.assertIn("[review]\n", toml)
        self.write("revali.toml", toml.replace("[review]\n", '[review]\ntests = "archive"\n'))
        self.commit_all("archive the tests")
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, 0, out)
        found = self.last()
        self.assertGreater(found["reviewer_test_lines"], 0)
        self.assertEqual(found["test_lines"], found["reviewer_test_lines"])

    def test_untestable_criteria_and_the_fields_of_a_fix(self):
        text = self.read(".revali/feature__mul/change.md")
        text = text.replace("kind: feature", "kind: fix\nescaped_from: #7\nfound_by: ci", 1)
        self.write(".revali/feature__mul/change.md", text)
        data = approve_response(not_testable=[{"ac": "AC-2", "reason": "documentation"}])
        data["tests"][0]["covers"] = ["AC-1"]
        self.claude(claude_entry(data))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, 0, out)
        found = self.last()
        self.assertEqual((found["acs"], found["acs_untested"]), (2, 1))
        self.assertEqual((found["escaped_from"], found["found_by"]), (7, "ci"))
        self.assertNotIn("ac_gap", found)

    def test_a_bad_field_stops_preflight(self):
        text = self.read(".revali/feature__mul/change.md")
        self.write(
            ".revali/feature__mul/change.md", text.replace("kind: feature", "kind: fix\nac_gap: ?")
        )
        code, out = run_cli(["preflight"])
        self.assertEqual(code, 2, out)
        self.assertIn("ac_gap", out)
        self.assertIn("yes, no", out)


class RecordedFailures(PlatformCase):
    def test_each_failed_platform_names_its_cause(self):
        self.platforms()
        failed = {"new_test": 1}
        self.runner_scenario(
            {
                "default": 0,
                "results": {"validate-r1-linux": failed, "validate-r1-windows": failed},
            }
        )
        # the second platform's diagnosis answers nothing that fits the schema
        self.claude(
            claude_entry(),
            claude_entry(diagnosis(), write_tests=False),
            claude_entry({}, write_tests=False),
        )
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, 2, out)
        found = read_history(os.path.join(self.home, "history.jsonl"))[-1]
        self.assertEqual(found["kind"], "feature")
        self.assertEqual(found["failed_causes"], ["code", "unknown"], json.dumps(found))


if __name__ == "__main__":
    unittest.main()
