"""The merge commit's body (feature/merge-commit-text): what `revali merge` writes for `squash`
and `merge`, and what it carries over from the branch's commits."""

import os
import shutil
import unittest
from types import SimpleNamespace

from revali import EXIT_ACTION, EXIT_OK, changedoc, mergetext
from revali.config import PrCfg
from revali.state import State
from tests.helpers import RepoCase, approve_response, claude_entry, git, run_cli

CFG = SimpleNamespace(
    pr=PrCfg(
        release_labels=["major", "minor", "patch", "docs"],
        kind_labels={"feature": "minor", "fix": "patch", "docs": "docs"},
    )
)


def doc(sections="## What\nAdded mul.\n\n## Why\nIt was missing.\n", front="kind: feature"):
    return changedoc.parse(
        "---\ntitle: T\n%s\nauthor_model: writer-1\n---\n\n%s" % (front, sections)
    )


def state(rounds=None, platforms=(("linux", "PASS"),)):
    return State(
        rounds=rounds if rounds is not None else [{"round": 1, "model": "m-1", "data": {}}],
        validations=[{"platforms": [{"name": n, "result": r} for n, r in platforms]}],
    )


def body(document=None, messages=(), st=None, engines=None, authors=()):
    return mergetext.compose(
        CFG,
        document or doc(),
        st or state(),
        list(messages),
        engines or {1: "claude"},
        authors=list(authors),
    ).body


def bullets(text):
    return [line for line in text.splitlines() if line.startswith("- ")]


class Bullets(unittest.TestCase):
    """AC-1"""

    def test_the_four_bullets_in_order(self):
        self.assertEqual(
            bullets(body()),
            [
                "- Type: feature",
                "- What: Added mul.",
                "- Why: It was missing.",
                "- Checked: linux passed; 1 review round; last round: no findings",
            ],
        )

    def test_only_the_first_paragraph_joined_and_wrapped(self):
        first = "one two three four five six seven eight nine ten\neleven twelve thirteen `a-b-c`."
        text = body(doc("## What\n%s\n\nsecond paragraph\n\n## Why\ny\n" % first))
        self.assertNotIn("second paragraph", text)
        self.assertIn(
            "- What: one two three four five six seven eight nine ten eleven twelve\n"
            "  thirteen `a-b-c`.\n",
            text,
        )

    def test_of_a_first_list_the_first_item_and_the_count_of_the_others(self):
        for listed, said in (
            (
                "- `a.py`: one\n  wrapped\n- `b.py`: two\n- three\n",
                "`a.py`: one wrapped (and 2 more in the PR)",
            ),
            ("- a\n\n- b\n\nA paragraph.\n\n- another list\n", "a (and 1 more in the PR)"),
            ("1. a\n   - nested\n   - nested\n2. b\n", "a (and 1 more in the PR)"),
            ("- alone\n\nA paragraph.\n", "alone"),
        ):
            text = body(doc("## What\n\n%s\n## Why\ny\n" % listed))
            self.assertIn("- What: %s\n- Why: y\n" % said, text)

    def test_a_list_right_below_the_first_paragraph_is_left_out(self):  # PR #188 r1 F2
        for listed in ("- a\n- b\n", "* a\n* b\n", "  - a\n", "1. a\n2. b\n"):
            text = body(doc("## What\nChanged:\n%s\n## Why\ny\n" % listed))
            self.assertIn("- What: Changed:\n- Why: y\n", text)
        # as in Markdown, only a list that starts at 1 can follow a paragraph's line directly
        text = body(doc("## What\nThe limit is\n30. It was 20.\n\n## Why\ny\n"))
        self.assertIn("- What: The limit is 30. It was 20.\n", text)

    def test_comments_are_not_text(self):
        text = body(doc("## What\n<!-- a\n\nhint -->\nreal\n\n## Why\ny\n"))
        self.assertIn("- What: real\n", text)

    def test_missing_and_empty_sections_read_not_stated(self):
        text = body(doc("## What\n\n## Goal\ng\n"))
        self.assertIn("- What: not stated\n- Why: not stated\n", text)

    def test_checked_names_platforms_rounds_and_the_last_rounds_findings(self):
        rounds = [
            {"round": 1, "model": "m", "data": {"findings": [{"severity": "high"}]}},
            {
                "round": 2,
                "model": "m",
                "data": {"findings": [{"severity": "low"}, {"severity": "low"}]},
            },
        ]
        text = body(st=state(rounds, (("linux", "PASS"), ("windows", "FAIL"))))
        joined = " ".join(text.split())
        self.assertIn(
            "- Checked: linux passed, windows failed; 2 review rounds; last round: 2 low findings",
            joined,
        )

    def test_a_docs_change_ran_no_tests(self):
        self.assertIn("- Checked: no tests run (docs);", body(doc(front="kind: docs")))

    def test_nothing_validated_is_said(self):
        self.assertIn("- Checked: not validated;", body(st=State()))


