"""`revali stats --by / --since / --repo` (M3.60): the trend in the run history."""

import datetime
import json
import os
import unittest

from revali.stats import summarise
from tests.helpers import RepoCase, run_cli


def row(branch="a", pr=1, at="2026-10-05T12:00:00+0800", verdict="PASS", **fields):
    out = {
        "repo": "o/r",
        "branch": branch,
        "pr": pr,
        "stage": "merged" if verdict == "PASS" else "needs_action",
        "rounds": 1,
        "fixes": 0,
        "last_verdict": verdict,
        "cost_usd": 1.0,
        "models": ["m"],
        "at": at,
        "revali_version": "0.9.0",
    }
    out.update(fields)
    return out


def table(text):
    """{label: cells} of the table's body, in the order printed."""
    lines = [line for line in text.splitlines() if line.startswith("| ")][1:]
    cells = [[c.strip() for c in line.strip("|").split("|")] for line in lines]
    return {c[0]: c[1:] for c in cells}


# one pipeline over two months and two versions, sent back once; one that failed validation
HISTORY = [
    row("a", 1, "2026-10-31T23:00:00+0800", "CHANGES_REQUESTED"),
    row("a", 1, "2026-11-01T09:00:00+0800", rounds=2, fixes=1, revali_version="0.10.0"),
    row("b", 2, "2026-11-02T09:00:00+0800", "FAIL", revali_version="0.10.0"),
    row("c", 3, "2026-11-03T09:00:00+0800", revali_version="0.10.0", repo="o/other"),
]


class ByGroup(unittest.TestCase):
    def test_month_of_the_first_row_and_the_first_round(self):
        found = table(summarise(HISTORY, by="month"))
        self.assertEqual(
            found,
            {
                "2026-10": ["1", "1/1", "0/1", "0/1", "2.0", "$1.00"],
                "2026-11": ["2", "0/2", "1/2", "1/1", "1.0", "$2.00"],
            },
        )

    def test_versions_compare_as_numbers_and_unknown_is_last(self):
        versions = ["0.10.0", "junk", "1.0.0", "0.9.0", None, "1.0.0-rc.1", 7.5]
        rows = [row(str(i), i, revali_version=v) for i, v in enumerate(versions, 1)]
        self.assertEqual(
            list(table(summarise(rows, by="version"))),
            ["0.9.0", "0.10.0", "1.0.0-rc.1", "1.0.0", "7.5", "(unknown)"],
        )
        self.assertEqual(table(summarise(rows, by="version"))["(unknown)"][0], "2")

    def test_months_out_of_order_and_unreadable_dates(self):
        dates = ["2026-11-01T00:00:00+0800", "", None, "2026-02-30T00:00:00", 5, "2025-12-31"]
        rows = [row(str(i), i, at) for i, at in enumerate(dates, 1)]
        del rows[1]["at"]
        found = table(summarise(rows, by="month"))
        self.assertEqual(list(found), ["2025-12", "2026-11", "(unknown)"])
        self.assertEqual(found["(unknown)"][0], "4")

    def test_first_round_result(self):
        rows = [
            row("a", 1, verdict="APPROVE", stage="error"),  # ended before the validation
            row("a", 1, verdict="FAIL"),
            row("a", 1, rounds=2, fixes=1),
            row("b", 2, verdict="NEEDS_INFO"),
            row("c", 3, verdict="", rounds=0, stage="error"),
        ]
        self.assertEqual(
            table(summarise(rows, by="month"))["2026-10"][:4], ["3", "0/2", "1/2", "0/1"]
        )
        only = table(summarise(rows[-1:], by="month"))["2026-10"]
        self.assertEqual(only, ["1", "-", "-", "-", "-", "$1.00"])

    def test_tokens_column_only_when_a_run_has_some(self):
        self.assertNotIn("tokens", summarise(HISTORY, by="month"))
        text = summarise(HISTORY + [row("d", 4, tokens=1234)], by="month")
        self.assertIn("tokens without a price |", text)
        self.assertEqual(table(text)["2026-10"][-1], "1,234")


class Filters(unittest.TestCase):
    def test_since_leaves_out_a_pipeline_started_earlier(self):
        text = summarise(HISTORY, since=datetime.date(2026, 11, 1))
        self.assertIn("only: started on or after 2026-11-01\nhistory rows: 2, pipelines: 2", text)
        self.assertIn("models seen: m (2)", text)
        self.assertIn("last verdicts: FAIL 1, PASS 1", text)

    def test_since_includes_the_day_itself(self):
        self.assertIn("pipelines: 3", summarise(HISTORY, since=datetime.date(2026, 10, 31)))

    def test_since_counts_unreadable_dates(self):
        rows = HISTORY + [row("x", 9, "soon"), row("y", 10, "soon", repo="o/other")]
        text = summarise(rows, since=datetime.date(2026, 11, 1), repo="O/R")
        self.assertIn("only: repo O/R, started on or after 2026-11-01\n", text)
        self.assertIn("no readable date in the first row: 1\n", text)
        self.assertIn("history rows: 1, pipelines: 1", text)
        self.assertNotIn("no readable date", summarise(rows, by="month"))

    def test_nothing_matches(self):
        for kwargs in ({"repo": "o/none"}, {"since": datetime.date(2030, 1, 1), "by": "month"}):
            with self.subTest(kwargs=kwargs):
                self.assertTrue(summarise(HISTORY, **kwargs).endswith("\nno runs match"))

    def test_all_three(self):
        text = summarise(HISTORY, by="version", since=datetime.date(2026, 11, 1), repo="o/r")
        self.assertEqual(list(table(text)), ["0.10.0"])
        self.assertEqual(table(text)["0.10.0"][0], "1")


class Command(RepoCase):
    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.home, "history.jsonl")
        with open(self.path, "w", encoding="utf-8", newline="") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in HISTORY)

    def files(self):
        with open(self.path, "rb") as fh:
            return sorted(os.listdir(self.home)), fh.read()

    def test_options_reach_the_summary_and_nothing_is_written(self):
        before = self.files()
        code, out = run_cli(
            ["stats", "--by", "month", "--since", "2026-11-01", "--repo", "O/Other"]
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(list(table(out)), ["2026-11"])
        self.assertEqual(self.files(), before)

    def test_no_match_exits_0(self):
        code, out = run_cli(["stats", "--repo", "o/none"])
        self.assertEqual(code, 0, out)
        self.assertIn("no runs match", out)

    def test_plain_output(self):
        code, out = run_cli(["stats"])
        self.assertEqual(code, 0, out)
        self.assertEqual(
            out,
            "history: %s\n" % self.path + """history rows: 4, pipelines: 3

| repo | runs | reached verdict | first-try pass | merged | needs human \
| fallback | mean rounds | cost |
|---|---|---|---|---|---|---|---|---|
| o/other | 1 | 1 | 1/1 | 1 | 0 | 0 | 1.0 | $1.00 |
| o/r | 2 | 1 | 0/1 | 1 | 0 | 0 | 2.0 | $2.00 |

models seen: m (3)
last verdicts: FAIL 1, PASS 2
issues opened: 0
merged outside `revali merge`: 0, closed without merging: 0
""",
        )

    def test_usage_errors(self):
        values = ["2026-02-30", "2026-1-5", "20261105", "2026-11-05T", "yesterday", ""]
        for argv in [["--by", "week"], ["--repo", ""], ["--repo", " "]] + [
            ["--since", v] for v in values
        ]:
            with self.subTest(argv=argv):
                self.assertEqual(run_cli(["stats"] + argv)[0], 2)


if __name__ == "__main__":
    unittest.main()
