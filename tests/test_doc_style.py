"""docs/long-pages: the shape of the documentation. A long page opens with what matters and a
list of its sections (AC-1), no section is endless (AC-2), and new text stays short: a diagram,
a table or a list takes the place of a long paragraph (AC-5). What was too long when the limits
came is on record and only goes down (AC-6). The rules for writing are in CONVENTIONS.md, under
"Writing documents"."""

import glob
import os
import re
import unittest
from collections import namedtuple

from tests.helpers import ROOT

LIMITS = {"paragraph": 80, "item": 60, "cell": 40, "section": 300, "diagram": 25, "page": 1500}
LONG_PAGE = 1500  # words from which a page needs a summary and a list of its sections
SUMMARY, CONTENTS = "In short", "On this page"
SUMMARY_MAX, SECTION_MAX = 150, 1000
ADVICE = {
    "paragraph": "make it a list (steps, conditions), a table (things with several properties) or "
    "a diagram (branches, several parties), or give it its own section",
    "item": "keep the point here and move the details to a table or a section of their own",
    "cell": "keep the fact here and move the details below the table",
    "section": "turn prose into a table or a list, or split the section with a heading",
    "diagram": "let each diagram answer one question: split it",
    "page": "split the page by topic, and leave the old page as the index of the new ones",
}
# The words (lines for a diagram) over each limit when the limits came, per page. A number only
# goes down; raising one, or adding one, needs the user's approval.
RECORD = {
    "CONVENTIONS.md": {"item": 279},
    "docs/commands.md": {"paragraph": 129},
    "docs/configuration.md": {"paragraph": 3245, "item": 788, "section": 659, "page": 7774},
    "docs/files.md": {"paragraph": 191, "cell": 749, "page": 1140},
    "docs/overview.md": {"item": 8, "cell": 47, "diagram": 21},
    "docs/releasing.md": {"paragraph": 822, "item": 200, "cell": 24, "section": 397, "page": 1335},
    "docs/sandbox.md": {"paragraph": 1331, "section": 20, "page": 1159},
    "docs/side-effects.md": {"paragraph": 36, "item": 3036, "section": 1647, "page": 3326},
    "docs/workflow.md": {"paragraph": 3286, "item": 7, "section": 384, "page": 5371},
}

Block = namedtuple("Block", "kind line size section")


def blocks(text):
    """The paragraphs, list items, table cells and diagrams of a page, with their first line,
    their size (words; lines for a diagram) and the number of the heading they stand under.
    Code blocks are left out, and the marker of an item or a quotation is no word."""
    found, words, kind, start, section = [], 0, "", 0, 0
    fence = diagram = None
    listed = False  # in a list: an indented paragraph belongs to its item

    def close():
        nonlocal words, kind
        if kind:
            found.append(Block(kind, start, words, section))
        words, kind = 0, ""

    for no, line in enumerate(text.splitlines(), 1):
        bare = line.strip()
        if line.startswith(("|", "```")):
            listed = False
        if bare.startswith("```"):
            if fence is None:
                close()
                fence, diagram = no, bare == "```mermaid"
            else:
                if diagram:
                    found.append(Block("diagram", fence, no - fence - 1, section))
                fence = None
        elif fence is not None:
            continue
        elif re.match(r"#{1,6} ", line):
            close()
            section += 1
            listed = False
        elif not bare:
            close()
        elif bare.startswith("|"):
            close()
            for cell in re.split(r"(?<!\\)\|", bare.strip("|")):
                if not re.fullmatch(r"\s*:?-+:?\s*", cell):
                    found.append(Block("cell", no, len(cell.split()), section))
        else:
            item = re.match(r"(?:[-*+]|\d+[.)]) ", bare)
            if item:
                close()
                kind, start, listed = "item", no, True
            elif not kind:
                listed = listed and line.startswith(" ")
                if line.startswith("    ") and not listed:
                    continue  # indented code
                kind, start = "paragraph", no
            words += len(re.sub(r"^(?:>\s*)+", "", bare[item.end() :] if item else bare).split())
    close()
    return found