class Breaking(unittest.TestCase):
    """AC-2"""

    MAJOR = "kind: feature\nrelease: major"

    def test_no_bullet_without_the_major_label(self):
        self.assertNotIn("Breaking", body(doc("## Impact on users\nall\n\n## What\nw\n")))

    def test_the_bullet_holds_the_impact_and_follows_why(self):
        text = body(doc("## Impact on users\nRename x.\n\nmore\n\n## What\nw\n", self.MAJOR))
        self.assertIn("- Why: not stated\n- Breaking: Rename x.\n- Checked:", text)

    def test_without_the_section_the_label_is_named(self):
        self.assertIn("- Breaking: yes (release label major)\n", body(doc(front=self.MAJOR)))

    def test_no_bullet_beside_a_breaking_change_line(self):
        document = doc("## Impact on users\nRename x.\n\n## What\nw\n", self.MAJOR)
        text = body(document, ["s\n\nBREAKING CHANGE: Rename x.\n"])
        self.assertNotIn("- Breaking", text)
        self.assertEqual(text.count("Rename x."), 1)


class CarriedOver(unittest.TestCase):
    """AC-3"""

    def tail(self, *messages):
        text = body(messages=messages)
        return text.split("- Checked:", 1)[1].split("\n\n", 1)[1]

    def test_every_closing_form_github_accepts(self):
        forms = [
            "Fixes #1",
            "fix #2",
            "Fixed #3",
            "Closes #4",
            "close: #5",
            "CLOSED #6",
            "Resolves #7",
            "resolve me/other-repo#8",
            "resolved https://github.com/me/repo/issues/9",
        ]
        tail = self.tail("subject\n\n" + "\n".join(forms))
        self.assertEqual(tail.split("\n\n")[0].splitlines(), forms)

    def test_a_reference_inside_a_sentence_leaves_the_sentence_behind(self):
        tail = self.tail("Multiply (fixes #12) at last\n\nand closes #13, closes #14.")
        self.assertEqual(
            tail.split("\n\n")[0].splitlines(), ["fixes #12", "closes #13", "closes #14"]
        )

    def test_what_only_looks_like_a_reference_is_left(self):
        self.assertNotIn("#", self.tail("see #1\n\nprefixes #2, fix#3, unresolved #4, fixes 5"))

    def test_equal_lines_once_whatever_the_case(self):
        tail = self.tail(
            "a\n\nFixes #1\nCo-Authored-By: A <a@x>\nSigned-off-by: S <s@x>",
            "b\n\nfixes #1\nCo-authored-by: A <a@x>\nCo-Authored-By: B <b@x>\n"
            "Signed-off-by: S <s@x>",
        )
        lines = tail.splitlines()
        self.assertEqual([x for x in lines if x.lower() == "fixes #1"], ["Fixes #1"])
        self.assertEqual(
            [x for x in lines if x.lower().startswith("co-")],
            ["Co-Authored-By: A <a@x>", "Co-Authored-By: B <b@x>"],
        )
        self.assertEqual(lines.count("Signed-off-by: S <s@x>"), 1)

    def test_a_breaking_change_keeps_its_wrapped_lines(self):
        tail = self.tail(
            "a\n\nBREAKING CHANGE: `x` is now\n`y`; rename it.\nCloses #3\n\nnot this",
            "b\n\nBREAKING CHANGE: `x` is now `y`; rename it.\nClaude-Session: https://c/1",
        )
        self.assertEqual(
            tail.split("\n\n")[0], "BREAKING CHANGE: `x` is now `y`; rename it.\nCloses #3"
        )

    def test_a_one_word_trailer_ends_a_breaking_change(self):  # PR #188 r1 F1
        for trailers in (
            "Refs: #9",
            "Ticket: ABC-1\nCo-Authored-By: A <a@x>",
            "Session: https://c/1\nFixes #1",
            "Refs: #9,\n  #10",
        ):
            tail = self.tail("a\n\nBREAKING CHANGE: x is\ngone.\n" + trailers)
            self.assertEqual(tail.splitlines()[0], "BREAKING CHANGE: x is gone.")
            for gone in ("Refs", "Ticket", "Session", "#10"):
                self.assertNotIn(gone, tail)
        # text follows it, so this is a wrapped line and not a trailer
        tail = self.tail("a\n\nBREAKING CHANGE: x is gone.\nNote: rename it\nto y.\nRefs: #9")
        self.assertEqual(tail.splitlines()[0], "BREAKING CHANGE: x is gone. Note: rename it to y.")

    def test_a_last_wrapped_line_with_a_colon_stays(self):  # PR #188 r2 F1
        tail = self.tail("a\n\nBREAKING CHANGE: `method` takes one more\nvalue: `rebase`.\n")
        self.assertEqual(
            tail.splitlines()[0], "BREAKING CHANGE: `method` takes one more value: `rebase`."
        )
        tail = self.tail("a\n\nBREAKING CHANGE: one more\nvalue: `rebase`.\nRefs: #9\n")
        self.assertEqual(tail.splitlines()[0], "BREAKING CHANGE: one more value: `rebase`.")
        self.assertNotIn("#9", tail)

    def test_nothing_else_comes_along(self):
        text = body(
            messages=[
                "feat: subject line\n\nThe body text.\n\nClaude-Session: https://c/1\nRefs: #9\n",
                "test: review tests (round 1)\n\nCo-Authored-By: C <c@x>\nRevali-Round: 1\n"
                "Revali-Engine: claude\nRevali-Model: m\n",
            ]
        )
        for gone in (
            "subject line",
            "body text",
            "Claude-Session",
            "Refs",
            "review tests",
            "Revali-Round:",
            "Revali-Engine:",
            "Revali-Model:",
        ):
            self.assertNotIn(gone, text)
        self.assertIn("Co-Authored-By: C <c@x>", text)

    def test_crlf_messages(self):
        tail = self.tail("a\r\n\r\nFixes #1\r\nSigned-off-by: S <s@x>\r\n")
        self.assertNotIn("\r", tail)
        self.assertTrue(tail.startswith("Fixes #1\n\n"))


