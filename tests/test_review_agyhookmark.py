"""Review tests for feature/agy-preflight: a session whose tool calls revali's hook never
saw, and an engine executable that resolves but cannot be started.

AC-6: the stub (tests/fixtures/fake_bin/agy_stub.py) prints the stream these tests give it
as `raw_stdout`, so the tool steps a turn shows are the tests' own; a call listed under
`calls` is put to the hook that hooks.json names, as agy does. A turn that shows a tool step
(`step_type` `tool` or `subagent`) in a session whose hook never ran stops with exit 1 and
its answer is not used; with the hook's mark, or with no tool step, the answer is returned.

AC-7: `REVALI_AGY_CMD` / `REVALI_CLAUDE_CMD` name a file that is not there, so the
executable resolves and the start fails: a stop with exit 1 that names the role and the
error, no traceback, and for agy the session home removed.
"""

import json
import os
import unittest

from revali import EXIT_ERROR
from revali.preflight import Stop
from tests.helpers import RepoCase, _quote, run_cli
from tests.test_review_agysession import AgyCase

ANSWER = {"ok": 1}
READ = {"tool": "read_file", "args": {"Path": "README.md"}}


def stream(*step_types):
    """A turn as agy streams it: each of `step_types` as a step that goes ACTIVE, then DONE,
    one agent step with its usage, and a successful result holding ANSWER."""
    events = []
    for n, kind in enumerate(step_types):
        for state in ("ACTIVE", "DONE"):
            step = {"conversation_id": "c1", "step_index": n, "step_type": kind, "state": state}
            events.append({"event": "step_update", "step_update": step})
    events.append(
        {
            "event": "step_update",
            "step_update": {
                "conversation_id": "c1",
                "step_index": len(step_types),
                "step_type": "agent_response",
                "state": "DONE",
                "usage": {"total_tokens": 70},
            },
        }
    )
    events.append(
        {
            "event": "result",
            "result": {
                "conversation_id": "c1",
                "status": "SUCCESS",
                "response": json.dumps(ANSWER),
                "duration_seconds": 1.5,
                "num_turns": 1,
                "usage": {"total_tokens": 70},
                "structured_output": ANSWER,
            },
        }
    )
    return "".join(json.dumps(event) + "\n" for event in events)


class HookMark(AgyCase):
    """AC-6"""

    def test_tool_steps_in_a_session_the_hook_never_saw_stop_it(self):
        for kinds in (("tool",), ("subagent",), ("agent_response", "tool", "tool")):
            with self.subTest(kinds=kinds):
                stop = self.stopped({"raw_stdout": stream(*kinds)})
                self.assertEqual(stop.exit_code, EXIT_ERROR)
                self.assertIn("reviewer", stop.message)
                self.assertIn("hook", stop.message)
                self.assertIn("not used", stop.message)
                self.assertEqual(os.listdir(self.temp), [], "the session home is removed")

    def test_the_hooks_mark_or_no_tool_step_lets_the_answer_through(self):
        # the hook is asked once, then the stream shows two tool steps: the mark stands
        result = self.run_session({"calls": [READ], "raw_stdout": stream("tool", "subagent")})
        self.assertEqual(result.data, ANSWER)
        self.assertEqual(len(self.sessions()[-1]["decisions"]), 1)
        # no tool step: no mark is needed
        result = self.run_session({"raw_stdout": stream()})
        self.assertEqual(result.data, ANSWER)
        result = self.run_session({"raw_stdout": stream("agent_response")})
        self.assertEqual(result.data, ANSWER)
        # and the same stream without the hook is the one that stops
        stop = self.stopped({"raw_stdout": stream("tool", "subagent")})
        self.assertEqual(stop.exit_code, EXIT_ERROR)
        self.assertIn("hook", stop.message)


class WillNotStart(AgyCase):
    """AC-7"""

    def test_an_agy_that_resolves_but_cannot_be_started(self):
        os.environ["REVALI_AGY_CMD"] = _quote(os.path.join(self.tmp, "no-such-cli"))
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request())
        self.assertEqual(cm.exception.exit_code, EXIT_ERROR)
        self.assertIn("reviewer", cm.exception.message)
        self.assertIn("no-such-cli", cm.exception.message)
        self.assertEqual(os.listdir(self.temp), [], "the session home is removed")


class ClaudeWillNotStart(RepoCase):
    """AC-7"""

    def test_a_claude_that_resolves_but_cannot_be_started(self):
        os.environ["REVALI_POLL_SECONDS"] = "0.01"
        os.environ["REVALI_CLAUDE_CMD"] = _quote(os.path.join(self.tmp, "no-such-cli"))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertNotIn("Traceback", out)
        self.assertNotIn("ExeNotFound", out)  # a message, not the exception that escaped
        named = [line for line in out.splitlines() if "reviewer" in line and "no-such-cli" in line]
        self.assertTrue(named, out)


if __name__ == "__main__":
    unittest.main()
