"""Acceptance tests for release/0.7.3.

AC-1: the package version is the release's or later, `revali --version` and `revali version`
      print `revali <version>`, README's Status paragraph names it, the two test files
      docs/releasing.md lists pin it, and `RELEASED` in tests/test_changelog.py lists the
      release directly above the previous one.
AC-2: CHANGELOG.md has the section `## 0.7.3 - 2026-12-03` directly above
      `## 0.7.2 - 2026-12-01`; the preamble and the released sections are, byte for byte,
      the file as it was before the release.
AC-3: the section opens with one sentence and names every PR merged between v0.7.2 and this
      change (#128) and no other; the section list in tests/test_changelog.py fails when it
      is left out.
AC-4: the PROMPT_VERSION step the section gives starts where the previous section's ended
      and ends at a number the code has reached. The wording of the part is documentation.
AC-7: the tests of tests/test_release_073.py read the documents with their whitespace folded
      and look the changelog headings up, so they go on passing when the section or a
      corrected document is wrapped elsewhere and once a later release adds its section
      above this one; they fail when the section loses its parts or any one of its
      sentences (each statement has a test), and they depend on what `changedoc.parse` does.

The version is compared as numbers and the changelog headings are looked up, so no assert
call here holds a literal of the current version: this file is not one of the version pins
docs/releasing.md lists, and a later release does not have to edit it. No sentence of a
document is pinned either: the documents are rewrapped and doctored by rule, not by their
words.
"""

import hashlib
import importlib
import io
import os
import re
import unittest
from unittest import mock

from revali import EXIT_OK, NAME, PROMPT_VERSION, VERSION, changedoc
from tests.helpers import ROOT, run_cli

RELEASE = (0, 7, 3)
NEW = "## 0.7.3 - 2026-12-03"
PREVIOUS = "## 0.7.2 - 2026-12-01"
NEW_PAIR = ("0.7.3", "2026-12-03")
PREVIOUS_PAIR = ("0.7.2", "2026-12-01")
# `git log --oneline v0.7.2..main`: one merge, #128
RELEASE_PRS = [128]
# `git rev-parse main:CHANGELOG.md` at 570d58d, the file before this change: the preamble
# followed by the sections released so far
RELEASED_BLOB = "5924ffc038ea70d991854c28b9234e02752a3cff"
# AC-4: the step of PROMPT_VERSION this release's section states
PROMPT_STEP = (21, 22)
STEP = re.compile(r"PROMPT_VERSION goes from (\d+) to (\d+)")
# AC-7: where one sentence of a paragraph ends and the next begins
SENTENCE_END = re.compile(r"(?<=\.)\s+(?=[A-Z])")
# the tests docs/releasing.md step 4 names as the pins of the version
PINS = ("tests/test_docs_split.py", "tests/test_review_docssplit.py")
# AC-6: the documents the audit's lows were fixed in
CORRECTED = (
    ("README.md",),
    ("docs", "workflow.md"),
    ("docs", "sandbox", "ssh.md"),
    ("docs", "configuration", "validation.md"),
    ("templates", "change.md"),
    ("skill", "SKILL.md"),
)
# what a later release would add at the top (made up, so it names no real version)
LATER_HEADING = "## 9.0.0 - 2027-03-01"
LATER = LATER_HEADING + "\n\nA later release (PR #900 to #901).\n\n- something new (#900)\n\n"
CHANGELOG = ("CHANGELOG.md",)
RELEASE_TESTS = "tests.test_release_073"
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
        if " " not in line.strip():
            continue
        head, last = line.rsplit(" ", 1)
        indent = following[: len(following) - len(following.lstrip())]
        lines[i] = head
        lines[i + 1] = indent + last + " " + following.lstrip()
    return "\n".join(lines)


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


class Version(unittest.TestCase):
    """AC-1"""

    def setUp(self):
        self.assertRegex(VERSION, r"^\d+\.\d+\.\d+$")
        self.assertGreaterEqual(tuple(int(n) for n in VERSION.split(".")), RELEASE)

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
        module = importlib.import_module("tests.test_changelog")
        found = module.version_pins(VERSION)
        for name in PINS:
            with self.subTest(pin=name):
                self.assertIn(name, found)

    def test_the_changelog_test_lists_the_release_above_the_previous_one(self):
        module = importlib.import_module("tests.test_changelog")
        released = [tuple(pair) for pair in module.RELEASED]
        self.assertIn(NEW_PAIR, released)
        self.assertEqual(released.count(NEW_PAIR), 1, released)
        self.assertEqual(released[released.index(NEW_PAIR) + 1], PREVIOUS_PAIR)


class Section(unittest.TestCase):
    """AC-2, AC-3, AC-4"""

    def setUp(self):
        self.text = read(*CHANGELOG)
        self.body = new_section(self.text)
        self.assertIsNotNone(self.body, "CHANGELOG.md has no section %s" % NEW)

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
        paragraphs = [fold(p) for p in self.body.split("\n\n") if p.strip()]
        self.assertGreater(len(paragraphs), 1, paragraphs)
        lead = paragraphs[0]
        self.assertFalse(lead.startswith(("-", "*", "#")), lead)
        self.assertFalse(lead.endswith(":"), lead)
        self.assertTrue(lead.endswith("."), lead)
        # one sentence: nothing follows a full stop, a question mark or an exclamation mark
        self.assertIsNone(re.search(r"[.!?]\s+\S", lead), lead)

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


