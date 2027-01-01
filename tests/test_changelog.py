"""feature/release-steps: CHANGELOG.md with one section per release (AC-1, AC-2), README's
Status paragraph pointing at it (AC-3), and the release steps in docs/releasing.md naming
every place a version bump touches (AC-4, AC-5)."""

import ast
import datetime
import os
import re
import unittest

from revali import VERSION

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

HEADING = re.compile(r"^## (\d+)\.(\d+)\.(\d+) - (\d{4})-(\d{2})-(\d{2})$")
RELEASED = (
    ("2.1.0", "2026-12-29"),
    ("2.0.0", "2026-12-27"),
    ("1.2.0", "2026-12-18"),
    ("1.1.0", "2026-12-16"),
    ("1.0.0", "2026-12-16"),
    ("0.9.0", "2026-12-07"),
    ("0.8.0", "2026-12-06"),
    ("0.7.3", "2026-12-03"),
    ("0.7.2", "2026-12-01"),
    ("0.7.1", "2026-11-24"),
    ("0.7.0", "2026-11-23"),
    ("0.6.0", "2026-11-23"),
    ("0.5.0", "2026-11-21"),
    ("0.4.0", "2026-11-19"),
    ("0.3.0", "2026-09-07"),
    ("0.2.0", "2026-09-05"),
    ("0.1.0", "2026-08-30"),
)


def read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8", newline="") as fh:
        return fh.read()


def unwrap(text):
    return " ".join(text.split())


def changelog_problems(text, version):
    """What is wrong with a changelog's section headings, as a list of messages."""
    problems = []
    versions = []
    for line in text.splitlines():
        if not line.startswith("## "):
            continue
        m = HEADING.match(line)
        if not m:
            problems.append("heading not `## x.y.z - YYYY-MM-DD`: %s" % line)
            continue
        try:
            datetime.date(*(int(n) for n in m.group(4, 5, 6)))
        except ValueError:
            problems.append("not a date: %s" % line)
        versions.append(tuple(int(n) for n in m.group(1, 2, 3)))
    if not versions:
        return problems + ["no release section"]
    newest = "%d.%d.%d" % versions[0]
    if newest != version:
        problems.append("newest section is %s, VERSION is %s" % (newest, version))
    for before, after in zip(versions, versions[1:], strict=False):
        if not before > after:
            problems.append("%d.%d.%d is not newer than %d.%d.%d" % (before + after))
    return problems


def section(text, version):
    """The body of the `## <version> - ...` section, up to the next `## `."""
    m = re.search(r"^## %s - .*?$(.*?)(?=^## |\Z)" % re.escape(version), text, re.M | re.S)
    return m.group(1) if m else None


def audit_problem(text):
    """None when one of the three newest sections records its own version's audit in one of
    the two forms docs/releasing.md gives ("From the <version> audit:" or "The <version>
    audit found nothing", whitespace folded), else a message naming those versions.
    docs/releasing.md runs the full documentation audit at every third release."""
    headings = [HEADING.match(line) for line in text.splitlines() if line.startswith("## ")]
    versions = ["%s.%s.%s" % m.group(1, 2, 3) for m in headings if m][:3]
    if not versions:
        return "no release section to look for a documentation audit in"
    for version in versions:
        v = re.escape(version)
        own = re.compile(r"\bFrom the %s audit:|\bThe %s audit found nothing\b" % (v, v))
        if own.search(unwrap(section(text, version) or "")):
            return None
    return "no documentation audit in %s: the audit runs at every third release" % ", ".join(
        versions
    )


def status_paragraph(readme):
    return unwrap(readme.split("\nStatus:", 1)[1].split("\n\n", 1)[0])


