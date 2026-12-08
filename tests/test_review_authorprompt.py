"""Acceptance tests for feature/author-neutral, the reviewer's side.

AC-7  AGENTS.md is one of the default `[review] doc_roots`, so the rendered prompt lists the
      documents reachable from it; PROMPT_VERSION moved to 26 or later.
AC-10 the review prompt (as revali renders it) and the diagnosis prompt tell the session,
      before its task, that the project's instruction files such as AGENTS.md describe the
      author's workflow and that it acts only in the role the prompt gives.

On the base branch AGENTS.md is no root, neither prompt names it and PROMPT_VERSION is 25.
"""

import os
import unittest

from revali import PROMPT_VERSION
from revali.preflight import preflight
from revali.review import build_prompt
from revali.state import State
from tests.helpers import ROOT, RepoCase


def flat(text):
    return " ".join(text.split())


class ReviewPrompt(RepoCase):
    def prompt(self):
        ctx = preflight(self.repo)
        ctx.log = None
        return build_prompt(ctx, State(), self.rdir(), 1)

    def test_a_document_only_agents_md_links_to_is_in_the_map(self):
        """AC-7: the fixture sets no doc_roots, so these are the defaults"""
        self.write("AGENTS.md", "# sample\n\nSee [the author guide](docs/authors.md).\n")
        self.write("docs/authors.md", "How changes are made here.\n")
        self.commit_all("author instructions")
        p = self.prompt()
        self.assertIn("- `AGENTS.md` (depth 0)", p)
        self.assertIn("- `docs/authors.md` (depth 1)", p)

    def test_a_document_reached_through_agents_md_is_listed_as_related(self):
        """AC-7: a code span naming what the diff adds, in a document under AGENTS.md"""
        self.write("AGENTS.md", "# sample\n\nSee [the author guide](docs/authors.md).\n")
        self.write("docs/authors.md", "Set `max_retries` to retry.\n")
        self.write("src/calc.py", self.read("src/calc.py") + "\nmax_retries = 3\n")
        self.commit_all("author instructions")
        self.assertIn(
            "- `docs/authors.md` (changed in this diff): mentions `max_retries`", self.prompt()
        )

    def test_the_session_is_told_whose_the_instruction_files_are(self):
        """AC-10: said before the task, so a session that loaded AGENTS.md reads it first"""
        self.write("AGENTS.md", "# sample\n\nWrite change.md before any change.\n")
        self.commit_all("author instructions")
        p = self.prompt()
        head = flat(p[: p.index("# What you are reviewing")])
        self.assertIn("`AGENTS.md`", head)
        self.assertIn("author's workflow", head)
        self.assertIn("role", head)
        self.assertIn("checklist", head)
        # the checklist it applies is still in the prompt
        self.assertIn("## Checklist", p)


class DiagnosisPrompt(unittest.TestCase):
    def test_the_session_is_told_whose_the_instruction_files_are(self):
        """AC-10"""
        with open(os.path.join(ROOT, "prompts", "diagnose.md"), encoding="utf-8") as fh:
            text = fh.read()
        head = flat(text[: text.index("Branch `$branch`")])
        self.assertIn("`AGENTS.md`", head)
        self.assertIn("author's workflow", head)
        self.assertIn("role", head)


class Version(unittest.TestCase):
    def test_prompt_version_moved(self):
        """AC-7, AC-10: both change the prompt as revali renders it"""
        self.assertRegex(PROMPT_VERSION, r"^\d+$")
        self.assertGreaterEqual(int(PROMPT_VERSION), 26)


if __name__ == "__main__":
    unittest.main()
