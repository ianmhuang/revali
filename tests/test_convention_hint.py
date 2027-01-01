"""The hint after a first round that passed and left only low findings about conventions: the
branch can be merged as it is once each is answered."""

import os
import unittest

from revali import EXIT_ACTION, EXIT_OK, stophint
from revali.state import State
from tests.helpers import ROOT, RepoCase, approve_response, claude_entry, run_cli
from tests.test_stop_hint import finding

LONG = "hint: the %d low finding(s) of round 1 are all about conventions; "
SHORT = "hint: %d low convention finding(s), can be merged once answered"


def state_of(*rounds):
    return State(rounds=[{"round": i, "data": {"findings": f}} for i, f in enumerate(rounds, 1)])


class WhichRounds(unittest.TestCase):
    def ids(self, *rounds):
        return [f["id"] for f in stophint.convention_lows(state_of(*rounds))]

    def test_only_low_convention_findings_of_round_one(self):
        low, other = finding("F1", 3), finding("F2", 0)
        self.assertEqual(self.ids([low, other]), ["F1", "F2"])
        self.assertEqual(self.ids([]), [])
        self.assertEqual(self.ids(), [])
        for kind, severity in (
            ("correctness", "low"),
            ("security", "low"),
            ("convention", "medium"),
            ("convention", "high"),
        ):
            with self.subTest(kind=kind, severity=severity):
                self.assertEqual(self.ids([low, finding("F2", 3, sev=severity, kind=kind)]), [])

    def test_a_later_round_has_none(self):
        self.assertEqual(self.ids([], [finding("F1", 3)]), [])


class Ready(RepoCase):
    def first_round(self, *findings, expect=EXIT_OK, **kw):
        self.claude(claude_entry(approve_response(findings=list(findings), **kw)))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, expect, out)
        return out

    def test_the_summary_wait_and_status_say_it(self):
        out = self.first_round(finding("F1", 13), finding("F2", 0))
        self.assertIn("READY TO MERGE", out)
        hint = next(line for line in out.splitlines() if "hint:" in line)
        self.assertIn(LONG % 2, hint)
        self.assertIn("the branch can be merged as it is once each is answered in ", hint)
        self.assertIn("response-1.md", hint)
        self.assertNotIn("the last fix", hint)
        state = State.load(self.rdir())
        self.assertEqual(state.message, "validation 1 passed; " + SHORT % 2)
        self.assertEqual((state.stage, state.last_exit), ("ready_to_merge", EXIT_OK))
        for command in (["wait", "--timeout", "1s"], ["status"]):
            code, said = run_cli(command)
            self.assertEqual(code, EXIT_OK, said)
            self.assertIn(SHORT % 2, said)

    def test_changes_requested_has_no_such_hint(self):
        out = self.first_round(finding("F1", 13), expect=EXIT_ACTION, verdict="CHANGES_REQUESTED")
        self.assertNotIn("hint:", out)


class Skill(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "skill", "SKILL.md"), encoding="utf-8") as fh:
            self.text = " ".join(fh.read().split())

    def test_an_authorized_item_goes_on_at_this_hint_only(self):
        self.assertIn("`hint:` line about conventions", self.text)
        self.assertIn("merge without asking", self.text)
        self.assertIn(
            "5. revali passed with a `hint:` line about the last fix: give your verdict on each "
            "low finding.",
            self.text,
        )

    def test_where_an_open_finding_goes(self):
        for said in (
            # review-1 F1: a wontfix too, or nobody hears of it
            "write every finding you did not fix, a wontfix with its reason included, into the "
            "project's progress file as something the next item must do",
            "When there is no such file, name them all to the user",
            # review-1 F2: a tracked file would hold the merge back
            "After the merge, and not on the reviewed branch",
            "Before a release",
        ):
            self.assertIn(said, self.text)

    def test_a_changed_branch_needs_another_round(self):
        self.assertIn("A branch changed after its review needs another round", self.text)


if __name__ == "__main__":
    unittest.main()
