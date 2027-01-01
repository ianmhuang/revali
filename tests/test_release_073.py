"""release/0.7.3: the 0.7.3 changelog section (AC-2 to AC-5) and the audit's lows (AC-6). The
version itself is pinned in the tests docs/releasing.md names. Documents are read with their
whitespace folded, so a rewrap does not matter but dropping a corrected statement does.
Headings are looked up, never taken by position, so a newer section does not break these
tests."""

import hashlib
import os
import re
import unittest

from revali import PROMPT_VERSION
from revali.changedoc import parse
from tests.fixtures.make_sample_repo import CHANGE_MD
from tests.helpers import ROOT

NEW = "## 0.7.3 - 2026-12-03"
PREVIOUS = "## 0.7.2 - 2026-12-01"
# every PR merged between v0.7.2 and this change (`git log --oneline v0.7.2..main`)
RELEASE_PRS = [128]
# sha256 of CHANGELOG.md from the 0.7.2 heading to the end, as v0.7.2 has it. A deliberate
# edit of a released section updates this hash.
RELEASED_SHA256 = "af8ff24de584b7fb4a9a8755eb13f3732331fb75931d4db82fedd5c4fc4476c1"
# sha256 of the preamble, CHANGELOG.md up to its first section whichever release that is,
# as v0.7.2 has it
PREAMBLE_SHA256 = "5bd589852800d0c0b8380e264e8c2ff86e7ec7eacd1d239100447f28ab786b0d"