def pins_version(source, version):
    """True when an `assert...(...)` call or an `assert` statement in `source` holds a string
    literal naming `version`: the test fails once VERSION moves on, so a release has to
    update it. A changelog heading (`## <version> - `) in a literal is a lookup, not a pin.
    A literal held in a variable and compared later is not seen."""
    token = re.compile(r"(?<![\d.])(?<!## )%s(?!\.?\d)(?! - )" % re.escape(version))
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if not name.startswith("assert"):
                continue
        elif not isinstance(node, ast.Assert):
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
                if token.search(inner.value):
                    return True
    return False


def version_pins(version):
    found = []
    for name in sorted(os.listdir(HERE)):
        if name.startswith("test_") and name.endswith(".py"):
            if pins_version(read("tests/" + name), version):
                found.append("tests/" + name)
    return found


class ChangelogChecker(unittest.TestCase):
    """AC-2: the checker the real changelog goes through catches each kind of mistake (on
    made-up 7.x versions, so these literals never pin the current one)."""

    GOOD = "# Changelog\n\n## 7.3.0 - 2026-09-07\n\n- a\n\n## 7.2.0 - 2026-09-05\n\n- b\n"

    def test_a_good_changelog_has_no_problem(self):
        self.assertEqual(changelog_problems(self.GOOD, "7.3.0"), [])

    def test_newest_section_must_be_the_version(self):
        problems = changelog_problems(self.GOOD, "7.4.0")
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("VERSION is 7.4.0", problems[0])

    def test_heading_format(self):
        for bad in (
            "## v7.3.0 - 2026-09-07",
            "## 7.3.0 (2026-09-07)",
            "## 7.3 - 2026-09-07",
            "## 7.3.0 - 7 Sep 2026",
            "## Unreleased",
        ):
            with self.subTest(bad=bad):
                problems = changelog_problems(
                    self.GOOD.replace("## 7.3.0 - 2026-09-07", bad), "7.3.0"
                )
                self.assertTrue(any("heading not" in p for p in problems), problems)

    def test_date_must_exist(self):
        for bad in ("## 7.3.0 - 2026-13-07", "## 7.3.0 - 2026-02-30", "## 7.3.0 - 2026-09-00"):
            with self.subTest(bad=bad):
                problems = changelog_problems(
                    self.GOOD.replace("## 7.3.0 - 2026-09-07", bad), "7.3.0"
                )
                self.assertEqual(problems, ["not a date: %s" % bad])

    def test_versions_descend(self):
        swapped = "## 7.2.0 - 2026-09-05\n\n## 7.3.0 - 2026-09-07\n"
        self.assertTrue(any("not newer" in p for p in changelog_problems(swapped, "7.2.0")))
        twice = "## 7.3.0 - 2026-09-07\n\n## 7.3.0 - 2026-09-07\n"
        self.assertTrue(any("not newer" in p for p in changelog_problems(twice, "7.3.0")))
        numeric = "## 7.10.0 - 2026-12-01\n\n## 7.9.0 - 2026-11-01\n"
        self.assertEqual(changelog_problems(numeric, "7.10.0"), [])

    def test_no_section_at_all(self):
        self.assertEqual(changelog_problems("# Changelog\n", "7.3.0"), ["no release section"])


