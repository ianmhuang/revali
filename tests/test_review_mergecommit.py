"""Reviewer acceptance tests for feature/merge-commit-text, rounds 1 and 2: the text
`revali merge` gives the commit it leaves on the base branch.

AC-1 the bullets Type, What, Why and Checked, in that order, for `squash` and `merge`; the
     title is left to GitHub; `rebase` gets no text
AC-2 the Breaking bullet: only with the release label `major` and no `BREAKING CHANGE:` line
AC-3 the lines carried over from the branch's commit messages, and nothing else of them
AC-4 the model record, in the last paragraph with the co-authors, and no cost
AC-5 a text that looks like it holds a credential stops the merge before the wait for CI
AC-6 commits that cannot be read: a warning, and the merge goes on with GitHub's own text

The rules of the text are checked on `mergetext.compose`, which builds it (no process is
needed for them). What `revali merge` does with the text is checked through the CLI: a state
written straight into `ready_to_merge`, real git, and the fake gh, which records the file
that `--body-file` names.
"""

import json
import os
import re
import unittest
from types import SimpleNamespace

from revali import EXIT_ACTION, EXIT_OK, changedoc, gitops, mergetext
from revali.config import PrCfg
from revali.state import State
from tests.helpers import RepoCase, git, run_cli

CFG = SimpleNamespace(
    pr=PrCfg(
        release_labels=["major", "minor", "patch", "docs", "internal", "skip-changelog"],
        kind_labels={"feature": "minor", "fix": "patch", "docs": "docs"},
    )
)
PLAIN = "## What\nAdded mul.\n\n## Why\nIt was missing.\n"
FRONT = "kind: feature\nauthor_model: writer-9"
MAJOR = FRONT + "\nrelease: major"
BULLET = re.compile(r"^- (\w+): (.*)$")


def change(sections=PLAIN, front=FRONT):
    return changedoc.parse(
        "---\ntitle: Add mul to calc\n%s\n---\n\n## Request\nadd mul\n\n%s" % (front, sections)
    )


def a_round(number, model="rev-a", severities=()):
    findings = [
        {"id": "F%d" % i, "severity": severity, "kind": "correctness"}
        for i, severity in enumerate(severities, 1)
    ]
    return {
        "round": number,
        "verdict": "APPROVE",
        "model": model,
        "cost_usd": 3.75,
        "tokens": 98765,
        "data": {"findings": findings},
    }


def a_state(rounds=None, platforms=(("linux", "PASS"),)):
    result = "PASS" if all(r == "PASS" for _, r in platforms) else "FAIL"
    return State(
        rounds=[a_round(1)] if rounds is None else rounds,
        validations=[
            {
                "number": 1,
                "result": result,
                "platforms": [{"name": name, "result": r} for name, r in platforms],
            }
        ],
        cost_usd=3.75,
    )


def text_for(document=None, messages=(), state=None, engines=None):
    return mergetext.compose(
        CFG,
        document or change(),
        state or a_state(),
        list(messages),
        {1: "claude"} if engines is None else engines,
    ).body


def bullets(text):
    """[(name, text)] of the bullets of a body, in order, each with its wrapped lines joined."""
    found = []
    inside = False
    for line in text.splitlines():
        m = BULLET.match(line)
        if m:
            found.append([m.group(1), m.group(2)])
            inside = True
        elif inside and line.strip() and line[:1].isspace():
            found[-1][1] += " " + line.strip()
        else:
            inside = False
    return [tuple(item) for item in found]


def names(text):
    return [name for name, _ in bullets(text)]


def bullet(text, name):
    return dict(bullets(text))[name]


def below(text):
    """The paragraphs of a body that follow its bullets."""
    paragraphs = text.strip("\n").split("\n\n")
    last = max(i for i, p in enumerate(paragraphs) if BULLET.match(p.splitlines()[0]))
    return paragraphs[last + 1 :]


def lines_below(text):
    return [line for paragraph in below(text) for line in paragraph.splitlines()]


