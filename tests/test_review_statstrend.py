"""Reviewer acceptance tests for feature/stats-trend: `revali stats` with `--by`, `--since` and
`--repo`, all through the command line, on a history file written by the test.

The numbers are read from the table by column name. On the base branch `stats` has none of the
three options and argparse ends every call that uses one with exit 2."""

import contextlib
import io
import json
import os

from revali.config import history_path
from tests.helpers import RepoCase, run_cli

CHANGES = "first round changes requested"
FAILED = "first round failed validation"
FIRST_TRY = "first-try pass"
FIGURES = ("runs", CHANGES, FAILED, FIRST_TRY, "mean rounds", "cost")


def row(repo, branch, pr, at, version, stage, verdict, rounds=1, fixes=0, cost=0.0, **extra):
    """A history row with the fields revali 0.1.0 wrote, and no field added since."""
    out = {
        "repo": repo,
        "branch": branch,
        "base": "main",
        "stage": stage,
        "exit": 0,
        "rounds": rounds,
        "fixes": fixes,
        "last_verdict": verdict,
        "cost_usd": cost,
        "models": ["m1"],
        "fallback": False,
        "pr": pr,
        "at": at,
        "revali_version": version,
        "prompt_version": "1",
    }
    out.update(extra)
    return out


# x: sent back in August under 0.9.0, fixed and merged in September under 0.10.0
# y: approved, but the run ended before the validation; then failed it; then fixed and merged.
#    Its first `at` is 3 September as written and 2 September in UTC
# z: passed at once    w: ended in NEEDS_INFO    v: ended before any round
HISTORY = [
    row(
        "o/a",
        "x",
        1,
        "2026-08-30T10:00:00+0800",
        "0.9.0",
        "needs_action",
        "CHANGES_REQUESTED",
        cost=1.0,
        fallback=True,
    ),
    row("o/a", "x", 1, "2026-09-02T10:00:00+0800", "0.10.0", "ready_to_merge", "PASS", 2, 1, 2.5),
    row("o/a", "y", 2, "2026-09-03T00:10:00+0800", "0.9.0", "error", "APPROVE", cost=0.5),
    row("o/a", "x", 1, "2026-09-03T10:00:00+0800", "0.10.0", "merged", "PASS", 2, 1, 2.5, issues=1),
    row("o/a", "y", 2, "2026-09-03T11:00:00+0800", "0.9.0", "needs_action", "FAIL", cost=0.75),
    row("o/a", "y", 2, "2026-09-04T11:00:00+0800", "0.10.0", "merged", "PASS", 2, 1, 2.0),
    row("o/b", "z", 3, "2026-09-10T10:00:00+0800", "0.10.0", "merged", "PASS", cost=1.25),
    row(
        "o/b", "w", 4, "2026-09-11T10:00:00+0800", "0.10.0", "needs_action", "NEEDS_INFO", cost=0.25
    ),
    row("o/a", "v", 0, "2026-10-01T10:00:00+0800", "0.10.0", "error", "", rounds=0),
]

PLAIN = """\
history rows: 9, pipelines: 5

| repo | runs | reached verdict | first-try pass | merged | needs human | fallback \
| mean rounds | cost |
|---|---|---|---|---|---|---|---|---|
| o/a | 3 | 2 | 0/2 | 2 | 0 | 1 | 2.0 | $4.50 |
| o/b | 2 | 1 | 1/1 | 1 | 0 | 0 | 1.0 | $1.50 |

models seen: m1 (5)
last verdicts: - 1, NEEDS_INFO 1, PASS 3
issues opened: 1
merged outside `revali merge`: 0, closed without merging: 0
"""


def table(text):
    """[(first cell, {column: cell})] of the only table in the output, in printed order."""
    lines = [line for line in text.splitlines() if line.startswith("|")]
    cells = [[c.strip() for c in line.strip("|").split("|")] for line in lines]
    assert len(cells) >= 2 and set("".join(cells[1])) <= set("-:"), text
    names = cells[0]
    return [(c[0], dict(zip(names, c, strict=True))) for c in cells[2:]]


def under_table(text):
    """The lines after the table."""
    lines = text.splitlines()
    last = max(i for i, line in enumerate(lines) if line.startswith("|"))
    return lines[last + 1 :]


