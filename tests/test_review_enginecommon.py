"""Review tests for feature/engine-shared: what the engines share, seen from each engine.

AC-1, AC-2: the stop of a session without a result, the line of a failed session, the saved
raw output, the reading of the event stream and its token counts, the reason a short query
failed and the notes on settings without effect are what `revali/engines/base.py` gives, for
an engine of any name.
AC-3: a claude and an agy session say, cost and save what they did before.
AC-4: the project's own check (tests/test_engine_shared.py) fails once an engine imports
another one (by a full or a relative name), a module outside an engine's own names an optional
engine (alone or inside a longer name), or an engine module spells a shared text out again.

No process is started: `run` and `run_stream`, which each engine calls itself, are replaced
in the engine's module.
"""

import contextlib
import importlib
import io
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from revali import EXIT_ERROR, engines
from revali.config import EngineCfg
from revali.engines import agy, base, claude
from revali.engines.base import EngineRequest, SessionCancelled
from revali.preflight import Stop
from revali.procs import ExeNotFound, ProcCancelled, ProcTimeout, Result

TIMED_OUT = "reviewer session timed out after 10 minutes"
CANCELLED = "reviewer session stopped before it answered"


def step(tokens):
    """A finished step of agy's stream that reports `tokens`."""
    update = {"step_type": "model", "state": "DONE", "usage": {"total_tokens": tokens}}
    return json.dumps({"event": "step_update", "step_update": update})


# 40 and "2" count; a line that is no JSON object, a word and a negative number do not
STEPS = [step(40), "not JSON at all", "[1, 2]", step("many"), step(-5), step("2")]
STEP_TOKENS = 42


def printed(lines):
    return "".join(line + "\n" for line in lines)


def stream(lines, returncode=0, stderr="", exc=None):
    """In place of `procs.run_stream`: hands `lines` to the reader, then ends as told."""

    def fake(cmd, on_line, **_kw):
        for line in lines:
            on_line(line)
        if exc is not None:
            exc.stdout, exc.stderr = printed(lines), stderr
            raise exc
        return Result(
            cmd=list(cmd), returncode=returncode, stdout=printed(lines), stderr=stderr, duration=0.0
        )

    return fake


