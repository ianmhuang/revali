"""The configuration, side effects, workflow, sandbox, releasing and files pages in parts.
docs/configuration/keys.md has every key of defaults.toml with its default (AC-3), the sections
that moved are still found at their old addresses (AC-4), and a directory under docs/ is listed
on the page of its name (AC-5)."""

import glob
import os
import re
import tomllib
import unittest

from revali.config import CONFIG_VERSION, USER_TOP_KEYS
from tests.helpers import ROOT
from tests.test_doc_style import anchors, headings, read

KEYS = "docs/configuration/keys.md"
ELSEWHERE = "\n## Keys that are not in defaults.toml\n"
SECTION = re.compile(r"`\[([^\]]+)\]`")
ROW = re.compile(r"\| `(?:\[(\w+)\] )?(\w+)` \| (.+) \|$")
OLD_SECTIONS = (
    "The three files",
    "Keys for the whole project",
    "Validation",
    "Lint and format",
    "Where the review files go",
    "What the Reviewer sees",
    "Models",
    "Credentials in the environment",
    "The API key switch",
    "The agy engine",
    "The codex engine",
    "What revali's sessions load",
    "Required CI checks",
    "Release labels",
    "README badges",
    "Document length",
    "Reserved keys",
    "Switching revali off",
)
# the sections that are on a page of their own by now
MOVED = (
    "Validation",
    "Lint and format",
    "Where the review files go",
    "What the Reviewer sees",
    "Models",
    "Credentials in the environment",
    "The API key switch",
    "The agy engine",
    "The codex engine",
    "What revali's sessions load",
    "Required CI checks",
    "Release labels",
    "README badges",
    "Document length",
)

SIDE_EFFECTS = (
    "Before the review",
    "Pushing and the draft PR",
    "Title, labels and format",
    "The Reviewer's test files",
    "Comments on the PR",
    "Issues for bugs the base already had",
    "Merging",
    "Archiving",
    "Badges, setup and releases",
    "Cleaning up after an unfinished review",
)
WORKFLOW = (
    "What this page covers",
    "Why separate sessions",
    "Workflow",
    "Several agents on one repository",
    "Running",
    "Installing revali",
    "Project setup",
)
WORKFLOW_MOVED = ("Workflow", "Several agents on one repository", "Running")
SANDBOX_MOVED = (
    "The wsl runner",
    "Which tests run",
    "The rerun on the base",
    "Times, and what the distro needs",
    "When WSL does not answer",
    "A session that ends early",
    "Limits on processes and file size",
    "The ssh runner",
    "Cleaning up",
)
SANDBOX = SANDBOX_MOVED + ("The three runners", "The local runner", "Verification record")
RELEASING_MOVED = (
    "When the documents are checked",
    "The documentation audit",
    "Making a release",
    "Releasing from another branch",
)
RELEASING = RELEASING_MOVED + ("Release notes for a project that uses revali",)
FILES_MOVED = (
    "The files of a branch",
    "Issues, the archive and locks",
    "Logs and tests",
    "Sandbox, history and badges",
    "Stages",
    "Editing `state.json` by hand",
)
FILES = FILES_MOVED + ("Setup files", "Checklists, prompts and documents")


def defaults():
    """{dotted key: default} of defaults.toml; a table that is a value (`kind_labels`) is one."""
    with open(os.path.join(ROOT, "defaults.toml"), "rb") as fh:
        data = tomllib.load(fh)
    found = {}
    for section, table in data.items():
        for key, value in table.items():
            if section == "engines" or (section, key) == ("validate", "platform"):
                found.update({"%s.%s.%s" % (section, key, k): v for k, v in value.items()})
            else:
                found["%s.%s" % (section, key)] = value
    return found


def documented(text):
    """{dotted key: [default, ...]} of the tables of the keys page."""
    found, section, engines = {}, "", []
    for line in text.split(ELSEWHERE)[0].splitlines():
        if line.startswith("## "):
            section = (SECTION.findall(line) or [""])[0]
        elif line.startswith("| Key |"):
            engines = re.findall(r"\w+", line)[1:-3] if "Default" not in line else []
        m = ROW.match(line)
        if not m:
            continue
        cells = [c.strip().strip("`") for c in m.group(3).split(" | ")]
        if engines:
            names = ["engines.%s.%s" % (e, m.group(2)) for e in engines]
        else:
            names = ["%s.%s" % (m.group(1) or section, m.group(2))]
        for name, cell in zip(names, cells, strict=False):
            found.setdefault(name, []).append(tomllib.loads("x = %s" % cell)["x"])
    return found


