"""Reviewer acceptance tests for fix/merge-commit-authors, rounds 1 and 2: who a squash commit
names.

AC-1 with `squash` the merge commit has `Co-Authored-By: <name> <email>` for every author of the
     branch's commits other than the PR's author, in the paragraph of the co-authors; one email
     gets one line, whatever its case, and none when a commit message names it already
AC-2 the PR's author is recognised by the GitHub account, so a commit of theirs under another
     address that GitHub links to the account gives no line
AC-3 when GitHub does not say who the authors are: a warning, and the merge goes on with the
     rest of the text (round 2: also when it names no account for the PR's author)
AC-4 with `merge` and `rebase` nothing changes

All through `revali merge`: a state written straight into `ready_to_merge`, real git commits
with the authors named here, and the fake gh, which answers `pr view` with what the scenario
says of the PR's commits and records the file that `--body-file` names.
"""

import os
import unittest

from revali import EXIT_OK, gitops
from revali.state import State
from tests.helpers import RepoCase, git, run_cli

FIXTURE = ("Fixture", "fixture@example.invalid")  # the fixture repository's git user
ELSEWHERE = ("Fixture Elsewhere", "fixture@second.invalid")  # the PR's author, another address
DANA = ("Dana Other", "dana@other.invalid")
ELI = ("Eli Named", "eli@other.invalid")
PAT = ("Pat Third", "pat@third.invalid")
ELI_NAMED = "Co-Authored-By: Eli N. <ELI@other.invalid>"  # as a commit message has it
# the account GitHub links an address to; an address not listed has none. The fake gh's PR
# author is "me".
LOGINS = {
    FIXTURE[1]: "me",
    ELSEWHERE[1]: "me",
    DANA[1]: "dana-gh",
    ELI[1]: "eli-gh",
}


def person(name, email):
    """One author of a commit as `gh pr view --json commits` reports it."""
    login = LOGINS.get(email.lower(), "")
    return {"email": email, "id": "U_" + login if login else "", "login": login, "name": name}