class Bullets(unittest.TestCase):
    """AC-1"""

    def test_type_what_why_and_checked_in_that_order_from_the_first_paragraphs(self):
        text = text_for(
            change(
                "## What\nAdded `mul(a, b)`\nto `src/calc.py`.\n\n"
                "A second paragraph on tests.\n\n"
                "## Why\nThe calculator only had add and sub.\n\nMore reasons follow.\n"
            )
        )
        self.assertEqual(names(text), ["Type", "What", "Why", "Checked"])
        self.assertEqual(bullet(text, "Type"), "feature")
        self.assertEqual(bullet(text, "What"), "Added `mul(a, b)` to `src/calc.py`.")
        self.assertEqual(bullet(text, "Why"), "The calculator only had add and sub.")
        self.assertNotIn("second paragraph", text)
        self.assertNotIn("More reasons", text)

    def test_a_list_that_comes_first_gives_its_first_item_and_the_number_of_the_others(self):
        text = text_for(
            change(
                "## What\n- `src/calc.py`: the new function\n"
                "- `tests/test_calc.py`: its tests\n- `README.md`: one line\n\n"
                "A closing paragraph.\n\n## Why\nIt was missing.\n"
            )
        )
        what = bullet(text, "What")
        self.assertTrue(what.startswith("`src/calc.py`: the new function"), what)
        self.assertRegex(what, r"\b2\b")  # the two other items, counted
        for left_out in ("tests/test_calc.py", "README.md", "closing paragraph"):
            self.assertNotIn(left_out, text)
        self.assertEqual(bullet(text, "Why"), "It was missing.")

    def test_a_list_right_below_the_first_paragraph_is_not_part_of_it(self):  # round 1, F2
        # Markdown ends a paragraph at a list that follows it without a blank line
        text = text_for(
            change(
                "## What\nChanged two files:\n- `src/calc.py`: the new function\n"
                "- `README.md`: one line\n\n## Why\nIt was missing:\n* nobody had written it\n"
            )
        )
        self.assertEqual(names(text), ["Type", "What", "Why", "Checked"])
        self.assertEqual(bullet(text, "What"), "Changed two files:")
        self.assertEqual(bullet(text, "Why"), "It was missing:")
        for left_out in ("src/calc.py", "README.md", "nobody had written"):
            self.assertNotIn(left_out, text)
        # a wrapped line that starts with a number is still the paragraph, as in Markdown
        text = text_for(change("## What\nThe limit is\n30. It was 20.\n\n## Why\nIt was low.\n"))
        self.assertEqual(bullet(text, "What"), "The limit is 30. It was 20.")

    def test_a_missing_or_empty_section_reads_not_stated(self):
        text = text_for(change("## What\n\n## Goal\ng\n"))
        self.assertEqual(names(text), ["Type", "What", "Why", "Checked"])
        self.assertEqual(bullet(text, "What"), "not stated")  # empty
        self.assertEqual(bullet(text, "Why"), "not stated")  # missing

    def test_checked_names_platforms_rounds_and_the_last_rounds_findings(self):
        rounds = [a_round(1, severities=["high"]), a_round(2, severities=["low", "medium", "low"])]
        checked = bullet(
            text_for(state=a_state(rounds, (("linux", "PASS"), ("windows", "PASS")))), "Checked"
        )
        self.assertRegex(checked, r"(?i)linux\W+pass")
        self.assertRegex(checked, r"(?i)windows\W+pass")
        self.assertRegex(checked, r"\b2 review rounds\b")
        self.assertRegex(checked, r"\b1 medium\b")
        self.assertRegex(checked, r"\b2 low\b")
        self.assertNotIn("high", checked)  # round 1's finding is not the last round's

    def test_checked_says_which_platform_failed(self):
        checked = bullet(
            text_for(state=a_state(platforms=(("linux", "PASS"), ("macos", "FAIL")))), "Checked"
        )
        self.assertRegex(checked, r"(?i)linux\W+pass")
        self.assertRegex(checked, r"(?i)macos\W+fail")
        self.assertRegex(checked, r"\b1 review round\b")


