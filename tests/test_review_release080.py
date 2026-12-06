"""Acceptance tests for release/0.8.0.

AC-1: the package version is the release's or later, `revali --version` and `revali version`
      print `revali <version>`, README's Status paragraph names it, the two test files
      docs/releasing.md lists pin it, `RELEASED` in tests/test_changelog.py lists the release
      directly above the previous one, and that test's section list fails when the section
      leaves a PR of the release out.
AC-2: CHANGELOG.md has the section `## 0.8.0 - 2026-12-06` directly above
      `## 0.7.3 - 2026-12-03`; the preamble and the released sections are, byte for byte,
      the file as it was before the release.
AC-3: the section opens with one sentence and names every PR merged between v0.7.3 and this
      change (#130 to #134) and no other.
AC-4: what the Upgrading part says is what the code does: the default it gives for each of
      the three new keys is the one in defaults.toml, the PROMPT_VERSION step starts where
      the previous section's ended and ends at a number the code has reached, the flag and
      the environment variable it names are the ones the claude engine uses, and a prompt
      placeholder it names is one the diagnosis prompt holds. The wording of the part is
      documentation.
AC-5: the section does not record a documentation audit of its own in either form
      docs/releasing.md keeps for an audited release, while the changelog still satisfies
      the every-third-release rule. The wording of the parts is documentation.
AC-6: the tests of tests/test_release_080.py read the changelog with its whitespace folded
      and look the headings up, so they go on passing when the section is wrapped elsewhere
      and once a later release adds its section above this one; they fail when the section
      loses a part or a list item, or when the preamble or a released section changes.

The version is compared as numbers and the changelog headings are looked up, so no assert
call here holds a literal of the current version: this file is not one of the version pins
docs/releasing.md lists, and a later release does not have to edit it.
"""

import hashlib
import importlib
import io
import os
import re
import tomllib
import unittest
from unittest import mock

from revali import EXIT_OK, NAME, PROMPT_VERSION, VERSION
from revali.engines.base import EngineRequest
from revali.engines.claude import scope_args, scope_env
from tests.helpers import ROOT, run_cli

RELEASE = (0, 8, 0)
NEW = "## 0.8.0 - 2026-12-06"
PREVIOUS = "## 0.7.3 - 2026-12-03"
NEW_PAIR = ("0.8.0", "2026-12-06")
PREVIOUS_PAIR = ("0.7.3", "2026-12-03")
# `git log --oneline v0.7.3..main`: five merges, #130 to #134
RELEASE_PRS = [130, 131, 132, 133, 134]
# `git rev-parse main:CHANGELOG.md` at 655bf7f (the same blob as v0.7.3's), the file before
# this change: the preamble followed by the sections released so far
RELEASED_BLOB = "7598b4d39cead6380a1a382c15ce477d791955d6"
# AC-4: the step of PROMPT_VERSION this release's section states
PROMPT_STEP = (22, 23)
STEP = re.compile(r"PROMPT_VERSION goes from (\d+) to (\d+)")
# AC-4: the keys the release adds, as (table, key) of defaults.toml
KEYS = (("review", "user_context"), ("review", "cache_ttl"), ("validate", "guard_tests"))
# the default the section gives for a key: the first "default `...`" after the key's code span
STATED_DEFAULT = r"`\[%s\] %s`[^`]*\bdefault `([^`]*)`"
CODE_SPAN = re.compile(r"`([^`]+)`")
ENV_SETTING = re.compile(r"[A-Z][A-Z0-9_]*=\S+")
# a placeholder of a prompt template, as a code span names it and as the template holds it
PLACEHOLDER = re.compile(r"\$[a-z_][a-z0-9_]*")
# the tests docs/releasing.md step 4 names as the pins of the version
PINS = ("tests/test_docs_split.py", "tests/test_review_docssplit.py")
# what a later release would add at the top (made up, so it names no real version)
LATER_HEADING = "## 9.0.0 - 2027-03-01"
LATER = LATER_HEADING + "\n\nA later release (PR #900 to #901).\n\n- something new (#900)\n\n"
CHANGELOG = ("CHANGELOG.md",)
RELEASE_TESTS = "tests.test_release_080"
CHANGELOG_TESTS = "tests.test_changelog"
REAL_OPEN = open