class AuditCadence(unittest.TestCase):
    """docs__audit-every-third AC-4: one of the three newest releases ran the documentation
    audit (made-up 7.x versions, so these literals never pin the current one)."""

    @staticmethod
    def changelog(*bodies):
        # bodies newest first: 7.9.0, 7.8.0, ...
        parts = ["# Changelog\n"]
        for i, body in enumerate(bodies):
            parts.append("## 7.%d.0 - 2026-09-%02d\n\n%s\n" % (9 - i, 20 - i, body))
        return "\n".join(parts)

    def test_newest_audited(self):
        text = self.changelog("From the 7.9.0 audit: none.", "b", "c", "d")
        self.assertIsNone(audit_problem(text))

    def test_only_the_third_newest_audited(self):
        text = self.changelog("a", "b", "The 7.7.0\naudit found nothing.", "d")
        self.assertIsNone(audit_problem(text))

    def test_none_of_three_audited(self):
        text = self.changelog("a", "b", "c", "From the 7.6.0 audit: x.")
        problem = audit_problem(text)
        self.assertIsNotNone(problem)
        self.assertIn("7.9.0, 7.8.0, 7.7.0", problem)

    def test_another_versions_audit_does_not_count(self):
        text = self.changelog("Fixes what the 7.6.0 audit found.", "b", "c", "From the 7.6.0 audit")
        self.assertIsNotNone(audit_problem(text))

    def test_other_wording_does_not_count(self):
        # review-1 F1: a release that skipped the audit may still mention it
        for body in (
            "The 7.9.0 audit was skipped (every third release).",
            "No run of the 7.9.0 audit.",
            "from the 7.9.0 audit: lower case",
        ):
            with self.subTest(body=body):
                self.assertIsNotNone(audit_problem(self.changelog(body, "b", "c")))

    def test_no_section_at_all(self):
        # review-1 F2: a message that names what is missing, not an empty list
        self.assertEqual(
            audit_problem("# Changelog\n"),
            "no release section to look for a documentation audit in",
        )

    def test_fewer_than_three_sections(self):
        self.assertIsNone(audit_problem(self.changelog("a", "From the 7.8.0 audit: x.")))
        problem = audit_problem(self.changelog("a", "b"))
        self.assertIn("7.9.0, 7.8.0", problem)


class Changelog(unittest.TestCase):
    """AC-1, AC-2"""

    def setUp(self):
        self.text = read("CHANGELOG.md")

    def test_headings_order_and_version(self):
        self.assertEqual(changelog_problems(self.text, VERSION), [])

    def test_audited_at_least_every_third_release(self):
        self.assertIsNone(audit_problem(self.text))

    def test_released_versions_with_their_tag_dates(self):
        headings = [line for line in self.text.splitlines() if line.startswith("## ")]
        tail = ["## %s - %s" % pair for pair in RELEASED]
        self.assertEqual(headings[-len(tail) :], tail)

    def test_no_unreleased_section(self):
        headings = [line for line in self.text.splitlines() if line.startswith("#")]
        self.assertEqual([h for h in headings if "unreleased" in h.lower()], [])

    def test_each_section_names_its_prs(self):
        expected = {
            "0.1.0": ("#1", "#6", "#10", "#11"),
            "0.2.0": ("#12", "#18", "PR #21 to #24", "#25", "black", "ruff"),
            "0.3.0": ("#26", "PR #28 to #33", "#38", "#41", "#43"),
            "0.4.0": ("PR #44 to #99", "#76", "#80", "#99", "Upgrading", "Known issues"),
            "0.5.0": ("PR #101 to #112", "#103", "#112", "Upgrading", "Known issues"),
            "0.6.0": (
                "PR #114 to #117",
                "#114",
                "#115",
                "#116",
                "#117",
                "Upgrading",
                "Known issues",
            ),
            "0.7.0": ("PR #119 and #120", "#119", "#120", "Upgrading", "Known issues"),
            "0.7.1": ("PR #122 and #123", "#122", "#123", "Upgrading", "Known issues"),
            "0.7.2": ("PR #125 and #126", "#125", "#126", "Upgrading", "Known issues"),
            "0.7.3": ("PR #128", "#128", "Upgrading", "Known issues"),
            "0.8.0": (
                "PR #130 to #134",
                "#130",
                "#131",
                "#132",
                "#133",
                "#134",
                "Upgrading",
                "Known issues",
            ),
            "0.9.0": ("PR #136 and #137", "#136", "#137", "Upgrading", "Known issues"),
            "1.0.0": ("PR #139 to #153", "#139", "#153", "Upgrading", "Known issues"),
            "1.1.0": ("PR #155 to #157", "#155", "#156", "#157", "Upgrading", "Known issues"),
            "1.2.0": (
                "PR #159 to #163",
                "#159",
                "#160",
                "#161",
                "#162",
                "#163",
                "Upgrading",
                "Known issues",
            ),
            "2.0.0": (
                "PR #167 to #178",
                "#167",
                "#168",
                "#169",
                "#170",
                "#171",
                "#172",
                "#173",
                "#174",
                "#175",
                "#176",
                "#177",
                "#178",
                "Upgrading",
                "Known issues",
            ),
            "2.1.0": (
                "PR #180 to #184",
                "#180",
                "#181",
                "#182",
                "#183",
                "#184",
                "Upgrading",
                "Known issues",
            ),
        }
        for version, needles in expected.items():
            body = section(self.text, version)
            self.assertIsNotNone(body, version)
            body = unwrap(body)
            for needle in needles:
                with self.subTest(version=version, needle=needle):
                    self.assertIn(needle, body)

    def test_readme_links_the_changelog(self):
        self.assertIn("(CHANGELOG.md)", read("README.md"))

    def test_lf_only(self):
        self.assertNotIn("\r", self.text)