class SessionCase(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = holder.name
        self.raw_path = os.path.join(self.tmp, "logs", "review.raw.json")

    def patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def request(self, **kw):
        fields = dict(
            role="reviewer",
            prompt="Review the change.\n",
            schema_text="{}",
            model="some-model",
            fallback_model="",
            effort="high",
            budget_usd=1.0,
            timeout_s=600,
            cwd=self.tmp,
            raw_path=self.raw_path,
        )
        fields.update(kw)
        return EngineRequest(**fields)

    def raw(self):
        with open(self.raw_path, encoding="utf-8", newline="") as fh:
            return fh.read()

    def stop_of(self, request):
        with self.assertRaises(Stop) as caught:
            self.engine.run(request)
        return caught.exception

    def assertStop(self, stop, kind, message, tokens, cost=0.0):
        self.assertIs(type(stop), kind)
        self.assertEqual(
            (stop.message, stop.exit_code, stop.tokens, stop.cost),
            (message, EXIT_ERROR, tokens, cost),
        )

    def assertSame(self, stop, shared):
        """`stop`, an engine's, is the one base.py makes."""
        self.assertIs(type(stop), type(shared))
        self.assertEqual(
            (stop.message, stop.exit_code, stop.tokens, stop.cost),
            (shared.message, shared.exit_code, shared.tokens, shared.cost),
        )


class ClaudeSessions(SessionCase):
    def setUp(self):
        super().setUp()
        self.patch(mock.patch.dict(os.environ, {"REVALI_CLAUDE_CMD": "claude-not-started"}))
        cfg = EngineCfg(name="claude", tiers=["haiku", "sonnet", "opus"])
        self.engine = engines.get_engine("claude", cfg)

    def test_a_process_without_a_result(self):
        """AC-1, AC-3: no cost, no tokens and no raw output file, as before"""
        could_not = ExeNotFound("cannot execute claude: bad format")
        cases = (
            (ProcTimeout("timed out after 600s: claude"), Stop, TIMED_OUT),
            (ProcCancelled("cancelled: claude"), SessionCancelled, CANCELLED),
            (could_not, Stop, "reviewer session could not start claude: %s" % could_not),
        )
        for exc, kind, message in cases:
            with self.subTest(message):
                request = self.request()
                with mock.patch.object(claude, "run", side_effect=exc):
                    stop = self.stop_of(request)
                self.assertStop(stop, kind, message, 0)
                self.assertSame(stop, base.session_ended(request, "claude", exc))
                self.assertIs(stop.__cause__, exc)
                self.assertFalse(os.path.exists(self.raw_path))

    def test_the_minutes_of_a_timeout_are_whole(self):
        request = self.request(timeout_s=119)
        exc = ProcTimeout("timed out after 119s: claude")
        with mock.patch.object(claude, "run", side_effect=exc):
            stop = self.stop_of(request)
        self.assertEqual(stop.message, "reviewer session timed out after 1 minutes")
        self.assertEqual(stop.message, base.timed_out(request))

    def failed(self, stderr):
        out = json.dumps({"is_error": True, "errors": ["boom"], "total_cost_usd": 0.25}) + "\n"
        res = Result(cmd=["claude"], returncode=1, stdout=out, stderr=stderr, duration=0.0)
        with mock.patch.object(claude, "run", return_value=res):
            return out, self.stop_of(self.request())

    def test_a_failed_session(self):
        """AC-1, AC-3: the line, the cost the result gave, and both streams in the file"""
        out, stop = self.failed("warning: slow\n")
        message = "reviewer session failed (exit 1): boom; raw output saved to %s" % self.raw_path
        self.assertStop(stop, Stop, message, 0, cost=0.25)
        self.assertEqual(stop.message, base.session_failed("reviewer", 1, "boom", self.raw_path))
        self.assertEqual(self.raw(), out + "\n--- stderr ---\nwarning: slow\n")
        self.assertEqual(self.raw(), base.raw_text(out, "warning: slow\n"))

    def test_raw_output_without_standard_error(self):
        out, _stop = self.failed(" \n")
        self.assertEqual(self.raw(), out)
        self.assertEqual(self.raw(), base.raw_text(out, " \n"))


class AgySessions(SessionCase):
    def setUp(self):
        super().setUp()
        self.user = os.path.join(self.tmp, "user")
        token = os.path.join(self.user, *agy.TOKEN_PATH)
        os.makedirs(os.path.dirname(token))
        with open(token, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("a-token-of-this-test-0123456789")
        homes = os.path.join(self.tmp, "homes")
        os.makedirs(homes)
        # `agy models` is asked once for each executable: every test names its own
        self.command = "agy-not-started-%s" % self.id().rsplit(".", 1)[-1]
        self.patch(mock.patch.dict(os.environ, {"REVALI_AGY_CMD": self.command}))
        self.patch(mock.patch.object(agy, "user_home", lambda: self.user))
        self.patch(mock.patch.object(agy, "windows_login", lambda: False))
        self.patch(mock.patch.object(tempfile, "tempdir", homes))
        self.engine = engines.get_engine("agy", EngineCfg(name="agy", tiers=["small", "large"]))

    def test_a_process_stopped_before_its_result(self):
        """AC-1, AC-2, AC-3: the tokens its steps reported, and what it printed, are kept"""
        cases = (
            (ProcTimeout("timed out after 660s: agy"), Stop, TIMED_OUT),
            (ProcCancelled("cancelled: agy"), SessionCancelled, CANCELLED),
        )
        for exc, kind, message in cases:
            with self.subTest(message):
                request = self.request()
                fake = stream(STEPS, stderr="late words\n", exc=exc)
                with mock.patch.object(agy, "run_stream", fake):
                    stop = self.stop_of(request)
                self.assertStop(stop, kind, message, STEP_TOKENS)
                self.assertSame(stop, base.session_ended(request, "agy", exc, STEP_TOKENS))
                self.assertIs(stop.__cause__, exc)
                self.assertEqual(self.raw(), printed(STEPS) + "\n--- stderr ---\nlate words\n")
                self.assertEqual(self.raw(), base.raw_text(printed(STEPS), "late words\n"))

    def test_a_process_that_does_not_start(self):
        request = self.request()
        exc = ExeNotFound("cannot execute agy: bad format")
        with mock.patch.object(agy, "run_stream", stream([], exc=exc)):
            stop = self.stop_of(request)
        self.assertStop(stop, Stop, "reviewer session could not start agy: %s" % exc, 0)
        self.assertSame(stop, base.session_ended(request, "agy", exc))
        self.assertFalse(os.path.exists(self.raw_path))

    def test_a_failed_session(self):
        """AC-1, AC-2, AC-3: agy's words on one line, and the result's own token count"""
        result = {"status": "ERROR", "error": "it   broke\nbadly", "usage": {"total_tokens": "55"}}
        lines = [step(40), json.dumps({"event": "result", "result": result})]
        fake = stream(lines, returncode=2, stderr="a note\n")
        with mock.patch.object(agy, "run_stream", fake):
            stop = self.stop_of(self.request())
        message = "reviewer session failed (exit 2): it broke badly; raw output saved to %s"
        self.assertStop(stop, Stop, message % self.raw_path, 55)
        self.assertEqual(
            stop.message, base.session_failed("reviewer", 2, "it broke badly", self.raw_path)
        )
        self.assertEqual(self.raw(), base.raw_text(printed(lines), "a note\n"))
        self.assertEqual(self.raw(), printed(lines) + "\n--- stderr ---\na note\n")

    def test_settings_without_effect(self):
        """AC-2, AC-3: a model that carries its effort is refused without asking agy"""
        _problems, notes = self.engine.session_problems(
            "reviewer", "large-high", "high", "small", "5m"
        )
        self.assertEqual(
            notes,
            [
                '[review] cache_ttl = "5m" has no effect on agy sessions',
                "agy has no fallback model: the reviewer runs once on large-high, not on small",
            ],
        )
        self.assertEqual(
            notes, self.engine.no_effect_notes("reviewer", "large-high", "small", "5m")
        )
        _problems, notes = self.engine.session_problems(
            "reviewer", "large-high", "high", "", "default"
        )
        self.assertEqual(notes, [])
        self.assertEqual(self.engine.no_effect_notes("reviewer", "large-high", "", "default"), [])

    def test_a_models_query_that_fails(self):
        """AC-2, AC-3: the first line of what it wrote, standard error first, cut to 200"""
        cases = (
            ("Fetching\n", "\nnot signed in\nsecond line\n", "exit 3: not signed in"),
            ("an answer\nmore\n", " \n", "exit 3: an answer"),
            ("", "", "exit 3: no output"),
            ("", "x" * 250 + "\n", "exit 3: " + "x" * 200),
        )
        for idx, (stdout, stderr, why) in enumerate(cases):
            with self.subTest(why):
                res = Result(
                    cmd=["agy", "models"], returncode=3, stdout=stdout, stderr=stderr, duration=0.0
                )
                command = {"REVALI_AGY_CMD": "%s-%d" % (self.command, idx)}
                with (
                    mock.patch.dict(os.environ, command),
                    mock.patch.object(agy, "run", return_value=res),
                ):
                    problems, _notes = self.engine.session_problems(
                        "reviewer", "large", "high", "", "default"
                    )
                self.assertEqual(
                    problems, ["cannot list agy's models (%s); is agy logged in?" % why]
                )
                self.assertEqual(base.query_failure(res), why)


class AnyEngine(unittest.TestCase):
    """AC-1, AC-2: nothing base.py holds knows which engine asks"""

    def test_the_name_is_the_callers(self):
        class Tool(base.Engine):
            name = "tool"

        tool = Tool(EngineCfg(name="tool", tiers=["a"]))
        self.assertEqual(
            tool.no_effect_notes("diagnoser", "a", "b", "default"),
            ["tool has no fallback model: the diagnoser runs once on a, not on b"],
        )
        self.assertEqual(
            tool.no_effect_notes("diagnoser", "a", "", "5m"),
            ['[review] cache_ttl = "5m" has no effect on tool sessions'],
        )
        request = SimpleNamespace(role="diagnoser", timeout_s=300)
        stop = base.session_ended(request, "tool", ExeNotFound("not executable"), 3)
        self.assertEqual(stop.message, "diagnoser session could not start tool: not executable")
        self.assertEqual((stop.exit_code, stop.tokens), (EXIT_ERROR, 3))
        stop = base.session_ended(request, "tool", ProcTimeout("late"), 3)
        self.assertEqual(stop.message, "diagnoser session timed out after 5 minutes")
        stop = base.session_ended(request, "tool", ProcCancelled("stopped"), 3)
        self.assertIs(type(stop), SessionCancelled)
        self.assertEqual((stop.exit_code, stop.tokens), (EXIT_ERROR, 3))

    def test_an_event_line_and_a_token_count(self):
        self.assertEqual(base.event('{"event": "init", "n": 1}'), {"event": "init", "n": 1})
        for line in ("", "{", "words", "[]", "3", '"text"', "null", "true"):
            self.assertEqual(base.event(line), {}, line)
        counted = [base.count(value) for value in (12, "12", 0, -4, None, "x", [], {})]
        self.assertEqual(counted, [12, 12, 0, 0, 0, 0, 0, 0])

    def test_a_line_for_a_caller_with_or_without_a_log(self):
        log = mock.Mock()
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown):
            base.say(log, "reviewer", "on the key")
        log.stage.assert_called_once_with("reviewer", "on the key")
        self.assertEqual(shown.getvalue(), "")
        with contextlib.redirect_stdout(shown):
            base.say(None, "reviewer", "on the key")
        self.assertEqual(shown.getvalue(), "reviewer: on the key\n")


# a shared text as an engine module would spell it out, without an engine's name in it
COPIES = (
    '"%s session timed out after %d minutes" % (role, request.timeout_s // 60)',
    '"%s session could not start it: %s" % (role, exc)',
    '"%s session failed (exit %d): %s; raw output saved to %s" % (role, code, detail, path)',
    'res.stdout + ("\\n--- stderr ---\\n" + res.stderr if res.stderr.strip() else "")',
    "'[review] cache_ttl = \"5m\" has no effect on these sessions'",
    '"it has no fallback model: the %s runs once on %s, not on %s" % (role, model, fallback)',
    '"exit %d: %s" % (res.returncode, text[0][:200] if text else "no output")',
)
IMPORTS = (
    "from revali.engines.%s import something",
    "from revali.engines import %s",
    "import revali.engines.%s",
    "from .%s import something",
    "from . import %s",
)


def reaches(name):
    """Lines that reach the engine `name` by a longer name than its own."""
    return (
        "KIND = %sEngine" % name.capitalize(),
        "from revali.engines import %s_hook" % name,
        '%s_HOME = ""' % name.upper(),
    )


class Guard(unittest.TestCase):
    """AC-4: the project's check, run on the package's text with one thing added to it."""

    @classmethod
    def setUpClass(cls):
        cls.guard = importlib.import_module("tests.test_engine_shared")
        cls.real = cls.guard.sources()
        cls.names = sorted(engines.ENGINES)
        cls.optional = [name for name in cls.names if name != "claude"]

    def failed(self, added):
        """The check's tests that fail once `added` ({path: a line}) ends those modules."""
        tree = dict(self.real)
        for path, line in added.items():
            self.assertIn(path, tree)
            tree[path] += "\n" + line + "\n"
        result = unittest.TestResult()
        with mock.patch.object(self.guard, "sources", return_value=tree):
            unittest.defaultTestLoader.loadTestsFromModule(self.guard).run(result)
        self.assertEqual(result.errors, [])
        self.assertGreater(result.testsRun, 0)
        return [test.id() for test, _trace in result.failures]

    def test_the_package_as_it_is(self):
        self.assertEqual(self.failed({}), [])

    def test_an_engine_that_imports_another(self):
        self.assertGreater(len(self.names), 1)
        pairs = [(user, other) for user in self.names for other in self.names if other != user]
        for user, other in pairs:
            for form in IMPORTS:
                with self.subTest(user=user, line=form % other):
                    added = {"engines/%s.py" % user: form % other}
                    self.assertNotEqual(self.failed(added), [])
        for name in self.names:
            with self.subTest(base=name):
                added = {"engines/base.py": "from revali.engines import %s" % name}
                self.assertNotEqual(self.failed(added), [])

    def test_a_module_that_names_an_optional_engine(self):
        self.assertNotEqual(self.optional, [])
        for name in self.optional:
            line = 'ENGINE = "%s"' % name
            for path in ("pipeline.py", "review.py", "engines/base.py", "engines/claude.py"):
                with self.subTest(name=name, path=path):
                    self.assertNotEqual(self.failed({path: line}), [])
            for longer in reaches(name):
                with self.subTest(name=name, line=longer):
                    self.assertNotEqual(self.failed({"pipeline.py": longer}), [])
            # its own module, the registry and the author tools' table may
            for path in ("engines/%s.py" % name, "engines/__init__.py", "project_init.py"):
                with self.subTest(name=name, path=path):
                    self.assertEqual(self.failed({path: line}), [])

    def test_a_shared_text_written_again(self):
        for name in self.names:
            for copy in COPIES:
                with self.subTest(engine=name, copy=copy):
                    added = {"engines/%s.py" % name: "_COPY = " + copy}
                    self.assertNotEqual(self.failed(added), [])


if __name__ == "__main__":
    unittest.main()
