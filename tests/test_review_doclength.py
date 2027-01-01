"""Acceptance tests for feature/doc-length, AC-3 to AC-7: a preflight that passes names the text a
change adds to Markdown files over the length limits (file, line, size, limit, the form to use),
leaves alone text that was there and did not grow, and ends with the exit code it had before.

An entry is a preflight line that starts with `<path>.md:<line>:` and is no long-line entry (those
give columns); the numbers in it are read whatever the words around them.
"""

import os
import re

from revali import EXIT_OK
from tests.helpers import RepoCase, git, run_cli

SAID = re.compile(r"(?m)^\[\d\d:\d\d:\d\d\] preflight: (.*)$")
ENTRY = re.compile(r"^\s*(\S+\.md):(\d+):\s*(.*)$")
FORM = re.compile(r"\b(?:list|table|diagram|section|split)\b")


def words(n, word="word"):
    return " ".join([word] * n)


def numbers(text):
    return {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text)}


class LengthCase(RepoCase):
    def on_base(self, files):
        """The files on main (pushed); feature/mul restarts from it."""
        git(["checkout", "-q", "main"], self.repo)
        for path, text in files.items():
            self.write(path, text)
        self.commit_all("text on the base")
        git(["push", "-q", "origin", "main"], self.repo)
        git(["checkout", "-q", "-B", "feature/mul", "main"], self.repo)

    def change(self, files):
        for path, text in files.items():
            self.write(path, text)
        self.commit_all("the change")

    def said(self, argv=("preflight",)):
        code, out = run_cli(list(argv))
        self.assertEqual(code, EXIT_OK, out)
        return SAID.findall(out)

    def entries(self, msgs):
        found = []
        for msg in msgs:
            m = ENTRY.match(msg)
            if m and " columns" not in msg:
                found.append((m.group(1), int(m.group(2)), m.group(3)))
        return found

    def places(self, msgs):
        return sorted((path, line) for path, line, _ in self.entries(msgs))


class Named(LengthCase):
    """AC-3"""

    def test_one_word_over_each_limit_is_named_and_the_limit_itself_is_not(self):
        page = "# t\n\n%s\n\n- short\n- %s\n\n| a | b |\n|---|---|\n| x | %s |\n"
        self.change(
            {
                "docs/over.md": page % (words(81), words(61), words(41)),
                "docs/at.md": page % (words(80), words(60), words(40)),
                "notes.txt": words(200) + "\n",
            }
        )
        for argv in (("preflight",), ("run", "--dry-run")):
            with self.subTest(argv=argv):
                msgs = self.said(argv)
                self.assertEqual(
                    self.places(msgs),
                    [("docs/over.md", 3), ("docs/over.md", 6), ("docs/over.md", 10)],
                    msgs,
                )
                texts = {line: text for _, line, text in self.entries(msgs)}
                for line, size, limit in ((3, 81, 80), (6, 61, 60), (10, 41, 40)):
                    self.assertLessEqual({size, limit}, numbers(texts[line]), texts[line])
                    self.assertRegex(texts[line], FORM)

    def test_twelve_are_ten_entries_and_the_number_of_the_rest(self):
        self.change({"docs/many.md": "\n\n".join([words(90, "w%d" % n) for n in range(12)])})
        msgs = self.said()
        self.assertEqual(self.places(msgs), [("docs/many.md", 1 + 2 * n) for n in range(10)], msgs)
        last = max(i for i, msg in enumerate(msgs) if ENTRY.match(msg))
        self.assertRegex(msgs[last + 1], r"\b2\b")


class WhatWasThere(LengthCase):
    """AC-4"""

    OLD = "# t\n\n%s typo.\n\n- %s typo.\n\n| a |\n|---|\n| %s typo. |\n" % (
        words(99, "alpha"),
        words(69, "beta"),
        words(49, "gamma"),
    )

    def test_a_corrected_word_says_nothing_and_an_added_sentence_does(self):
        self.on_base({"docs/old.md": self.OLD, "docs/moved.md": self.OLD + "\nmoved\n"})
        git(["mv", "docs/moved.md", "docs/there.md"], self.repo)
        fixed = self.OLD.replace("typo", "fixed")
        self.change(
            {
                "docs/old.md": fixed,
                "docs/there.md": fixed + "\nmoved\n",
                "docs/new.md": words(81) + "\n",
            }
        )
        msgs = self.said()
        self.assertEqual(self.places(msgs), [("docs/new.md", 1)], msgs)

        grown = fixed.replace("alpha fixed.", "alpha fixed. One sentence more.")
        self.change({"docs/old.md": grown})
        msgs = self.said()
        self.assertEqual(self.places(msgs), [("docs/new.md", 1), ("docs/old.md", 3)], msgs)
        text = [t for path, _, t in self.entries(msgs) if path == "docs/old.md"][0]
        self.assertLessEqual({103, 80}, numbers(text), text)

    def test_new_text_beside_an_edited_old_paragraph_is_told_from_it(self):
        """Round 1 F1 and F2: the old text excuses itself, whole or cut in two, and nothing else."""
        old = ["w%d" % n for n in range(300)]
        half, other = (" ".join("%s%d" % (c, n) for n in range(90)) for c in "ab")
        self.on_base({"docs/same.md": " ".join(old) + "\n", "docs/cut.md": half + " " + other})
        fixed = " ".join(["fixed"] + old[1:])
        added = " ".join(old[100:200])  # in the words of the old paragraph
        self.change(
            {
                "docs/same.md": "# t\n\n%s\n\n%s\n" % (added, fixed),
                "docs/cut.md": "%s\n\n%s\n\n%s\n" % (half, other, words(200)),
                "docs/tab.md": "- a\n\n\t%s\n" % words(81),
            }
        )
        msgs = self.said()
        want = [("docs/cut.md", 5), ("docs/same.md", 3), ("docs/tab.md", 3)]
        self.assertEqual(self.places(msgs), want, msgs)