class StatsCase(RepoCase):
    with_remote = False

    def history(self, rows):
        self.path = history_path(None)
        with open(self.path, "w", encoding="utf-8", newline="\n") as fh:
            for r in rows:
                fh.write(json.dumps(r) + "\n")

    def stats(self, *argv):
        """What `revali stats` prints after its `history: <path>` line."""
        code, out = run_cli(["stats"] + list(argv))
        self.assertEqual(code, 0, out)
        first, rest = out.split("\n", 1)
        self.assertEqual(first, "history: %s" % self.path)
        return rest

    def labels(self, *argv):
        return [label for label, _ in table(self.stats(*argv))]

    def figures(self, *argv):
        return {
            label: tuple(cells[name] for name in FIGURES)
            for label, cells in table(self.stats(*argv))
        }


class Groups(StatsCase):
    def setUp(self):
        super().setUp()
        self.history(HISTORY)

    def test_plain_output_is_unchanged_and_by_replaces_only_the_table(self):  # AC-1, AC-2
        self.assertEqual(self.stats(), PLAIN)
        for by in ("month", "version"):
            with self.subTest(by=by):
                text = self.stats("--by", by)
                self.assertNotIn("| repo |", text)
                self.assertEqual(under_table(text), under_table(PLAIN))

    def test_by_month(self):  # AC-2, AC-3, AC-4
        self.assertEqual(self.labels("--by", "month"), ["2026-08", "2026-09", "2026-10"])
        self.assertEqual(
            self.figures("--by", "month"),
            {
                "2026-08": ("1", "1/1", "0/1", "0/1", "2.0", "$2.50"),
                "2026-09": ("3", "0/3", "1/3", "1/2", "1.5", "$3.50"),
                "2026-10": ("1", "-", "-", "-", "-", "$0.00"),
            },
        )

    def test_by_version(self):  # AC-2, AC-3, AC-4
        self.assertEqual(self.labels("--by", "version"), ["0.9.0", "0.10.0"])
        self.assertEqual(
            self.figures("--by", "version"),
            {
                "0.9.0": ("2", "1/2", "1/2", "0/2", "2.0", "$4.50"),
                "0.10.0": ("3", "0/2", "0/2", "1/1", "1.0", "$1.50"),
            },
        )

    def test_a_round_one_result_is_the_first_one_recorded(self):  # AC-3
        """After `revali reset` the rounds count from 1 again, under the same PR."""
        at = "2026-09-01T10:00:00+0800"
        self.history(
            [
                row("o/a", "x", 1, at, "1.0.0", "needs_action", "CHANGES_REQUESTED"),
                row("o/a", "x", 1, at, "1.0.0", "merged", "PASS"),
                row("o/a", "y", 2, at, "1.0.0", "merged", "PASS", rounds=2, fixes=1),
            ]
        )
        cells = dict(table(self.stats("--by", "month")))["2026-09"]
        self.assertEqual((cells["runs"], cells[CHANGES], cells[FAILED]), ("2", "1/1", "0/1"))


class Unreadable(StatsCase):
    def test_unknown_groups_come_last(self):  # AC-4
        good = "2026-09-01T10:00:00+0800"
        dates = [None, "soon", "2026-13-01T10:00:00+0800", 12345, ["x"], good, "2025-12-01"]
        rows = [
            row("o/a", "d%d" % i, i, at, "1.0.0", "merged", "PASS")
            for i, at in enumerate(dates, start=1)
        ]
        del rows[0]["at"]
        self.history(rows)
        found = table(self.stats("--by", "month"))
        self.assertEqual([label for label, _ in found], ["2025-12", "2026-09", "(unknown)"])
        self.assertEqual(found[-1][1]["runs"], "5")

        versions = [None, "", "junk", ["x"], "0.10.0", "0.9.0", "1.0.0", "0.10.1", "0.2.0"]
        rows = [
            row("o/a", "v%d" % i, i, good, version, "merged", "PASS")
            for i, version in enumerate(versions, start=1)
        ]
        del rows[0]["revali_version"]
        self.history(rows)
        found = table(self.stats("--by", "version"))
        self.assertEqual(
            [label for label, _ in found],
            ["0.2.0", "0.9.0", "0.10.0", "0.10.1", "1.0.0", "(unknown)"],
        )
        self.assertEqual(found[-1][1]["runs"], "4")

    def test_since_leaves_out_what_has_no_date_and_says_how_many(self):  # AC-5
        bad = [
            row("o/a", "b%d" % i, 10 + i, at, "1.0.0", "merged", "PASS")
            for i, at in enumerate((None, "soon", "2026-02-30T10:00:00+0800"))
        ]
        self.history(HISTORY + bad)
        text = self.stats("--since", "2026-09-01")
        self.assertIn("history rows: 6, pipelines: 4", text)
        said = [line for line in text.splitlines() if "left out" in line or "date" in line]
        self.assertTrue(any("3" in line.split() for line in said), text)


