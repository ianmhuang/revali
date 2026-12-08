"""Review tests for agy-windows-command-regex: agy's own command rules on Windows.

AC-1: on Windows a session with a shell allowlist holds one `command(regex:...)` rule per
allowed prefix and no plain `command(<prefix>)` rule; elsewhere the prefix rules stay, and a
read-only session is the same on both. AC-2: what the Windows pattern takes and refuses,
matched against the whole line (`re.fullmatch` stands in for agy's match, as the AC says).
AC-3: the hook takes ASCII letters and digits only, on every platform, so it refuses first
whatever the Windows rule would; the tool policy says "ASCII letters, digits" and
PROMPT_VERSION is at least 28. AC-4: the characters of the Windows rule are the hook's
`WINDOWS_CHARS`.

Either platform is played with `agy.ON_WINDOWS`, the hook's character set with
`agy_hook.SHELL_CHARS` (the `decide` helper of tests/test_review_agywinchars.py), so the
tests run the same on every host. Non-ASCII characters are written as `chr()` calls.

Round 2 (round 1 F1): a refused character that would not show in the hook's reason (a tab, a
no-break space, a zero-width space) is named there by its code point.
"""

import contextlib
import os
import re
import unittest
from unittest import mock

from revali import PROMPT_VERSION
from revali.engines import agy, agy_hook
from revali.engines.base import EngineRequest
from revali.review import SHELL_ALLOW
from tests.test_review_agysession import ANSWER, BODY, AgyCase, content, rules
from tests.test_review_agywinchars import HookCase, decide

REGEX = "command(regex:"
E_ACUTE = chr(0xE9)
ARABIC_THREE = chr(0x663)  # a digit to str.isdigit, not an ASCII one
NO_BREAK_SPACE = chr(0xA0)
IDEOGRAPHIC_SPACE = chr(0x3000)
ZERO_WIDTH_SPACE = chr(0x200B)

# AC-2, as written there
ACCEPTED = (
    "git diff",
    "git log",
    "git show",
    "git log -n 5",
    "git diff main...HEAD",
    "git show HEAD^:src/calc.py",
    "git log --format=%H",
    "git show HEAD:src\\calc.py",
    "git  log  -n 1",
)
REFUSED = (
    "git logx",
    "git push",
    "git log -n 1; echo x",
    "git log | more",
    "git log $(x)",
    "git log @x",
    "git log a,b",
    "git log 'a'",
    'git log "a"',
    "git -c core.pager=x log",
)
# AC-3: how a line may start and end, each start put before each end. What the hook allows
# of these (with the Windows characters) the Windows rule must take
HEADS = (
    "git log",
    "git diff",
    "git show",
    " git log",
    "\tgit log",
    "git\tlog",
    "git logx",
    "git push",
    "echo git log",
)
TAILS = (
    "",
    " ",
    "  ",
    "\t",
    NO_BREAK_SPACE,
    " -n 5",
    " -3\t",
    " HEAD~1 -- src",
    " HEAD^:src/a.py",
    " --format=%H -1",
    " -- src\\a.py",
    " main...HEAD -- .",
    " a@b",
    " a,b",
    " -- " + E_ACUTE + ".txt",
    " -n " + ARABIC_THREE,
    " 'a'",
    ' "a"',
    "; echo x",
    " | more",
    " $(x)",
)


def request(**kw):
    values = dict(
        role="reviewer",
        prompt=BODY,
        schema_text='{"type": "object"}',
        model="gemini-4-carbon",
        fallback_model="",
        effort="medium",
        budget_usd=0.0,
        timeout_s=1200,
        cwd=os.getcwd(),
        raw_path=os.path.join(os.getcwd(), "review.raw.json"),
        may_write=["tests"],
        shell_allow=list(SHELL_ALLOW),
        user_context=False,
        budget_tokens=500000,
    )
    values.update(kw)
    return EngineRequest(**values)


def command_rules(call):
    return [r for r in rules(call, "allow") if r.startswith("command(")]


def settings_on(windows, chars=None, **kw):
    """The settings of a session on Windows or elsewhere; `chars` plays the hook's Windows
    character set."""
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(agy, "ON_WINDOWS", windows))
        if chars is not None:
            stack.enter_context(mock.patch.object(agy_hook, "WINDOWS_CHARS", chars))
        return {"settings": agy.session_settings(request(**kw), ["tests"])}


def windows_patterns(case, chars=None):
    """The patterns of the command rules a reviewer's settings hold on Windows; each rule
    must be a `command(regex:<pattern>)`."""
    found = command_rules(settings_on(True, chars))
    case.assertEqual(len(found), len(SHELL_ALLOW), found)
    for rule in found:
        case.assertTrue(rule.startswith(REGEX) and rule.endswith(")"), rule)
    return [rule[len(REGEX) : -1] for rule in found]