class StatusParagraph(unittest.TestCase):
    """AC-3"""

    def setUp(self):
        self.readme = read("README.md")
        self.para = status_paragraph(self.readme)

    def test_version_changelog_and_verification(self):
        self.assertIn("package version %s" % VERSION, self.para)
        self.assertIn("[CHANGELOG.md](CHANGELOG.md)", self.para)
        self.assertIn("Verified end to end on a private GitHub repository", self.para)
        self.assertIn("(docs/sandbox.md)", self.para)

    def test_release_notes_left_the_readme(self):
        self.assertNotIn("PR #", self.para)
        self.assertNotIn("archive_dir", self.para)


class ReleaseSteps(unittest.TestCase):
    """AC-4"""

    def setUp(self):
        text = read("docs/releasing/release.md")
        m = re.search(r"^## The steps$(.*?)(?=^## |\Z)", text, re.M | re.S)
        self.assertIsNotNone(m, "no '## The steps' section")
        self.body = m.group(1)
        self.steps = [unwrap(s) for s in re.split(r"^\d+\. ", self.body, flags=re.M)[1:]]

    def test_five_steps_in_order(self):
        self.assertEqual(len(self.steps), 5, self.steps)
        when, audit, version, change, tag = self.steps
        self.assertIn("no fixed schedule", when)
        self.assertIn("tools/doc_audit.py", audit)
        self.assertIn("high or medium finding blocks the release", audit)
        self.assertIn("known issues", audit)
        self.assertIn("minor", version)
        self.assertIn("patch", version)
        self.assertIn("revali/__init__.py", change)
        self.assertIn("CHANGELOG.md", change)
        self.assertIn("Status", change)
        self.assertIn("git tag -a v<version>", tag)
        self.assertIn("git push origin v<version>", tag)
        self.assertIn("maintainer", tag)

    def test_when_to_release(self):
        # docs/release-rules-agy-notes AC-2
        when = self.steps[0]
        self.assertIn("the maintainer decides", when)
        self.assertIn(
            "when a milestone is done or about five changes a user can notice have been merged, "
            "not after every merge",
            when,
        )
        self.assertIn("Changes to documents, tests or CI alone make no release", when)
        self.assertIn(
            "A bug that can cause a wrong merge, lose data or keep revali from running does not "
            "wait: it is released as soon as its fix is merged, as a patch unless step 3 gives a "
            "larger number for what else was merged since the last tag",  # PR #152 round 1 F1
            when,
        )
        self.assertIn("The audit rule of step 2 applies to such a release too", when)

    def test_which_number(self):
        # docs/release-rules-agy-notes AC-1
        version = self.steps[2]
        self.assertNotIn("Before 1.0", version)
        self.assertIn(
            "From 1.0.0 on, the largest of the changes merged since the last tag decides", version
        )
        major, minor, patch = (version.index("- %s: " % n) for n in ("major", "minor", "patch"))
        self.assertTrue(major < minor < patch, version)
        for case in (
            "has to change something to keep working",
            "A command, a flag or a `revali.toml` key is removed or renamed",
            "a key's value is no longer accepted",
            "an exit code changes its meaning",
            "a file under `.revali/<branch>/` is removed, renamed or changed in its documented "
            "format",
            "the lowest supported Python version goes up",
        ):
            self.assertIn(case, version[major:minor])
        self.assertIn("an existing setup still works", version[minor:patch])
        self.assertIn("a verdict is not an interface", version[minor:patch])
        self.assertIn("fixes only", version[patch:])
        self.assertIn("`1.0.9` is followed by `1.0.10`", version)
        self.assertIn("[CONVENTIONS.md](../../CONVENTIONS.md)", version)
        interfaces = read("CONVENTIONS.md").split("## Interfaces")[1].split("\n## ")[0]
        self.assertIn("(docs/releasing/release.md#the-steps), step 3", interfaces)

    def test_audit_every_third_release(self):
        # docs__audit-every-third AC-1 to AC-3
        audit = self.steps[1]
        self.assertTrue(audit.startswith("At every third release, audit main"), audit)
        self.assertIn("a release is audited when neither of the two releases before it was", audit)
        self.assertIn("may audit any other release too", audit)
        self.assertIn('"From the <version> audit: ..."', audit)
        self.assertIn('"The <version> audit found nothing."', audit)
        self.assertIn("A release that was not audited uses neither", audit)
        self.assertIn("tests/test_changelog.py", audit)
        page = unwrap(read("docs/releasing/audit.md"))
        self.assertIn(
            "## When the documents are checked At every third release, every document", page
        )
        overview = read("docs/overview.md")
        self.assertIn("An audit of every document against the code every third release", overview)
        self.assertNotIn("against the code before a release", overview)