class WholePage(LengthCase):
    """AC-5"""

    def test_a_page_is_named_when_the_change_takes_it_over_the_limit(self):
        item = "- %s\n" % words(50)
        below = item * 29 + "- %s\n" % words(40)  # 1,490 words
        self.on_base({"docs/big.md": item * 31, "docs/grows.md": below})
        long = item * 31
        self.change(
            {
                "docs/big.md": item * 32,  # over it on the base already
                "docs/grows.md": below + "- %s\n" % words(20),
                "docs/at.md": item * 30,
                "README.md": long + "\n%s\n" % words(81),  # its paragraph still counts
                "AGENTS.md": long,
                "CLAUDE.md": long,
                "GEMINI.md": long,
                "CONVENTIONS.md": long,
                "skill/SKILL.md": long,
            }
        )
        msgs = self.said()
        found = self.entries(msgs)
        self.assertEqual(sorted(path for path, _, _ in found), ["README.md", "docs/grows.md"], msgs)
        page = [text for path, _, text in found if path == "docs/grows.md"][0]
        self.assertLessEqual({1510, 1500}, numbers(page), page)
        self.assertIn("split", page)
        readme = [text for path, _, text in found if path == "README.md"][0]
        self.assertLessEqual({81, 80}, numbers(readme), readme)


class WhatCounts(LengthCase):
    """AC-6"""

    def test_wide_characters_weigh_less_and_code_and_addresses_nothing(self):
        kanji, hangul, kana = "\u5b57", "\ud55c", "\u3042"
        self.change(
            {
                "docs/fits.md": "\n\n".join([c * 130 for c in (kanji, hangul, kana)]) + "\n",
                "docs/over.md": "\n\n".join([c * 150 for c in (kanji, hangul, kana)]) + "\n",
                "docs/code.md": "# t\n\n```\n%s\n```\n\n```mermaid\n%s\n```\n"
                % (words(200), words(200)),
                "docs/links.md": "%s [x](%s.md)\n" % (words(70), kanji * 200),
                "docs/front.md": "---\ndescription: %s\n---\n\nshort\n" % words(200),
            }
        )
        msgs = self.said()
        self.assertEqual(
            self.places(msgs), [("docs/over.md", 1), ("docs/over.md", 3), ("docs/over.md", 5)], msgs
        )
        for _, _, text in self.entries(msgs):
            self.assertLessEqual({90, 80}, numbers(text), text)  # 150 x 0.6


class SwitchedOff(LengthCase):
    """AC-7"""

    def user_config(self, text):
        path = os.path.join(self.home, "config.toml")
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)

    def test_either_file_switches_it_off_and_the_project_wins(self):
        toml = self.read("revali.toml")
        self.change({"docs/new.md": words(81) + "\n"})
        self.assertEqual(self.places(self.said()), [("docs/new.md", 1)])  # on by default
        self.user_config("[docs]\ncheck = false\n")
        self.assertEqual(self.places(self.said()), [])
        self.change({"revali.toml": toml + "\n[docs]\ncheck = true\n"})
        self.assertEqual(self.places(self.said()), [("docs/new.md", 1)])
        self.user_config("")
        self.change({"revali.toml": toml + "\n[docs]\ncheck = false\n"})
        self.assertEqual(self.places(self.said()), [])

    def test_a_value_that_is_not_true_or_false_is_a_configuration_error(self):
        self.change({"revali.toml": self.read("revali.toml") + '\n[docs]\ncheck = "no"\n'})
        code, out = run_cli(["preflight"])
        self.assertNotEqual(code, EXIT_OK, out)
        self.assertIn("docs.check must be true/false", out)
