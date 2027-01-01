"""agy's own command rule on Windows (change agy-windows-command-regex).

On Windows shells agy matches `command(<x>)` against the whole command line, so the plain
prefix rule let only a bare `git log` through and a reviewer's `git log -n 5` ended its turn
(analysis M3.28.4b). On Windows each allowed prefix is written as a `command(regex:...)`
rule, matched by agy across the whole line; elsewhere the prefix rule stays. The pattern is
checked here with Python's `re.fullmatch`, which stands in for agy's whole-line match (the
host measurement is AC-6, by hand). The hook takes letters and digits as ASCII only, so it
refuses, without ending the turn, what the Windows rule would refuse.

Either platform is played with `agy.ON_WINDOWS`; the hook's Windows characters with
`agy_hook.SHELL_CHARS = agy_hook.WINDOWS_CHARS`.
"""

import os
import re
import unittest
from unittest import mock

from revali import PROMPT_VERSION
from revali.engines import agy, agy_hook
from revali.review import SHELL_ALLOW
from tests.test_review_agysession import ANSWER, AgyCase, content, rules
from tests.test_review_agywinchars import HookCase, decide

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ACCEPTED = (
    "git log",
    "git diff",
    "git show",
    "git log -n 5",
    "git diff main...HEAD",
    "git show HEAD^:src/calc.py",
    "git log --format=%H",
    "git show HEAD:src\\calc.py",
    "git  log  -n 1",
    "git diff HEAD~1 -- a.txt",
    "git log -3 -- tests/test_x.py",
)
REFUSED = (
    "git logx",
    "git push",
    "git status",
    "git log -n 1; echo x",
    "git log | more",
    "git log $(x)",
    "git log @x",
    "git log a,b",
    "git log 'a b'",
    'git log "a"',
    "git -c core.pager=x log",
    "git log -- é.txt",
    "git log\tHEAD",
    "echo git log",
)


def windows_rules(chars=None):
    """The command rules of a reviewer's settings on Windows."""
    patches = [mock.patch.object(agy, "ON_WINDOWS", True)]
    if chars is not None:
        patches.append(mock.patch.object(agy_hook, "WINDOWS_CHARS", chars))
    for p in patches:
        p.start()
    try:
        return [agy.command_rule(prefix) for prefix in SHELL_ALLOW]
    finally:
        for p in reversed(patches):
            p.stop()


def pattern_of(rule):
    """`command(regex:<p>)` gives <p>."""
    found = re.fullmatch(r"command\(regex:(.*)\)", rule, re.S)
    return found.group(1) if found else None


def matched(line, rules_):
    return any(re.fullmatch(pattern_of(r), line) for r in rules_)


class SettingsRules(AgyCase):
    """AC-1"""

    def settings(self, windows, **kw):
        with mock.patch.object(agy, "ON_WINDOWS", windows):
            return {"settings": agy.session_settings(self.request(**kw), ["tests"])}

    def test_windows_writes_one_regex_rule_per_prefix(self):
        allow = rules(self.settings(True), "allow")
        commands = [r for r in allow if r.startswith("command(")]
        self.assertEqual(len(commands), len(SHELL_ALLOW), allow)
        for rule in commands:
            self.assertIsNotNone(pattern_of(rule), rule)
        for prefix in SHELL_ALLOW:
            self.assertNotIn("command(%s)" % prefix, allow)

    def test_elsewhere_the_prefix_rules_stay(self):
        allow = rules(self.settings(False), "allow")
        commands = [r for r in allow if r.startswith("command(")]
        self.assertEqual(commands, ["command(%s)" % p for p in SHELL_ALLOW])

    def test_a_read_only_session_is_unchanged_on_both(self):
        for windows in (True, False):
            call = self.settings(windows, read_only=True, may_write=[], shell_allow=[])
            self.assertIn("command(*)", rules(call, "deny"))
            self.assertEqual([r for r in rules(call, "allow") if r.startswith("command(")], [])

    def test_the_session_writes_the_rule_of_the_platform_it_runs_on(self):
        self.run_session(ANSWER)
        (call,) = self.sessions()
        commands = [r for r in rules(call, "allow") if r.startswith("command(")]
        self.assertEqual(commands, [agy.command_rule(p) for p in SHELL_ALLOW])
        if os.name == "nt":
            self.assertTrue(all(pattern_of(r) for r in commands), commands)


