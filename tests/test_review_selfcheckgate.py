"""Reviewer acceptance tests for feature/ac-selfcheck: when the AC self-check applies.

AC-1: `[review] selfcheck` (false) and `selfcheck_min_lines` (300) are in the defaults; a
      wrong type or a negative minimum is a configuration problem like any other invalid
      key; with the defaults and no file, preflight says and does what it did.
AC-2: the check applies before the first round, to a change that is not `kind: docs`, of at
      least `selfcheck_min_lines` lines by the count of preflight's `diff:` line, the same
      way for `run`, `run --dry-run` and `preflight`; when it does not apply nothing about
      it is printed and nothing stops.
AC-3: required and missing: exit 2, the message names the file, the two line forms and the
      key.
AC-6: the check comes before the secrets scan, lint and the baseline, so a stop for it
      starts no session; a passing check prints `selfcheck: <n> AC, <m> not met`, which is
      also in logs/revali.log.
AC-9: nothing changes for a project that neither sets the key nor writes the file.

The fixture's branch adds 4 lines to src/calc.py; its change.md has AC-1 and AC-2, kind
feature. A key added to revali.toml is one more line in the diff.
"""

import os
import re

from revali import EXIT_ACTION, EXIT_ERROR, EXIT_OK
from revali.config import UserConfig, load_project_config
from revali.preflight import Stop, preflight
from tests.fixtures.make_sample_repo import PY
from tests.helpers import RepoCase, claude_entry, run_cli

SHOWN = ".revali/feature__mul/selfcheck.md"
FORM = "- AC-n: <code location>; <test name>"
FORM_NOT_MET = "- AC-n: not met: <reason>"
BOTH = "- AC-1: src/calc.py mul; test_calc.test_mul\n- AC-2: src/calc.py mul; test_calc.test_zero\n"
REQUIRED = ("selfcheck = true", "selfcheck_min_lines = 0")


class ListLog:
    """What preflight is given as its log: the stage lines, in order."""

    def __init__(self, lines):
        self.lines = lines

    def stage(self, stage, msg):
        self.lines.append("%s: %s" % (stage, msg))

    def detail(self, msg):
        pass


def about(lines):
    """The lines that say anything about the self-check."""
    return [line for line in lines if "selfcheck" in line.lower()]


def counted(lines):
    """The number preflight's `diff:` line printed."""
    found = [m.group(1) for m in (re.search(r"diff: (\d+) lines", ln) for ln in lines) if m]
    assert len(found) == 1, lines
    return int(found[0])


def summaries(lines):
    """The `selfcheck: <n> AC, <m> not met` lines, without what stands before them."""
    found = (re.search(r"selfcheck: \d+ AC, \d+ not met$", line.rstrip()) for line in lines)
    return [m.group(0) for m in found if m]


class SelfcheckRepo(RepoCase):
    """The fixture, with what these tests do to it. No tests of its own."""

    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"

    def review_keys(self, *lines):
        """Add lines to the project's `[review]` table and commit."""
        toml = self.read("revali.toml")
        self.assertEqual(toml.count("[review]\n"), 1, toml)
        added = "".join(line + "\n" for line in lines)
        self.write("revali.toml", toml.replace("[review]\n", "[review]\n" + added))
        self.commit_all("project keys")

    def pad(self, rows, name="pad"):
        """A new source file of `rows` lines, committed."""
        self.write("src/%s.py" % name, "".join("%s_%d = %d\n" % (name, i, i) for i in range(rows)))
        self.commit_all("more code")

    def the_file(self):
        return os.path.join(self.rdir(), "selfcheck.md")

    def author_writes(self, content):
        """The author's file, byte for byte (`content` is text or bytes)."""
        data = content if isinstance(content, bytes) else content.encode("utf-8")
        with open(self.the_file(), "wb") as fh:
            fh.write(data)

    def refused(self, **kwargs):
        lines = []
        with self.assertRaises(Stop) as caught:
            preflight(self.repo, log=ListLog(lines), **kwargs)
        return caught.exception, lines

    def passed(self, **kwargs):
        lines = []
        preflight(self.repo, log=ListLog(lines), **kwargs)
        return lines