def path_of(parts):
    return os.path.join(ROOT, *parts)


def read(*parts):
    with open(path_of(parts), "r", encoding="utf-8", newline="") as fh:
        return fh.read()


def fold(text):
    return " ".join(text.split())


def headings(text):
    return [line for line in text.split("\n") if line.startswith("## ")]


def section(text, heading):
    """The body of the section under `heading` (up to the next `## ` line), or None."""
    lines = text.split("\n")
    if heading not in lines:
        return None
    start = lines.index(heading) + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start:end])


def new_section(text):
    return section(text, NEW)


def with_section(text, body):
    """`text` with the body of the release's section replaced by `body`."""
    old = new_section(text)
    start = text.index("\n" + NEW + "\n") + len(NEW) + 2
    if text[start : start + len(old)] != old:
        raise AssertionError("the section of %s is not where its heading is" % NEW)
    return text[:start] + body + text[start + len(old) :]


def with_later_section(text):
    """`text` as the next release would leave it: one more section between the preamble and
    the newest section."""
    head, sep, rest = text.partition("\n## ")
    if not sep:
        raise AssertionError("CHANGELOG.md has no section")
    return head + "\n" + LATER + "## " + rest


def rewrapped(body):
    """`body` with its lines broken elsewhere: the last word of every line that goes on in
    the next one moves down to it. A line before a blank line or before a list item is left
    alone, and so is a short one, so every paragraph and item starts with the words it had."""
    lines = body.split("\n")
    for i in range(len(lines) - 1):
        line, following = lines[i], lines[i + 1]
        if not line.strip() or not following.strip():
            continue
        if following.lstrip().startswith("- ") or len(line.split()) < 4:
            continue
        head, last = line.rsplit(" ", 1)
        indent = following[: len(following) - len(following.lstrip())]
        lines[i] = head
        lines[i + 1] = indent + last + " " + following.lstrip()
    return "\n".join(lines)


def list_items(paragraph):
    """Where the list items of a paragraph are: (first line, the line after its last)."""
    lines = paragraph.split("\n")
    starts = [i for i, line in enumerate(lines) if line.startswith("- ")]
    if not starts:
        return []
    return list(zip(starts, starts[1:] + [len(lines)], strict=True))


def reading(texts):
    """A stand-in for `open` that gives `texts[parts]` for a read of the repository file
    `parts` names and passes every other call on."""
    targets = {
        os.path.normcase(os.path.realpath(path_of(parts))): text for parts, text in texts.items()
    }

    def fake(file, mode="r", *args, **kwargs):
        if isinstance(file, (str, os.PathLike)) and "r" in mode and "+" not in mode:
            text = targets.get(os.path.normcase(os.path.realpath(os.fspath(file))))
            if text is not None:
                if "b" in mode:
                    return io.BytesIO(text.encode("utf-8"))
                return io.StringIO(text)
        return REAL_OPEN(file, mode, *args, **kwargs)

    return fake


def run_module(name, texts=None, case=""):
    """Run the tests of the test module `name`, or of its class `case` alone, with the
    repository files of `texts` reading as given there: the unittest result."""
    module = importlib.import_module(name)
    loader = unittest.TestLoader()
    if case:
        suite = loader.loadTestsFromTestCase(getattr(module, case))
    else:
        suite = loader.loadTestsFromModule(module)
    result = unittest.TestResult()
    with mock.patch("builtins.open", reading(texts or {})):
        suite.run(result)
    return result


def problems(result):
    return "\n".join(trace for _, trace in result.failures + result.errors)


def session(user_context, cache_ttl):
    """The request of a session with the scope `[review] user_context` and `cache_ttl` give."""
    return EngineRequest(
        role="reviewer",
        prompt="prompt",
        schema_text="{}",
        model="model",
        fallback_model="",
        effort="high",
        budget_usd=1.0,
        timeout_s=60,
        cwd=ROOT,
        raw_path=os.path.join(ROOT, "unused.raw.json"),
        user_context=user_context,
        cache_ttl=cache_ttl,
    )