class Breaking(unittest.TestCase):
    """AC-2"""

    IMPACT = "## Impact on users\nRename `x` to `y` in revali.toml.\n\nNothing else changes.\n\n"

    def test_it_follows_why_and_holds_the_first_paragraph_of_the_impact(self):
        text = text_for(change(self.IMPACT + PLAIN, MAJOR))
        self.assertEqual(names(text), ["Type", "What", "Why", "Breaking", "Checked"])
        self.assertEqual(bullet(text, "Breaking"), "Rename `x` to `y` in revali.toml.")
        self.assertNotIn("Nothing else changes", text)

    def test_without_the_section_it_names_the_label(self):
        text = text_for(change(PLAIN, MAJOR))
        self.assertEqual(names(text), ["Type", "What", "Why", "Breaking", "Checked"])
        self.assertIn("major", bullet(text, "Breaking"))

    def test_no_bullet_without_the_major_label(self):
        # the kind's own label (minor) and one named in change.md, with and without the section
        for front in (FRONT, FRONT + "\nrelease: minor", FRONT + "\nrelease: patch"):
            for sections in (self.IMPACT + PLAIN, PLAIN):
                with self.subTest(front=front, sections=sections):
                    text = text_for(change(sections, front))
                    self.assertEqual(names(text), ["Type", "What", "Why", "Checked"])
        # and with the label, the bullet is there: the label is what decides
        self.assertIn("Breaking", names(text_for(change(self.IMPACT + PLAIN, MAJOR))))

    def test_no_bullet_when_a_commit_has_a_breaking_change_line(self):
        message = "Rename the key\n\nBREAKING CHANGE: Rename `x` to `y` in revali.toml.\n"
        text = text_for(change(self.IMPACT + PLAIN, MAJOR), ["Add mul\n", message])
        self.assertEqual(names(text), ["Type", "What", "Why", "Checked"])
        self.assertEqual(text.count("BREAKING CHANGE:"), 1)
        self.assertEqual(text.count("Rename `x` to `y` in revali.toml."), 1)