def headings(text):
    """(line, level, title) of every heading outside code blocks."""
    found, fence = [], False
    for no, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            fence = not fence
        m = re.match(r"(#{1,6}) (.+)", line)
        if m and not fence:
            found.append((no, len(m.group(1)), m.group(2).strip()))
    return found


def page_words(found):
    return sum(b.size for b in found if b.kind != "diagram")


def over_limits(text, whole_page=True):
    """{limit: [(line, size, what is over it)]} of everything in a page that is too long."""
    found, over = blocks(text), {}
    lines = [1] + [no for no, _, _ in headings(text)]
    for b in found:
        if b.size > LIMITS[b.kind]:
            over.setdefault(b.kind, []).append((b.line, b.size, b.size - LIMITS[b.kind]))
    for n, line in enumerate(lines):
        prose = sum(b.size for b in found if b.section == n and b.kind in ("paragraph", "item"))
        if prose > LIMITS["section"]:
            over.setdefault("section", []).append((line, prose, prose - LIMITS["section"]))
    total = page_words(found)
    if whole_page and total > LIMITS["page"]:
        over["page"] = [(1, total, total - LIMITS["page"])]
    return over


def problems(page, text, record):
    """What `page` has over the limits beyond its record, and a record that can go down."""
    said = []
    over = over_limits(text, whole_page=page.startswith("docs/"))
    for limit in LIMITS:
        places = over.get(limit, [])
        now, then = sum(p[2] for p in places), record.get(limit, 0)
        unit = "lines" if limit == "diagram" else "words"
        if now > then:
            where = ", ".join("line %d (%d %s)" % (no, size, unit) for no, size, _ in places)
            said.append(
                "%s: %s over %d %s by %d in all, %d on record: %s. CONVENTIONS.md, Writing "
                "documents: %s."
                % (page, limit, LIMITS[limit], unit, now, then, where, ADVICE[limit])
            )
        elif now < then:
            said.append(
                "%s: %s: %d %s over the limit, %d on record: lower the number in RECORD "
                "(tests/test_doc_style.py)" % (page, limit, now, unit, then)
            )
    return said


def anchors(heads):
    """GitHub's anchor for each heading: a title that comes again gets -1, -2, ..."""
    found, seen = [], {}
    for _, _, title in heads:
        slug = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
        found.append("%s-%d" % (slug, seen[slug]) if slug in seen else slug)
        seen[slug] = seen.get(slug, 0) + 1
    return found


def shape_problems(page, text):
    """AC-1 and AC-2 for a page over LONG_PAGE words."""
    found = blocks(text)
    if page_words(found) <= LONG_PAGE:
        return []
    said, heads = [], headings(text)
    top = [(no, title) for no, level, title in heads if level == 2]
    if [title for _, title in top[:2]] != [SUMMARY, CONTENTS] or heads[1][2] != SUMMARY:
        return [
            '%s is over %d words: it has to start with the sections "%s" (what matters, at most '
            '%d words) and "%s" (a link to every other section)'
            % (page, LONG_PAGE, SUMMARY, SUMMARY_MAX, CONTENTS)
        ]
    at = {title: n for n, (_, _, title) in enumerate(heads, 1)}
    if any(b.section < at[SUMMARY] for b in found):
        said.append('%s: text before "%s"' % (page, SUMMARY))
    summary = [b for b in found if b.section == at[SUMMARY]]
    if sum(b.size for b in summary) > SUMMARY_MAX:
        said.append('%s: "%s" is over %d words' % (page, SUMMARY, SUMMARY_MAX))
    if not {b.kind for b in summary} & {"item", "cell", "diagram"} or any(
        b.kind == "paragraph" and b.size > 25 for b in summary
    ):
        said.append('%s: "%s" has to be a list, a table or a diagram' % (page, SUMMARY))
    listed = text.split("\n## %s\n" % CONTENTS, 1)[1].split("\n## ", 1)[0]
    links = re.findall(r"^- \[([^\]]+)\]\(#([^)]+)\)", listed, re.M)
    wanted = [
        (title.replace("`", ""), anchor)
        for (_, level, title), anchor in zip(heads, anchors(heads), strict=True)
        if level == 2
    ][2:]
    if links != wanted:
        said.append('%s: "%s" has to link to these sections: %s' % (page, CONTENTS, wanted))
    for n, (no, _, title) in enumerate(heads, 1):
        size = sum(b.size for b in found if b.section == n and b.kind != "diagram")
        if size > SECTION_MAX:
            said.append(
                '%s:%d: "%s" has %d words before the next heading, over %d: split it with a heading'
                % (page, no, title, size, SECTION_MAX)
            )
    return said