class OtherAuthors(unittest.TestCase):
    """AC-1 of fix/merge-commit-authors"""

    def people(self, **kwargs):
        last = body(**kwargs).rstrip("\n").split("\n\n")[-1]
        return [line for line in last.splitlines() if not line.startswith("Revali-")]

    def test_a_line_each_after_the_written_ones(self):
        self.assertEqual(
            self.people(
                messages=["a\n\nCo-Authored-By: W <w@x>"], authors=[("B b", "b@x"), ("C", "c@x")]
            ),
            ["Co-Authored-By: W <w@x>", "Co-Authored-By: B b <b@x>", "Co-Authored-By: C <c@x>"],
        )

    def test_one_line_an_email_whatever_its_case(self):
        self.assertEqual(
            self.people(authors=[("B", "b@x"), ("B again", "B@X"), ("B", "b@x")]),
            ["Co-Authored-By: B <b@x>"],
        )

    def test_none_for_an_email_a_message_names(self):
        self.assertEqual(
            self.people(messages=["a\n\nco-authored-by: Bee <B@x>"], authors=[("B", "b@x")]),
            ["co-authored-by: Bee <B@x>"],
        )

    def test_a_sign_off_is_not_an_authorship(self):
        self.assertEqual(
            self.people(messages=["a\n\nSigned-off-by: B <b@x>"], authors=[("B", "b@x")]),
            ["Signed-off-by: B <b@x>", "Co-Authored-By: B <b@x>"],
        )


