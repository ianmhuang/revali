"""fix/prompt-blocking-rules (M3.57): the Severity section of the review prompt names every
rule that blocks a merge, not only the ones about findings, and the code blocks on each of
them when the Reviewer answered APPROVE."""

import re
import unittest

from revali import PROMPT_VERSION
from revali.preflight import preflight
from revali.review import APPROVE, CHANGES_REQUESTED, ac_gaps, build_prompt, compute_verdict
from revali.state import State
from tests.helpers import RepoCase, approve_response

FINDING_RULE = (
    "`high` and `medium` findings of kind `correctness` or `security` block the merge; "
    "`convention` blocks only at `high`; `low` never blocks."
)
OTHER_RULES = (
    "Whatever the findings say, a `test_changes` or `dependencies_changed` entry with "
    "`justified: false` blocks too, and so does an AC that is neither in a `covers` list nor "
    "in `not_testable` with a reason."
)
ENTRY = {"file": "some/file", "reason": "none given"}


class Prompt(RepoCase):
    def test_the_severity_section_names_every_blocking_rule(self):
        """AC-1: after the rule about findings, which is unchanged"""
        ctx = preflight(self.repo)
        ctx.log = None
        prompt = build_prompt(ctx, State(), self.rdir(), 1)
        section = re.search(r"(?ms)^## Severity\n(.*?)^## ", prompt)
        self.assertIsNotNone(section)
        self.assertIn(FINDING_RULE + " " + OTHER_RULES, " ".join(section.group(1).split()))


class Verdict(unittest.TestCase):
    """AC-2: each rule the prompt names overrides an APPROVE that has no finding."""

    def verdict(self, ac_ids=("AC-1",), **over):
        data = approve_response(**over)
        self.assertEqual((data["verdict"], data["findings"]), (APPROVE, []))
        return compute_verdict(data, ac_gaps(data, list(ac_ids)), True)[0]

    def test_unjustified_entries_block(self):
        for field in ("test_changes", "dependencies_changed"):
            for justified, expected in ((False, CHANGES_REQUESTED), (True, APPROVE)):
                with self.subTest(field=field, justified=justified):
                    entry = dict(ENTRY, justified=justified)
                    self.assertEqual(self.verdict(**{field: [entry]}), expected)

    def test_an_ac_without_a_test_or_a_reason_blocks(self):
        acs = ("AC-1", "AC-9")
        self.assertEqual(self.verdict(acs), CHANGES_REQUESTED)
        for reason, expected in (("", CHANGES_REQUESTED), ("needs hardware", APPROVE)):
            with self.subTest(reason=reason):
                listed = [{"ac": "AC-9", "reason": reason}]
                self.assertEqual(self.verdict(acs, not_testable=listed), expected)


class Version(unittest.TestCase):
    def test_prompt_version_moved(self):
        """AC-3"""
        self.assertGreaterEqual(int(PROMPT_VERSION), 29)


if __name__ == "__main__":
    unittest.main()