class CarriedOver(unittest.TestCase):
    """AC-3"""

    def test_closing_references_in_the_forms_github_accepts(self):
        forms = [
            "Fixes #1",
            "closes: #2",
            "Resolves octo/widgets#3",
            "Fixed https://github.com/octo/widgets/issues/4",
        ]
        text = text_for(
            messages=[
                "Add mul\n\n%s\n" % forms[0],
                "More tests\n\nSome prose.\n\n%s\n%s\n" % (forms[1], forms[2]),
                "Docs\n\n%s\n" % forms[3],
            ]
        )
        carried = lines_below(text)
        for form in forms:
            self.assertIn(form, carried)
            self.assertEqual(text.count(form), 1, form)

    def test_a_breaking_change_comes_with_its_wrapped_lines(self):
        text = text_for(
            messages=[
                "Rename the key\n\nBREAKING CHANGE: the key `old_name` is now\n"
                "`new_name`; rename it in revali.toml.\n\nSigned-off-by: S <s@x.invalid>\n"
            ]
        )
        joined = " ".join(" ".join(lines_below(text)).split())
        self.assertIn(
            "BREAKING CHANGE: the key `old_name` is now `new_name`; rename it in revali.toml.",
            joined,
        )

    def test_a_trailer_right_below_a_breaking_change_is_not_part_of_it(self):  # round 1, F1
        text = text_for(
            messages=[
                "Rename the key\n\nBREAKING CHANGE: the key `old_name` is\ngone.\n"
                "Ticket: ABC-1\nRefs: #9\nSigned-off-by: S <s@x.invalid>\n"
            ]
        )
        carried = lines_below(text)
        self.assertIn("BREAKING CHANGE: the key `old_name` is gone.", carried)
        self.assertIn("Signed-off-by: S <s@x.invalid>", carried)
        for gone in ("Ticket", "ABC-1", "Refs", "#9"):
            self.assertNotIn(gone, text)

    def test_co_authors_and_sign_offs_come_along(self):
        text = text_for(
            messages=[
                "Add mul\n\nCo-Authored-By: Pat <pat@x.invalid>\n"
                "Signed-off-by: Sam <sam@x.invalid>\n"
            ]
        )
        carried = lines_below(text)
        self.assertIn("Co-Authored-By: Pat <pat@x.invalid>", carried)
        self.assertIn("Signed-off-by: Sam <sam@x.invalid>", carried)

    def test_equal_lines_appear_once(self):
        trailers = (
            "BREAKING CHANGE: `x` is gone.\n\nFixes #1\nCo-Authored-By: Pat <pat@x.invalid>\n"
            "Signed-off-by: Sam <sam@x.invalid>\n"
        )
        text = text_for(messages=["one\n\n" + trailers, "two\n\n" + trailers, "three\n\nFixes #1"])
        for line in (
            "BREAKING CHANGE: `x` is gone.",
            "Fixes #1",
            "Co-Authored-By: Pat <pat@x.invalid>",
            "Signed-off-by: Sam <sam@x.invalid>",
        ):
            self.assertEqual(text.count(line), 1, line)

    def test_nothing_else_of_the_messages_is_in_the_body(self):
        text = text_for(
            messages=[
                "Teach calc to multiply\n\nUses repeated addition under the hood.\n\n"
                "Claude-Session: https://claude.invalid/s/1\nRefs: #9\n"
                "Reviewed-by: Rae <rae@x.invalid>\n",
                "test: review tests (round 1)\n\nCo-Authored-By: Pat <pat@x.invalid>\n"
                "Revali-Round: 1\nRevali-Engine: claude\nRevali-Model: rev-a\n",
            ]
        )
        for gone in (
            "Teach calc",
            "repeated addition",
            "Claude-Session",
            "claude.invalid",
            "Refs",
            "#9",
            "Reviewed-by",
            "review tests",
            "Revali-Round",
            "Revali-Engine",
            "Revali-Model:",
        ):
            self.assertNotIn(gone, text)
        self.assertIn("Co-Authored-By: Pat <pat@x.invalid>", lines_below(text))


class ModelRecord(unittest.TestCase):
    """AC-4"""

    def last(self, **kw):
        return below(text_for(**kw))[-1].splitlines()

    def test_it_stands_in_the_last_paragraph_with_the_co_authors(self):
        lines = self.last(messages=["Add mul\n\nFixes #1\nCo-Authored-By: Pat <pat@x.invalid>\n"])
        self.assertIn("Revali-Author-Model: writer-9", lines)
        self.assertIn("Co-Authored-By: Pat <pat@x.invalid>", lines)
        (reviewer,) = [line for line in lines if line.startswith("Revali-Reviewer-Model:")]
        self.assertIn("rev-a", reviewer)
        self.assertIn("claude", reviewer)
        self.assertRegex(reviewer, r"\b1\b")

    def test_one_line_per_reviewer_model_with_its_engine_and_rounds(self):
        rounds = [a_round(1, "rev-a"), a_round(2, "rev-b"), a_round(3, "rev-a")]
        lines = self.last(state=a_state(rounds), engines={1: "claude", 2: "codex", 3: "claude"})
        reviewers = [line for line in lines if line.startswith("Revali-Reviewer-Model:")]
        self.assertEqual(len(reviewers), 2, lines)
        (first,) = [line for line in reviewers if "rev-a" in line]
        (second,) = [line for line in reviewers if "rev-b" in line]
        self.assertIn("claude", first)
        self.assertRegex(first, r"\b1\b")
        self.assertRegex(first, r"\b3\b")
        self.assertNotRegex(first, r"\b2\b")
        self.assertIn("codex", second)
        self.assertRegex(second, r"\b2\b")
        self.assertNotRegex(second, r"\b[13]\b")

    def test_what_is_not_known_reads_unknown(self):
        document = change(PLAIN, "kind: fix")  # no author_model
        lines = self.last(document=document, state=a_state([a_round(1, model="")]), engines={})
        self.assertIn("Revali-Author-Model: unknown", lines)
        (reviewer,) = [line for line in lines if line.startswith("Revali-Reviewer-Model:")]
        self.assertIn("unknown", reviewer)
        self.assertNotIn("claude", reviewer)

    def test_the_body_holds_no_cost(self):
        rounds = [a_round(1, severities=["low"]), a_round(2)]
        text = text_for(state=a_state(rounds), engines={1: "claude", 2: "claude"})
        for cost in ("3.75", "7.5", "98765", "$", "cost", "tokens"):
            self.assertNotIn(cost, text.lower())