class Version(unittest.TestCase):
    """AC-1"""

    def setUp(self):
        self.assertRegex(VERSION, r"^\d+\.\d+\.\d+$")
        self.assertGreaterEqual(tuple(int(n) for n in VERSION.split(".")), RELEASE)

    def test_it_is_the_release_while_its_section_is_the_newest(self):
        if headings(read(*CHANGELOG))[0] == NEW:
            self.assertEqual(VERSION, NEW_PAIR[0])

    def test_the_flag_and_the_command_print_the_package_version(self):
        for argv in (["--version"], ["version"]):
            with self.subTest(argv=argv):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_OK, out)
                self.assertEqual(out.strip(), "%s %s" % (NAME, VERSION))

    def test_the_status_paragraph_names_the_package_version(self):
        readme = read("README.md")
        status = [line for line in readme.split("\n") if line.startswith("Status:")]
        self.assertEqual(len(status), 1, status)
        paragraph = readme[readme.index(status[0]) :].split("\n\n", 1)[0]
        self.assertIn(VERSION, fold(paragraph))

    def test_the_listed_test_files_pin_the_package_version(self):
        module = importlib.import_module(CHANGELOG_TESTS)
        found = module.version_pins(VERSION)
        for name in PINS:
            with self.subTest(pin=name):
                self.assertIn(name, found)

    def test_the_changelog_test_lists_the_release_above_the_previous_one(self):
        module = importlib.import_module(CHANGELOG_TESTS)
        released = [tuple(pair) for pair in module.RELEASED]
        self.assertIn(NEW_PAIR, released)
        self.assertEqual(released.count(NEW_PAIR), 1, released)
        self.assertEqual(released[released.index(NEW_PAIR) + 1], PREVIOUS_PAIR)


class SectionCase(unittest.TestCase):
    """The changelog and the body of the release's section."""

    def setUp(self):
        self.text = read(*CHANGELOG)
        self.body = new_section(self.text)
        self.assertIsNotNone(self.body, "CHANGELOG.md has no section %s" % NEW)
        self.paragraphs = self.body.strip("\n").split("\n\n")

    def only_the_section_changed(self, text):
        self.assertEqual(headings(text), headings(self.text))
        self.assertEqual(text[: text.index("\n## ")], self.text[: self.text.index("\n## ")])
        at = "\n" + PREVIOUS + "\n"
        self.assertEqual(text[text.index(at) :], self.text[self.text.index(at) :])

    def release_tests(self, text):
        """What the release's own tests report on the changelog `text`: "" when they pass."""
        result = run_module(RELEASE_TESTS, {CHANGELOG: text})
        self.assertGreater(result.testsRun, 0)
        return problems(result).strip()


class Section(SectionCase):
    """AC-2, AC-3"""

    def test_it_sits_directly_above_the_previous_release(self):
        found = headings(self.text)
        self.assertEqual(found.count(NEW), 1, found)
        self.assertEqual(found.count(PREVIOUS), 1, found)
        self.assertEqual(found[found.index(NEW) + 1], PREVIOUS)

    def test_the_preamble_and_the_released_sections_are_the_file_as_it_was(self):
        # the preamble (up to the first section, whichever it is) and everything from the
        # previous release's heading on, put together, are the file main held before
        preamble = self.text[: self.text.index("\n## ") + 1]
        released = self.text[self.text.index("\n" + PREVIOUS + "\n") + 1 :]
        data = (preamble + released).encode("utf-8")
        blob = hashlib.sha1(b"blob %d\x00" % len(data) + data, usedforsecurity=False)
        self.assertEqual(blob.hexdigest(), RELEASED_BLOB)

    def test_every_pr_of_the_release_is_named_and_no_other(self):
        named = {int(n) for n in re.findall(r"#(\d+)\b", self.body)}
        self.assertEqual(sorted(set(RELEASE_PRS) - named), [], "PRs of the release not named")
        self.assertEqual(sorted(named - set(RELEASE_PRS)), [], "PRs of another release named")

    def test_it_opens_with_one_sentence(self):
        self.assertGreater(len(self.paragraphs), 1, self.paragraphs)
        lead = fold(self.paragraphs[0])
        self.assertFalse(lead.startswith(("-", "*", "#")), lead)
        self.assertFalse(lead.endswith(":"), lead)
        self.assertTrue(lead.endswith("."), lead)
        # one sentence: nothing follows a full stop, a question mark or an exclamation mark
        self.assertIsNone(re.search(r"[.!?]\s+\S", lead), lead)


