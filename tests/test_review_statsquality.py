"""Reviewer acceptance tests for feature/stats-quality: what `revali stats --quality`,
`--by model` and `--by kind` print for a history file the test writes (AC-1, AC-2, AC-3, AC-9,
AC-10, AC-11).

All through the command line. On the base branch `--quality` and the two values of `--by` are
usage errors (exit 2)."""

import json
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

from tests.helpers import run_cli

ONE_ROUND = "passed in one round"
CAUSES = "failed validations by cause"
UNTESTED = "criteria without a test"
PER_LINE = "test lines per code line"
PER_AC = "reviewer test lines per criterion"
ESCAPED = "escaped bugs"
COLUMNS = ["runs", ONE_ROUND, CAUSES, UNTESTED, PER_LINE, PER_AC, ESCAPED]
MEASURED = COLUMNS[2:]  # what only rows of this version hold
NEW_FIELDS = (
    "kind",
    "failed_causes",
    "acs",
    "acs_untested",
    "code_lines",
    "test_lines",
    "reviewer_test_lines",
    "escaped_from",
    "found_by",
    "ac_gap",
)


def old(pr, stage="merged", verdict="PASS", rounds=1, repo="o/a", **extra):
    """A row with the fields from before this change."""
    out = {
        "repo": repo,
        "branch": "b%d" % pr,
        "base": "main",
        "stage": stage,
        "exit": 0,
        "rounds": rounds,
        "fixes": rounds - 1,
        "last_verdict": verdict,
        "cost_usd": 1.0,
        "models": ["m-a"],
        "fallback": False,
        "pr": pr,
        "issues": 0,
        "at": "2026-12-01T10:00:00+0800",
        "revali_version": "1.2.0",
    }
    out.update(extra)
    return out


def ready(pr, acs=5, untested=0, code=10, tests=10, mine=5, kind="feature", **extra):
    """The row of a run of this version that reached ready to merge."""
    fields = {
        "stage": "ready_to_merge",
        "kind": kind,
        "acs": acs,
        "acs_untested": untested,
        "code_lines": code,
        "test_lines": tests,
        "reviewer_test_lines": mine,
    }
    return old(pr, **{**fields, **extra})


def table(text):
    """{first cell: {column: cell}} of the only table in the output."""
    lines = [line for line in text.splitlines() if line.startswith("|")]
    cells = [[c.strip() for c in line.strip("|").split("|")] for line in lines]
    return {c[0]: dict(zip(cells[0][1:], c[1:], strict=True)) for c in cells[2:]}


def below(text):
    lines = text.splitlines()
    last = max(i for i, line in enumerate(lines) if line.startswith("|"))
    return "\n".join(lines[last + 1 :])