class AtMerge(RepoCase):
    """What `revali merge` does with the text: AC-1, AC-3, AC-4, AC-5, AC-6"""

    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def ready(self, messages=(), method="", base_sha=None):
        """The fixture branch ready to merge, with `messages` as further commits on it."""
        if method:
            toml = self.read("revali.toml")
            self.write("revali.toml", toml.replace('method = "squash"', 'method = "%s"' % method))
            self.commit_all("Set the merge method")
        for message in messages:
            git(["commit", "-q", "--allow-empty", "-m", message], self.repo)
        # the round's file as a run leaves it: the engine of the round is in its meta
        self.write(
            ".revali/feature__mul/review-1.json",
            json.dumps({"meta": {"round": 1, "engine": "claude"}, "verdict": "APPROVE"}) + "\n",
        )
        State(
            repo="me/sample",
            branch="feature/mul",
            base="main",
            stage="ready_to_merge",
            message="validation 1 passed",
            last_exit=EXIT_OK,
            pr_number=7,
            head_sha=gitops.rev_parse("HEAD", self.repo),
            base_sha=gitops.rev_parse("main", self.repo) if base_sha is None else base_sha,
            rounds=[
                {
                    "round": 1,
                    "verdict": "APPROVE",
                    "model": "rev-model-x",
                    "cost_usd": 0.5,
                    "data": {"findings": []},
                }
            ],
            validations=[
                {
                    "number": 1,
                    "result": "PASS",
                    "round": 1,
                    "cost_usd": 0.0,
                    "platforms": [{"name": "linux", "result": "PASS"}],
                }
            ],
            cost_usd=0.5,
        ).save(self.rdir())
        git(["push", "-q", "-u", "origin", "feature/mul"], self.repo)

    def gh(self, *verb):
        return [c for c in self.fake_calls("gh") if c["argv"][: len(verb)] == list(verb)]

    def test_squash_sends_the_text_and_leaves_the_title_to_github(self):  # AC-1, AC-3, AC-4
        self.ready(
            [
                "Tidy the docstring\n\nSome detail nobody needs on main.\n\nFixes #5\n"
                "Claude-Session: https://claude.invalid/s/1\n"
                "Co-Authored-By: Pat <pat@example.invalid>\n",
                "test: review tests (round 1)\n\nCo-Authored-By: Pat <pat@example.invalid>\n"
                "Revali-Round: 1\nRevali-Engine: claude\nRevali-Model: rev-model-x\n",
            ]
        )
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("MERGED: PR #7 into main", out)
        (call,) = self.gh("pr", "merge")
        argv = call["argv"]
        self.assertEqual(argv[:5], ["pr", "merge", "7", "--squash", "--delete-branch"])
        self.assertIn("--body-file", argv)
        self.assertEqual(os.path.basename(argv[argv.index("--body-file") + 1]), "merge-body.md")
        for title_flag in ("--subject", "-t"):
            self.assertNotIn(title_flag, argv)  # the title stays GitHub's, the PR's
        text = call["body"]
        self.assertEqual(
            bullets(text)[:3],
            [
                ("Type", "feature"),
                ("What", "Added `mul(a, b)` to `src/calc.py`."),
                ("Why", "The calculator only had add and sub."),
            ],
        )
        self.assertEqual(names(text), ["Type", "What", "Why", "Checked"])
        checked = bullet(text, "Checked")
        self.assertRegex(checked, r"(?i)linux\W+pass")
        self.assertRegex(checked, r"\b1 review round\b")
        self.assertIn("Fixes #5", lines_below(text))
        last = below(text)[-1].splitlines()
        self.assertIn("Revali-Author-Model: fixture", last)
        (reviewer,) = [line for line in last if line.startswith("Revali-Reviewer-Model:")]
        self.assertIn("rev-model-x", reviewer)
        self.assertIn("claude", reviewer)
        self.assertIn("Co-Authored-By: Pat <pat@example.invalid>", last)
        self.assertEqual(text.count("Co-Authored-By: Pat <pat@example.invalid>"), 1)
        for gone in (
            "Tidy the docstring",
            "nobody needs",
            "Claude-Session",
            "review tests",
            "Revali-Round",
            "Revali-Engine",
            "Revali-Model:",
            "0.5",
            "$",
        ):
            self.assertNotIn(gone, text)

    def test_a_merge_commit_gets_the_bullets_too(self):  # AC-1
        self.ready(["wip\n\nCloses #5\n"], method="merge")
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        (call,) = self.gh("pr", "merge")
        self.assertEqual(call["argv"][:5], ["pr", "merge", "7", "--merge", "--delete-branch"])
        self.assertIn("--body-file", call["argv"])
        self.assertEqual(names(call["body"]), ["Type", "What", "Why", "Checked"])
        self.assertEqual(bullet(call["body"], "Type"), "feature")
        self.assertIn("Closes #5", lines_below(call["body"]))

    def test_rebase_is_merged_as_before(self):  # AC-1: no new commit, so no text
        self.ready(["wip\n\nCloses #5\n"], method="rebase")
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        (call,) = self.gh("pr", "merge")
        self.assertEqual(call["argv"], ["pr", "merge", "7", "--rebase", "--delete-branch"])
        self.assertNotIn("body", call)

    def test_a_rebase_says_nothing_of_commits_it_has_no_use_for(self):  # AC-1; round 1, F3
        # no new commit and no issue in the state: whether the commits can be read changes nothing
        self.ready(["wip\n\nCloses #5\n"], method="rebase", base_sha="deadbeef" * 5)
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("MERGED: PR #7 into main", out)
        (call,) = self.gh("pr", "merge")
        self.assertEqual(call["argv"], ["pr", "merge", "7", "--rebase", "--delete-branch"])
        self.assertNotIn("body", call)
        for said in ("the branch's commits", "GitHub's own text"):
            self.assertNotIn(said, out)

    def test_a_credential_in_the_text_stops_the_merge_before_the_ci_wait(self):  # AC-5
        token = "ghp_" + "Zx9k" * 9  # built here, so no file holds what looks like a token
        self.ready(["Rotate the key\n\nBREAKING CHANGE: the token %s stops working.\n" % token])
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertIn("credential", out.lower())
        self.assertNotIn(token, out)
        self.assertEqual(self.gh("pr", "checks"), [])  # stopped before the wait for CI
        self.assertEqual(self.gh("pr", "merge"), [])
        self.assertEqual(State.load(self.rdir()).stage, "ready_to_merge")
        self.assertEqual(gitops.current_branch(self.repo), "feature/mul")
        self.assertIsNotNone(gitops.rev_parse("feature/mul", self.repo))

    def test_commits_that_cannot_be_read_leave_githubs_own_text(self):  # AC-6
        self.ready(["wip\n\nCloses #5\n"], base_sha="deadbeef" * 5)  # no such commit
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("MERGED: PR #7 into main", out)
        (call,) = self.gh("pr", "merge")
        self.assertEqual(call["argv"], ["pr", "merge", "7", "--squash", "--delete-branch"])
        self.assertNotIn("body", call)
        warnings = [line for line in out.splitlines() if "warning" in line and "commits" in line]
        self.assertTrue(warnings, out)


if __name__ == "__main__":
    unittest.main()