class TheListIsHeld(SectionCase):
    """AC-1: the section list in tests/test_changelog.py fails when the section leaves a PR
    of the release out."""

    def failures(self, text):
        # the class that reads CHANGELOG.md; the module's other classes parse every test file
        result = run_module(CHANGELOG_TESTS, {CHANGELOG: text}, case="Changelog")
        self.assertGreater(result.testsRun, 0)
        return problems(result).strip()

    def test_the_section_as_written_passes(self):
        self.assertEqual(self.failures(self.text), "")

    def test_each_pr_left_out_fails(self):
        for number in RELEASE_PRS:
            with self.subTest(left_out=number):
                self.assertIn("#%d" % number, self.body)
                body = self.body.replace("#%d" % number, "%d" % number)
                self.assertNotEqual(self.failures(with_section(self.text, body)), "")


class UpgradingIsTheCode(SectionCase):
    """AC-4: what the Upgrading part says matches defaults.toml, PROMPT_VERSION and the
    claude engine."""

    def setUp(self):
        super().setUp()
        parts = [fold(p) for p in self.paragraphs if fold(p).startswith("Upgrading from ")]
        self.assertEqual(len(parts), 1, parts)
        self.upgrading = parts[0]

    def test_it_upgrades_from_the_previous_release(self):
        self.assertTrue(
            self.upgrading.startswith("Upgrading from %s:" % PREVIOUS_PAIR[0]), self.upgrading[:40]
        )

    def test_the_default_it_gives_for_each_new_key_is_the_one_in_defaults_toml(self):
        with open(path_of(("defaults.toml",)), "rb") as fh:
            defaults = tomllib.load(fh)
        for table, key in KEYS:
            name = "[%s] %s" % (table, key)
            with self.subTest(key=name):
                found = re.search(STATED_DEFAULT % (table, key), self.upgrading)
                self.assertIsNotNone(found, "no default given for %s" % name)
                stated = tomllib.loads("value = " + found.group(1))["value"]
                self.assertIn(key, defaults[table])
                self.assertEqual(stated, defaults[table][key])
                self.assertIs(type(stated), type(defaults[table][key]))

    def test_the_prompt_version_step_follows_the_previous_release_and_the_code(self):
        steps = [(int(a), int(b)) for a, b in STEP.findall(fold(self.body))]
        self.assertEqual(steps, [PROMPT_STEP])
        before = section(self.text, PREVIOUS)
        self.assertIsNotNone(before, "CHANGELOG.md has no section %s" % PREVIOUS)
        earlier = [(int(a), int(b)) for a, b in STEP.findall(fold(before))]
        self.assertTrue(earlier, "the previous section states no PROMPT_VERSION step")
        # the step starts at the number the previous release ended on
        self.assertEqual(earlier[-1][1], PROMPT_STEP[0])
        # and the code has reached the number it ends on
        self.assertGreaterEqual(int(PROMPT_VERSION), PROMPT_STEP[1])

    def test_the_flag_it_names_is_the_one_a_session_without_user_context_gets(self):
        flags = [span for span in CODE_SPAN.findall(self.upgrading) if span.startswith("--")]
        self.assertTrue(flags, "the Upgrading part names no flag of the sessions")
        project_only = " ".join(scope_args(session(False, "5m")))
        with_user = " ".join(scope_args(session(True, "5m")))
        for flag in flags:
            with self.subTest(flag=flag):
                self.assertIn(flag, project_only)
                # `true` is the behaviour of the release before: no such flag
                self.assertNotIn(flag, with_user)

    def test_the_variable_it_names_is_the_one_a_5m_session_gets(self):
        settings = [s for s in CODE_SPAN.findall(self.upgrading) if ENV_SETTING.fullmatch(s)]
        self.assertTrue(settings, "the Upgrading part names no environment variable")
        five = scope_env(session(False, "5m")) or {}
        default = scope_env(session(False, "default")) or {}
        for setting in settings:
            name, value = setting.split("=", 1)
            with self.subTest(variable=name):
                self.assertEqual(five.get(name), value)
                self.assertNotIn(name, default)

    def test_a_placeholder_it_names_is_one_the_diagnosis_prompt_holds(self):
        # the part need not name one (its wording is documentation); one it names exists
        named = [s for s in CODE_SPAN.findall(self.upgrading) if PLACEHOLDER.fullmatch(s)]
        held = PLACEHOLDER.findall(read("prompts", "diagnose.md"))
        self.assertTrue(held, "prompts/diagnose.md holds no placeholder")
        for name in named:
            with self.subTest(placeholder=name):
                self.assertIn(name, held)


