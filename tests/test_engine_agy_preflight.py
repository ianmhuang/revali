"""feature/agy-preflight (M3.28.3f): what preflight checks for a role on agy, the hook's mark
that it ran, and an agy that resolves but will not start.

The stub (tests/fixtures/fake_bin/agy_stub.py) answers `agy models` and `agy --version`
(logged with exe "agy-query") and shows each tool call in its stream; with "no_hook" it runs
them without asking the hook, as an agy that looks for hooks.json elsewhere would. The
claude engine's half of AC-7 is in tests/test_engine_failures.py."""

import contextlib
import io
import json
import os
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK
from revali.engines import agy, agy_hook
from revali.preflight import Stop
from revali.procs import ExeNotFound
from tests.helpers import run_cli
from tests.test_engine_agy import StubCase

ENTRIES = (["preflight"], ["run", "--dry-run"], ["run", "--foreground"])
ON_AGY = '[review]\nengine = "agy"\nbudget_tokens = 1000\n'
BOTH_ON_AGY = ON_AGY + '[validate]\nengine = "agy"\nbudget_tokens = 1000\n'


class Preflight(StubCase):
    def models_asked(self):
        return [c for c in self.fake_calls("agy-query") if c["argv"] == ["models"]]

    def stops_every_entry(self, *expected):
        for argv in ENTRIES:
            with self.subTest(argv=argv):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_ERROR, out)
                for text in expected:
                    self.assertIn(text, out)
        self.assertEqual(self.sessions(), [])
        self.assertEqual(self.fake_calls("claude"), [])

    def test_agy_not_installed(self):
        """AC-1"""
        self.user_config(ON_AGY)
        missing = ExeNotFound("executable not found on PATH: agy")
        with mock.patch.object(agy, "resolve", side_effect=missing):
            self.stops_every_entry(
                "the agy engine needs the Antigravity CLI: executable not found on PATH: agy"
            )

    def test_agy_not_logged_in(self):
        """AC-1: named once, though both roles are on agy. The message off Windows;
        feature/agy-windows-login pins Windows's, which names the Credential Manager too, in
        tests/test_engine_agy_login.py"""
        self.user_config(BOTH_ON_AGY)
        token = os.path.join(self.user, *agy.TOKEN_PATH)
        os.remove(token)
        patcher = mock.patch.object(agy, "ON_WINDOWS", False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.stops_every_entry("agy is not logged in (%s not found); run `agy` once" % token)
        code, out = run_cli(["preflight"])
        self.assertEqual(out.count("agy is not logged in"), 1, out)

    def test_the_version_is_noted(self):
        """AC-2"""
        self.user_config(ON_AGY)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("agy 1.5.25", self.logged(out))
        real = agy.run

        def no_version(cmd, **kw):
            if cmd[-1:] == ["--version"]:
                raise OSError("version broke")
            return real(cmd, **kw)

        with mock.patch.object(agy, "run", no_version):
            code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("agy version unknown: version broke", self.logged(out))

    def test_an_effort_agy_does_not_offer(self):
        """AC-3: auto gives the Reviewer gemini-4-neon, which has no max"""
        self.user_config(ON_AGY + 'effort = "max"\n')
        self.stops_every_entry(
            "the reviewer would run on gemini-4-neon at effort max, which agy does not "
            "offer (it takes high, low, medium, xhigh); set effort or model for that role"
        )

    def test_a_model_agy_does_not_list(self):
        """AC-3"""
        self.user_config(ON_AGY + 'model = "gemini-4-argon"\n')
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("(`agy models` does not list gemini-4-argon)", out)

    def test_the_reviewer_model_of_the_run_is_the_one_checked(self):
        """AC-3: `run --reviewer-model`"""
        self.user_config(ON_AGY)
        self.scenario({"agy_models": ["gemini-4-carbon-medium", "gemini-4-neon-medium"]})
        code, out = run_cli(["run", "--dry-run", "--reviewer-model", "gemini-4-neon"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("gemini-4-neon at effort high, which agy does not offer", out)
        self.assertIn("(it takes medium)", out)

    def test_agy_models_fails(self):
        """AC-3, r1 F1: asked and said once, though both roles are on agy"""
        self.user_config(BOTH_ON_AGY)
        self.scenario({"models_exit": 1})
        failed = "cannot list agy's models (exit 1: error: not signed in); is agy logged in?"
        self.stops_every_entry(failed)
        asked = len(self.models_asked())
        code, out = run_cli(["preflight"])
        self.assertEqual(out.count(failed), 1, out)
        self.assertEqual(len(self.models_asked()), asked + 1)

    def test_agy_models_hangs(self):
        """AC-3, r1 follow-up: its timeout, waited once for both roles"""
        self.user_config(BOTH_ON_AGY)
        self.scenario({"models_sleep": 30})
        with mock.patch.object(agy, "QUERY_TIMEOUT_S", 1):
            code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertEqual(out.count("cannot list agy's models (timed out after 1s"), 1, out)

    def test_a_model_agy_lists_without_levels(self):
        """AC-3, r1 F3: listed bare, so the way on is no effort, not another name"""
        self.user_config(ON_AGY + 'model = "gemini-pro-orchestrator"\n')
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn(
            "the reviewer would run on gemini-pro-orchestrator at effort high, but agy lists "
            'gemini-pro-orchestrator without effort levels; set that role\'s effort = "" to '
            "run it without --effort",
            out,
        )
        self.assertNotIn("does not list", out)
        self.user_config(ON_AGY + 'model = "gemini-pro-orchestrator"\neffort = ""\n')
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)

    def test_asked_once_for_both_roles_and_again_next_time(self):
        """AC-3, AC-5"""
        self.user_config(BOTH_ON_AGY)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(self.models_asked()), 1)
        log = self.logged(out)
        # r1 F2: said once, though both roles are on agy
        self.assertEqual(out.count('[review] cache_ttl = "5m" has no effect on agy sessions'), 1)
        self.assertIn('[review] cache_ttl = "5m" has no effect on agy sessions', log)
        self.assertIn(
            "agy has no fallback model: the diagnoser runs once on gemini-4-carbon, not on "
            "gemini-helium",
            log,
        )
        # the next preflight asks again: a model agy dropped since is not taken from a cache
        self.scenario({"agy_models": ["gemini-4-carbon-medium"]})
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertEqual(len(self.models_asked()), 2)
        self.assertIn("the reviewer would run on gemini-4-neon at effort high", out)

    def test_no_notes_without_their_settings(self):
        """AC-5: a Reviewer has no fallback; the 1-hour cache has nothing to note"""
        self.user_config(ON_AGY + 'cache_ttl = "default"\n')
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        log = self.logged(out)
        self.assertNotIn("cache_ttl", log)
        self.assertNotIn("no fallback model", log)

    def test_a_level_for_the_retired_tier(self):
        """feature/agy-helium r1 F1: a file written while Hydrogen was a tier loads, and the
        level it gives Hydrogen is the one a role set to Hydrogen runs at"""
        levels = (
            '[engines.agy]\ntier_effort = { "gemini-4-hydrogen" = "xhigh", '
            '"gemini-4-carbon" = "medium" }\n'
        )
        self.user_config(levels)  # both roles on claude: every engine table is checked
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.user_config(levels + ON_AGY + 'model = "gemini-4-hydrogen"\n')
        self.scenario({"agy_models": ["gemini-4-hydrogen-xhigh"]})
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)

    def test_a_level_for_a_name_that_never_was_a_tier(self):
        """r1 F1: a misspelled tier is still an error"""
        self.user_config('[engines.agy]\ntier_effort = { "gemini-4-hydrogne" = "low" }\n')
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("engines.agy.tier_effort names gemini-4-hydrogne", out)

    def test_a_model_id_with_its_effort(self):
        """AC-4"""
        self.user_config(ON_AGY + 'model = "gemini-4-neon-xhigh"\n')
        self.stops_every_entry(
            "the reviewer's model gemini-4-neon-xhigh carries its effort in the id; write "
            'gemini-4-neon and set that role\'s effort = "xhigh"'
        )