def taken(line, patterns):
    """Whether a rule takes the line, matched whole as agy matches a `regex:` rule."""
    return any(re.fullmatch(p, line) for p in patterns)


class SessionRules(AgyCase):
    """AC-1: the settings a session is started with, seen from the stub"""

    def session(self, windows, **kw):
        with mock.patch.object(agy, "ON_WINDOWS", windows):
            self.run_session(ANSWER, **kw)
        return self.sessions()[-1]

    def test_on_windows_each_prefix_is_one_regex_rule_and_no_plain_rule(self):
        call = self.session(True)
        allow = rules(call, "allow")
        commands = command_rules(call)
        self.assertEqual(len(commands), len(SHELL_ALLOW), allow)
        for rule in commands:
            self.assertTrue(rule.startswith(REGEX) and rule.endswith(")"), rule)
        for prefix in SHELL_ALLOW:
            self.assertNotIn("command(%s)" % prefix, allow)
        patterns = [rule[len(REGEX) : -1] for rule in commands]
        # one rule for each prefix: a prefix with arguments is taken by exactly one of them
        for prefix in SHELL_ALLOW:
            holders = [p for p in patterns if re.fullmatch(p, prefix + " -n 1")]
            self.assertEqual(len(holders), 1, (prefix, patterns))
        # what a session is not given by the prefix rules it is not given by these either
        self.assertNotIn("command(*)", rules(call, "deny"))
        self.assertEqual(len([r for r in allow if r.startswith("write_file(")]), 1, allow)

    def test_only_the_windows_reviewer_differs(self):
        plain = ["command(%s)" % p for p in SHELL_ALLOW]
        self.assertEqual(command_rules(self.session(False)), plain)
        for windows in (True, False):
            call = self.session(windows, read_only=True, may_write=[], shell_allow=[])
            self.assertIn("command(*)", rules(call, "deny"), windows)
            self.assertIn("write_file(*)", rules(call, "deny"), windows)
            self.assertEqual(command_rules(call), [], windows)
        # and the Windows reviewer does differ
        self.assertFalse(set(command_rules(self.session(True))) & set(plain))


class WindowsPattern(unittest.TestCase):
    """AC-2"""

    def test_the_lines_it_takes(self):
        patterns = windows_patterns(self)
        for line in ACCEPTED:
            self.assertTrue(taken(line, patterns), line)

    def test_a_word_of_any_windows_character_is_taken(self):
        patterns = windows_patterns(self)
        for char in agy_hook.WINDOWS_CHARS.strip():
            for prefix in SHELL_ALLOW:
                line = "%s a%sb9 Z" % (prefix, char)
                self.assertTrue(taken(line, patterns), line)

    def test_the_lines_it_refuses(self):
        patterns = windows_patterns(self)
        for line in REFUSED:
            self.assertFalse(taken(line, patterns), line)

    def test_nothing_past_the_end_of_the_line_is_taken(self):
        patterns = windows_patterns(self)
        for prefix in SHELL_ALLOW:
            for rest in ("; echo x", " -n 1; echo x", " && x", " -n 1\necho x", " > out.txt"):
                self.assertFalse(taken(prefix + rest, patterns), prefix + rest)
            self.assertFalse(taken("echo x; " + prefix, patterns), prefix)

    def test_elsewhere_the_rule_is_the_prefix(self):
        """AC-1's other half, without a session"""
        windows_patterns(self)
        found = command_rules(settings_on(False))
        self.assertEqual(found, ["command(%s)" % p for p in SHELL_ALLOW])


