"""revali's comments on the PR: what a reader needs is visible, the rest is in one block."""

import unittest

from revali import review, validate
from revali.runners import RunReport, StepResult

STATE_DIR = ".revali"
NOTE = "the reviewer's own words"
IDS = ["AC-1", "AC-2", "AC-3"]


def answer(**more):
    data = {"verdict": "APPROVE", "summary": "all good"}
    for key in (
        "questions",
        "findings",
        "previous_findings",
        "scope_mismatch",
        "dependencies_changed",
        "test_changes",
        "tests",
        "not_testable",
        "suggestions",
    ):
        data[key] = []
    data.update(more)
    return data


FULL = answer(
    verdict="CHANGES_REQUESTED",
    questions=["why? " + NOTE],
    findings=[
        {
            "id": "F3",
            "severity": "high",
            "kind": "correctness",
            "file": "src/a.py",
            "line": 3,
            "text": NOTE,
            "suggestion": "better: " + NOTE,
        }
    ],
    previous_findings=[
        {"id": "F1", "status": "resolved", "note": NOTE},
        {"id": "F2", "status": "unresolved", "note": NOTE},
        {"id": "F4", "status": "accepted", "note": NOTE},
    ],
    scope_mismatch=[NOTE],
    dependencies_changed=[
        {"file": "good.txt", "justified": True, "reason": NOTE},
        {"file": "bad.txt", "justified": False, "reason": NOTE},
    ],
    test_changes=[
        {"file": "tests/good.py", "justified": True, "reason": NOTE},
        {"file": "tests/bad.py", "justified": False, "reason": NOTE},
    ],
    tests=[{"path": "tests/new.py", "covers": ["AC-1"], "purpose": NOTE, "expected": NOTE}],
    not_testable=[{"ac": "AC-2", "reason": NOTE}],
    suggestions=[NOTE, NOTE],
)


def comment(data, full, kind="feature", gaps=(), number=2):
    verdict, reasons = review.compute_verdict(data, list(gaps), True)
    outcome = review.RoundOutcome(
        round_no=number,
        verdict=verdict,
        reasons=reasons,
        data=data,
        model_actual="claude-opus-5",
        cost=0.5,
        gaps=list(gaps),
        meta={"tool": "revali", "round": number, "engine": "claude"},
    )
    return review.render_review_comment(outcome, IDS, kind, STATE_DIR, full=full)


def parts(text):
    """(what is visible, what is in the block)."""
    if "<details>" not in text:
        return text, ""
    before, rest = text.split("<details>", 1)
    inside, after = rest.split("</details>", 1)
    return before + after, inside


