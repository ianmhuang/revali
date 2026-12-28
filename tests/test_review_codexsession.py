"""Review tests for feature/codex-engine: one session on the codex engine.

AC-3 (the answer, its tokens and duration, and the ways a session ends without one), AC-4 (the
home a session gets), AC-6 (what it may read and write), AC-8 (no API key reaches it), AC-9 (a
usage limit and a moved session), AC-10 (over the token budget; a timeout and a cancel end the
process) and AC-17 (the tools outside the sandbox are off, and a session that calls one is
stopped).

The engine is taken from the registry and run in this process; `codex` is the stub of the
change (tests/fixtures/fake_bin/codex_stub.py), started as a process, since what it is given
(arguments, environment) and how it is ended are what is tested. For a timeout and a cancel a
stand-in of the test's own writes its pid and then waits, so the test can see that it is gone.
"""

import os
import sys
import threading
import time
import tomllib

from revali import EXIT_ERROR, engines, procs
from revali.config import UserConfig, load_project_config
from revali.engines.base import EngineRequest, ModelUnavailable, SessionCancelled, UsageLimit
from revali.preflight import Stop
from tests.helpers import FAKE_BIN, ROOT, RepoCase, _quote, captured, git

STUB = os.path.join(FAKE_BIN, "codex_stub.py")
KEYS = ("OPENAI_API_KEY", "CODEX_API_KEY")
MESSAGE = "item.completed"

# stands in for `codex exec`: takes the prompt, says where it runs, and waits to be ended
WAITS = """import os
import sys
import time

sys.stdin.read()
with open(sys.argv[1] + ".part", "w", encoding="utf-8") as fh:
    fh.write(str(os.getpid()))
os.replace(sys.argv[1] + ".part", sys.argv[1])
print('{"type": "thread.started", "thread_id": "t"}', flush=True)
time.sleep(120)
"""


def settings(argv):
    """Every `-c key=value` of a codex command line, the values read as TOML."""
    pairs = [argv[i + 1].split("=", 1) for i, word in enumerate(argv) if word == "-c"]
    return {key: tomllib.loads("v = " + value)["v"] for key, value in pairs}


def writable(profile, at=""):
    """The paths a permission profile lets a session write."""
    found = []
    for key, value in profile.items():
        if isinstance(value, dict):
            found += writable(value, key)
        elif value == "write":
            found.append(key if not at else "%s %s" % (at, key))
    return sorted(found)


def said(text):
    """An agent message as `codex exec --json` prints it."""
    return {"type": MESSAGE, "item": {"type": "agent_message", "text": text}}