class ModelRecord(unittest.TestCase):
    """AC-4"""

    def last(self, **kw):
        return body(**kw).rstrip("\n").split("\n\n")[-1].splitlines()

    def test_it_shares_the_last_paragraph_with_the_co_authors(self):
        self.assertEqual(
            self.last(messages=["a\n\nFixes #1\nCo-Authored-By: A <a@x>"]),
            [
                "Revali-Author-Model: writer-1",
                "Revali-Reviewer-Model: m-1 (claude, round 1)",
                "Co-Authored-By: A <a@x>",
            ],
        )

    def test_one_line_per_reviewer_model(self):
        rounds = [{"round": n, "model": m, "data": {}} for n, m in ((1, "a"), (2, "b"), (3, "a"))]
        lines = self.last(st=state(rounds), engines={1: "claude", 2: "codex", 3: "claude"})
        self.assertEqual(
            lines[1:],
            [
                "Revali-Reviewer-Model: a (claude, rounds 1, 3)",
                "Revali-Reviewer-Model: b (codex, round 2)",
            ],
        )

    def test_what_is_not_known_reads_unknown(self):
        document = changedoc.parse("---\ntitle: T\nkind: fix\n---\n## What\nw\n")
        lines = self.last(
            document=document, st=state([{"round": 1, "model": "", "data": {}}]), engines={2: "x"}
        )
        self.assertEqual(
            lines,
            ["Revali-Author-Model: unknown", "Revali-Reviewer-Model: unknown (unknown, round 1)"],
        )
        self.assertIn("Revali-Reviewer-Model: unknown", body(st=State()))

    def test_no_cost(self):
        rounds = [{"round": 1, "model": "m", "data": {}, "cost_usd": 1.25, "tokens": 77}]
        text = body(st=state(rounds))
        self.assertNotIn("1.25", text)
        self.assertNotIn("77", text)
        self.assertNotIn("$", text)


