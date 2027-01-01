"""Acceptance tests for feature/pr-body-no-request (AC-1 .. AC-4).

The body revali hands to `gh pr create` and to every `gh pr edit` after a round is
change.md without its `## Request` section, on a private repository as on a public one;
the other sections and the status table are unchanged. Since feature/merge-commit-text What
and Why come first and the rest is in collapsed blocks (`laid_out`). The Request goes
wherever it sits in change.md, and only a heading line counts. The local change.md is not
touched and is still validated (an empty Request stops the run before the push), and the
PR comment rules (summaries on a non-private repository, full text on a private one) stay
as they were. Black-box through the CLI and the fake gh / claude / runner.
"""

import re
import unittest

from revali import EXIT_ERROR, EXIT_OK
from tests.fixtures.make_sample_repo import CHANGE_MD
from tests.helpers import RepoCase, approve_response, claude_entry, git, run_cli

REQUEST_LINE = "add a mul(a, b) function to calc that multiplies two numbers"
REQUEST_BLOCK = "## Request\n" + REQUEST_LINE + "\n\n"
# the fixture change.md with its Request section (heading, text, blank line) removed
WITHOUT_REQUEST = CHANGE_MD.replace(REQUEST_BLOCK, "", 1)
STATUS_HEADING = "\n## revali status\n"
FOLD_START = "<details>\n<summary><b>%s</b></summary>\n\n"
FOLD_END = "\n</details>\n"
# the line a body opens with after the one APPROVE round, without findings or a question
VALIDATING = "**Validation running. 1 review round; not validated; last round: no findings**\n\n"
READY = "**Ready to merge. 1 review round; last validation passed; last round: no findings**\n\n"
SUMMARIES_LINE = "public repository: PR comments will carry summaries only"
FINDING_TEXT = "mul returns a float when both operands are large ints"


def laid_out(text, end=FOLD_END):
    """The PR body for change.md `text` (without its Request): What and Why first, everything
    else in the collapsed blocks, each section as it was written. `end` "" leaves the last block
    open, for a body whose status table of one round follows."""
    taken = {}
    for name in ("What", "Why", "Acceptance criteria"):
        section = re.search(r"^## %s\n.*?(?=^## |\Z)" % name, text, re.M | re.S).group(0)
        text = text.replace(section, "", 1)
        taken[name] = section.rstrip("\n") + "\n"
    front, goal = text.split("## Goal\n")
    last = "Header of change.md" if end else "Review rounds (1), and the header of change.md"
    return "".join(
        [
            taken["What"] + "\n" + taken["Why"] + "\n",
            FOLD_START % "Goal and scope" + "## Goal\n" + goal.rstrip("\n") + "\n" + FOLD_END,
            "\n" + FOLD_START % "Acceptance criteria (2)" + taken["Acceptance criteria"] + FOLD_END,
            "\n" + FOLD_START % last + front.rstrip("\n") + "\n" + end,
        ]
    )


def review_with_a_low_finding():
    return approve_response(
        findings=[
            {
                "id": "F1",
                "severity": "low",
                "kind": "convention",
                "file": "src/calc.py",
                "line": 7,
                "text": FINDING_TEXT,
                "suggestion": "cast the product back to int",
            }
        ]
    )


class BodyCase(RepoCase):
    def bodies(self, verb):
        """The bodies gh received with `pr <verb> ... --body-file`, in order."""
        return [
            call["body"]
            for call in self.fake_calls("gh")
            if call["argv"][:2] == ["pr", verb] and "body" in call
        ]

    def assert_no_request(self, body):
        # a heading line, not the substring: `## Requests handled` is another section and stays
        # (test_a_longer_heading_is_not_the_request asserts that). Any spelling the parser
        # takes for the heading counts: case, extra spaces, a CRLF line ending.
        self.assertIsNone(re.search(r"^##\s+Request\s*$", body, re.M | re.I), body)
        self.assertNotIn(REQUEST_LINE, body)
        self.assertNotIn("withheld", body)

    def body_for(self, change_md):
        """The body `gh pr create` received for this change.md (line endings normalised by
        the gh stub, which reads the file in text mode)."""
        self.write(".revali/feature__mul/change.md", change_md)
        self.run_ok()
        created = self.bodies("create")
        self.assertEqual(len(created), 1, self.fake_calls("gh"))
        return created[0]

    def assert_other_sections_verbatim(self, body):
        """Everything but the Request section is on the PR, unchanged."""
        self.assertIn("---\ntitle: Add mul to calc\nkind: feature\n", body)
        for section in (
            "## What\nAdded `mul(a, b)` to `src/calc.py`.\n",
            "## Why\nThe calculator only had add and sub.\n",
            "## Goal\n`mul` multiplies two integers.\n",
            "## Acceptance criteria\n"
            "- AC-1: mul(a, b) returns the product of a and b for integers\n"
            "- AC-2: mul with zero returns zero\n",
            "## Out of scope\nDivision.\n",
            "## Dependencies\nnone\n",
        ):
            self.assertIn(section, body)

    def run_ok(self, response=None):
        self.claude(claude_entry(response if response is not None else approve_response()))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        return out