class ReviewComment(unittest.TestCase):
    def test_what_is_open_is_visible(self):
        for full in (True, False):
            with self.subTest(full=full):
                seen, folded = parts(comment(FULL, full, gaps=["AC-3"]))
                for text in (
                    "# Review round 2: CHANGES_REQUESTED",
                    "model: claude-opus-5, cost: $0.50",
                    "## Blocking",
                    "## Findings",
                    "F3",
                    "`src/a.py:3`",
                    "- F2: unresolved",
                    "- F4: accepted",
                    "`tests/bad.py`: NOT justified",
                    "`bad.txt`: NOT justified",
                    "- AC-3: **uncovered**",
                ):
                    self.assertIn(text, seen)
                    self.assertNotIn(text, folded)
                for text in (
                    "- F1: resolved",
                    "`tests/good.py`: justified",
                    "`good.txt`: justified",
                    "`tests/new.py` covers AC-1",
                    "- AC-2: no new test",
                ):
                    self.assertIn(text, folded)
                    self.assertNotIn(text, seen)
                self.assertIn("- AC-1: ", folded)
                self.assertRegex(folded, r"^\n<summary><b>.+</b></summary>\n\n")
                self.assertNotIn("not testable", seen + folded)

    def test_the_full_text_has_the_words_in_their_place(self):
        seen, folded = parts(comment(FULL, True, gaps=["AC-3"]))
        for text in (
            "all good",
            "- why? " + NOTE,
            "  - suggestion: better: " + NOTE,
            "- F2: unresolved " + NOTE,
            "## Scope mismatch\n\n- " + NOTE,
            "`bad.txt`: NOT justified (%s)" % NOTE,
        ):
            self.assertIn(text, seen)
        for text in (
            "- F1: resolved " + NOTE,
            "`good.txt`: justified (%s)" % NOTE,
            "- AC-2: no new test: " + NOTE,
            "## Follow-up suggestions (not required)\n\n- " + NOTE,
        ):
            self.assertIn(text, folded)

    def test_a_summary_has_none_of_the_reviewers_words(self):
        text = comment(FULL, False, gaps=["AC-3"])
        self.assertNotIn(NOTE, text)
        self.assertNotIn("all good", text)
        seen, folded = parts(text)
        self.assertIn("1 question(s) for the author", seen)
        self.assertIn("1 scope note(s)", seen)
        self.assertIn("- AC-2: no new test (reason in `review-2.md`)", folded)
        self.assertIn("2 follow-up suggestion(s)", folded)
        self.assertIn("Full text: `.revali/<branch>/review-2.md`", seen)
        blocking = seen.split("## Blocking")[1].split("## Findings")[0]
        for text in ("F3 [high correctness]", "tests/bad.py", "bad.txt", "AC-3"):
            self.assertIn(text, blocking)

    def test_the_verdict_alone_asks_for_changes(self):
        data = answer(verdict="CHANGES_REQUESTED", summary=NOTE)
        self.assertIn(NOTE, comment(data, True).split("## Blocking")[1])
        text = comment(data, False)
        self.assertNotIn(NOTE, text)
        self.assertIn("review-2.md", text.split("## Blocking")[1].split("## Findings")[0])

    def test_docs_say_why_there_is_no_test(self):
        data = answer(not_testable=[{"ac": i, "reason": NOTE} for i in IDS])
        for full in (True, False):
            _, folded = parts(comment(data, full, kind="docs"))
            for i in IDS:
                self.assertIn("- %s: no new test (docs change)\n" % i, folded)

    def test_no_block_when_it_would_be_empty(self):
        for full in (True, False):
            text = comment(answer(), full, gaps=IDS)
            self.assertNotIn("<details>", text)
            self.assertEqual(text.count("**uncovered**"), 3)

    def test_the_local_file_keeps_its_wording(self):
        md = review.render_review_md(FULL, "APPROVE", [], {"round": 2}, IDS)
        self.assertIn("- AC-2: not testable (%s)" % NOTE, md)
        self.assertNotIn("<details>", md)


def outcome(result="PASS", steps=(("new_test", 0),), **more):
    report = RunReport("validate-r1", [StepResult(n, "cmd", c) for n, c in steps])
    return validate.ValidationOutcome(number=1, result=result, report=report, **more)


class ValidationComment(unittest.TestCase):
    def rendered(self, o):
        return [validate.render_comment(o, STATE_DIR, full) for full in (True, False)]

    def test_a_pass_folds_the_steps_and_shows_the_notes(self):
        for text in self.rendered(outcome(suite_note="suite not rerun", guard_note="guards ran")):
            seen, folded = parts(text)
            for note in ("## Validation 1: PASS", "suite not rerun", "guards ran"):
                self.assertIn(note, seen)
            self.assertNotIn("| new_test |", seen)
            self.assertIn("| new_test | 0 |", folded)
            self.assertRegex(folded, r"^\n<summary><b>.+</b></summary>\n\n")

    def test_several_platforms(self):
        whole = outcome()
        whole.platforms = [
            outcome(platform="linux"),
            validate.ValidationOutcome(
                number=1, result="PASS", platform="windows", skipped_reason="nothing to run: x"
            ),
        ]
        for text in self.rendered(whole):
            seen, folded = parts(text)
            self.assertEqual(text.count("<details>"), 1)
            self.assertIn("- linux: PASS", seen)
            self.assertIn("- windows: PASS, nothing to run: x", seen)
            self.assertIn("### linux: PASS\n\n| step | exit |", folded)
            self.assertNotIn("windows", folded)

    def test_a_failed_or_skipped_one_is_as_before(self):
        failed = outcome("FAIL", failed_step="new_test", section_md="the section of tests.md")
        skipped = validate.ValidationOutcome(
            number=1,
            result="PASS",
            skipped_reason="kind docs: nothing to run",
            section_md="the section of tests.md",
        )
        for o in (failed, skipped):
            full, summary = self.rendered(o)
            self.assertEqual(full, o.section_md)
            self.assertEqual(summary, validate.render_section_summary(o, STATE_DIR))
            self.assertNotIn("<details>", summary)

    def test_the_section_of_tests_md_is_not_folded(self):
        self.assertNotIn("<details>", validate.render_section(None, outcome()))


if __name__ == "__main__":
    unittest.main()
