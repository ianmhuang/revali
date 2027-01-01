"""The text of the PR: the result line on top, the sections under it, what is collapsed, and
when a run or `revali stop` renews the line."""

import unittest
from types import SimpleNamespace
from unittest import mock

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_HUMAN, EXIT_OK, changedoc, gitops, review
from revali.pr import FOLD_END, FOLD_START, lay_out, pr_body
from revali.prtext import restated, result_line
from revali.state import State
from tests.helpers import RepoCase, approve_response, claude_entry, git, run_cli
from tests.test_gh_timeouts import HUNG
from tests.test_pipeline import finding

FRONT = "---\ntitle: Add mul\nkind: feature\n---\n\n"
GOAL = "## Goal\ng\n\n"
WHAT = "## What\nw one\n\n"
WHY = "## Why\ny\n\n"
IMPACT = "## Impact on users\nCalls to mul work.\n\n"
RELATED = "## Related\n- #207: fixes the low finding of its round 2\n\n"
HOW = "## How it was checked\nRan `make check`: 12 passed.\n\n"
HOW_OPEN = "## How it was checked\nRan `make check`.\nThe ssh host is Unverified: none at hand.\n\n"
STATUS = "## revali status\n\n| round |\n|---|\n| 1 |\n"
PASSED = {"result": "PASS", "round": 1}
FAILED = {"result": "FAIL", "round": 1}


def a_round(number=1, *severities, verdict="APPROVE"):
    found = [{"id": "F%d" % i, "severity": s} for i, s in enumerate(severities, 1)]
    return {"round": number, "verdict": verdict, "model": "m", "data": {"findings": found}}


def line_of(stage, verdict="", rounds=None, validations=(), kind="feature"):
    state = State(stage=stage, last_verdict=verdict, validations=list(validations))
    state.rounds = [a_round()] if rounds is None else rounds
    return result_line(SimpleNamespace(kind=kind), state)


class ResultLine(unittest.TestCase):
    def test_each_result_has_its_own_words(self):
        cases = (
            ("ready_to_merge", "PASS", "Ready to merge"),
            ("review", "CHANGES_REQUESTED", "Review running"),
            ("pr", "CHANGES_REQUESTED", "Review running"),
            ("validate", "APPROVE", "Validation running"),
            ("needs_action", "CHANGES_REQUESTED", "Changes requested"),
            ("needs_action", "NEEDS_INFO", "Question for the author"),
            ("needs_action", "FAIL", "Validation failed"),
            ("needs_action", "APPROVE", "The author has to act"),
            ("needs_human", "CHANGES_REQUESTED", "A human must decide"),
            ("stopped", "APPROVE", "Stopped before a result"),
            ("error", "APPROVE", "Ended by an error"),
        )
        for stage, verdict, words in cases:
            with self.subTest(stage=stage, verdict=verdict):
                line = line_of(stage, verdict)
                self.assertTrue(line.startswith("**%s. " % words), line)
                self.assertTrue(line.endswith("**"), line)
                self.assertNotIn("\n", line)

    def test_rounds_validation_and_findings_follow(self):
        rounds = [a_round(1, "high"), a_round(2, "low", "medium", "low")]
        self.assertEqual(
            line_of("ready_to_merge", "PASS", rounds, [FAILED, {"result": "PASS", "round": 2}]),
            "**Ready to merge. 2 review rounds; last validation passed; "
            "last round: 1 medium finding, 2 low findings**",
        )
        self.assertEqual(
            line_of("review"),
            "**Review running. 1 review round; not validated; last round: no findings**",
        )

    def test_a_validation_of_an_earlier_round_says_so(self):
        line = line_of("needs_action", "CHANGES_REQUESTED", [a_round(1), a_round(2)], [FAILED])
        self.assertIn("; last validation failed (after round 1); ", line)
        self.assertIn("; last validation passed; ", line_of("validate", validations=[PASSED]))

    def test_docs_run_no_tests(self):
        line = line_of("ready_to_merge", "PASS", validations=[PASSED], kind="docs")
        self.assertIn("; no tests run (docs); ", line)

    def test_none_before_the_first_round(self):
        self.assertEqual(line_of("review", rounds=[]), "")
        document = SimpleNamespace(doc=changedoc.parse(FRONT + GOAL + WHAT))
        for state in (None, State(stage="review")):
            self.assertTrue(pr_body(document, state).startswith("## What\n"))