class HookAsciiOnly(HookCase):
    """AC-3: the hook refuses first what the Windows rule would refuse"""

    def test_a_non_ascii_letter_is_refused_with_a_reason_that_says_ascii(self):
        line = "git log -- %s.txt" % E_ACUTE
        for chars in (agy_hook.WINDOWS_CHARS, agy_hook.POSIX_CHARS):
            reason = decide(line, self.policy, chars)
            self.assert_refused(reason, chars)
            self.assertIn("ASCII", reason)
            # the same line in ASCII passes: the letter is what was refused
            self.assertEqual(decide("git log -- e.txt", self.policy, chars), "", chars)

    def test_a_non_ascii_digit_is_refused(self):
        for chars in (agy_hook.WINDOWS_CHARS, agy_hook.POSIX_CHARS):
            reason = decide("git log -n %s" % ARABIC_THREE, self.policy, chars)
            self.assert_refused(reason, chars)
            self.assertEqual(decide("git log -n 3", self.policy, chars), "", chars)

    def test_the_windows_rule_refuses_the_non_ascii_line_too(self):
        patterns = windows_patterns(self)
        self.assertFalse(taken("git log -- %s.txt" % E_ACUTE, patterns))
        self.assertTrue(taken("git log -- e.txt", patterns))

    def test_what_the_hook_allows_the_windows_rule_takes(self):
        patterns = windows_patterns(self)
        allowed = []
        for head in HEADS:
            for tail in TAILS:
                line = head + tail
                if decide(line, self.policy, agy_hook.WINDOWS_CHARS) == "":
                    allowed.append(line)
                    self.assertTrue(taken(line, patterns), repr(line))
        # the check is not empty: plain lines of each command are among what the hook allows
        for line in ("git log", "git diff HEAD~1 -- src", "git show HEAD^:src/a.py", " git log "):
            self.assertIn(line, allowed)

    def test_whitespace_other_than_a_space_is_refused_by_both(self):
        patterns = windows_patterns(self)
        for line in ("\tgit log", "git log\t", "git log -3\t", "git log" + NO_BREAK_SPACE):
            self.assertFalse(taken(line, patterns), repr(line))
            reason = decide(line, self.policy, agy_hook.WINDOWS_CHARS)
            self.assert_refused(reason, repr(line))
        # spaces at either end pass both
        self.assertTrue(taken("  git show HEAD  ", patterns))
        self.assertEqual(decide("  git show HEAD  ", self.policy, agy_hook.WINDOWS_CHARS), "")

    def test_a_refused_character_that_does_not_show_is_named_by_its_code_point(self):
        """Round 1 F1: the reason must tell the session what to remove, so a character that
        would leave a blank in it is written as its code point."""
        for chars in (agy_hook.WINDOWS_CHARS, agy_hook.POSIX_CHARS):
            for line, char, name in (
                ("git log\t", "\t", "U+0009"),
                ("\tgit log -n 5", "\t", "U+0009"),
                ("git log" + NO_BREAK_SPACE, NO_BREAK_SPACE, "U+00A0"),
                ("git log" + IDEOGRAPHIC_SPACE, IDEOGRAPHIC_SPACE, "U+3000"),
                ("git log -- a" + ZERO_WIDTH_SPACE + "b", ZERO_WIDTH_SPACE, "U+200B"),
            ):
                reason = decide(line, self.policy, chars)
                self.assert_refused(reason, repr(line))
                self.assertIn(name, reason, repr(line))
                self.assertNotIn(char, reason, repr(line))
                self.assertIn("ASCII", reason, repr(line))
            # a character that shows is still written as itself, next to one that does not
            reason = decide("git log -- %s.txt\t" % E_ACUTE, self.policy, chars)
            self.assertIn(E_ACUTE, reason)
            self.assertIn("U+0009", reason)
            self.assertNotIn("U+00E9", reason)
            self.assertNotIn("\t", reason)


class PolicyAbovePrompt(AgyCase):
    """AC-3: the tool policy at the top of the prompt, and the prompt version"""

    def test_the_policy_says_ascii_letters(self):
        self.run_session(ANSWER)
        text = content(self.sessions()[-1])
        self.assertTrue(text.endswith(BODY), text[-200:])
        self.assertIn("ASCII letters, digits", text[: -len(BODY)])

    def test_the_prompt_version_moved(self):
        self.assertGreaterEqual(int(PROMPT_VERSION), 28)


class CharactersFromTheHook(unittest.TestCase):
    """AC-4"""

    def test_a_character_added_to_the_hooks_set_is_in_the_rule(self):
        self.assertFalse(taken("git log a#b", windows_patterns(self)))
        after = windows_patterns(self, agy_hook.WINDOWS_CHARS + "#")
        for prefix in SHELL_ALLOW:
            self.assertTrue(taken(prefix + " a#b", after), prefix)
        # the rest of the set is still there, and chaining still is not
        self.assertTrue(taken("git log --format=%H HEAD^", after))
        self.assertFalse(taken("git log a#b; echo x", after))

    def test_a_character_taken_out_of_the_hooks_set_leaves_the_rule(self):
        self.assertTrue(taken("git log --format=%H", windows_patterns(self)))
        after = windows_patterns(self, agy_hook.WINDOWS_CHARS.replace("%", ""))
        self.assertFalse(taken("git log --format=%H", after))
        self.assertTrue(taken("git log -n 5", after))


if __name__ == "__main__":
    unittest.main()