class StatsCase(unittest.TestCase):
    """`stats` needs no repository, only the user directory with the history in it."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="revali stats ")
        self.addCleanup(shutil.rmtree, self.home)
        patch = mock.patch.dict(os.environ, {"REVALI_HOME": self.home})
        patch.start()
        self.addCleanup(patch.stop)

    def history(self, *rows):
        path = os.path.join(self.home, "history.jsonl")
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in rows)

    def stats(self, *argv):
        code, out = run_cli(["stats"] + list(argv))
        self.assertEqual(code, 0, out)
        return out

    def quality(self, *argv):
        return table(self.stats("--quality", *argv))


class Table(StatsCase):
    def test_columns_and_figures_per_repository(self):  # AC-1, AC-10
        self.history(
            old(1, "needs_action", "FAIL", kind="feature", failed_causes=["test", "env"]),
            ready(1, acs=4, untested=1, code=200, tests=300, mine=60, rounds=2),
            old(1, rounds=2),
            ready(2, acs=6, untested=2, code=100, tests=30, mine=20),
            old(2),
            old(3, repo="o/b"),
        )
        found = self.quality()
        self.assertEqual(list(found), ["o/a", "o/b"])
        self.assertEqual(list(found["o/a"]), COLUMNS)
        new = found["o/a"]
        self.assertEqual((new["runs"], new[ONE_ROUND]), ("2", "1/2"))
        for part in ("test 1", "code 0", "env 1", "unknown 0"):
            self.assertIn(part, new[CAUSES])
        self.assertEqual(new[UNTESTED], "3/10")
        self.assertEqual(new[PER_LINE], "1.1")  # 330 / 300
        self.assertEqual(new[PER_AC], "8.0")  # 80 / 10
        self.assertEqual(new[ESCAPED], "0/2")
        # a repository with only old rows: no data, not zero
        self.assertEqual((found["o/b"]["runs"], found["o/b"][ONE_ROUND]), ("1", "1/1"))
        self.assertEqual([found["o/b"][name] for name in MEASURED], ["-"] * len(MEASURED))

    def test_one_round_of_what_reached_ready_to_merge(self):  # AC-2, on old rows
        self.history(
            old(1, "ready_to_merge"),
            old(1),
            old(2, "ready_to_merge"),  # ready, not merged yet
            old(3, "needs_action", "CHANGES_REQUESTED"),
            old(3, "ready_to_merge", rounds=2),
            old(4, "needs_action", "CHANGES_REQUESTED"),  # never got there
            old(5, "error", "", rounds=0),
            old(6, "ready_to_merge"),  # ready after one round, then reviewed once more
            old(6, rounds=2),
        )
        self.assertEqual(self.quality()["o/a"][ONE_ROUND], "2/4")
        self.history(old(4, "needs_action", "CHANGES_REQUESTED"))
        self.assertEqual(self.quality()["o/a"][ONE_ROUND], "-")

    def rounds(self):
        """The one-round cell, and the number of review rounds the causes come from."""
        cells = self.quality()["o/a"]
        return cells[ONE_ROUND], int(re.search(r"([0-9]+) rounds?", cells[CAUSES]).group(1))

    def test_rounds_before_a_restart_count(self):  # AC-2
        """`rounds` of a row starts again at 1 after a rebase or `revali reset`."""
        sent_back = old(1, "needs_action", "CHANGES_REQUESTED", kind="feature")
        refused = old(1, "error", "", rounds=0)
        for name, rows in (
            ("sent back, then passed", [sent_back, ready(1, cost_usd=2.0)]),
            ("ready, rebased, ready again", [ready(1), ready(1, cost_usd=2.0)]),
            ("refused in between", [sent_back, refused, ready(1, cost_usd=2.0)]),
        ):
            for last in ([], [old(1, cost_usd=2.0)]):  # not merged yet, and merged
                with self.subTest(name, merged=bool(last)):
                    self.history(*rows, *last)
                    self.assertEqual(self.rounds(), ("0/1", 2))

    def test_a_stopped_session_is_no_round(self):  # AC-2
        """A Reviewer session that hit its usage limit, say, costs money and ends no round: the
        row keeps the rounds and the verdict of the round before it."""
        with self.subTest("before the second round"):
            self.history(
                old(1, "needs_action", "CHANGES_REQUESTED", kind="feature"),
                old(1, "error", "CHANGES_REQUESTED", exit=1, cost_usd=1.4),
                ready(1, rounds=2, cost_usd=2.4),
            )
            self.assertEqual(self.rounds(), ("0/1", 2))
        with self.subTest("after the only round, then merged on GitHub"):
            self.history(
                ready(1),
                old(1, "error", "PASS", exit=1, cost_usd=1.4),
                old(1, cost_usd=1.4, merged_outside=True),
            )
            self.assertEqual(self.rounds(), ("1/1", 1))

    def test_an_approved_round_that_was_never_validated(self):  # AC-2
        """The next run continues it for nothing, or reviews anew when the branch was rewritten:
        then it pays for a round 1 of its own."""
        approved = old(1, "error", "APPROVE", exit=1, kind="feature")
        for name, cost, expected in (
            ("continued", 1.0, ("1/1", 1)),
            ("reviewed anew", 2.0, ("0/1", 2)),
        ):
            with self.subTest(name):
                self.history(approved, ready(1, cost_usd=cost), old(1, cost_usd=cost))
                self.assertEqual(self.rounds(), expected)

    def test_wrong_types_print_as_no_data(self):  # AC-10
        fields = [name for name in NEW_FIELDS if name != "failed_causes"]
        for bad in (None, -1, 2.5, True, ["x"], {"a": 1}):
            with self.subTest(bad=bad):
                self.history(old(1, failed_causes=bad, **dict.fromkeys(fields, bad)))
                for argv in ([], ["--by", "model"], ["--by", "kind"]):
                    (cells,) = self.quality(*argv).values()
                    self.assertEqual((cells["runs"], cells[ONE_ROUND]), ("1", "1/1"))
                    self.assertEqual([cells[n] for n in MEASURED], ["-"] * len(MEASURED))
                self.stats()
        # a good pull request number beside values that say nothing
        self.history(ready(1), old(1), ready(2, escaped_from=1, found_by=5, ac_gap="x"), old(2))
        self.assertEqual(self.quality()["o/a"][ESCAPED], "1/2")


class Groups(StatsCase):
    def test_by_model_and_by_kind(self):  # AC-3
        self.history(
            old(1, "error", "", rounds=0, models=[]),  # stopped before its first round
            old(1, "needs_action", "CHANGES_REQUESTED", models=["m-b"]),
            ready(1, rounds=2, models=["m-b", "m-a"], kind="fix"),
            ready(2, models=["m-a"], kind="docs"),
            old(3, models=[]),
        )
        for argv in ([], ["--quality"]):
            with self.subTest(argv=argv):
                found = table(self.stats("--by", "model", *argv))
                self.assertEqual(sorted(found), ["(unknown)", "m-a", "m-b"])
                self.assertEqual([cells["runs"] for cells in found.values()], ["1"] * 3)
                found = table(self.stats("--by", "kind", *argv))
                self.assertEqual(sorted(found), ["(unknown)", "docs", "fix"])
                self.assertEqual([cells["runs"] for cells in found.values()], ["1"] * 3)
        by_model = self.quality("--by", "model")
        self.assertEqual(by_model["m-b"][ONE_ROUND], "0/1")
        self.assertEqual(by_model["m-a"][ONE_ROUND], "1/1")


class EscapedBugs(StatsCase):
    def test_counted_where_the_bug_came_in_once_the_fix_is_merged(self):  # AC-9
        fix = ready(2, kind="fix", escaped_from=1, found_by="user", ac_gap=True)
        self.history(ready(1), old(1), fix)
        self.assertEqual(self.quality("--by", "kind")["feature"][ESCAPED], "0/1")
        self.history(ready(1), old(1), fix, old(2))
        found = self.quality("--by", "kind")
        self.assertEqual(found["feature"][ESCAPED], "1/1")
        self.assertEqual(found["fix"][ESCAPED], "0/1")

    def test_a_field_taken_out_before_the_merge_does_not_count(self):  # AC-7, AC-9
        named = ready(2, kind="fix", escaped_from=1, found_by="user", ac_gap=True)
        self.history(ready(1), old(1), named, ready(2, kind="fix", rounds=2), old(2, rounds=2))
        text = self.stats("--quality", "--by", "kind")
        self.assertEqual(table(text)["feature"][ESCAPED], "0/1")
        self.assertEqual(below(text).strip(), "")

    def test_an_unknown_pull_request_is_counted_below(self):  # AC-9
        self.history(ready(1), old(1))
        plain = self.stats("--quality")
        self.history(ready(1), old(1), ready(2, kind="fix", escaped_from=77), old(2))
        text = self.stats("--quality")
        self.assertEqual(table(text)["o/a"][ESCAPED], "0/2")
        said = [line for line in below(text).splitlines() if line.strip()]
        self.assertTrue(any("1" in line.split() for line in said), text)
        self.assertEqual(below(plain).strip(), "")

    def test_the_same_number_in_another_repository_is_another_one(self):  # AC-9
        self.history(
            ready(1),
            old(1),
            ready(2, kind="fix", escaped_from=1, repo="o/b"),
            old(2, repo="o/b"),
        )
        found = self.quality()
        self.assertEqual((found["o/a"][ESCAPED], found["o/b"][ESCAPED]), ("0/1", "0/1"))


class WithoutTheOption(StatsCase):
    def test_the_new_fields_change_nothing(self):  # AC-11
        rows = [
            old(1, "needs_action", "FAIL", kind="fix", failed_causes=["code"]),
            ready(1, rounds=2, kind="fix", escaped_from=3, found_by="ci", ac_gap=False),
            old(1, rounds=2),
            ready(2),
            old(2),
        ]
        bare = [{k: v for k, v in r.items() if k not in NEW_FIELDS} for r in rows]
        for argv in ([], ["--by", "month"], ["--by", "version"], ["--repo", "o/a"]):
            with self.subTest(argv=argv):
                self.history(*rows)
                new = self.stats(*argv)
                self.assertNotEqual(self.stats("--quality", *argv), new)
                self.history(*bare)
                self.assertEqual(self.stats(*argv), new)
                self.assertNotIn(ONE_ROUND, new)


if __name__ == "__main__":
    unittest.main()
