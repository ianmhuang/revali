"""feature/merge-with-convention-lows: the hint after a first round that passed and left only
low findings about conventions (AC-1 to AC-6).

The fixture's src/calc.py has 13 lines: `return a + b` is line 5."""

import os
import unittest

from revali import EXIT_ACTION, EXIT_OK
from revali.state import State
from tests.helpers import RepoCase, approve_response, claude_entry, git, run_cli
from tests.test_validate import diagnosis


def finding(fid, line, sev="low", kind="convention"):
    return {
        "id": fid,
        "file": "src/calc.py",
        "line": line,
        "severity": sev,
        "kind": kind,
        "text": "%s wording" % fid,
        "suggestion": "",
    }


def hint_lines(out):
    return [line.strip() for line in out.splitlines() if line.strip().startswith("hint:")]


class HintCase(RepoCase):
    def run_once(self, findings, *later, expect=EXIT_OK, write_tests=True, **answer):
        data = approve_response(findings=findings, **answer)
        self.claude(claude_entry(data, write_tests=write_tests), *later)
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, expect, out)
        return out

    def state(self):
        return State.load(self.rdir())

    def assert_no_hint(self, out):
        self.assertEqual(hint_lines(out), [], out)
        self.assertNotIn("hint:", self.state().message)


class FirstRoundPassed(HintCase):
    def test_the_hint_and_what_it_leaves_alone(self):
        out = self.run_once([finding("F1", 13), finding("F2", 0)])
        self.assertIn("READY TO MERGE", out)
        lines = hint_lines(out)
        self.assertEqual(len(lines), 1, out)  # AC-1
        self.assertIn("convention", lines[0])
        self.assertIn("merged as it is", lines[0])
        self.assertIn("answered", lines[0])
        self.assertIn(os.path.join(self.rdir(), "response-1.md"), lines[0])

        for command in (["wait", "--timeout", "1s"], ["status"]):  # AC-2
            with self.subTest(command=command[0]):
                code, said = run_cli(command)
                self.assertEqual(code, EXIT_OK, said)
                short = [line for line in said.splitlines() if "hint:" in line]
                self.assertEqual(len(short), 1, said)
                self.assertIn("convention", short[0])
                self.assertIn("merged", short[0])

        state = self.state()  # AC-6: the outcome of an approved and validated round
        self.assertEqual((state.stage, state.last_exit), ("ready_to_merge", EXIT_OK))
        self.assertEqual([r["verdict"] for r in state.rounds], ["APPROVE"])
        self.assertEqual(state.fixes, 0)
        self.assertFalse(state.fix_due)
        self.assertEqual(state.validated_sha, git(["rev-parse", "HEAD"], self.repo).strip())
        # AC-6: the answers are the author's duty, `revali merge` does not ask for them
        self.assertFalse(os.path.exists(os.path.join(self.rdir(), "response-1.md")))
        code, merged = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, merged)
        merges = [c for c in self.fake_calls("gh") if c["argv"][:2] == ["pr", "merge"]]
        self.assertEqual(len(merges), 1)

    def test_the_two_hints_can_be_told_apart(self):
        first = hint_lines(self.run_once([finding("F1", 5)]))
        self.assertEqual(len(first), 1)
        self.assertNotIn("last fix", first[0])

        text = self.read("src/calc.py")
        self.assertIn("    return a + b\n", text)
        self.write("src/calc.py", text.replace("    return a + b\n", "    return b + a\n", 1))
        self.commit_all("swap the operands of add")
        resolved = [{"id": "F1", "status": "resolved", "note": "fixed"}]
        out = self.run_once([finding("F2", 5)], write_tests=False, previous_findings=resolved)
        second = hint_lines(out)  # AC-5: round 2 gets the older hint, and only that one
        self.assertEqual(len(second), 1, out)
        self.assertIn("last fix", second[0])
        self.assertIn("round 2", second[0])
        self.assertIn("response-2.md", second[0])
        self.assertNotIn("convention", second[0])
        message = self.state().message
        self.assertIn("consider stopping", message)
        self.assertNotIn("convention", message)


class NoHint(HintCase):
    def test_a_low_correctness_finding_among_them(self):
        self.assert_no_hint(
            self.run_once([finding("F1", 5), finding("F2", 13, kind="correctness")])
        )  # AC-3

    def test_a_low_security_finding_among_them(self):
        self.assert_no_hint(
            self.run_once([finding("F1", 5), finding("F2", 13, kind="security")])
        )  # AC-3

    def test_a_medium_convention_finding_among_them(self):
        out = self.run_once([finding("F1", 5), finding("F2", 13, sev="medium")])
        self.assertIn("READY TO MERGE", out)
        self.assert_no_hint(out)  # AC-3

    def test_no_findings(self):
        self.assert_no_hint(self.run_once([]))  # AC-4

    def test_a_failed_validation(self):
        self.runner_scenario(
            {
                "default": 0,
                "results": {"validate-r1": {"new_test": 1}},
                "outputs": {"validate-r1": {"new_test": "AssertionError: 12 != 7"}},
            }
        )
        out = self.run_once(
            [finding("F1", 5)],
            claude_entry(diagnosis(), write_tests=False, model="claude-opus-5", cost=0.2),
            expect=EXIT_ACTION,
        )
        self.assertIn("FAILED", out)
        self.assert_no_hint(out)  # AC-1: only when the validation passes


if __name__ == "__main__":
    unittest.main()
