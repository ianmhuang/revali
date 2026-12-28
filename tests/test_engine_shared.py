"""feature/codex-engine AC-16: what several engines do the same way is in base.py, and each
engine stands alone, so one can be removed, or another added, without touching the rest."""

import ast
import glob
import os
import re
import unittest
from types import SimpleNamespace

from revali import EXIT_ERROR, engines
from revali.config import EngineCfg
from revali.engines import base
from revali.procs import ExeNotFound, ProcCancelled, ProcTimeout
from tests.helpers import ROOT

PACKAGE = os.path.join(ROOT, "revali")
# base.py's own words: an engine that spells one out again has its own copy of the code
WRITTEN_ONCE = (
    "session timed out after",
    "session could not start",
    "session failed (exit",
    "--- stderr ---",
    "has no fallback model",
    'cache_ttl = "5m" has no effect',
)


def sources():
    """{path relative to the package: text}"""
    out = {}
    for path in glob.glob(os.path.join(PACKAGE, "**", "*.py"), recursive=True):
        with open(path, encoding="utf-8", newline="") as fh:
            out[os.path.relpath(path, PACKAGE).replace(os.sep, "/")] = fh.read()
    return out


def imported(text):
    """The modules of revali.engines a module imports."""
    found = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.ImportFrom) and node.module == "revali.engines":
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("revali.engines."):
            found.add(node.module.split(".")[2])
        elif isinstance(node, ast.Import):
            found |= {a.name.split(".")[2] for a in node.names if a.name.count(".") >= 2}
    return found


class StandAlone(unittest.TestCase):
    def setUp(self):
        self.sources = sources()

    def test_no_engine_uses_another_engines_code(self):
        for name in engines.ENGINES:
            others = {
                module
                for module in imported(self.sources["engines/%s.py" % name])
                if module != "base" and module != name and not module.startswith(name + "_")
            }
            self.assertEqual(others, set(), name)
        self.assertEqual(imported(self.sources["engines/base.py"]), set())

    def test_no_other_module_names_an_optional_engine(self):
        """claude is the default engine; `AUTHOR_TOOLS` names the author's tools"""
        for name in set(engines.ENGINES) - {"claude"}:
            named = [
                path
                for path, text in self.sources.items()
                if re.search(r"\b%s\b" % name, text)
                and not re.fullmatch(r"engines/(%s(_\w+)?|__init__)\.py" % name, path)
                and path != "project_init.py"
            ]
            self.assertEqual(named, [], name)

    def test_shared_text_is_written_once(self):
        for text in WRITTEN_ONCE:
            holders = [
                path
                for path, source in self.sources.items()
                if path.startswith("engines/") and text in source
            ]
            self.assertEqual(holders, ["engines/base.py"], text)


class Shared(unittest.TestCase):
    def test_a_session_without_a_result(self):
        request = SimpleNamespace(role="reviewer", timeout_s=600)
        stop = base.session_ended(request, "tool", ProcCancelled("x"), 7)
        self.assertIs(type(stop), base.SessionCancelled)
        self.assertEqual((stop.exit_code, stop.tokens), (EXIT_ERROR, 7))
        stop = base.session_ended(request, "tool", ProcTimeout("x"), 7)
        self.assertEqual(stop.message, "reviewer session timed out after 10 minutes")
        self.assertEqual((stop.exit_code, stop.tokens), (EXIT_ERROR, 7))
        stop = base.session_ended(request, "tool", ExeNotFound("no such file"))
        self.assertEqual(stop.message, "reviewer session could not start tool: no such file")
        self.assertEqual((stop.exit_code, stop.tokens), (EXIT_ERROR, 0))

    def test_what_a_cli_printed(self):
        self.assertEqual(base.event('{"type": "x"}'), {"type": "x"})
        for line in ("", "plain text", "[1]", "null"):
            self.assertEqual(base.event(line), {}, line)
        self.assertEqual([base.count(v) for v in (5, "5", -1, None, "x", [])], [5, 5, 0, 0, 0, 0])
        self.assertEqual(base.raw_text("out", " \n"), "out")
        self.assertEqual(base.raw_text(None, "bad"), "\n--- stderr ---\nbad")

        def failed(stdout, stderr):
            return SimpleNamespace(returncode=3, stdout=stdout, stderr=stderr)

        self.assertEqual(base.query_failure(failed("out", "one\ntwo\n")), "exit 3: one")
        self.assertEqual(base.query_failure(failed("out", " ")), "exit 3: out")
        self.assertEqual(base.query_failure(failed("", "")), "exit 3: no output")

    def test_settings_without_effect(self):
        class Tool(base.Engine):
            name = "tool"

        tool = Tool(EngineCfg(name="tool", tiers=["a"]))
        self.assertEqual(tool.no_effect_notes("reviewer", "a", "", "default"), [])
        self.assertEqual(
            tool.no_effect_notes("reviewer", "a", "b", "5m"),
            [
                '[review] cache_ttl = "5m" has no effect on tool sessions',
                "tool has no fallback model: the reviewer runs once on a, not on b",
            ],
        )


if __name__ == "__main__":
    unittest.main()
