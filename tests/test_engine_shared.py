"""feature/engine-shared: what several engines do the same way is in base.py, and each
engine stands alone, so one can be removed, or another added, without touching the rest."""

import ast
import glob
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from revali import EXIT_ERROR, engines
from revali.config import EngineCfg, UserConfig, load_project_config
from revali.engines import base
from revali.procs import ExeNotFound, ProcCancelled, ProcTimeout, child_env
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
    '"exit %d: %s"',
)


def sources():
    """{path relative to the package: text}"""
    out = {}
    for path in glob.glob(os.path.join(PACKAGE, "**", "*.py"), recursive=True):
        with open(path, encoding="utf-8", newline="") as fh:
            out[os.path.relpath(path, PACKAGE).replace(os.sep, "/")] = fh.read()
    return out


def imported(text):
    """The modules of revali.engines a module in it imports, by a full or a relative name."""
    found = set()
    prefix = "revali.engines."
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:  # 1 is revali.engines, 2 is revali
                package = "revali.engines" if node.level == 1 else "revali"
                module = (package + "." + module).rstrip(".")
            names = [module + "." + alias.name for alias in node.names]
            if module.startswith(prefix):
                names = [module]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        else:
            continue
        found |= {name[len(prefix) :].split(".")[0] for name in names if name.startswith(prefix)}
    return found


def starts(text):
    """[(line, whether its environment is `self.process_env(...)`)] for each process that
    module text `text` starts."""
    found = []
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, ast.Call):
            continue
        called = ast.unparse(node.func)
        ours = called.rpartition(".")[2] in ("run", "run_stream", "run_retry", "spawn_detached")
        if re.match(r"os\.(system|popen|startfile|spawn|posix_spawn|exec)", called):
            found.append((node.lineno, False))
        elif called.startswith("subprocess."):
            if called != "subprocess.list2cmdline":
                found.append((node.lineno, False))
        elif ours and called.rpartition(".")[0] in ("", "procs"):
            env = next((k.value for k in node.keywords if k.arg == "env"), None)
            given = isinstance(env, ast.Call) and ast.unparse(env.func) == "self.process_env"
            found.append((node.lineno, given))
    return found


def belongs(module, name):
    """Whether `module` is the engine `name`'s own: itself, or `<name>_<anything>`."""
    return module == name or module.startswith(name + "_")


class StandAlone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = sources()

    def test_no_engine_uses_another_engines_code(self):
        for name in engines.ENGINES:
            for path, text in self.sources.items():
                folder, _, module = path[: -len(".py")].rpartition("/")
                if folder == "engines" and belongs(module, name):
                    others = {m for m in imported(text) if m != "base" and not belongs(m, name)}
                    self.assertEqual(others, set(), path)
        self.assertEqual(imported(self.sources["engines/base.py"]), set())

    def test_how_an_import_is_read(self):
        for text, found in (
            ("from revali.engines import claude, base", {"claude", "base"}),
            ("from revali.engines.claude import x", {"claude"}),
            ("from . import claude", {"claude"}),
            ("from .claude import x", {"claude"}),
            ("from ..engines import claude", {"claude"}),
            ("from ..engines.claude import x", {"claude"}),
            ("import revali.engines.claude as c", {"claude"}),
            ("import xml.etree.ElementTree\nfrom revali.procs import run\nfrom .. import x", set()),
        ):
            self.assertEqual(imported(text), found, text)

    def test_no_other_module_names_an_optional_engine(self):
        """claude is the default engine; `AUTHOR_TOOLS` names the author's tools. In any case
        and inside a longer name: `AgyEngine` and `agy_hook` reach the engine too."""
        for name in set(engines.ENGINES) - {"claude"}:
            named = [
                path
                for path, text in self.sources.items()
                if re.search(r"(?i)(?<![a-z])%s" % re.escape(name), text)
                and not re.fullmatch(r"engines/(%s(_\w+)?|__init__)\.py" % name, path)
                and path != "project_init.py"
            ]
            self.assertEqual(named, [], name)

    def test_every_process_gets_the_environment_of_base(self):
        """feature/session-env AC-7: with `Shared.test_a_planted_token_...` below, no engine's
        process can get what `Engine.withheld` names."""
        for name in engines.ENGINES:
            started = 0
            for path, text in self.sources.items():
                folder, _, module = path[: -len(".py")].rpartition("/")
                if folder == "engines" and belongs(module, name):
                    found = starts(text)
                    self.assertEqual([line for line, ok in found if not ok], [], path)
                    started += len(found)
            self.assertGreater(started, 0, name)
        self.assertEqual(starts(self.sources["engines/base.py"]), [])

    def test_how_a_start_is_read(self):
        for text, ok in (
            ("run(exe, env=self.process_env())", True),
            ("run_stream(exe, f, env=self.process_env(env))", True),
            ("run(exe)", False),
            ("run(exe, env=env)", False),
            ("procs.run(exe, env={})", False),
            ("subprocess.Popen(exe, env=self.process_env())", False),
            ("os.system(x)", False),
            ("os.execvpe(x, y, z)", False),
        ):
            self.assertEqual(starts(text), [(1, ok)], text)
        self.assertEqual(starts("engine.run(request)\nsubprocess.list2cmdline(x)"), [])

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

    def test_a_planted_token_reaches_no_engines_process(self):
        """feature/session-env AC-7"""
        cfg = load_project_config(ROOT, UserConfig(), local=False)
        with mock.patch.dict(os.environ, GH_TOKEN="planted", PLAIN="kept"):
            for name in engines.ENGINES:
                engine = engines.get_engine(name, cfg.engines[name])
                env = child_env(engine.process_env({"ADDED": "x"}))
                self.assertNotIn("GH_TOKEN", env, name)
                self.assertEqual((env["PLAIN"], env["ADDED"]), ("kept", "x"), name)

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