class BumpPlaces(unittest.TestCase):
    """AC-5"""

    def test_detector(self):
        # 9.8.7 stands for the current version, so this file pins nothing itself
        pins = (
            'self.assertEqual(VERSION, "9.8.7")',
            'self.assertEqual(out.strip(), "revali 9.8.7")',
            'self.assertIn("9.8.7", line)',
            'self.assertEqual(\n    out,\n    "revali 9.8.7.",\n)',
            'assertEqual(x, "9.8.7")',
            'assert VERSION == "9.8.7"',
        )
        for source in pins:
            with self.subTest(source=source):
                self.assertTrue(pins_version(source, "9.8.7"))
        free = (
            "self.assertIn(VERSION, line)",
            'self.assertIn("19.8.7", line)',
            'self.assertIn("9.8.70", line)',
            'self.assertIn("9.8.7.1", line)',
            'words = ("9.8.7",)',
            'body = text.split("## 9.8.7 - ")',
            # a changelog section looked up inside the assert call is not a pin either
            'self.assertIn("#21", text.split("\\n## 9.8.7 - ", 1)[1])',
            'self.assertIn("## 9.8.7 - 2026-12-01", text)',
            'assert "9.8.7 - " in text',
        )
        for source in free:
            with self.subTest(source=source):
                self.assertFalse(pins_version(source, "9.8.7"))

    def test_the_pins_today_are_found(self):
        # the detector finds the known pins; a new pin needs no edit here, only in the page
        found = version_pins(VERSION)
        for known in ("tests/test_docs_split.py", "tests/test_review_docssplit.py"):
            self.assertIn(known, found)

    def test_releasing_names_every_place(self):
        text = read("docs/releasing/release.md")
        for place in ["revali/__init__.py", "CHANGELOG.md", "Status"] + version_pins(VERSION):
            with self.subTest(place=place):
                self.assertIn(place, text)


if __name__ == "__main__":
    unittest.main()