class Layout(unittest.TestCase):
    def test_related_follows_why_whatever_the_order(self):
        for text in (
            FRONT + GOAL + HOW + IMPACT + WHAT + WHY + RELATED,
            FRONT + RELATED + WHY + GOAL + WHAT + HOW + IMPACT,
        ):
            body = lay_out(text, STATUS, "**R**")
            top, inside = body.split(FOLD_START)
            self.assertEqual(top, "**R**\n\n" + IMPACT + WHAT + WHY + RELATED)
            for folded in (FRONT, GOAL, HOW, STATUS):
                self.assertIn(folded.strip(), inside)
            self.assertTrue(body.endswith(FOLD_END + "\n"))

    def test_a_check_that_was_not_done_is_never_folded(self):
        body = lay_out(FRONT + GOAL + HOW_OPEN + WHAT + WHY, STATUS)
        self.assertTrue(body.startswith(WHAT + WHY + HOW_OPEN + FOLD_START), body)
        self.assertEqual(body.count("## How it was checked"), 1)
        # part of another word does not count
        other = HOW.replace("12 passed", "no unverifiedness")
        self.assertIn(other.strip(), lay_out(FRONT + other + WHAT, "").split(FOLD_START)[1])

    def test_the_summary_line_is_bold_and_names_the_contents(self):
        line = FOLD_START.split("\n")[1]
        self.assertRegex(line, r"^<summary><b>.+</b></summary>$")
        for named in ("goal", "acceptance criteria", "scope", "checks", "review"):
            self.assertIn(named, line.lower())
        self.assertTrue(FOLD_START.endswith("</summary>\n\n"))

    def test_nothing_to_show_first_folds_nothing(self):
        body = lay_out(FRONT + GOAL, STATUS, "**R**")
        self.assertEqual(body, "**R**\n\n" + FRONT + GOAL.strip() + "\n\n" + STATUS + "\n")

    def test_crlf(self):
        text = (FRONT + GOAL + WHAT + RELATED).replace("\n", "\r\n")
        body = lay_out(text, STATUS, "**R**")
        self.assertTrue(body.startswith("**R**\n\n## What\r\nw one\r\n\r\n## Related\r\n"), body)


class Restated(unittest.TestCase):
    """What `revali stop` makes of the text sent last."""

    BODY = "**Review running. 1 review round; not validated**\n\n## What\nx\n\nstage: `review`\n"

    def test_only_the_result_and_the_stage_change(self):
        wanted = self.BODY.replace("Review running", "Stopped before a result")
        self.assertEqual(restated(self.BODY, "stopped"), wanted.replace("`review`", "`stopped`"))

    def test_a_text_without_the_line_stays(self):
        self.assertEqual(restated("## What\n**a. b**\n", "stopped"), "")