class Keys(SelfcheckRepo):
    def test_the_defaults_are_off_and_300_lines(self):
        """AC-1, AC-9: the project file sets neither key, so the values are the defaults:
        false and 300. A change of 324 lines without the file passes preflight as before,
        with its `diff:` and `ok:` lines and no line about the self-check."""
        cfg = load_project_config(self.repo, UserConfig()).review
        self.assertIs(cfg.selfcheck, False)
        self.assertEqual(cfg.selfcheck_min_lines, 300)
        self.pad(320)
        lines = self.passed()
        self.assertEqual(counted(lines), 324)
        self.assertEqual(about(lines), [])
        self.assertTrue(lines[-1].startswith("preflight: ok: Add mul to calc"), lines)

    def test_a_wrong_type_or_a_negative_minimum_is_a_config_problem(self):
        """AC-1: each bad value stops preflight the way another invalid `[review]` key does
        (`max_fixes = "two"`: exit 1), and the message names the key."""
        base = self.read("revali.toml")
        self.write("revali.toml", base.replace("max_fixes = 2", 'max_fixes = "two"'))
        known, _ = self.refused()
        self.assertEqual(known.exit_code, EXIT_ERROR, known.message)
        self.assertIn("review.max_fixes", known.message)
        for line, key in [
            ('selfcheck = "yes"', "review.selfcheck"),
            ("selfcheck = 1", "review.selfcheck"),
            ('selfcheck_min_lines = "300"', "review.selfcheck_min_lines"),
            ("selfcheck_min_lines = true", "review.selfcheck_min_lines"),
            ("selfcheck_min_lines = 2.5", "review.selfcheck_min_lines"),
            ("selfcheck_min_lines = -1", "review.selfcheck_min_lines"),
        ]:
            with self.subTest(line=line):
                self.write("revali.toml", base.replace("[review]\n", "[review]\n%s\n" % line))
                stop, _ = self.refused()
                self.assertEqual(stop.exit_code, known.exit_code, stop.message)
                self.assertRegex(stop.message, r"%s\b(?!\.)" % re.escape(key))

    def test_a_minimum_of_zero_is_valid(self):
        """AC-1: only a negative minimum is refused; 0 with `selfcheck = false` and no file
        changes nothing."""
        self.review_keys("selfcheck = false", "selfcheck_min_lines = 0")
        self.assertEqual(about(self.passed()), [])


class Applies(SelfcheckRepo):
    def test_required_and_missing_stops_with_exit_2(self):
        """AC-3: `selfcheck = true`, the check applies (minimum 0, kind feature, no round)
        and there is no file: exit 2, and the message names the file, change.md, both line
        forms and the key."""
        self.review_keys(*REQUIRED)
        stop, _ = self.refused()
        self.assertEqual(stop.exit_code, EXIT_ACTION, stop.message)
        self.assertIn(SHOWN, stop.message.replace("\\", "/"))
        self.assertIn("change.md", stop.message)
        self.assertIn(FORM, stop.message)
        self.assertIn(FORM_NOT_MET, stop.message)
        # the key, apart from the file's name
        self.assertRegex(stop.message.replace("selfcheck.md", ""), r"\bselfcheck\b")

    def test_the_default_minimum_counts_preflights_lines_inclusive(self):
        """AC-2: with `selfcheck = true` and the default minimum, a change preflight counts
        as 299 lines (4 + 1 for the key + 294) needs no file and prints nothing about it;
        one line more makes it 300, and the missing file stops with exit 2."""
        self.review_keys("selfcheck = true")
        self.pad(294)
        lines = self.passed()
        self.assertEqual(counted(lines), 299)
        self.assertEqual(about(lines), [])
        self.pad(1, name="one")
        stop, lines = self.refused()
        self.assertEqual(counted(lines), 300)
        self.assertEqual(stop.exit_code, EXIT_ACTION, stop.message)
        self.assertIn(SHOWN, stop.message.replace("\\", "/"))

    def test_under_the_minimum_a_file_is_not_read(self):
        """AC-2: the change has fewer lines than the minimum, so even an empty file, which
        would stop a change the check applies to, stops nothing and nothing is printed."""
        self.review_keys("selfcheck = true", "selfcheck_min_lines = 1000")
        self.author_writes("")
        self.assertEqual(about(self.passed()), [])

    def test_kind_docs_is_exempt(self):
        """AC-2: the same project and branch as the AC-3 test, but `kind: docs`: no stop
        without the file, none with an empty one, and no line about it."""
        self.review_keys(*REQUIRED)
        with open(self.change_md(), "r", encoding="utf-8", newline="") as fh:
            text = fh.read()
        self.assertEqual(text.count("kind: feature\n"), 1, text)
        with open(self.change_md(), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text.replace("kind: feature\n", "kind: docs\n"))
        self.assertEqual(about(self.passed()), [])
        self.author_writes("")
        self.assertEqual(about(self.passed()), [])

    def test_run_dry_run_and_preflight_check_the_same_way(self):
        """AC-2, AC-3, AC-6: without the file all three commands end with exit 2 and name
        it, and `run` has started neither a sandbox session nor a Reviewer. With the file
        all three pass and print the summary line; `run` then starts its sessions, and the
        line is in logs/revali.log."""
        self.review_keys(*REQUIRED)
        for argv in (["preflight"], ["run", "--dry-run"], ["run", "--foreground"]):
            with self.subTest(argv=argv, file="missing"):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_ACTION, out)
                self.assertIn(SHOWN, out.replace("\\", "/"))
        self.assertEqual(self.fake_calls("runner"), [])
        self.assertEqual(self.fake_calls("claude"), [])

        self.author_writes(BOTH)
        self.claude(claude_entry())
        for argv in (["preflight"], ["run", "--dry-run"], ["run", "--foreground"]):
            with self.subTest(argv=argv, file="complete"):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_OK, out)
                self.assertEqual(summaries(out.splitlines()), ["selfcheck: 2 AC, 0 not met"])
        self.assertIn("baseline", [call["label"] for call in self.fake_calls("runner")])
        self.assertEqual(len(self.fake_calls("claude")), 1)
        log = self.read(".revali/feature__mul/logs/revali.log")
        self.assertIn("selfcheck: 2 AC, 0 not met", log)