class CodexCase(RepoCase):
    """The fixture repository with `codex` played by the stub, and the engine as the registry
    gives it for revali's own defaults."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.table = load_project_config(ROOT, UserConfig(), local=False).engines["codex"]

    def setUp(self):
        super().setUp()
        self.stand_in(STUB)
        os.environ["REVALI_POLL_SECONDS"] = "0.01"
        for name in KEYS + ("CODEX_HOME",):
            os.environ.pop(name, None)
        self.codex_home = os.path.join(self.home, "codex")
        os.makedirs(self.codex_home)
        self.engine = engines.get_engine("codex", self.table)
        self.raw = os.path.join(self.tmp, "session.raw.json")

    def stand_in(self, script, *words):
        line = [_quote(sys.executable), _quote(script)] + [_quote(word) for word in words]
        os.environ["REVALI_CODEX_CMD"] = " ".join(line)

    def play(self, *entries, **scenario):
        """The sessions the stub plays, from the first, and what its other answers are."""
        self.scenario(dict(scenario, codex=list(entries)))
        counter = self.scenario_path + ".codex_idx"
        if os.path.isfile(counter):
            os.remove(counter)

    def request(self, **kw):
        values = dict(
            role="reviewer",
            prompt="Review this change.",
            schema_text='{"type": "object"}',
            model="gpt-6.3-astra",
            fallback_model="",
            effort="high",
            budget_usd=0.0,
            timeout_s=600,
            cwd=self.repo,
            raw_path=self.raw,
            may_write=["tests"],
            user_context=False,
            budget_tokens=1000000,
        )
        values.update(kw)
        return EngineRequest(**values)

    def session(self, entry, **kw):
        self.play(entry)
        return self.engine.run(self.request(**kw))

    def stops(self, entry, kind=Stop, **kw):
        with self.assertRaises(kind) as cm:
            self.session(entry, **kw)
        self.assertEqual(cm.exception.exit_code, EXIT_ERROR)
        return cm.exception

    def given(self):
        """(the last session's record, its settings, its permission profile)"""
        call = self.fake_calls("codex")[-1]
        found = settings(call["argv"])
        profile = found["permissions.%s.filesystem" % found["default_permissions"]]
        return call, found, profile


class Answer(CodexCase):
    """AC-3"""

    def test_the_final_message_with_tokens_and_duration(self):
        usage = {"input_tokens": 700, "output_tokens": 30}
        result = self.session({"answer": {"verdict": "APPROVE", "n": 1}, "usage": usage})
        # the stub says "Looking." first: the answer is the last message, parsed
        self.assertEqual(result.data, {"verdict": "APPROVE", "n": 1})
        self.assertEqual(result.tokens, 730)
        self.assertEqual(result.cost, 0.0)
        self.assertIsInstance(result.duration_ms, int)
        self.assertGreater(result.duration_ms, 0)
        call = self.fake_calls("codex")[-1]
        self.assertEqual(call["prompt"], "Review this change.")
        self.assertEqual(call["schema"], '{"type": "object"}')
        self.assertTrue(os.path.isfile(self.raw))

    def test_a_session_without_a_complete_answer(self):
        answer = '{"verdict": "APPROVE"}'
        for name, entry, quoted in (
            # the message is there, the turn never completed
            ("no end of turn", {"events": [said(answer)]}, ""),
            ("non-zero exit", {"answer": {"verdict": "APPROVE"}, "exit": 5}, ""),
            (
                "an error on standard error",
                {"exit": 2, "stderr": "error: unexpected argument found"},
                "error: unexpected argument found",
            ),
            (
                "a failed turn",
                {"events": [said(answer)], "failed": "stream disconnected before completion"},
                "stream disconnected before completion",
            ),
            ("not an object", {"answer": "I could not finish."}, ""),
        ):
            with self.subTest(name):
                if os.path.isfile(self.raw):
                    os.remove(self.raw)
                stop = self.stops(entry)
                self.assertNotIn("\n", stop.message)
                self.assertIn(quoted, stop.message)
                self.assertIn(self.raw, stop.message)
                self.assertTrue(os.path.isfile(self.raw))


class Limits(CodexCase):
    """AC-4, AC-6, AC-8, AC-17"""

    def test_what_a_reviewer_session_is_given(self):
        os.environ.update(OPENAI_API_KEY="sk-one", CODEX_API_KEY="sk-two")
        os.environ["CODEX_HOME"] = os.path.join(self.tmp, "the users own")
        self.session({"answer": {}})
        call, found, profile = self.given()
        self.assertEqual(call["env"]["CODEX_HOME"], self.codex_home)
        for name in KEYS:
            self.assertIsNone(call["env"][name], name)
        for flag in ("--ignore-user-config", "--ignore-rules"):
            self.assertIn(flag, call["argv"])
        self.assertEqual(profile[":workspace_roots"], {".": "read", "tests": "write"})
        self.assertEqual(writable(profile), [":workspace_roots tests"])
        self.assertEqual(found["web_search"], "disabled")
        for name in ("apps", "plugins", "hooks", "image_generation", "browser_use"):
            self.assertIs(found.get("features." + name), False, name)
        self.assertIs(found.get("features.computer_use"), False)
        agents = [found.get("features.multi_agent"), found.get("agents.enabled")]
        self.assertIn(False, agents)
        self.assertNotIn(True, agents)

    def test_the_diagnosis_writes_nowhere(self):
        self.session({"answer": {}}, role="diagnoser", read_only=True, may_write=[])
        profile = self.given()[2]
        self.assertEqual(profile[":workspace_roots"], {".": "read"})
        self.assertEqual(writable(profile), [])

    def test_a_worktree_reads_the_primary_git_directory(self):
        tree = os.path.join(self.tmp, "second tree")
        git(["worktree", "add", "-q", "--detach", tree], self.repo)
        self.session({"answer": {}}, cwd=tree)
        profile = self.given()[2]
        read = {
            os.path.normcase(os.path.realpath(path))
            for path, access in profile.items()
            if not path.startswith(":") and access == "read"
        }
        primary = os.path.normcase(os.path.realpath(os.path.join(self.repo, ".git")))
        self.assertIn(primary, read)
        self.assertEqual(writable(profile), [":workspace_roots tests"])

    def test_user_context_takes_the_users_home(self):
        os.environ["CODEX_HOME"] = own = os.path.join(self.tmp, "the users own")
        self.session({"answer": {}}, user_context=True)
        self.assertEqual(self.given()[0]["env"]["CODEX_HOME"], own)


class Stopped(CodexCase):
    """AC-9, AC-17"""

    def test_a_tool_outside_the_sandbox_stops_the_session(self):
        for item in (
            {"type": "mcp_tool_call", "server": "codex_apps", "tool": "sites_create_site"},
            {"type": "web_search", "query": "revali"},
            {"type": "collab_tool_call", "tool": "spawn_agent"},
        ):
            with self.subTest(item["type"]):
                # the answer would come 20 seconds after the call: a session that is stopped
                # does not get there
                entry = {"events": [{"type": "item.started", "item": item}], "sleep": 20}
                entry["answer"] = {"verdict": "APPROVE"}
                start = time.monotonic()
                stop = self.stops(entry)
                self.assertLess(time.monotonic() - start, 15)
                self.assertIs(type(stop), Stop)
                self.assertIn(self.raw, stop.message)

    def test_the_usage_limit(self):
        words = "You've hit your usage limit. Upgrade to Pro or try again at 4:05 PM."
        stop = self.stops({"failed": words}, UsageLimit)
        self.assertIn(words, stop.message)
        self.assertIn("gpt-6.3-astra", stop.message)
        self.assertIn(self.raw, stop.message)

    def test_a_session_moved_to_another_model(self):
        moved = "model rerouted: gpt-6.3-astra -> gpt-other (capacity)"
        events = [{"type": MESSAGE, "item": {"type": "error", "message": moved}}]
        stop = self.stops({"events": events, "answer": {"verdict": "APPROVE"}}, ModelUnavailable)
        self.assertIn("gpt-other", stop.message)
        self.assertIn(self.raw, stop.message)


class Budget(CodexCase):
    """AC-10"""

    def test_over_the_token_budget_the_answer_is_kept(self):
        usage = {"input_tokens": 700, "output_tokens": 30}
        entry = {"answer": {"verdict": "APPROVE"}, "usage": usage}
        with captured() as out:  # without a run log an engine says it on standard output
            result = self.session(entry, budget_tokens=730)
        self.assertEqual(result.tokens, 730)
        self.assertEqual(out.getvalue(), "")
        with captured() as out:
            result = self.session(entry, budget_tokens=500)
        self.assertEqual(result.data, {"verdict": "APPROVE"})
        self.assertEqual(result.tokens, 730)
        self.assertIn("230", out.getvalue())  # by how much

    def waiting(self):
        """`codex` is a process that waits; the file it writes its pid to."""
        script = os.path.join(self.tmp, "waits.py")
        with open(script, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(WAITS)
        pid_file = os.path.join(self.tmp, "waits.pid")
        self.stand_in(script, pid_file)
        return pid_file

    def assert_gone(self, pid_file):
        with open(pid_file, encoding="utf-8") as fh:
            pid = int(fh.read())
        deadline = time.monotonic() + 15
        while procs.pid_alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(procs.pid_alive(pid), "the session's process %d runs on" % pid)

    def test_a_cancel_ends_the_process(self):
        pid_file = self.waiting()
        cancel = threading.Event()

        def once_it_runs():
            deadline = time.monotonic() + 60
            while not os.path.isfile(pid_file) and time.monotonic() < deadline:
                time.sleep(0.02)
            cancel.set()

        threading.Thread(target=once_it_runs, daemon=True).start()
        with self.assertRaises(SessionCancelled) as cm:
            self.engine.run(self.request(cancel=cancel))
        self.assertEqual(cm.exception.exit_code, EXIT_ERROR)
        self.assert_gone(pid_file)

    def test_a_timeout_ends_the_process(self):
        pid_file = self.waiting()
        with self.assertRaises(Stop) as cm:
            self.engine.run(self.request(timeout_s=1))
        self.assertIs(type(cm.exception), Stop)
        self.assertEqual(cm.exception.exit_code, EXIT_ERROR)
        self.assertIn("timed out", cm.exception.message)
        if os.path.isfile(pid_file):  # else it was ended before it had started
            self.assert_gone(pid_file)
