"""Reviewer acceptance tests for feature/stats-quality: the front matter of a fix for a bug an
earlier pull request brought in (AC-7, AC-8), from change.md over the history row to the table
once the fix is merged (AC-9).

On the base branch preflight ignores the three fields and the row does not hold them."""

import json
import os
import unittest

from revali.state import read_history
from tests.helpers import RepoCase, claude_entry, run_cli

CHANGE = ".revali/feature__mul/change.md"
FOUND_BY = ("user", "author", "ci", "review", "audit", "other")


class FieldCase(RepoCase):
    def setUp(self):
        super().setUp()
        self.original = self.read(CHANGE)
        self.assertEqual(self.original.splitlines()[2], "kind: feature")

    def front(self, kind, *lines):
        """change.md with `lines` after its `kind:`, so the first of them is line 4."""
        text = "\n".join(["kind: " + kind] + list(lines))
        self.write(CHANGE, self.original.replace("kind: feature", text, 1))

    def history(self):
        return os.path.join(self.home, "history.jsonl")

    def refused(self, line):
        """What preflight says about the field `line` gives, after it stopped with exit 2."""
        code, out = run_cli(["preflight"])
        self.assertEqual(code, 2, out)
        said = [x for x in out.splitlines() if line.split(":")[0] in x]
        self.assertTrue(said, out)
        self.assertIn("line 4", said[0])
        return said[0]


class Preflight(FieldCase):
    def test_another_value_stops_with_exit_2(self):  # AC-8
        for line, accepted in (
            ("escaped_from: 12", ["#"]),
            ("escaped_from: #abc", ["#"]),
            ("escaped_from: #12, #13", ["#"]),
            ("found_by: customer", FOUND_BY),
            ("ac_gap: maybe", ["yes", "no"]),
        ):
            with self.subTest(line=line):
                self.front("fix", line)
                said = self.refused(line)
                for value in accepted:
                    self.assertIn(value, said)

    def test_another_kind_stops_with_exit_2(self):  # AC-8
        for line in ("escaped_from: #12", "found_by: ci", "ac_gap: no"):
            with self.subTest(line=line):
                self.front("feature", line)
                self.assertIn("fix", self.refused(line))


class FromChangeToTable(FieldCase):
    def escaped(self):
        """{kind: the escaped bugs cell} and the whole output."""
        code, out = run_cli(["stats", "--quality", "--by", "kind"])
        self.assertEqual(code, 0, out)
        lines = [ln.strip("|").split("|") for ln in out.splitlines() if ln.startswith("|")]
        at = [c.strip() for c in lines[0]].index("escaped bugs")
        return {c[0].strip(): c[at].strip() for c in lines[2:]}, out

    def test_a_merged_fix_counts_for_the_pull_request_it_names(self):  # AC-7, AC-9
        os.environ["REVALI_POLL_SECONDS"] = "0.01"
        earlier = {
            "repo": "me/sample",
            "branch": "feature/earlier",
            "pr": 3,
            "stage": "merged",
            "rounds": 1,
            "fixes": 0,
            "last_verdict": "PASS",
            "cost_usd": 1.0,
            "models": ["m"],
            "kind": "feature",
            "at": "2026-12-01T10:00:00+0800",
        }
        with open(self.history(), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(earlier) + "\n")
        self.front("fix", "escaped_from: #3", "found_by: audit", "ac_gap: yes")
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, 0, out)
        row = read_history(self.history())[-1]
        self.assertEqual(row["kind"], "fix")
        self.assertEqual(str(row["escaped_from"]).lstrip("#"), "3")
        self.assertEqual(row["found_by"], "audit")
        self.assertIn(row["ac_gap"], (True, "yes"))
        self.assertEqual(self.escaped()[0]["feature"], "0/1")  # the fix is not merged yet
        code, out = run_cli(["merge"])
        self.assertEqual(code, 0, out)
        found, out = self.escaped()
        self.assertEqual(found, {"feature": "1/1", "fix": "0/1"})
        self.assertIn("audit 1", out)

    def test_each_field_is_optional(self):  # AC-7
        self.front("fix", "found_by: user")
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, 0, out)
        row = read_history(self.history())[-1]
        self.assertEqual(row["found_by"], "user")
        self.assertNotIn("escaped_from", row)
        self.assertNotIn("ac_gap", row)


if __name__ == "__main__":
    unittest.main()