def raw(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", newline="") as fh:
        return fh.read()


def flat(*parts):
    return " ".join(raw(*parts).split())


def section_073():
    text = raw("CHANGELOG.md")
    return text.split("\n%s\n" % NEW, 1)[1].split("\n## ", 1)[0]


def part(name):
    """The lines of the 0.7.3 section from the line that starts with `name` to the next
    blank line, folded."""
    body = section_073()
    start = body.index("\n" + name)
    return " ".join(body[start:].split("\n\n", 1)[0].split())


class Changelog(unittest.TestCase):
    """AC-2 to AC-5"""

    def test_the_new_section_is_directly_above_0_7_2(self):
        headings = [line for line in raw("CHANGELOG.md").split("\n") if line.startswith("## ")]
        self.assertEqual(headings.count(NEW), 1)
        self.assertEqual(headings[headings.index(NEW) + 1], PREVIOUS)

    def test_the_preamble_and_released_sections_are_unchanged(self):
        text = raw("CHANGELOG.md")
        released = text[text.index(PREVIOUS) :]
        self.assertEqual(hashlib.sha256(released.encode("utf-8")).hexdigest(), RELEASED_SHA256)
        preamble = text[: text.index("\n## ") + 1]
        self.assertEqual(hashlib.sha256(preamble.encode("utf-8")).hexdigest(), PREAMBLE_SHA256)

    def test_every_pr_of_the_release_and_no_other(self):
        named = {int(n) for n in re.findall(r"#(\d+)\b", section_073())}
        self.assertEqual(sorted(set(RELEASE_PRS) - named), [], "PRs left out")
        self.assertEqual(sorted(named - set(RELEASE_PRS)), [], "PRs not of this release")

    def test_opens_with_one_lead_sentence(self):
        lead = " ".join(section_073().strip().split("\n\n", 1)[0].split())
        self.assertEqual(len(re.findall(r"\.(\s|$)", lead)), 1, lead)
        for word in ("renames under both of its names", "closes the 0.7.2 known issue"):
            self.assertIn(word, lead)

    def test_upgrading(self):
        text = part("Upgrading from 0.7.2")
        for needle in (
            "PROMPT_VERSION goes from 21 to 22 (#128)",
            '"Dependency manifests in the diff above"',
            "either name of a rename",
            "`<old> (renamed to <new>)`",
            "(`setup.cfg` to `setup.cfg.bak`)",
            "a manifest the review's diff leaves out is still not",
            "Checklist item 9",
            "`skip-changelog`",
            "`revali.toml` keys",
            "`defaults.toml` values",
            "exit codes",
            "`state.json`",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_the_prompt_version_upgrading_names_is_the_code_s(self):
        # "22" when 0.7.3 was released; a later bump keeps the released section's number
        # true for its own release
        self.assertGreaterEqual(int(PROMPT_VERSION), 22)

    def test_what_upgrading_says_is_in_the_code_and_checklist(self):
        from revali.review import RENAMED_MANIFEST

        self.assertEqual(RENAMED_MANIFEST, "%s (renamed to %s)")
        self.assertIn(
            "The change that releases a version may carry", flat("checklists", "default.md")
        )

    def test_documentation_names_the_side_effects_blocks(self):
        text = part("Documentation:")
        self.assertIn("`### <platform>: RESULT` block per platform (#128)", text)
        self.assertIn(
            "`### <platform>: RESULT` block per platform",
            flat("docs", "side-effects", "comments-issues.md"),
        )

    def test_documentation_names_the_audit_fixes(self):  # review round 1 F1
        text = part("Documentation:")
        for needle in (
            "From the 0.7.3 audit:",
            # the Reviewer's and the diagnosis session's inputs
            "README and docs/workflow.md say the Reviewer gets change.md, the Developer's "
            "What and Why included, and not the Developer's session",
            "the diagnosis session gets neither session",
            # the probe
            "docs/sandbox.md and docs/configuration.md say only the preflight of "
            "`revali run` probes the runners, `revali preflight` and `run --dry-run` none",
            # the AC rule
            "templates/change.md, skill/SKILL.md and docs/workflow.md say that inside an "
            "AC's text only a list item or an `AC-n:` line",
            "`-AC-2 text` right under an AC joins its text",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_known_issues(self):
        text = part("Known issues")
        self.assertIn("None new", text)
        # review round 1 follow-up 3: the 0.7.2 section's known issue stays there
        self.assertIn("The 0.7.2 section still lists the manifest gap this release closes", text)
        self.assertIn("released sections are not rewritten", text)


class AuditLows(unittest.TestCase):
    """AC-6"""

    def test_reviewer_inputs(self):
        for parts in (("docs", "workflow.md"),):
            with self.subTest(file=parts):
                text = flat(*parts)
                self.assertIn(
                    "the Reviewer gets change.md (the request, the acceptance criteria and the "
                    "Developer's What and Why), the diff and the documents the diff concerns, "
                    "not the Developer's session",
                    text,
                )
                self.assertNotIn("not the Developer's reasoning", text)
                # review round 1 follow-up 1: the diagnosis session's clause in the same
                # sentence
                self.assertIn("neither the Developer's session nor the Reviewer's", text)
                self.assertNotIn("nor the Reviewer's reasoning", text)

    def test_reviewer_prompt_carries_the_whole_change_md(self):
        self.assertIn("$change_md", raw("prompts", "review.md"))

    def test_only_the_run_probes_the_runner(self):
        sandbox = flat("docs", "sandbox", "ssh.md")
        self.assertIn("The preflight of `revali run` probes the host", sandbox)
        configuration = flat("docs", "configuration", "validation.md")
        self.assertIn(
            "The preflight of `revali run` probes the runner of every listed platform",
            configuration,
        )
        for text in (sandbox, configuration):
            self.assertIn("`revali preflight` and `run --dry-run` probe none", text)
        self.assertNotIn("(a dry run probes none)", configuration)

    def test_ac_rule_names_the_joined_line(self):
        for parts in (
            ("templates", "change.md"),
            ("skill", "SKILL.md"),
            ("docs", "workflow", "change.md"),
        ):
            with self.subTest(file=parts):
                text = flat(*parts).replace('"', "`")
                self.assertIn(
                    "inside an AC's text only a list item or an `AC-n:` line does, so "
                    "`-AC-2 text` right under an AC joins it",
                    text,
                )

    def test_the_ac_rule_is_what_the_parser_does(self):
        acs = "- AC-1: mul(a, b) returns the product of a and b for integers\n"
        assert acs in CHANGE_MD
        # right under an AC: joined, not reported
        doc = parse(CHANGE_MD.replace(acs, acs + "-AC-2 text\n"))
        self.assertEqual(doc.malformed_acs, [])
        self.assertIn("-AC-2 text", doc.acs[0][1])
        # after a blank line: reported
        doc = parse(CHANGE_MD.replace(acs, acs + "\n-AC-3 text\n"))
        self.assertEqual([line for _, line in doc.malformed_acs], ["-AC-3 text"])
        # a list item or an `AC-n:` line right under an AC: reported
        for line in ("1. AC-3 text", "AC-3: text"):
            with self.subTest(line=line):
                doc = parse(CHANGE_MD.replace(acs, acs + line + "\n"))
                self.assertEqual([found for _, found in doc.malformed_acs], [line])


if __name__ == "__main__":
    unittest.main()
