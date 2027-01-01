"""release/1.0.0: the 1.0.0 changelog section (AC-2 to AC-4, AC-8), README's table of the
engines (AC-5) and the audit's findings (AC-6, AC-7). The version itself is pinned in the
tests docs/releasing.md names. Documents are read with their whitespace folded; headings are
looked up, never taken by position, so a newer section does not break these tests."""

import hashlib
import os
import re
import unittest

from revali import PROMPT_VERSION, STATE_VERSION
from revali.config import load_defaults
from revali.engines.agy import AgyEngine
from revali.engines.claude import ClaudeEngine
from revali.project_init import AUTHOR_TOOLS
from tests.helpers import ROOT

NEW = "## 1.0.0 - 2026-12-16"
PREVIOUS = "## 0.9.0 - 2026-12-07"
# every PR merged between v0.9.0 and this change (`git log --oneline v0.9.0..main`)
RELEASE_PRS = list(range(139, 154))
# sha256 of CHANGELOG.md from the 0.9.0 heading to the end, and of the preamble (up to the
# first section, whichever release that is), as v0.9.0 has them. A deliberate edit of a
# released section updates the hash.
RELEASED_SHA256 = "e1f1743c18bb4b884cb523dd7ed48e386c2eea5aac8196bca013295ca7a99f63"
PREAMBLE_SHA256 = "5bd589852800d0c0b8380e264e8c2ff86e7ec7eacd1d239100447f28ab786b0d"


