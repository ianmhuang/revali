"""feature/ac-selfcheck (M3.61.1): the author's AC self-check, `.revali/<branch>/selfcheck.md`.

Preflight checks it before the first review round (AC-1 to AC-6); the Reviewer prompt does
not carry it (AC-7); the docs describe it (AC-8).

The fixture's branch changes 4 lines; its change.md has AC-1 and AC-2.
"""

import os
import unittest
from unittest import mock

from revali import EXIT_ACTION, EXIT_OK
from revali.config import ConfigError, UserConfig, load_project_config, parse_project_config
from revali.preflight import Stop, preflight
from tests.helpers import ROOT, RepoCase, claude_entry, run_cli

SHOWN = ".revali/feature__mul/selfcheck.md"
BOTH = "- AC-1: src/calc.py mul; test_calc.test_mul\n- AC-2: src/calc.py mul; test_calc.test_zero\n"
TOKEN = "SELFCHECK-TOKEN-7741"


def read(path):
    with open(path, "r", encoding="utf-8", newline="") as fh:
        return fh.read()


class _ListLog:
    def __init__(self):
        self.lines = []

    def stage(self, stage, msg):
        self.lines.append("%s: %s" % (stage, msg))

    def detail(self, msg):
        pass


class SelfcheckCase(RepoCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def configure(self, required=True, min_lines=0):
        """`[review] selfcheck` and `selfcheck_min_lines` in the project file, committed."""
        toml = self.read("revali.toml")
        keys = "selfcheck = %s\nselfcheck_min_lines = %d\n" % (
            "true" if required else "false",
            min_lines,
        )
        self.assertIn("max_diff_lines = 800\n", toml)
        self.write(
            "revali.toml", toml.replace("max_diff_lines = 800\n", "max_diff_lines = 800\n" + keys)
        )
        self.commit_all("selfcheck keys")

    def write_selfcheck(self, text):
        return self.write(SHOWN, text)

    def stop(self, **kwargs):
        with self.assertRaises(Stop) as cm:
            preflight(self.repo, **kwargs)
        return cm.exception

    def passes(self, **kwargs):
        log = _ListLog()
        ctx = preflight(self.repo, log=log, **kwargs)
        return ctx, log.lines

    def run_fg(self):
        return run_cli(["run", "--foreground"])


class Config(SelfcheckCase):
    def test_defaults(self):
        # AC-1
        cfg = load_project_config(self.repo, UserConfig()).review
        self.assertIs(cfg.selfcheck, False)
        self.assertEqual(cfg.selfcheck_min_lines, 300)

    def test_wrong_types_and_a_negative_minimum_are_config_errors(self):
        # AC-1
        base = self.read("revali.toml")
        for keys, expected in [
            ('selfcheck = "yes"\n', "review.selfcheck must be true/false"),
            ('selfcheck_min_lines = "300"\n', "review.selfcheck_min_lines must be an integer"),
            ("selfcheck_min_lines = -1\n", "review.selfcheck_min_lines must be >= 0"),
        ]:
            text = base.replace("[review]\n", "[review]\n" + keys, 1)
            with self.assertRaises(ConfigError) as caught:
                parse_project_config(text)
            self.assertTrue(
                any(expected in p for p in caught.exception.problems), caught.exception.problems
            )

    def test_defaults_without_a_file_print_nothing_new(self):
        # AC-1: the change is under 300 lines and there is no file; nothing about it is printed
        _, lines = self.passes()
        self.assertFalse([line for line in lines if "selfcheck" in line], lines)


class WhenItApplies(SelfcheckCase):
    def test_required_and_missing_stops_with_exit_2(self):
        # AC-3
        self.configure()
        stop = self.stop()
        self.assertEqual(stop.exit_code, EXIT_ACTION)
        self.assertIn(SHOWN, stop.message)
        self.assertIn("[review] selfcheck", stop.message)
        self.assertIn("- AC-n: <code location>; <test name>", stop.message)
        self.assertIn("- AC-n: not met: <reason>", stop.message)

    def test_kind_docs_is_exempt(self):
        # AC-2
        self.configure()
        self.write(
            ".revali/feature__mul/change.md",
            read(self.change_md()).replace("kind: feature", "kind: docs", 1),
        )
        _, lines = self.passes()
        self.assertFalse([line for line in lines if "selfcheck" in line], lines)

    def test_a_change_under_the_minimum_is_exempt(self):
        # AC-2: the branch changes fewer than 1000 lines by preflight's count
        self.configure(min_lines=1000)
        ctx, lines = self.passes()
        self.assertLess(ctx.diff_lines, 1000)
        self.assertFalse([line for line in lines if "selfcheck" in line], lines)

    def test_the_minimum_counts_preflight_lines_inclusive(self):
        # AC-2: a minimum equal to preflight's own count applies, one above it does not
        self.configure(min_lines=0)
        ctx, _ = self.passes(rounds_done=1)
        count = ctx.diff_lines  # rewriting the added key line below keeps the count
        for minimum, applies in [(count, True), (count + 1, False)]:
            toml = self.read("revali.toml")
            self.write(
                "revali.toml",
                toml.replace(
                    [line for line in toml.splitlines() if "selfcheck_min_lines" in line][0],
                    "selfcheck_min_lines = %d" % minimum,
                ),
            )
            self.commit_all("minimum %d" % minimum)
            if applies:
                self.assertEqual(self.stop().exit_code, EXIT_ACTION)
            else:
                ctx, _ = self.passes()
                self.assertEqual(ctx.diff_lines, count)

    def test_after_the_first_round_nothing_is_checked(self):
        # AC-2: from round 2 on, even with a broken file
        self.configure()
        self.write_selfcheck("nothing here\n")
        _, lines = self.passes(rounds_done=1)
        self.assertFalse([line for line in lines if "selfcheck" in line], lines)

    def test_preflight_and_dry_run_check_the_same_way(self):
        # AC-2
        self.configure()
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertIn(SHOWN, out)
        code, out = run_cli(["run", "--dry-run"])
        self.assertEqual(code, EXIT_ACTION, out)
        self.assertIn(SHOWN, out)
        self.write_selfcheck(BOTH)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        code, out = run_cli(["run", "--dry-run"])
        self.assertEqual(code, EXIT_OK, out)


class TheFile(SelfcheckCase):
    def test_every_ac_with_a_line_passes_and_says_so(self):
        # AC-4, AC-6
        self.configure()
        self.write_selfcheck(BOTH)
        _, lines = self.passes()
        self.assertIn("preflight: selfcheck: 2 AC, 0 not met", lines)

    def test_a_missing_ac_is_named_and_stops(self):
        # AC-4
        self.configure()
        self.write_selfcheck("- AC-1: src/calc.py; test_mul\n- AC-10: something else\n")
        stop = self.stop()
        self.assertEqual(stop.exit_code, EXIT_ACTION)
        self.assertIn("no line for AC-2;", stop.message)
        self.assertNotIn("AC-1,", stop.message)

    def test_an_empty_file_names_every_ac(self):
        # AC-4
        self.configure()
        self.write_selfcheck("")
        stop = self.stop()
        self.assertEqual(stop.exit_code, EXIT_ACTION)
        self.assertIn("no line for AC-1, AC-2;", stop.message)

    def test_line_forms(self):
        # AC-4: optional indent, `-` or `*` bullet or none, an ASCII or a full-width colon
        self.configure()
        self.write_selfcheck("  * AC-1: src/calc.py\nAC-2\uff1a src/calc.py\n")
        _, lines = self.passes()
        self.assertIn("preflight: selfcheck: 2 AC, 0 not met", lines)

    def test_an_id_only_in_prose_does_not_count(self):
        # AC-4: the id must start the line
        self.configure()
        self.write_selfcheck("- AC-1: src/calc.py\nSee AC-2: later.\n")
        self.assertIn("no line for AC-2;", self.stop().message)

    def test_extra_ids_are_a_note(self):
        # AC-4
        self.configure()
        self.write_selfcheck(BOTH + "- AC-9: left over\n")
        _, lines = self.passes()
        self.assertIn(
            "preflight: note: %s names AC-9, which change.md does not have" % SHOWN, lines
        )

    def test_not_utf8_stops(self):
        # AC-4
        self.configure()
        path = self.write_selfcheck("")
        with open(path, "wb") as fh:
            fh.write(b"- AC-1: \xff\xfe\n- AC-2: x\n")
        stop = self.stop()
        self.assertEqual(stop.exit_code, EXIT_ACTION)
        self.assertIn("%s is not valid UTF-8" % SHOWN, stop.message)

    def test_a_bom_and_crlf_are_read(self):
        # AC-4
        self.configure()
        path = self.write_selfcheck("")
        with open(path, "wb") as fh:
            fh.write(b"\xef\xbb\xbf- AC-1: a\r\n- AC-2: b\r\n")
        _, lines = self.passes()
        self.assertIn("preflight: selfcheck: 2 AC, 0 not met", lines)

    def test_a_file_is_checked_when_not_required(self):
        # AC-4: selfcheck = false still checks a file the author wrote
        self.configure(required=False)
        self.write_selfcheck("- AC-1: src/calc.py\n")
        self.assertEqual(self.stop().exit_code, EXIT_ACTION)

    def test_no_file_and_not_required_passes_silently(self):
        # AC-2
        self.configure(required=False)
        _, lines = self.passes()
        self.assertFalse([line for line in lines if "selfcheck" in line], lines)

    def test_not_met_passes_with_a_note(self):
        # AC-5, AC-6
        self.configure()
        self.write_selfcheck("- AC-1: src/calc.py; test_mul\n- AC-2: Not met: zero is next\n")
        _, lines = self.passes()
        self.assertIn("preflight: selfcheck: 2 AC, 1 not met", lines)
        notes = [line for line in lines if "not met; say in change.md why" in line]
        self.assertEqual(len(notes), 1, lines)
        self.assertIn("marks AC-2 not met", notes[0])

    def test_a_stop_comes_before_secrets_lint_and_the_baseline(self):
        # AC-6
        self.configure()
        called = []
        with mock.patch("revali.preflight.check_secrets", side_effect=called.append):
            with mock.patch("revali.preflight.check_lint", side_effect=called.append):
                self.stop(baseline=called.append)
        self.assertEqual(called, [])

    def test_the_summary_reaches_the_run_log(self):
        # AC-6
        self.configure()
        self.write_selfcheck(BOTH)
        code, out = run_cli(["run", "--dry-run"])
        self.assertEqual(code, EXIT_OK, out)
        log = read(os.path.join(self.rdir(), "logs", "revali.log"))
        self.assertIn("selfcheck: 2 AC, 0 not met", log)


class NotInThePrompt(SelfcheckCase):
    def test_neither_its_content_nor_its_name(self):
        # AC-7
        self.configure()
        self.write_selfcheck(BOTH + "- AC-3: %s\n" % TOKEN)
        self.claude(claude_entry())
        code, out = self.run_fg()
        self.assertEqual(code, EXIT_OK, out)
        sessions = self.fake_calls("claude")
        self.assertEqual(len(sessions), 1)
        self.assertNotIn(TOKEN, sessions[0]["prompt"])
        # the diff carries the new revali.toml keys; the file's name never appears
        self.assertNotIn("selfcheck.md", sessions[0]["prompt"])


class Docs(unittest.TestCase):
    def test_the_docs_describe_the_file_and_the_keys(self):
        # AC-8
        configuration = read(os.path.join(ROOT, "docs", "configuration", "review.md"))
        self.assertIn("selfcheck_min_lines", configuration)
        self.assertIn("`[review] selfcheck`", configuration)
        files = read(os.path.join(ROOT, "docs", "files", "branch.md"))
        self.assertIn("selfcheck.md", files)
        self.assertIn("not met", files)
        template = read(os.path.join(ROOT, "templates", "revali.toml"))
        self.assertIn("# selfcheck = ", template)
        self.assertIn("# selfcheck_min_lines = ", template)
        # M3.69.2: the AGENTS.md block points to the skill and no longer repeats it
        self.assertIn("selfcheck.md", read(os.path.join(ROOT, "skill", "SKILL.md")))

    def test_the_readme_stays_short(self):
        # AC-8
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            self.assertLessEqual(len(fh.read().splitlines()), 200)


if __name__ == "__main__":
    unittest.main()