# ---- AC-1: the created and the edited body, public and private -----------------


class PublicRepoBody(BodyCase):
    def setUp(self):
        super().setUp()
        self.scenario({"visibility": "PUBLIC"})

    def test_created_body_is_change_md_without_the_request(self):  # AC-1
        self.run_ok()
        created = self.bodies("create")
        self.assertEqual(len(created), 1, self.fake_calls("gh"))
        self.assert_no_request(created[0])
        self.assert_other_sections_verbatim(created[0])
        self.assertEqual(created[0], laid_out(WITHOUT_REQUEST))

    def test_every_edited_body_keeps_the_status_table_and_no_request(self):  # AC-1
        self.run_ok()
        edited = self.bodies("edit")
        self.assertEqual(len(edited), 2, self.fake_calls("gh"))
        for result, body in zip((VALIDATING, READY), edited, strict=True):
            self.assert_no_request(body)
            self.assert_other_sections_verbatim(body)
            # the result, the sections, verbatim, then the status table
            head = result + laid_out(WITHOUT_REQUEST, "") + STATUS_HEADING
            self.assertTrue(body.startswith(head), body)
            self.assertIn("| round | verdict | model | cost |", body)
            self.assertIn("| 1 | APPROVE | claude-opus-5 | $0.50 |", body)
            self.assertIn("stage: `", body)
        # the copy on disk is the last body sent
        self.assertEqual(self.read(".revali/feature__mul/logs/pr-body.md"), edited[-1])

    def test_comments_stay_summaries_and_the_log_line_stays(self):  # AC-1, AC-4
        out = self.run_ok(review_with_a_low_finding())
        self.assertIn(SUMMARIES_LINE, out)
        comment = self.read(".revali/feature__mul/logs/comment-review-1.md")
        self.assertIn("summary only", comment)
        self.assertNotIn(FINDING_TEXT, comment)
        self.assertIn(FINDING_TEXT, self.read(".revali/feature__mul/review-1.md"))
        for body in self.bodies("create") + self.bodies("edit"):
            self.assert_no_request(body)


class PrivateRepoBody(BodyCase):
    def test_created_and_edited_bodies_have_no_request(self):  # AC-1
        self.run_ok()
        created, edited = self.bodies("create"), self.bodies("edit")
        self.assertEqual(len(created), 1, self.fake_calls("gh"))
        self.assertTrue(edited, self.fake_calls("gh"))
        self.assertEqual(created[0], laid_out(WITHOUT_REQUEST))
        for body in created + edited:
            self.assert_no_request(body)
            self.assert_other_sections_verbatim(body)
        self.assertTrue(
            edited[-1].startswith(READY + laid_out(WITHOUT_REQUEST, "") + STATUS_HEADING),
            edited[-1],
        )

    def test_comments_keep_the_full_text(self):  # AC-1, AC-4
        out = self.run_ok(review_with_a_low_finding())
        self.assertNotIn("summaries only", out)
        comment = self.read(".revali/feature__mul/logs/comment-review-1.md")
        self.assertIn(FINDING_TEXT, comment)
        self.assertNotIn("summary only", comment)
        for body in self.bodies("create") + self.bodies("edit"):
            self.assert_no_request(body)


# ---- AC-2: wherever the section sits; only a heading line counts ----------------


class RequestPlacement(BodyCase):
    def test_request_in_the_middle_goes(self):  # AC-2
        text = WITHOUT_REQUEST.replace("## Goal\n", REQUEST_BLOCK + "## Goal\n", 1)
        self.assertIn(REQUEST_LINE, text)
        body = self.body_for(text)
        self.assert_no_request(body)
        self.assertEqual(body, laid_out(WITHOUT_REQUEST))

    def test_request_last_with_no_heading_after_it_goes(self):  # AC-2
        body = self.body_for(WITHOUT_REQUEST + "\n## Request\n" + REQUEST_LINE + "\n")
        self.assert_no_request(body)
        self.assertEqual(body, laid_out(WITHOUT_REQUEST))

    def test_request_last_without_a_trailing_newline_goes(self):  # AC-2
        body = self.body_for(WITHOUT_REQUEST + "\n## Request\n" + REQUEST_LINE)
        self.assert_no_request(body)
        self.assertEqual(body, laid_out(WITHOUT_REQUEST))

    def test_multi_paragraph_request_goes_whole(self):  # AC-1, AC-2
        second = "and keep the signature (a, b), no keyword arguments"
        text = CHANGE_MD.replace(REQUEST_BLOCK, REQUEST_BLOCK + second + "\n\n", 1)
        body = self.body_for(text)
        self.assert_no_request(body)
        self.assertNotIn(second, body)
        self.assertEqual(body, laid_out(WITHOUT_REQUEST))

    def test_heading_with_trailing_spaces_still_counts(self):  # AC-2
        text = CHANGE_MD.replace("## Request\n", "## Request  \n", 1)
        body = self.body_for(text)
        self.assert_no_request(body)
        self.assertEqual(body, laid_out(WITHOUT_REQUEST))

    def test_the_words_inside_another_section_stay(self):  # AC-2
        why = "## Why\nThe calculator only had add and sub; see ## Request above.\n"
        text = CHANGE_MD.replace("## Why\nThe calculator only had add and sub.\n", why, 1)
        self.assertIn(why, text)
        body = self.body_for(text)
        self.assertIn(why, body)  # the Why section is untouched
        self.assertNotIn("\n## Request", body)  # no Request heading line
        self.assertNotIn(REQUEST_LINE, body)
        self.assertNotIn("withheld", body)
        expected = WITHOUT_REQUEST.replace("## Why\nThe calculator only had add and sub.\n", why, 1)
        self.assertEqual(body, laid_out(expected))

    def test_a_longer_heading_is_not_the_request(self):  # AC-2
        # `## Requests handled` is another section; the Request itself is still dropped
        extra = "## Requests handled\nnone so far\n\n"
        text = CHANGE_MD.replace("## Out of scope\n", extra + "## Out of scope\n", 1)
        body = self.body_for(text)
        self.assert_no_request(body)
        self.assertIn(extra, body)
        expected = WITHOUT_REQUEST.replace("## Out of scope\n", extra + "## Out of scope\n", 1)
        self.assertEqual(body, laid_out(expected))