class NotAudited(SectionCase):
    """AC-5: the section records no documentation audit of its own, and the changelog still
    has one in its three newest sections (docs/releasing.md step 2)."""

    def test_the_section_alone_has_neither_audit_form(self):
        module = importlib.import_module(CHANGELOG_TESTS)
        alone = "# Changelog\n\n" + NEW + "\n" + self.body
        self.assertEqual(headings(alone), [NEW])
        self.assertIsNotNone(module.audit_problem(alone))

    def test_the_changelog_is_audited_often_enough_without_it(self):
        module = importlib.import_module(CHANGELOG_TESTS)
        self.assertIsNone(module.audit_problem(self.text))


class TheReleaseTestsKeepPassing(SectionCase):
    """AC-6: the release's own tests fold the whitespace of what they read and look their
    headings up, so neither a rewrap nor the next release's section above this one breaks
    them (docs/releasing.md step 4), and they notice what the section loses."""

    def test_they_pass_on_the_changelog_as_it_is(self):
        self.assertEqual(self.release_tests(self.text), "")

    def test_they_pass_under_a_later_section(self):
        later = with_later_section(self.text)
        found = headings(later)
        self.assertEqual(found[0], LATER_HEADING)
        self.assertLess(found.index(LATER_HEADING), found.index(NEW))
        self.assertEqual(new_section(later), self.body)
        self.assertEqual(self.release_tests(later), "")

    def test_they_pass_on_the_section_wrapped_elsewhere(self):
        wrapped = rewrapped(self.body)
        # the same words in the same order, on other lines
        self.assertNotEqual(wrapped, self.body)
        self.assertEqual(fold(wrapped), fold(self.body))
        text = with_section(self.text, wrapped)
        self.only_the_section_changed(text)
        self.assertEqual(self.release_tests(text), "")

    def test_they_fail_when_the_section_loses_any_one_part(self):
        self.assertGreater(len(self.paragraphs), 1, self.paragraphs)
        for at, paragraph in enumerate(self.paragraphs):
            with self.subTest(dropped=fold(paragraph)[:60]):
                others = self.paragraphs[:at] + self.paragraphs[at + 1 :]
                text = with_section(self.text, "\n" + "\n\n".join(others) + "\n")
                self.only_the_section_changed(text)
                self.assertNotIn(fold(paragraph), fold(new_section(text)))
                self.assertNotEqual(self.release_tests(text), "")

    def test_they_fail_when_the_section_loses_any_one_list_item(self):
        dropped = 0
        for at, paragraph in enumerate(self.paragraphs):
            lines = paragraph.split("\n")
            for first, end in list_items(paragraph):
                item = "\n".join(lines[first:end])
                with self.subTest(dropped=fold(item)[:60]):
                    kept = "\n".join(lines[:first] + lines[end:])
                    others = self.paragraphs[:at] + ([kept] if kept else [])
                    others += self.paragraphs[at + 1 :]
                    text = with_section(self.text, "\n" + "\n\n".join(others) + "\n")
                    self.only_the_section_changed(text)
                    self.assertNotIn(fold(item), fold(new_section(text)))
                    self.assertNotEqual(self.release_tests(text), "")
                    dropped += 1
        # at least an item for each new key
        self.assertGreaterEqual(dropped, len(KEYS))

    def test_they_fail_when_a_released_section_changes(self):
        # one more line at the end of the file: the oldest released section is not as it was
        self.assertNotEqual(self.release_tests(self.text + "\n- one more line\n"), "")

    def test_they_fail_when_the_preamble_changes(self):
        head, sep, rest = self.text.partition("\n## ")
        self.assertTrue(sep, "CHANGELOG.md has no section")
        text = head + "\nOne more line.\n" + sep + rest
        self.assertEqual(headings(text), headings(self.text))
        self.assertNotEqual(self.release_tests(text), "")


if __name__ == "__main__":
    unittest.main()
