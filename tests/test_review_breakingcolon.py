"""Reviewer acceptance tests for fix/merge-commit-authors, round 1, AC-5 (PR #188 round 2 F1):
the last wrapped line of a `BREAKING CHANGE:` that starts with a lower case word and a colon
stays with it, and a trailer such as `Refs: #9` below it is still left out.

Checked on `mergetext.compose`, which builds the merge commit's text from the branch's commit
messages: no process is needed for a rule of the text.
"""

import unittest
from types import SimpleNamespace

from revali import changedoc, mergetext
from revali.config import PrCfg
from revali.state import State

CFG = SimpleNamespace(
    pr=PrCfg(
        release_labels=["major", "minor", "patch", "docs"],
        kind_labels={"feature": "minor", "fix": "patch", "docs": "docs"},
    )
)
CHANGE = (
    "---\ntitle: Add rebase\nkind: feature\nauthor_model: writer-9\n---\n\n"
    "## What\nAdded a method.\n\n## Why\nIt was asked for.\n"
)
WHOLE = "BREAKING CHANGE: `method` takes one more value: `rebase`."


def carried(message):
    """The lines below the bullets of the text for a branch with this one commit message."""
    state = State(
        rounds=[{"round": 1, "model": "rev-a", "data": {"findings": []}}],
        validations=[{"number": 1, "result": "PASS", "platforms": []}],
    )
    text = mergetext.compose(CFG, changedoc.parse(CHANGE), state, [message], {1: "claude"}).body
    below = text.split("- Checked:", 1)[1].split("\n\n", 1)[1]
    return [" ".join(line.split()) for line in below.splitlines() if line.strip()]


class ALastLineWithAColon(unittest.TestCase):
    """AC-5"""

    def test_it_stays_when_the_message_ends_there(self):
        lines = carried(
            "Add a method\n\nBREAKING CHANGE: `method` takes one more\nvalue: `rebase`.\n"
        )
        self.assertIn(WHOLE, lines)
        self.assertEqual([line for line in lines if "rebase" in line], [WHOLE])

    def test_it_stays_and_a_trailer_below_it_is_left_out(self):
        lines = carried(
            "Add a method\n\nBREAKING CHANGE: `method` takes one more\nvalue: `rebase`.\n"
            "Refs: #9\n"
        )
        self.assertIn(WHOLE, lines)
        for line in lines:
            self.assertNotIn("Refs", line)
            self.assertNotIn("#9", line)


if __name__ == "__main__":
    unittest.main()