class OnThePr(RepoCase):
    def sent(self):
        calls = self.fake_calls("gh")
        return [c["body"] for c in calls if c["argv"][:2] == ["pr", "edit"] and "body" in c]

    def results(self):
        return [b.split(". ")[0].lstrip("*") for b in self.sent() if b.startswith("**")]

    def go(self, code):
        got, out = run_cli(["run", "--foreground"])
        self.assertEqual(got, code, out)
        return out

    def first_round(self, *later):
        """Changes requested in round 1, and gh lists the PR it opened from then on."""
        asks = approve_response(verdict="CHANGES_REQUESTED", findings=[finding()])
        self.claude(claude_entry(asks))
        self.go(EXIT_ACTION)
        self.scenario({"prs_open": [{"number": 7, "url": "https://github.example/pull/7"}]})
        self.claude(*later)

    def fix(self):
        self.write("src/calc.py", self.read("src/calc.py") + "\n# fixed\n")
        self.commit_all("fix")

    def test_a_fix_cycle(self):
        self.first_round(claude_entry(write_tests=False))
        self.assertEqual(self.results(), ["Changes requested"])
        self.assertIn("1 high finding", self.sent()[-1].split("\n")[0])
        self.fix()
        self.go(EXIT_OK)
        later = ["Review running", "Validation running", "Ready to merge"]
        self.assertEqual(self.results()[1:], later)
        self.assertIn(". 2 review rounds; last validation passed; ", self.sent()[-1].split("\n")[0])

    def test_a_question(self):
        self.claude(claude_entry(approve_response(verdict="NEEDS_INFO", questions=["q?"]), False))
        self.go(EXIT_ACTION)
        self.assertEqual(self.results(), ["Question for the author"])

    def test_a_human_must_decide(self):
        config = self.read("revali.toml").replace("max_fixes = 2", "max_fixes = 0")
        self.write("revali.toml", config)
        self.commit_all("no fix cycles")
        self.first_round()
        self.fix()
        self.go(EXIT_HUMAN)
        self.assertEqual(self.results()[-1], "A human must decide")
        self.assertIn("stage: `needs_human`", self.sent()[-1])

    def test_an_error_in_a_later_round(self):
        self.first_round(claude_entry(is_error=True, exit=1))
        self.fix()
        self.go(EXIT_ERROR)
        self.assertEqual(self.results()[-2:], ["Review running", "Ended by an error"])

    def test_a_run_that_preflight_refuses_leaves_the_text(self):
        self.claude(claude_entry())
        self.go(EXIT_OK)
        before = self.sent()
        self.write("src/calc.py", self.read("src/calc.py") + "\n# not committed\n")
        code, _ = run_cli(["run", "--foreground"])
        self.assertNotEqual(code, EXIT_OK)
        self.assertEqual(self.sent(), before)

    def test_a_tree_that_moved_leaves_the_text(self):
        self.claude(claude_entry())
        real = review.commit_tests

        def commit_then_switch(*args, **kw):
            sha = real(*args, **kw)
            git(["checkout", "-q", "-b", "feature/other"], self.repo)
            return sha

        with mock.patch.object(review, "commit_tests", side_effect=commit_then_switch):
            out = self.go(EXIT_ERROR)
        self.assertIn("the working tree moved under the run", out)
        self.assertEqual(self.sent(), [])

    def test_a_pr_that_is_no_longer_open_keeps_its_text(self):
        self.first_round()
        before = self.sent()
        self.scenario({"prs_open": [], "prs_all": [{"number": 7, "state": "MERGED"}]})
        self.go(EXIT_ACTION)  # nothing changed since the review: stops before it asks for the PR
        state = State.load(self.rdir())
        state.stage, state.last_exit = "review", -1
        state.save(self.rdir())
        self.assertEqual(run_cli(["stop"])[0], EXIT_OK)
        self.assertEqual(self.sent(), before)

    def test_gh_that_hangs_gets_a_short_wait_and_a_warning(self):
        self.first_round()
        before = self.sent()
        state = State.load(self.rdir())
        state.stage, state.last_exit = "review", -1
        state.save(self.rdir())
        with mock.patch.object(gitops, "run_retry", side_effect=HUNG) as gh:
            code, out = run_cli(["stop"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("warning: could not update the PR body: " + str(HUNG), out)
        self.assertEqual([c.kwargs["timeout"] for c in gh.call_args_list], [30])
        self.assertEqual(gh.call_args.kwargs["retries"], 0)
        self.assertEqual(self.sent(), before)

    def test_revali_stop(self):
        self.first_round()
        path = self.rdir()
        state = State.load(path)
        for stage, renewed in (("review", True), ("ready_to_merge", False)):
            with self.subTest(stage):
                before = len(self.sent())
                state.stage, state.last_exit = stage, -1
                state.save(path)
                code, out = run_cli(["stop"])
                self.assertEqual(code, EXIT_OK, out)
                self.assertEqual(len(self.sent()), before + renewed, out)
        self.assertEqual(self.results()[-1], "Stopped before a result")
        self.assertIn("stage: `stopped`", self.sent()[-1])


if __name__ == "__main__":
    unittest.main()