class AtMerge(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def ready(self, message="", method="squash"):
        if method != "squash":
            toml = self.read("revali.toml")
            self.write("revali.toml", toml.replace('method = "squash"', 'method = "%s"' % method))
            self.commit_all("config")
        if message:
            git(["commit", "-q", "--allow-empty", "-m", message], self.repo)
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)

    def merges(self):
        return [c for c in self.fake_calls("gh") if c["argv"][:2] == ["pr", "merge"]]

    def test_squash_sends_the_body(self):  # AC-1, AC-3, AC-4
        self.ready("wip\n\nCloses #5\nClaude-Session: https://c/1")
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        (call,) = self.merges()
        self.assertNotIn("--subject", call["argv"])  # the title stays GitHub's, from the PR
        text = call["body"]
        self.assertTrue(
            text.startswith(
                "- Type: feature\n- What: Added `mul(a, b)` to `src/calc.py`.\n"
                "- Why: The calculator only had add and sub.\n- Checked: linux passed;"
            ),
            text,
        )
        self.assertIn("\n\nCloses #5\n\nRevali-Author-Model: fixture\n", text)
        self.assertRegex(text, r"Revali-Reviewer-Model: \S+ \(claude, round 1\)\n")
        self.assertIn("Co-Authored-By: Claude", text)  # the reviewer's test commit
        self.assertNotIn("Claude-Session", text)

    def by_others(self, method="squash", **scenario):
        """The PR author's commits, one of them under a second address, and two by B."""
        for name, email in (
            ("Me", "me@home.invalid"),
            ("B b", "b@x.invalid"),
            ("B", "B@x.invalid"),
        ):
            author = "%s <%s>" % (name, email)
            git(["commit", "-q", "--allow-empty", "--author", author, "-m", "more"], self.repo)
        self.scenario(scenario)
        self.ready(method=method)
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        return self.merges()[0], out

    KNOWN = [
        {"authors": [{"login": "me", "email": "fixture@example.invalid"}]},
        {"authors": [{"login": "me", "email": "Me@home.invalid"}]},
        {"authors": [{"login": "", "email": "b@x.invalid"}, {"login": "me", "email": "z@x"}]},
    ]

    def test_a_squash_names_the_other_authors(self):  # fix/merge-commit-authors AC-1, AC-2
        call, out = self.by_others(pr_commits=self.KNOWN)
        lines = [x for x in call["body"].splitlines() if "invalid>" in x]
        self.assertEqual(lines, ["Co-Authored-By: B b <b@x.invalid>"])
        self.assertNotIn("warning", out)

    def test_authors_github_does_not_tell_are_a_warning(self):  # fix/merge-commit-authors AC-3
        call, out = self.by_others(pr_commits=None)
        self.assertNotIn("invalid>", call["body"])
        self.assertIn("- Type: feature\n- What: Added `mul(a, b)`", call["body"])
        self.assertIn("warning: could not read the authors of the PR's commits", out)

    def test_a_pr_author_without_a_login_is_not_told(self):  # AC-3, PR #189 r1 F1
        # an author GitHub knows no account for has an empty login too
        call, out = self.by_others(pr_author="", pr_commits=self.KNOWN)
        self.assertNotIn("invalid>", call["body"])
        self.assertIn("warning: could not read the authors of the PR's commits", out)

    def test_a_merge_commit_needs_no_authors(self):  # fix/merge-commit-authors AC-4
        call, out = self.by_others(method="merge", pr_commits=None)
        self.assertNotIn("invalid>", call["body"])
        self.assertNotIn("warning: could not read the authors", out)

    def test_a_merge_commit_starts_with_the_title(self):  # AC-1
        # GitHub's own merge commit has the PR title as its body, below "Merge pull request #7"
        self.ready(method="merge")
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertTrue(self.merges()[0]["body"].startswith("Add mul to calc\n\n- Type: feature\n"))

    def test_rebase_sends_none(self):  # AC-1
        self.ready(method="rebase")
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("--body-file", self.merges()[0]["argv"])

    def test_a_credential_stops_before_the_ci_wait(self):  # AC-5
        self.ready()
        text = self.read(".revali/feature__mul/change.md")
        token = "ghp_" + "a1B2" * 9
        self.write(
            ".revali/feature__mul/change.md",
            text.replace("## What\n", "## What\nUses %s now.\n" % token),
        )
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertEqual(self.merges(), [])
        self.assertFalse([c for c in self.fake_calls("gh") if c["argv"][:2] == ["pr", "checks"]])
        self.assertIn("credential", out)
        self.assertNotIn(token, out)
        # taken out again, the same branch merges
        self.write(".revali/feature__mul/change.md", text)
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)

    def test_unreadable_commits_leave_githubs_text(self):  # AC-6
        self.ready("wip\n\nCloses #5")
        saved = State.load(self.rdir())
        saved.base_sha = "0" * 40
        saved.save(self.rdir())
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("--body-file", self.merges()[0]["argv"])
        self.assertIn("warning: could not read the branch's commits", out)
        self.assertIn("the merge commit keeps GitHub's own text", out)

    def test_unreadable_commits_do_not_matter_to_a_rebase(self):  # AC-1, PR #188 r1 F3
        self.ready(method="rebase")
        saved = State.load(self.rdir())
        saved.base_sha = "0" * 40
        saved.save(self.rdir())
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("could not read", out)
        self.assertNotIn("GitHub's own text", out)

    def test_a_merge_from_a_linked_worktree_sends_the_body(self):  # AC-1, PR #188 r1 F4
        linked = os.path.join(self.tmp, "linked")
        git(["checkout", "-q", "main"], self.repo)
        git(["worktree", "add", "-q", linked, "feature/mul"], self.repo)
        shutil.copytree(os.path.join(self.repo, ".revali"), os.path.join(linked, ".revali"))
        os.chdir(linked)
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        (call,) = self.merges()
        self.assertEqual(call["argv"][:5], ["pr", "merge", "7", "--squash", "--body-file"])
        self.assertEqual(len(call["argv"]), 6)
        self.assertTrue(call["body"].startswith("- Type: feature\n- What: Added `mul(a, b)`"))

    def test_no_change_md_still_makes_a_body(self):  # AC-1
        self.ready()
        os.remove(self.change_md())
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("- Type: not stated\n- What: not stated\n", self.merges()[0]["body"])

    def test_the_last_rounds_findings_are_counted(self):  # AC-1
        low = {
            "id": "F1",
            "file": "src/calc.py",
            "line": 1,
            "severity": "low",
            "kind": "convention",
            "text": "t",
            "suggestion": "",
        }
        self.claude(claude_entry(approve_response(findings=[low])))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("last round: 1 low finding", " ".join(self.merges()[0]["body"].split()))


if __name__ == "__main__":
    unittest.main()