def read(page):
    with open(os.path.join(ROOT, page), encoding="utf-8", newline="") as fh:
        return fh.read()


def pages():
    docs = glob.glob(os.path.join(ROOT, "docs", "**", "*.md"), recursive=True)
    return ["README.md", "CONVENTIONS.md"] + sorted(
        os.path.relpath(p, ROOT).replace(os.sep, "/") for p in docs
    )


class Pages(unittest.TestCase):
    maxDiff = None

    def test_nothing_is_longer_than_the_record_allows(self):  # AC-5, AC-6
        said = [s for page in pages() for s in problems(page, read(page), RECORD.get(page, {}))]
        self.assertEqual(said, [], "\n".join(said))

    def test_a_long_page_opens_with_what_matters(self):  # AC-1, AC-2
        said = [s for page in pages()[2:] for s in shape_problems(page, read(page))]
        self.assertEqual(said, [], "\n".join(said))

    def test_the_record_names_pages_that_exist(self):  # AC-6
        self.assertEqual(sorted(set(RECORD) - set(pages())), [])

    def test_the_rules_are_written_down(self):  # AC-4, AC-6
        rules = read("CONVENTIONS.md").split("\n## Writing documents\n", 1)[1].split("\n## ", 1)[0]
        flat = " ".join(rules.split())
        for limit in list(LIMITS.values()) + [SUMMARY_MAX, SECTION_MAX]:
            self.assertRegex(flat, r"(?<!\d)%s(?!\d)" % format(limit, ","))
        for word in ("flowchart", "sequence diagram", "state diagram", "table", "list", "approval"):
            self.assertIn(word, flat)


def words(n):
    return " ".join(["word"] * n)