class TheListIsHeld(unittest.TestCase):
    """AC-3: the section list in tests/test_changelog.py fails when the section leaves a PR
    of the release out."""

    MODULE = "tests.test_changelog"

    def setUp(self):
        self.text = read(*CHANGELOG)
        self.body = new_section(self.text)
        self.assertIsNotNone(self.body, "CHANGELOG.md has no section %s" % NEW)

    def failures(self, text):
        # the class that reads CHANGELOG.md; the module's other classes parse every test file
        result = run_module(self.MODULE, {CHANGELOG: text}, case="Changelog")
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


class TheReleaseTestsKeepPassing(unittest.TestCase):
    """AC-7: the release's own tests fold the whitespace of what they read and look their
    headings up, so neither a rewrap nor the next release's section above this one breaks
    them (docs/releasing.md step 4)."""

    def setUp(self):
        self.text = read(*CHANGELOG)
        self.body = new_section(self.text)
        self.assertIsNotNone(self.body, "CHANGELOG.md has no section %s" % NEW)

    def test_they_pass_on_the_documents_as_they_are(self):
        result = run_module(RELEASE_TESTS)
        self.assertGreater(result.testsRun, 0)
        self.assertEqual(problems(result).strip(), "")

    def test_they_pass_under_a_later_section(self):
        later = with_later_section(self.text)
        found = headings(later)
        self.assertEqual(found[0], LATER_HEADING)
        self.assertLess(found.index(LATER_HEADING), found.index(NEW))
        result = run_module(RELEASE_TESTS, {CHANGELOG: later})
        self.assertGreater(result.testsRun, 0)
        self.assertEqual(problems(result).strip(), "")

    def test_this_section_is_still_found_under_a_later_one(self):
        later = with_later_section(self.text)
        self.assertEqual(new_section(later), new_section(self.text))

    def test_they_pass_on_the_section_wrapped_elsewhere(self):
        wrapped = rewrapped(self.body)
        # the same words in the same order, on other lines
        self.assertNotEqual(wrapped, self.body)
        self.assertEqual(fold(wrapped), fold(self.body))
        text = with_section(self.text, wrapped)
        self.assertEqual(headings(text), headings(self.text))
        result = run_module(RELEASE_TESTS, {CHANGELOG: text})
        self.assertGreater(result.testsRun, 0)
        self.assertEqual(problems(result).strip(), "")

    def test_they_pass_on_the_corrected_documents_wrapped_elsewhere(self):
        texts = {}
        for parts in CORRECTED:
            with self.subTest(document="/".join(parts)):
                original = read(*parts)
                wrapped = rewrapped(original)
                self.assertNotEqual(wrapped, original)
                self.assertEqual(fold(wrapped), fold(original))
                texts[parts] = wrapped
        result = run_module(RELEASE_TESTS, texts)
        self.assertGreater(result.testsRun, 0)
        self.assertEqual(problems(result).strip(), "")

    def test_they_fail_when_the_section_loses_its_parts(self):
        # the lead sentence alone: the Upgrading, Documentation and Known issues parts are gone
        lead = self.body.strip().split("\n\n", 1)[0]
        text = with_section(self.text, "\n" + lead + "\n")
        self.assertEqual(headings(text), headings(self.text))
        result = run_module(RELEASE_TESTS, {CHANGELOG: text})
        self.assertNotEqual(problems(result).strip(), "")

    def test_they_fail_when_the_section_loses_any_one_sentence(self):
        # round 2: each statement of the section has a test, so no sentence of it can be
        # deleted with the release's tests still passing (round 1 F1 was one that could)
        paragraphs = self.body.strip("\n").split("\n\n")
        self.assertGreater(len(paragraphs), 1, paragraphs)
        dropped = 0
        for at, paragraph in enumerate(paragraphs):
            sentences = SENTENCE_END.split(paragraph)
            for skip, sentence in enumerate(sentences):
                with self.subTest(dropped=fold(sentence)[:60]):
                    kept = " ".join(sentences[:skip] + sentences[skip + 1 :])
                    others = paragraphs[:at] + ([kept] if kept else []) + paragraphs[at + 1 :]
                    text = with_section(self.text, "\n" + "\n\n".join(others) + "\n")
                    # only the section changed: the preamble and the released sections are
                    # as they were, so a failure is about the sentence that is gone
                    self.assertEqual(headings(text), headings(self.text))
                    self.assertEqual(
                        text[: text.index("\n## ")], self.text[: self.text.index("\n## ")]
                    )
                    self.assertEqual(
                        text[text.index("\n" + PREVIOUS + "\n") :],
                        self.text[self.text.index("\n" + PREVIOUS + "\n") :],
                    )
                    self.assertNotIn(fold(sentence), fold(new_section(text)))
                    result = run_module(RELEASE_TESTS, {CHANGELOG: text})
                    self.assertGreater(result.testsRun, 0)
                    self.assertNotEqual(problems(result).strip(), "")
                    dropped += 1
        # the lead and at least two sentences in each of the parts after it
        self.assertGreater(dropped, len(paragraphs))

    def test_they_fail_when_the_released_sections_change(self):
        # one more line at the end of the file: the oldest released section is not as it was
        result = run_module(RELEASE_TESTS, {CHANGELOG: self.text + "\n- one more line\n"})
        self.assertNotEqual(problems(result).strip(), "")

    def test_they_depend_on_what_the_parser_does(self):
        # a parser that reads no acceptance criterion at all: the AC rule the documents state
        # is no longer what `parse` does, and the release's tests say so
        module = importlib.import_module(RELEASE_TESTS)

        def reads_nothing(text):
            return changedoc.ChangeDoc(raw=text)

        with mock.patch.object(changedoc, "parse", reads_nothing):
            with mock.patch.object(module, "parse", reads_nothing, create=True):
                result = run_module(RELEASE_TESTS)
        self.assertGreater(result.testsRun, 0)
        self.assertNotEqual(problems(result).strip(), "")


if __name__ == "__main__":
    unittest.main()