class HookMark(StubCase):
    CALL = {"tool": "read_file", "args": {"AbsolutePath": "README.md"}}

    def test_tool_calls_the_hook_never_saw_stop_the_session(self):
        """AC-6"""
        self.agy(
            {
                "structured_output": {"ok": 1},
                "step_tokens": [70],
                "calls": [self.CALL] * 2,
                "no_hook": True,
            }
        )
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request())
        self.assertEqual(cm.exception.exit_code, EXIT_ERROR)
        self.assertIn(
            "reviewer session ran 2 tool call(s) without revali's hook, so its limits on "
            "reading, writing and commands did not apply; the answer is not used",
            cm.exception.message,
        )
        self.assertIn(os.path.join(self.tmp, "review.raw.json"), cm.exception.message)
        self.assertEqual(cm.exception.tokens, 70)
        self.assertEqual(self.homes_left(), [])

    def test_the_hook_leaves_its_mark(self):
        """AC-6: the same calls through the hook pass, and so does a session without tools"""
        self.agy({"structured_output": {"ok": 1}, "step_tokens": [70], "calls": [self.CALL]})
        result = self.engine().run(self.request())
        self.assertEqual(result.data, {"ok": 1})
        self.assertEqual(self.sessions()[0]["policy"]["seen"].rsplit(os.sep, 1)[-1], agy.SEEN_FILE)
        self.agy({"structured_output": {"ok": 2}, "step_tokens": [10]})
        self.assertEqual(self.engine().run(self.request()).data, {"ok": 2})

    def test_each_turn_needs_its_own_mark(self):
        """AC-6, r1 follow-up: the first turn's mark does not stand for the resumed one"""
        refused = {"denied_actions": [{"action": "command"}], "step_tokens": [30]}
        refused["calls"] = [self.CALL]
        answer = {"structured_output": {"ok": 1}, "step_tokens": [10], "calls": [self.CALL]}
        self.agy(refused, answer)
        self.assertEqual(self.engine().run(self.request()).data, {"ok": 1})
        self.agy(refused, dict(answer, no_hook=True))
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request())
        self.assertIn("ran 1 tool call(s) without revali's hook", cm.exception.message)
        self.assertEqual(cm.exception.tokens, 40)

    def test_a_call_is_counted_once_with_or_without_its_index(self):
        """AC-6, r1 follow-up: ACTIVE and DONE of one call are one call"""

        def step(state, index=None):
            update = {"step_type": "tool", "state": state, "tool_name": "read_file"}
            if index is not None:
                update["step_index"] = index
            return json.dumps({"event": "step_update", "step_update": update})

        turn = agy._Turn(0, 0)
        for text in (step("ACTIVE", 0), step("DONE", 0), step("ACTIVE", 1), step("ERROR", 1)):
            turn.line(text)
        self.assertEqual(turn.calls(), 2)
        for text in (step("ACTIVE"), step("DONE"), step("ACTIVE"), step("DONE")):
            turn.line(text)
        self.assertEqual(turn.calls(), 4)
        only_ends = agy._Turn(0, 0)
        only_ends.line(step("DONE"))
        self.assertEqual(only_ends.calls(), 1)

    def test_the_hook_marks_once_and_survives_a_bad_path(self):
        """AC-6, the hook itself"""
        seen = os.path.join(self.tmp, "seen")
        agy_hook._mark(seen)
        self.assertTrue(os.path.isfile(seen))
        with open(seen, "w", encoding="utf-8") as fh:
            fh.write("kept")
        agy_hook._mark(seen)
        with open(seen, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "kept")
        for path in (None, "", 7):
            agy_hook._mark(path)  # no mark asked for: nothing done, nothing raised
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            agy_hook._mark(os.path.join(self.tmp, "no such dir", "seen"))
        self.assertIn("revali hook: the mark was not left:", err.getvalue())


class WillNotStart(StubCase):
    def test_agy_resolves_but_will_not_start(self):
        """AC-7: a Stop instead of a traceback, and the session home still removed"""
        failed = ExeNotFound("cannot execute agy: [Errno 8] Exec format error")
        with mock.patch.object(agy, "run_stream", side_effect=failed):
            with self.assertRaises(Stop) as cm:
                self.engine().run(self.request())
        self.assertEqual(cm.exception.exit_code, EXIT_ERROR)
        self.assertEqual(
            cm.exception.message,
            "reviewer session could not start agy: cannot execute agy: [Errno 8] Exec format "
            "error",
        )
        self.assertEqual(self.homes_left(), [])


if __name__ == "__main__":
    unittest.main()