class TheMeasure(unittest.TestCase):
    """AC-5, AC-6: what the two tests above see, on small pages"""

    def over(self, text, page="docs/x.md"):
        return {k: [p[:2] for p in v] for k, v in over_limits(text, page != "README.md").items()}

    def test_each_kind_at_its_limit_and_one_over(self):
        for kind, text in (
            ("paragraph", "# t\n\n%s\n"),
            ("item", "# t\n\n- %s\n"),
            ("cell", "# t\n\n| a | b |\n|---|---|\n| x | %s |\n"),
        ):
            line = 5 if kind == "cell" else 3
            with self.subTest(kind=kind):
                self.assertEqual(self.over(text % words(LIMITS[kind])), {})
                over = self.over(text % words(LIMITS[kind] + 1))
                self.assertEqual(over, {kind: [(line, LIMITS[kind] + 1)]})

    def test_a_paragraph_over_several_lines_is_one(self):
        text = "# t\n\n" + "\n".join([words(10)] * 9)
        self.assertEqual(self.over(text), {"paragraph": [(3, 90)]})
        self.assertEqual(self.over(text.replace("word\n", "word\n\n", 4)), {})

    def test_an_item_ends_where_the_next_one_starts(self):
        self.assertEqual(self.over("# t\n\n" + "\n".join(["1. " + words(50)] * 5)), {})
        self.assertEqual(
            self.over("# t\n\n- %s\n  %s\n" % (words(40), words(40))), {"item": [(3, 80)]}
        )

    def test_a_section_counts_prose_and_no_table(self):
        item = "- %s\n" % words(50)
        self.assertEqual(self.over("# t\n\n" + item * 6), {})
        self.assertEqual(self.over("# t\n\n## a\n\n" + item * 7), {"section": [(3, 350)]})
        self.assertEqual(self.over("# t\n\n" + item * 4 + "\n## a\n\n" + item * 4), {})
        self.assertEqual(self.over("# t\n\n" + "| %s |\n" % words(39) * 9), {})

    def test_a_diagram_counts_lines_and_code_nothing(self):
        body = "a --> b\n" * 26
        self.assertEqual(self.over("# t\n\n```mermaid\n%s```\n" % body), {"diagram": [(3, 26)]})
        self.assertEqual(self.over("# t\n\n```\n%s# no heading\n%s\n```\n" % (body, words(99))), {})
        self.assertEqual(self.over("# t\n\nRun:\n\n    %s\n    x\n" % words(99)), {})

    def test_a_marker_is_no_word_and_an_indented_paragraph_is_no_code(self):
        sizes = [(b.kind, b.size) for b in blocks("> a b\n> c\n\n1. > d e\n\n    f g h\n")]
        self.assertEqual(sizes, [("paragraph", 3), ("item", 2), ("paragraph", 3)])

    def test_every_indented_paragraph_of_an_item_counts(self):  # PR #194 round 2 F1
        text = "- a\n\n    b b\n\n    c c c\n\n"
        sizes = [(b.kind, b.size) for b in blocks(text + "d\n\n    code code\n")]
        item = [("item", 1), ("paragraph", 2), ("paragraph", 3)]
        self.assertEqual(sizes, item + [("paragraph", 1)])
        sizes = [(b.kind, b.size) for b in blocks(text + "# e\n\n    code code\n")]
        self.assertEqual(sizes, item)
        self.assertEqual(self.over(text + "    %s\n" % words(200)), {"paragraph": [(7, 200)]})
        for ends, kinds in (("| t |\n", ["cell"]), ("```\nx\n```\n", [])):
            found = blocks("- a\n\n%s\n    code code\n" % ends)
            self.assertEqual([b.kind for b in found], ["item"] + kinds)

    def test_a_page_counts_tables_and_no_code(self):
        rows = "| %s |\n" % words(30) * 51
        self.assertEqual(self.over("# t\n\n" + rows), {"page": [(1, 1530)]})
        self.assertEqual(self.over("# t\n\n" + rows, "README.md"), {})
        self.assertEqual(self.over("# t\n\n```\n%s```\n" % rows), {})

    def test_the_record_lets_through_what_was_there_and_no_word_more(self):
        text = "# t\n\n%s\n" % words(100)
        self.assertEqual(problems("docs/x.md", text, {"paragraph": 20}), [])
        said = problems("docs/x.md", text + "one more", {"paragraph": 20})
        self.assertEqual(len(said), 1)
        for part in ("docs/x.md", "line 3 (102 words)", "make it a list", "CONVENTIONS.md"):
            self.assertIn(part, said[0])
        said = problems("docs/x.md", text, {"paragraph": 25})
        self.assertIn("lower the number in RECORD", said[0])

    def long_page(self, summary="- this matters\n", contents="- [A b](#a-b)\n- [C](#c)\n"):
        text = "# t\n\n## In short\n\n%s\n## On this page\n\n%s" % (summary, contents)
        part = "- %s\n" % words(50) * 16
        return text + "\n## A `b`\n\n%s\n## C\n\n%s" % (part, part)

    def test_what_a_long_page_needs(self):
        self.assertEqual(shape_problems("docs/x.md", self.long_page()), [])
        self.assertEqual(shape_problems("docs/x.md", "# t\n\n%s\n" % words(1500)), [])
        long = "# t\n\n## A\n\n" + "- %s\n" % words(50) * 40
        self.assertIn("has to start with the sections", shape_problems("docs/x.md", long)[0])
        for text, said in (
            (self.long_page(summary="- %s\n" % words(160)), "over 150 words"),
            (self.long_page(summary=words(60) + "\n"), "has to be a list"),
            (self.long_page(contents="- [C](#c)\n"), "has to link to these sections"),
            (self.long_page(contents="- [A b](#a-x)\n- [C](#c)\n"), "has to link to these"),
            (self.long_page(contents="- [A b](#a-b-1)\n- [C](#c)\n"), "has to link to these"),
            (self.long_page().replace("# t\n", "# C\n"), "('C', 'c-1')"),
            (self.long_page().replace("# t\n", "# t\n\nhello\n"), "text before"),
            (self.long_page() + "- %s\n" % words(50) * 10, "split it with a heading"),
        ):
            with self.subTest(said=said):
                self.assertIn(said, " ".join(shape_problems("docs/x.md", text)))


if __name__ == "__main__":
    unittest.main()