class WindowsPattern(unittest.TestCase):
    """AC-2"""

    def test_accepted_lines(self):
        found = windows_rules()
        for line in ACCEPTED:
            self.assertTrue(matched(line, found), line)

    def test_refused_lines(self):
        found = windows_rules()
        for line in REFUSED:
            self.assertFalse(matched(line, found), line)

    def test_each_rule_holds_one_prefix(self):
        for prefix, rule in zip(SHELL_ALLOW, windows_rules(), strict=True):
            self.assertTrue(re.fullmatch(pattern_of(rule), prefix), rule)
            others = [p for p in SHELL_ALLOW if p != prefix]
            for other in others:
                self.assertFalse(re.fullmatch(pattern_of(rule), other + " -n 1"), rule)


class HookAscii(HookCase):
    """AC-3"""

    def test_a_non_ascii_letter_is_refused_and_named(self):
        for chars in (agy_hook.WINDOWS_CHARS, agy_hook.POSIX_CHARS):
            reason = decide("git log -- é.txt", self.policy, chars)
            self.assert_refused(reason, chars)
            self.assertIn("ASCII", reason)

    def test_a_non_ascii_digit_is_refused(self):
        reason = decide("git log -n ٣", self.policy, agy_hook.POSIX_CHARS)
        self.assert_refused(reason, "arabic-indic digit")

    def test_ascii_lines_still_pass(self):
        for line in ("git log -n 5", "git show HEAD^:src/x.py", "git diff HEAD~1 -- src"):
            self.assertEqual(decide(line, self.policy, agy_hook.WINDOWS_CHARS), "", line)

    def test_whitespace_other_than_a_space_is_refused_at_either_end(self):
        for line in ("\tgit log", "git log\t", "git log　"):
            self.assert_refused(decide(line, self.policy, agy_hook.WINDOWS_CHARS), repr(line))

    def test_a_character_that_does_not_print_is_named_by_code_point(self):  # r1 F1
        for line, name in (
            ("git log\t", "U+0009"),
            (" git log", "U+00A0"),
            ("git log　", "U+3000"),
        ):
            reason = decide(line, self.policy, agy_hook.WINDOWS_CHARS)
            self.assertIn("hold %s;" % name, reason)
        self.assertIn("hold é;", decide("git log é", self.policy, agy_hook.WINDOWS_CHARS))

    def test_every_line_the_hook_allows_the_windows_rule_takes(self):
        found = windows_rules()
        for line in ACCEPTED + REFUSED:
            if decide(line, self.policy, agy_hook.WINDOWS_CHARS) == "":
                self.assertTrue(matched(line, found), line)


class PolicyText(AgyCase):
    """AC-3: the tool policy above the prompt"""

    def test_the_policy_says_ascii(self):
        self.run_session(ANSWER)
        (call,) = self.sessions()
        self.assertIn("ASCII letters, digits", content(call))

    def test_prompt_version(self):
        self.assertGreaterEqual(int(PROMPT_VERSION), 28)


class CharsFromHook(unittest.TestCase):
    """AC-4"""

    def test_a_character_added_to_the_hook_set_reaches_the_rule(self):
        before = windows_rules()
        self.assertFalse(matched("git log a#b", before))
        after = windows_rules(agy_hook.WINDOWS_CHARS + "#")
        self.assertTrue(matched("git log a#b", after))

    def test_a_character_taken_out_leaves_the_rule(self):
        after = windows_rules(agy_hook.WINDOWS_CHARS.replace("%", ""))
        self.assertFalse(matched("git log --format=%H", after))
        self.assertTrue(matched("git log -n 5", after))


class Docs(unittest.TestCase):
    """AC-5"""

    def test_configuration_names_the_windows_rule(self):
        with open(os.path.join(REPO, "docs", "configuration", "agy.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("`regex:`", text)
        self.assertIn("whole command line", text)


if __name__ == "__main__":
    unittest.main()