def raw(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", newline="") as fh:
        return fh.read()


def flat(*parts):
    return " ".join(raw(*parts).split())


def comments(name):
    """A TOML file's text with the `#` that starts a comment dropped, folded."""
    return " ".join(re.sub(r"(^|\s)#+(?=\s)", " ", raw(*name.split("/"))).split())


def section_100():
    return raw("CHANGELOG.md").split("\n%s\n" % NEW, 1)[1].split("\n## ", 1)[0]


def part(name):
    """The lines of the 1.0.0 section from the line that starts with `name` to the next
    blank line, folded."""
    body = section_100()
    start = body.index("\n" + name)
    return " ".join(body[start:].split("\n\n", 1)[0].split())


class Needles(unittest.TestCase):
    def all_in(self, needles, text):
        for needle in needles:
            with self.subTest(needle=needle):
                self.assertIn(needle, text)


class Placement(unittest.TestCase):
    """AC-2, AC-8"""

    def test_the_new_section_is_directly_above_0_9_0(self):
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
        named = {int(n) for n in re.findall(r"#(\d+)\b", section_100())}
        self.assertEqual(sorted(set(RELEASE_PRS) - named), [], "PRs left out")
        self.assertEqual(sorted(named - set(RELEASE_PRS)), [], "PRs not of this release")


class Section(Needles):
    """AC-2 to AC-4"""

    def test_the_first_sentence_names_both_tools_in_both_roles(self):
        first = " ".join(section_100().split()).split(". ", 1)[0]
        self.all_in(
            (
                "Claude Code and agy (the Antigravity CLI, Gemini models) are both supported",
                "as the Developer's tool",
                "as the engine of the Reviewer and the diagnosis",
            ),
            first,
        )

    def test_the_version_rules_apply_from_here(self):
        lead = " ".join(section_100().strip().split("\n\n", 1)[0].split())
        self.assertIn(
            "From this release on the version numbers follow the rules of docs/releasing.md, "
            "step 3",
            lead,
        )

    def test_upgrading(self):
        self.all_in(
            (
                "Nothing has to change in a project that runs on 0.9.0 with Claude",
                "`[review] budget_tokens` and `[validate] budget_tokens` (#139), default 0",
                "`[engines.<name>] effort` and `tier_effort` (#140)",
                "the table `[engines.agy]` (#143)",
                "0.9.0 refuses `budget_tokens`, and `effort` and `tier_effort` in an "
                "`[engines.<name>]` table, as unknown keys "
                'and `engine = "agy"` as an unknown engine',
                '`[review] effort` and `[validate] effort` are `"auto"` (#140), which is `high` '
                "on claude",
                "`[review] doc_roots` adds `AGENTS.md`",
                "`revali init` writes `AGENTS.md` and one thin entry file per author tool",
                "`kept CLAUDE.md (old block)`",
                "STATE_VERSION 12 to 13",
                "a `state.json` written by 0.9.0 is read, with the tokens at zero",
                "PROMPT_VERSION goes from 23 to 28",
                "A `gh` that hangs until its timeout",
                "Unchanged: the exit codes",
            ),
            part("Upgrading from 0.9.0:"),
        )

    def test_what_upgrading_says_is_the_code(self):
        defaults = load_defaults()
        self.assertEqual(defaults["review"]["budget_tokens"], 0)
        self.assertEqual(defaults["validate"]["budget_tokens"], 0)
        self.assertEqual(defaults["review"]["effort"], "auto")
        self.assertEqual(defaults["validate"]["effort"], "auto")
        self.assertEqual(defaults["engines"]["claude"]["effort"], "high")
        self.assertEqual(defaults["engines"]["claude"]["tier_effort"], {})
        self.assertIn("AGENTS.md", defaults["review"]["doc_roots"])
        # 13 and "28" when 1.0.0 is released; a later bump keeps the released section true
        self.assertGreaterEqual(STATE_VERSION, 13)
        self.assertGreaterEqual(int(PROMPT_VERSION), 28)

    def test_the_audit(self):
        self.all_in(
            (
                "From the 1.0.0 audit:",
                "bench/README.md says where agy's notes go",
                "are the claude engine's",
                "at most one issue per failing platform",
                "say when `budget_tokens` has to be above 0",
                "13 smaller corrections",
            ),
            part("Documentation:"),
        )

    def test_known_issues(self):
        self.all_in(
            (
                "From the 1.0.0 audit: prompts/review.md does not tell the Reviewer",
                "revali blocks on them whatever the verdict says",
                "two benchmark cases run once each",
                "agy's login has been checked on Windows and Linux only",
            ),
            part("Known issues:"),
        )


class ReadmeTable(Needles):
    """AC-5"""

    def setUp(self):
        block = raw("docs", "overview.md").split("\n## Claude Code, agy and Codex\n\n", 1)[1]
        lead, table = block.split("\n\n", 2)[:2]
        self.lead = " ".join(lead.split())
        rows = [[c.strip() for c in ln.strip("|").split("|")] for ln in table.splitlines()]
        self.header, self.rows = rows[0], rows[2:]

    def test_shape(self):
        self.assertEqual(self.header, ["", "Claude Code", "agy", "Codex"])
        self.assertEqual([len(r) for r in self.rows], [4, 4, 4])
        self.assertIn("Claude Code and agy (the Antigravity CLI, Gemini models) are", self.lead)
        self.assertIn("supported in either role; Codex", self.lead)

    def test_the_developer_row(self):
        name, claude, agy, codex = self.rows[0]
        self.assertTrue(name.startswith("Developer"), name)
        self.assertIn("`revali init --author claude`", claude)
        self.all_in(("`revali init --author agy`", "`revali run --foreground`"), agy)
        self.assertLessEqual({"claude", "agy"}, set(AUTHOR_TOOLS))
        # feature/codex-developer AC-4: what was tried, and that it is no more than that
        self.all_in(("tried on Windows only", "two headless and one interactive"), codex)
        self.assertIn("`revali init --author codex`", codex)

    def test_the_reviewer_row(self):
        name, claude, agy, codex = self.rows[1]
        self.assertTrue(name.startswith("Reviewer and diagnosis"), name)
        self.assertIn('`"claude"`, the default', claude)
        self.all_in(("logged in once", "not on macOS", "`budget_tokens`"), agy)
        # docs/model-comparison: compared since, so the row says what came out and where it is
        self.all_in(
            (
                "logged in once",
                "not on macOS",
                "`budget_tokens`",
                "as many known bugs as Claude and overrated more findings",
                "(model-comparison.md)",
            ),
            codex,
        )
        self.assertIn("(model-comparison.md)", agy)
        defaults = load_defaults()
        self.assertEqual(defaults["review"]["engine"], "claude")
        self.assertEqual(defaults["validate"]["engine"], "claude")
        self.assertFalse(AgyEngine.priced)
        self.assertTrue(ClaudeEngine.priced)

    def test_the_api_key_row(self):
        name, claude, agy, codex = self.rows[2]
        self.assertIn("API key", name)
        self.all_in(("off by default", "`[engines.claude] api_key_env`"), claude)
        self.assertEqual(agy, "no")
        self.assertEqual(codex, "no; a session never gets one")
        self.assertEqual(load_defaults()["engines"]["claude"]["api_key_env"], "")


class AuditHighAndMedium(Needles):
    """AC-6"""

    def test_bench_notes(self):
        text = flat("bench", "README.md")
        self.assertIn(
            "are printed as `note:` lines, each once per run, and are not in `results.json`", text
        )
        self.assertNotIn("land in the case's `notes`", text)

    def test_which_engines_recognise_limits_and_overloads(self):
        self.all_in(
            (
                "The claude and codex engines recognise a limit and an overload",
                "`reviewer session failed (exit <n>): <agy's error>; raw output saved to <path>`",
            ),
            flat("docs", "workflow", "results.md"),
        )

    def test_one_issue_per_failing_platform(self):
        self.assertIn(
            "at most one `gh issue create` per failing platform",
            flat("docs", "side-effects", "comments-issues.md"),
        )

    def test_budget_tokens(self):
        for name in ("templates/revali.toml", "defaults.toml"):
            with self.subTest(name=name):
                text = comments(name)
                self.assertIn("has to be above 0 on an engine that reports tokens", text)
                self.assertIn("and 0 on the claude engine", text)
                self.assertNotIn("0 = none (the claude engine", text)


class AuditLow(Needles):
    """AC-7"""

    def test_readme(self):
        text = flat("docs", "commands.md") + flat("docs", "development.md")
        self.all_in(
            (
                "checks only (no lint, no sandbox probe, no baseline)",
                "each test in its own copy of a fixture repository",
            ),
            text,
        )
        self.assertNotIn("every test builds its own repository", text)

    def test_conventions(self):
        self.assertIn(
            "the agy hook's read of the policy file revali wrote for it", flat("CONVENTIONS.md")
        )

    def test_sandbox(self):
        self.all_in(
            (
                "at `<sandbox_dir>/<repo>/<branch>-<key>/<label>/` (`sandbox_dir` defaults to "
                "`~/.revali/sandbox`;",
                "The wall time of a sandbox session that returned a result",
                "a validation that stopped at `setup` or `build` has it in `run: timing` only",
                "A step that times out under the local runner leaves none of its output in the log",
                "The wsl runner's clone is the exception",
            ),
            " ".join(
                [flat("docs", "sandbox.md")]
                + [flat("docs", "sandbox", page) for page in ("session.md", "wsl.md")]
            ),
        )

    def test_configuration(self):
        self.all_in(
            ("a `run:` line with the tokens without a price, when there are any, comes between",),
            flat("docs", "configuration", "api-key.md"),
        )
        self.assertIn(
            "name the guards added to `new_test` (also when an earlier step failed",
            flat("docs", "configuration", "validation.md"),
        )

    def test_side_effects(self):
        self.assertIn(
            "cost (and the token count, for an engine that reports no price)",
            flat("docs", "side-effects", "comments-issues.md"),
        )

    def test_files(self):
        user = flat("docs", "files", "user.md")
        self.assertIn(
            "[tools/bench_case.py](../../tools/bench_case.py), which builds a benchmark case", user
        )
        text = flat("docs", "files", "branch.md")
        self.all_in(
            (
                "`<label>.sh`",
                "`<label>-<step>.cmd`",
                "`pr-body.md`",
                "`comment-review-<round>.md`",
                "`comment-validate-<validation>.md`",
            ),
            text,
        )
        self.assertNotIn("nothing in revali reads it", text + user)

    def test_the_windows_runner(self):
        self.all_in(
            (
                "runner for windows (the default, wsl, is refused there)",
                "[validate.windows] takes local or ssh",
            ),
            comments("templates/revali.toml"),
        )
        self.assertEqual(load_defaults()["validate"]["platform"]["runner"], "wsl")


if __name__ == "__main__":
    unittest.main()