class Filters(StatsCase):
    def setUp(self):
        super().setUp()
        self.history(HISTORY)

    def test_since_goes_by_the_first_row_and_the_date_as_written(self):  # AC-5
        for day, pipelines in (
            ("2026-08-30", 5),  # the day itself is in
            ("2026-08-31", 4),  # x has later rows in range and is out whole
            ("2026-09-03", 4),  # y started on the 3rd as written, the 2nd in UTC
            ("2026-09-04", 3),
            ("2026-10-01", 1),
        ):
            with self.subTest(since=day):
                self.assertIn("pipelines: %d\n" % pipelines, self.stats("--since", day))
        self.assertEqual(
            self.labels("--by", "month", "--since", "2026-08-31"), ["2026-09", "2026-10"]
        )

    def test_every_number_covers_only_what_is_kept(self):  # AC-5, AC-7
        text = self.stats("--since", "2026-09-01")
        self.assertIn("2026-09-01", text)  # the filter is named
        self.assertIn("history rows: 6, pipelines: 4\n", text)
        cells = dict(table(text))
        self.assertEqual((cells["o/a"]["runs"], cells["o/a"]["cost"]), ("2", "$2.00"))
        self.assertEqual(cells["o/a"]["fallback"], "0")
        below = under_table(text)
        self.assertIn("models seen: m1 (4)", below)
        self.assertIn("last verdicts: - 1, NEEDS_INFO 1, PASS 2", below)
        self.assertIn("issues opened: 0", below)

    def test_repo_without_regard_to_case_and_combined(self):  # AC-6, AC-7
        for name in ("o/b", "O/B"):
            with self.subTest(repo=name):
                text = self.stats("--repo", name)
                self.assertEqual([label for label, _ in table(text)], ["o/b"])
                self.assertIn("history rows: 2, pipelines: 2\n", text)
                self.assertIn("last verdicts: NEEDS_INFO 1, PASS 1", under_table(text))
        text = self.stats("--repo", "O/A", "--since", "2026-09-01", "--by", "version")
        self.assertEqual(
            [(label, cells["runs"]) for label, cells in table(text)],
            [("0.9.0", "1"), ("0.10.0", "1")],
        )
        self.assertIn("o/a", text.lower())
        self.assertIn("2026-09-01", text)
        self.assertIn("models seen: m1 (2)", under_table(text))

    def test_nothing_left(self):  # AC-6
        for argv in (
            ["--repo", "o/none"],
            ["--since", "2030-01-01"],
            ["--repo", "o/b", "--since", "2026-10-01"],
            ["--by", "month", "--repo", "o/none"],
        ):
            with self.subTest(argv=argv):
                text = self.stats(*argv)
                self.assertIn("no runs match", text.lower())
                self.assertNotIn("|", text)


class Command(StatsCase):
    def setUp(self):
        super().setUp()
        self.history(HISTORY)

    def snapshot(self):
        found = {}
        for root, _, names in os.walk(self.home):
            for name in names:
                path = os.path.join(root, name)
                with open(path, "rb") as fh:
                    found[path] = fh.read()
        return found

    def test_nothing_is_written(self):  # AC-8
        before = self.snapshot()
        self.stats("--by", "month", "--since", "2026-09-01", "--repo", "o/a")
        self.stats("--by", "version")
        self.stats()
        self.assertEqual(self.snapshot(), before)

    def test_usage_errors(self):  # AC-2, AC-5, and the empty --repo change.md describes
        self.stats("--by", "month", "--since", "2024-02-29")  # a real date, in a leap year
        bad_dates = ("2026-02-29", "2026-13-01", "2026-9-1", "20260901", "yesterday", "")
        bad = [["--by", "week"], ["--by", ""], ["--repo", ""], ["--repo", " "]]
        for argv in bad + [["--since", day] for day in bad_dates]:
            with self.subTest(argv=argv):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    code, out = run_cli(["stats"] + argv)
                self.assertEqual(code, 2, out)
                self.assertIn("argument %s" % argv[0], err.getvalue())

    def test_help_describes_each_option(self):  # AC-9
        code, out = run_cli(["stats", "--help"])
        self.assertEqual(code, 0, out)
        options = out.split("--help", 1)[1]
        for option, word in (("--by", "month"), ("--since", "date"), ("--repo", "repository")):
            with self.subTest(option=option):
                self.assertIn(option, options)
                described = options.split(option, 1)[1].split("\n  --", 1)[0]
                self.assertIn(word, described)
                self.assertGreater(len(described.split()), 4, described)