class Order(SelfcheckRepo):
    def test_the_stop_comes_before_lint(self):
        """AC-6: the lint line fails. Without the file the stop is the self-check's, not
        lint's; with the file lint runs and its failure is the stop."""
        toml = self.read("revali.toml")
        self.assertEqual(toml.count('lint = ""'), 1, toml)
        failing = 'lint = "%s -c \\"import sys; sys.exit(3)\\""' % PY
        self.write("revali.toml", toml.replace('lint = ""', failing))
        self.review_keys(*REQUIRED)
        stop, lines = self.refused()
        self.assertEqual(stop.exit_code, EXIT_ACTION, stop.message)
        self.assertIn(SHOWN, stop.message.replace("\\", "/"))
        self.assertNotIn("lint failed", stop.message)
        self.assertEqual([line for line in lines if "lint:" in line], [])
        self.author_writes(BOTH)
        stop, lines = self.refused()
        self.assertIn("lint failed", stop.message)
        self.assertEqual(summaries(lines), ["selfcheck: 2 AC, 0 not met"])

    def test_the_stop_comes_before_the_secrets_scan(self):
        """AC-6: the diff adds an access key, which the secrets scan refuses with exit 1.
        Without the file the stop is the self-check's exit 2; with it, the scan's exit 1."""
        key = "AKIA" + "IOSFODNN7EXAMPLE"  # in two parts: this file is scanned too
        self.write("src/keys.py", 'AWS = "%s"\n' % key)
        self.review_keys(*REQUIRED)
        stop, _ = self.refused()
        self.assertEqual(stop.exit_code, EXIT_ACTION, stop.message)
        self.assertIn(SHOWN, stop.message.replace("\\", "/"))
        self.author_writes(BOTH)
        stop, _ = self.refused()
        self.assertEqual(stop.exit_code, EXIT_ERROR, stop.message)
        self.assertNotIn("selfcheck", stop.message)

    def test_the_stop_comes_before_the_baseline(self):
        """AC-6: the baseline preflight is given is not called when the self-check stops,
        and is called once when it passes."""
        self.review_keys(*REQUIRED)
        called = []
        stop, _ = self.refused(baseline=called.append)
        self.assertEqual(stop.exit_code, EXIT_ACTION, stop.message)
        self.assertEqual(called, [])
        self.author_writes(BOTH)
        self.passed(baseline=called.append)
        self.assertEqual(len(called), 1)