class SquashAuthorsCase(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def commit(self, who, message):
        git(
            ["commit", "-q", "--allow-empty", "--author", "%s <%s>" % who, "-m", message],
            self.repo,
        )

    def pr_commits(self, co_authors=None):
        """The branch's commits as gh reports them: the git author first, then the co-authors
        its message names (`co_authors` maps a subject to them)."""
        log = git(["log", "--reverse", "--format=%H%x1f%an%x1f%ae%x1f%s", "main..HEAD"], self.repo)
        commits = []
        for line in log.splitlines():
            oid, name, email, subject = line.split("\x1f")
            others = (co_authors or {}).get(subject, [])
            commits.append(
                {
                    "authors": [person(name, email)] + [person(*other) for other in others],
                    "messageHeadline": subject,
                    "oid": oid,
                }
            )
        return commits

    def ready(self, method=""):
        """The branch as it stands, ready to merge."""
        if method:
            toml = self.read("revali.toml")
            self.write("revali.toml", toml.replace('method = "squash"', 'method = "%s"' % method))
            self.commit_all("Set the merge method")
        State(
            repo="me/sample",
            branch="feature/mul",
            base="main",
            stage="ready_to_merge",
            message="validation 1 passed",
            last_exit=EXIT_OK,
            pr_number=7,
            head_sha=gitops.rev_parse("HEAD", self.repo),
            base_sha=gitops.rev_parse("main", self.repo),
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

    def merge(self):
        """Run `revali merge`: (the one `gh pr merge` call, the output)."""
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("MERGED: PR #7 into main", out)
        (call,) = [c for c in self.fake_calls("gh") if c["argv"][:2] == ["pr", "merge"]]
        return call, out

    @staticmethod
    def co_authors(text):
        return [line for line in text.splitlines() if line.lower().startswith("co-authored-by:")]

    @staticmethod
    def author_warnings(out):
        return [
            line
            for line in out.splitlines()
            if "warning" in line.lower() and "author" in line.lower()
        ]


class SquashNamesTheOtherAuthors(SquashAuthorsCase):
    def test_every_other_author_has_one_line_and_the_prs_author_none(self):  # AC-1, AC-2
        self.commit(ELSEWHERE, "From the second machine")
        self.commit(DANA, "Dana's part")
        self.commit((DANA[0], "Dana@Other.invalid"), "Dana's part, again")
        self.commit(ELI, "Eli's part")
        self.commit(FIXTURE, "Paired with Eli\n\n%s\n" % ELI_NAMED)
        self.commit(PAT, "Pat's part")
        self.scenario(
            {"pr_commits": self.pr_commits({"Paired with Eli": [("Eli N.", "ELI@other.invalid")]})}
        )
        self.ready()
        call, out = self.merge()
        self.assertEqual(call["argv"][:4], ["pr", "merge", "7", "--squash"])
        text = call["body"]
        lines = self.co_authors(text)
        # the form the AC gives, name and email as the commit has them
        self.assertIn("Co-Authored-By: %s <%s>" % PAT, lines)
        # one email, one line, whatever its case
        dana = [line for line in lines if DANA[1] in line.lower()]
        self.assertEqual(len(dana), 1, lines)
        self.assertTrue(dana[0].startswith("Co-Authored-By: %s <" % DANA[0]), dana)
        self.assertEqual(dana[0].lower(), ("Co-Authored-By: %s <%s>" % DANA).lower())
        # none for an email a commit message names already: that line is carried as before
        self.assertEqual([line for line in lines if ELI[1] in line.lower()], [ELI_NAMED])
        # AC-2: the PR's author under either address, both linked to the account
        self.assertEqual([line for line in lines if "fixture@" in line.lower()], [])
        self.assertEqual(len(lines), 3, lines)
        # in the paragraph of the co-authors: the one that holds the carried line
        (paragraph,) = [p for p in text.strip("\n").split("\n\n") if ELI_NAMED in p.splitlines()]
        for line in lines:
            self.assertIn(line, paragraph.splitlines())
        self.assertEqual(self.author_warnings(out), [])


class GitHubDoesNotSay(SquashAuthorsCase):
    """AC-3"""

    def not_told(self, scenario):
        """`scenario` is what the fake gh is told, or a function that gives it once the
        branch has its commits."""
        self.commit(DANA, "Dana's part")
        self.commit(FIXTURE, "Paired with Eli\n\nFixes #5\n%s\n" % ELI_NAMED)
        self.scenario(scenario() if callable(scenario) else scenario)
        self.ready()
        call, out = self.merge()
        # it merged, and a warning says the authors could not be read
        self.assertEqual(call["argv"][:4], ["pr", "merge", "7", "--squash"])
        self.assertTrue(self.author_warnings(out), out)
        # the rest of the text is the one the commit gets anyway
        text = call["body"]
        self.assertNotIn(DANA[1], text.lower())
        self.assertTrue(
            text.startswith(
                "- Type: feature\n- What: Added `mul(a, b)` to `src/calc.py`.\n"
                "- Why: The calculator only had add and sub.\n- Checked: "
            ),
            text,
        )
        self.assertIn("Fixes #5", text.splitlines())
        self.assertIn("Revali-Author-Model: fixture", text.splitlines())
        self.assertEqual(self.co_authors(text), [ELI_NAMED])

    def test_an_answer_without_the_authors_is_a_warning(self):
        self.not_told({"pr_commits": None})  # gh answers, with neither `author` nor `commits`

    def test_a_gh_that_fails_is_a_warning(self):
        self.not_told({"pr_view_exit": 1})

    def test_a_pr_author_without_an_account_is_a_warning(self):  # round 1 F1
        # GitHub names no account for the PR's author, and none for an address it links to
        # nobody: the two cannot be told apart, so it has not said who the authors are
        def nameless():
            commits = self.pr_commits()
            for commit in commits:
                for author in commit["authors"]:
                    if author["login"] == "me":
                        author.update(login="", id="")
            return {"pr_author": "", "pr_commits": commits}

        self.not_told(nameless)


class OtherMethodsAreAsBefore(SquashAuthorsCase):
    """AC-4: these hold on the base branch too, since the AC is that nothing changes"""

    def test_a_merge_commit_names_nobody_more(self):
        self.commit(DANA, "Dana's part")
        self.ready(method="merge")
        self.scenario({"pr_commits": self.pr_commits()})  # GitHub does say who wrote what
        call, out = self.merge()
        self.assertEqual(call["argv"][:4], ["pr", "merge", "7", "--merge"])
        self.assertIn("- Type: feature\n", call["body"])
        self.assertEqual(self.co_authors(call["body"]), [])
        self.assertNotIn(DANA[1], call["body"].lower())
        self.assertEqual(self.author_warnings(out), [])

    def test_a_rebase_has_no_text_and_no_warning(self):
        self.commit(DANA, "Dana's part")
        self.scenario({"pr_commits": None})  # and nothing is missed when GitHub would not say
        self.ready(method="rebase")
        call, out = self.merge()
        self.assertEqual(call["argv"], ["pr", "merge", "7", "--rebase", "--delete-branch"])
        self.assertNotIn("body", call)
        self.assertEqual(self.author_warnings(out), [])


if __name__ == "__main__":
    unittest.main()
