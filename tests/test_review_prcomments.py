"""Review of feature/pr-readability: the comments revali posts on the PR.

AC-4 a review comment shows what is open and folds what is settled, in the full text and in the
summary; AC-5 the comment of a validation that passed folds its table of steps, one that failed
folds nothing; AC-6 the wording for an AC without a test, and the local files that keep theirs.

Black-box: each comment is what the fake gh received from a run."""

import unittest

from revali import EXIT_ACTION, EXIT_OK
from tests.helpers import RepoCase, approve_response, claude_entry, run_cli

WORDS = "words only the reviewer wrote"
RDIR = ".revali/feature__mul/"


def judged(good, bad):
    return [
        {"file": good, "justified": True, "reason": WORDS},
        {"file": bad, "justified": False, "reason": WORDS},
    ]


def open_and_settled():
    """An answer with something open and something settled of every kind."""
    data = approve_response(
        verdict="CHANGES_REQUESTED",
        summary=WORDS,
        findings=[
            {
                "id": "F3",
                "severity": "high",
                "kind": "correctness",
                "file": "src/calc.py",
                "line": 9,
                "text": WORDS,
                "suggestion": WORDS,
            }
        ],
        previous_findings=[
            {"id": "F1", "status": "resolved", "note": WORDS},
            {"id": "F2", "status": "unresolved", "note": WORDS},
        ],
        scope_mismatch=[WORDS],
        test_changes=judged("tests/fine.py", "tests/weaker.py"),
        dependencies_changed=judged("fine.txt", "surprise.txt"),
        not_testable=[{"ac": "AC-2", "reason": WORDS}],
        suggestions=[WORDS],
    )
    data["tests"][0].update(covers=["AC-1"], purpose=WORDS, expected=WORDS)
    return data


class CommentCase(RepoCase):
    def comments(self, *entries, wanted=EXIT_OK, **scenario):
        self.scenario(scenario)
        self.claude(*entries)
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, wanted, out)
        return [
            call["body"]
            for call in self.fake_calls("gh")
            if call["argv"][:2] == ["pr", "comment"] and "body" in call
        ]

    def split(self, text):
        """(what is visible, what is in the one collapsed block)."""
        self.assertEqual(text.count("<details>"), 1, text)
        self.assertEqual(text.count("</details>"), 1, text)
        before, rest = text.split("<details>")
        inside, after = rest.split("</details>")
        return before + after, inside


class OfAReview(CommentCase):
    def check_places(self, comment):  # AC-4
        seen, folded = self.split(comment)
        for shown in (
            "CHANGES_REQUESTED",
            "claude-opus-5",
            "$0.50",
            "F3",
            "src/calc.py:9",
            "F2",
            "tests/weaker.py",
            "surprise.txt",
        ):
            self.assertIn(shown, seen)
            self.assertNotIn(shown, folded)
        for settled in ("F1", "tests/fine.py", "`fine.txt`", "tests/test_review_mul.py", "AC-2"):
            self.assertIn(settled, folded)
            self.assertNotIn(settled, seen)
        self.assertNotIn("not testable", comment)
        return seen, folded

    def check_local_files(self):  # AC-6
        self.assertIn("- AC-2: not testable (%s)" % WORDS, self.read(RDIR + "review-1.md"))
        self.assertIn("not testable: " + WORDS, self.read(RDIR + "tests.md"))
        self.assertNotIn("<details>", self.read(RDIR + "review-1.md"))

    def test_the_full_text_on_a_private_repository(self):
        entry = claude_entry(open_and_settled())
        seen, folded = self.check_places(self.comments(entry, wanted=EXIT_ACTION)[0])
        self.assertIn(WORDS, seen)
        self.assertRegex(folded, r"AC-2: no new test\b.*" + WORDS)
        self.check_local_files()

    def test_the_summary_on_a_public_one(self):
        entry = claude_entry(open_and_settled())
        comment = self.comments(entry, wanted=EXIT_ACTION, visibility="PUBLIC")[0]
        _, folded = self.check_places(comment)
        self.assertNotIn(WORDS, comment)
        self.assertRegex(folded, r"AC-2: no new test\b.*review-1\.md")
        self.check_local_files()

    def test_an_ac_without_a_test_or_a_reason_is_visible(self):  # AC-4
        data = approve_response()
        data["tests"][0]["covers"] = ["AC-1"]
        # sent back once for the gap; the second answer lists the AC, with a blank reason
        blank = dict(data, not_testable=[{"ac": "AC-2", "reason": " "}])
        entries = (claude_entry(data), claude_entry(blank))
        sent = self.comments(*entries, wanted=EXIT_ACTION, visibility="PUBLIC")
        seen, folded = self.split(sent[0])
        self.assertIn("AC-2", seen)
        self.assertNotIn("AC-2", folded)
        self.assertIn("AC-1", folded)

    def test_a_docs_change(self):  # AC-6
        change = self.read(RDIR + "change.md").replace("kind: feature", "kind: docs")
        self.write(RDIR + "change.md", change)
        reasons = [{"ac": ac, "reason": WORDS} for ac in ("AC-1", "AC-2")]
        data = approve_response(tests=[], not_testable=reasons)
        review, validation = self.comments(claude_entry(data, write_tests=False))
        _, folded = self.split(review)
        for ac in ("AC-1", "AC-2"):
            self.assertIn(ac + ": no new test (docs change)", folded)
        self.assertNotIn("<details>", validation)  # AC-5: a skipped validation folds nothing


class OfAValidation(CommentCase):
    """AC-5"""

    def test_a_pass_folds_the_steps_only(self):
        for visibility in ("PRIVATE", "PUBLIC"):
            with self.subTest(visibility):
                sent = self.comments(claude_entry(), visibility=visibility)
                if visibility == "PUBLIC":  # the same branch again: its comments come after
                    self.assertEqual(len(sent), 4)
                seen, folded = self.split(sent[-1])
                self.assertRegex(seen, r"## Validation \d: PASS")
                self.assertIn("existing suite not rerun", seen)
                self.assertIn("| new_test | 0", folded)
                self.assertNotIn("| new_test |", seen)

    def test_a_failure_folds_nothing(self):
        self.runner_scenario({"default": 0, "results": {"validate-r1": {"new_test": 1}}})
        diagnosis = {
            "summary": WORDS,
            "cause": "code",
            "introduced_by": "branch",
            "failures": [],
            "recommendation": "fix it",
        }
        answer = claude_entry(diagnosis, write_tests=False)
        sent = self.comments(claude_entry(), answer, wanted=EXIT_ACTION)
        self.assertIn("FAIL", sent[-1])
        self.assertIn("| new_test | 1", sent[-1])
        self.assertNotIn("<details>", sent[-1])


if __name__ == "__main__":
    unittest.main()