# ---- AC-1, AC-2: every spelling of the heading that validates is the one dropped ---
# (round 1, F1: a change.md that passes validation with its Request section must not
# reach GitHub with the request in it, whatever the heading looks like)


class HeadingRule(BodyCase):
    def test_a_crlf_change_md_loses_the_request_and_keeps_its_line_endings(self):  # AC-1
        crlf = CHANGE_MD.replace("\n", "\r\n")
        body = self.body_for(crlf)  # normalised by the stub; the content is what matters here
        self.assert_no_request(body)
        self.assertEqual(body, laid_out(WITHOUT_REQUEST))
        # the file on disk, read without newline translation: CRLF kept, no Request heading
        on_disk = self.read(".revali/feature__mul/logs/pr-body.md")
        self.assert_no_request(on_disk)
        self.assertIn("## Goal\r\n`mul` multiplies two integers.\r\n", on_disk)
        self.assertNotIn("\n## Request", on_disk)
        # revali's own lines, the result and those around each block's text, end in LF
        expected_head = laid_out(WITHOUT_REQUEST, "").replace("\n", "\r\n")
        own = r"<details>\r\n<summary>.*</summary>\r\n\r\n|\r\n</details>\r\n\r\n"
        expected_head = re.sub(own, lambda m: m.group(0).replace("\r\n", "\n"), expected_head)
        self.assertTrue(on_disk.startswith(READY + expected_head + STATUS_HEADING), on_disk)
        # the local change.md is still the CRLF file the author wrote (AC-3)
        self.assertEqual(self.read(".revali/feature__mul/change.md"), crlf)

    def test_a_lowercase_heading_is_the_request(self):  # AC-2
        text = CHANGE_MD.replace("## Request\n", "## request\n", 1)
        self.assertIn("## request\n" + REQUEST_LINE, text)
        body = self.body_for(text)
        self.assert_no_request(body)
        self.assertEqual(body, laid_out(WITHOUT_REQUEST))

    def test_extra_spaces_after_the_hashes_are_the_request(self):  # AC-2
        text = CHANGE_MD.replace("## Request\n", "##  Request\n", 1)
        self.assertIn("##  Request\n" + REQUEST_LINE, text)
        body = self.body_for(text)
        self.assert_no_request(body)
        self.assertEqual(body, laid_out(WITHOUT_REQUEST))


# ---- AC-3: the local change.md is untouched and still validated -----------------


class LocalChangeMd(BodyCase):
    def test_empty_request_stops_before_the_push_and_the_file_is_never_rewritten(self):
        # AC-3, then AC-1 once the request is filled in
        empty = CHANGE_MD.replace(REQUEST_LINE + "\n", "", 1)
        self.assertIn("## Request\n\n## What", empty)
        self.write(".revali/feature__mul/change.md", empty)
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("## Request", out)
        self.assertEqual(self.bodies("create"), [])
        self.assertEqual(git(["ls-remote", "--heads", "origin", "feature/mul"], self.repo), "")
        self.assertEqual(self.read(".revali/feature__mul/change.md"), empty)

        self.write(".revali/feature__mul/change.md", CHANGE_MD)
        self.run_ok()
        # the request is stripped from the PR body only; the local file keeps it
        self.assertEqual(self.read(".revali/feature__mul/change.md"), CHANGE_MD)
        created = self.bodies("create")
        self.assertEqual(created, [laid_out(WITHOUT_REQUEST)])
        for body in self.bodies("edit"):
            self.assert_no_request(body)


if __name__ == "__main__":
    unittest.main()
