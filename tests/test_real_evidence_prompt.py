"""feature/real-evidence-review (M3.77): the review prompt says where an acceptance criterion
about a try on the real thing goes, and how to judge the result the author recorded."""

import re
import unittest

from revali import PROMPT_VERSION
from revali.preflight import preflight
from revali.review import APPROVE, ac_gaps, build_prompt, compute_verdict, render_review_md
from revali.state import State
from tests.helpers import RepoCase, approve_response


def flat(text):
    return " ".join(text.split())


class Prompt(RepoCase):
    def rendered(self, kind="feature"):
        ctx = preflight(self.repo)
        ctx.log = None
        ctx.doc.kind = kind
        return build_prompt(ctx, State(), self.rdir(), 1)

    def test_where_the_criterion_goes_for_every_kind(self):
        """AC-1"""
        for kind in ("feature", "fix", "docs"):
            with self.subTest(kind=kind):
                prompt = self.rendered(kind)
                section = re.search(r"(?ms)^## Tests you must write.*?^## Checklist", prompt)
                text = flat(section.group(0))
                self.assertIn(
                    "An AC that asks for a try on the real thing (step 3) goes into "
                    "`not_testable` whatever the change kind",
                    text,
                )
                for reason in ("`tried by the author: ", "`unverified: ", "`not shown: "):
                    self.assertIn(reason, text)
                self.assertIn("A test against a stand-in does not cover it.", text)

    def test_how_the_record_is_judged(self):
        """AC-2: each outcome is tied to its own consequence, in the step that checks the AC"""
        step = re.search(r"(?ms)^3\. Check every AC.*?^4\. ", self.rendered()).group(0)
        outcomes = [flat(part) for part in re.split(r"(?m)^   - ", step)[1:]]
        self.assertEqual(len(outcomes), 4)
        agrees, contradicts, missing, unverified = outcomes
        self.assertRegex(agrees, r"^it agrees.*no finding")
        self.assertRegex(contradicts, r"^it contradicts.*`correctness` / `high`")
        self.assertRegex(missing, r"no result, only that it ran, or less was tried")
        self.assertIn("`correctness` / `medium`", missing)
        self.assertRegex(unverified, r'"unverified".*no finding.*`summary`')


class Outcome(unittest.TestCase):
    def test_unverified_is_shown_and_does_not_block(self):
        """AC-1, AC-2: the reason reaches the review file, and the user decides"""
        reason = "unverified: no Python 3.11 at hand"
        data = approve_response(not_testable=[{"ac": "AC-9", "reason": reason}])
        acs = ["AC-1", "AC-9"]
        self.assertEqual(compute_verdict(data, ac_gaps(data, acs), True)[0], APPROVE)
        review = render_review_md(data, APPROVE, [], {}, acs)
        self.assertIn("- AC-9: not testable (%s)" % reason, review)


class Version(unittest.TestCase):
    def test_prompt_version_moved(self):
        """AC-6"""
        self.assertGreaterEqual(int(PROMPT_VERSION), 30)


if __name__ == "__main__":
    unittest.main()