def key_problems(keys, rows):
    said = ["%s has no row" % k for k in keys if k not in rows]
    said += ["%s is not in defaults.toml" % k for k in rows if k not in keys]
    for key, given in rows.items():
        if len(given) > 1:
            said.append("%s has %d rows" % (key, len(given)))
        if key in keys and (given[0] != keys[key] or type(given[0]) is not type(keys[key])):
            said.append("%s is %r in defaults.toml, not %r" % (key, keys[key], given[0]))
    return said


class Keys(unittest.TestCase):
    def test_every_key_has_one_row_with_its_default(self):  # AC-3
        keys = defaults()
        self.assertGreater(len(keys), 100)
        self.assertEqual(key_problems(keys, documented(read(KEYS))), [])

    def test_what_the_check_says(self):  # AC-3
        text, keys = read(KEYS), defaults()
        row = next(x for x in text.splitlines() if x.startswith("| `max_fixes` |"))
        for broken, said in (
            (text.replace(row + "\n", ""), "review.max_fixes has no row"),
            (text.replace(row, row + "\n" + row), "review.max_fixes has 2 rows"),
            (
                text.replace(row, row.replace("`2`", "`3`")),
                "review.max_fixes is 2 in defaults.toml",
            ),
            (text.replace(row, row.replace("max_", "most_")), "review.most_fixes is not in"),
            (
                text.replace('| `"opus"` |', '| `"fable"` |'),
                "engines.claude.reviewer_top is 'opus'",
            ),
            (text.replace("`[docs] check` | `true`", "`[docs] check` | `1`"), "docs.check is True"),
        ):
            with self.subTest(said=said):
                self.assertNotEqual(broken, text)
                self.assertIn(said, "; ".join(key_problems(keys, documented(broken))))

    def test_the_keys_defaults_toml_does_not_hold(self):  # review round 1, F1
        rows = [m for m in map(ROW.match, read(KEYS).split(ELSEWHERE)[1].splitlines()) if m]
        self.assertEqual(
            {(m.group(1), m.group(2)): m.group(3).split("`")[1] for m in rows},
            {(None, k): "~/.revali/config.toml" for k in USER_TOP_KEYS}
            | {("project", "config_version"): "revali.toml"},
        )
        self.assertIn("has to be `%d`" % CONFIG_VERSION, rows[-1].group(3))

    def test_a_reserved_key_is_called_so(self):
        reserved = read("docs/configuration.md").split("\n## Reserved keys\n", 1)[1]
        named = set(re.findall(r"`\[[\w.]+\] (\w+)", reserved.split("\n## ", 1)[0]))
        rows = {m.group(2): m.group(3) for m in map(ROW.match, read(KEYS).splitlines()) if m}
        self.assertEqual({k for k, v in rows.items() if v.endswith("| reserved")}, named)


class Places(unittest.TestCase):
    def test_the_old_addresses_still_lead_somewhere(self):  # AC-4
        for name, sections, moved in (
            ("configuration", OLD_SECTIONS, MOVED),
            ("side-effects", SIDE_EFFECTS, SIDE_EFFECTS),
            ("workflow", WORKFLOW, WORKFLOW_MOVED),
            ("sandbox", SANDBOX, SANDBOX_MOVED),
            ("releasing", RELEASING, RELEASING_MOVED),
            ("files", FILES, FILES_MOVED),
        ):
            text = read("docs/%s.md" % name)
            titles = [t for _, level, t in headings(text) if level == 2]
            self.assertEqual([t for t in sections if t not in titles], [])
            for title in moved:
                part = text.split("\n## %s\n" % title, 1)[1].split("\n## ", 1)[0]
                self.assertLess(len(part.split()), 40)
                link = re.search(r"\]\((%s/[\w-]+\.md)#([\w-]+)\)" % name, part)
                self.assertIn(link.group(2), anchors(headings(read("docs/" + link.group(1)))))

    def test_a_directory_is_listed_on_the_page_of_its_name(self):  # AC-5
        pages = glob.glob(os.path.join(ROOT, "docs", "*", "**", "*.md"), recursive=True)
        self.assertTrue(pages)
        for path in pages:
            rel = os.path.relpath(path, os.path.join(ROOT, "docs")).replace(os.sep, "/")
            index = "docs/%s.md" % rel.split("/")[0]
            self.assertIn("[docs/%s](%s)" % (rel, rel), read(index), rel)

    def test_the_diagram_of_the_three_files(self):  # AC-6
        part = read("docs/configuration.md").split("\n## The three files\n", 1)[1]
        diagram = part.split("```mermaid\n", 1)[1].split("```", 1)[0]
        order = [
            diagram.index(n) for n in (" revali.toml", "~/.revali/config.toml", "defaults.toml")
        ]
        self.assertEqual(order, sorted(order))


if __name__ == "__main__":
    unittest.main()
