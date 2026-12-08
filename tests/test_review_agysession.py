"""Review tests for feature/agy-engine-3: one agy session, seen from outside the engine.

The stub (tests/fixtures/fake_bin/agy_stub.py) stands in for `agy`, records what it was
given and puts each tool call it plays to the hook that hooks.json names. The user's home
is a directory of the test's own (HOME and USERPROFILE), and the session homes are made in
a directory whose name holds a space.

AC-2: the prompt on standard input. AC-3: the session home. AC-4: the settings. AC-5: the
hook decides each call. AC-6: one resume after a refusal. AC-7: the token budget. AC-8: how
a session fails. AC-9: the tool policy above the prompt.

Round 2 adds what round 1's findings asked for: the policy names the tools a Reviewer
reads and writes with (F1), the timeout is the session's and not each turn's (F2), a home
that stays is reported, without its token copy (F3), a token agy echoes is taken out of the
raw output and the error (F5), the effort is always passed (F6), and an `AGY_ERROR` line
stops the session even beside an answer (F7).

Round 3 adds round 2's F3: a home that stays after a failure while it is being filled,
before agy starts, is reported too, without its token copy.
"""

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from revali import PROMPT_VERSION
from revali.config import EngineCfg
from revali.engines import agy, agy_hook, get_engine
from revali.engines.base import EngineRequest, SessionCancelled
from revali.preflight import Stop
from revali.review import SHELL_ALLOW
from tests.helpers import FAKE_BIN, RepoCase, _quote

AGY_STUB = os.path.join(FAKE_BIN, "agy_stub.py")
SECRET = "review-login-token-7f3a91c2"
TOKEN = (".gemini", "antigravity-cli", "antigravity-oauth-token")
BODY = "PROMPT-BODY-STARTS-HERE\nReview the change.\n"
ANSWER = {"structured_output": {"ok": 1}, "step_tokens": [10]}
AGY_TIMEOUT = {
    "status": "ERROR",
    "exit": 3,
    "finished_reason": "print_timeout",
    "error": "print timeout",
    "step_tokens": [900],
    "stderr": 'AGY_ERROR: {"status":"DEADLINE_EXCEEDED","reason":"print_timeout"}\n',
}


def real(path):
    return os.path.normcase(os.path.realpath(path))


def content(call):
    """The prompt a session was given: the content of its one line of standard input."""
    return json.loads(call["stdin"])["message"]["content"]


def flag(call, name):
    argv = call["argv"]
    return argv[argv.index(name) + 1]


def print_timeout(call):
    """The seconds a turn was given: the value of its `--print-timeout`."""
    return int(re.fullmatch(r"(\d+)s?", flag(call, "--print-timeout")).group(1))


def says_refused(text, char):
    """Whether the policy names `char` in its list of refused characters, "(`HEAD~1` works;
    `@`, `,` are refused)". feature/agy-windows-login: the list is read on its own, since the
    allowed characters just before it now include ^ and % on Windows too."""
    found = re.search(r"works; ([^)]*) are refused\)", text)
    return found is not None and ("`%s`" % char) in found.group(1)


def rules(call, kind):
    settings = call["settings"]
    return list(settings.get("permissions", settings).get(kind) or [])


class AgyCase(RepoCase):
    """The stub in place of agy, a user home that holds the login, and a temporary
    directory of the test's own for the session homes."""

    def setUp(self):
        super().setUp()
        os.environ["REVALI_AGY_CMD"] = "%s %s" % (_quote(sys.executable), _quote(AGY_STUB))
        self.user = os.path.join(self.tmp, "user home")
        self.token = os.path.join(self.user, *TOKEN)
        os.makedirs(os.path.dirname(self.token))
        with open(self.token, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(SECRET)
        # the user's own home, on either platform
        os.environ["HOME"] = self.user
        os.environ["USERPROFILE"] = self.user
        self.temp = os.path.join(self.tmp, "temp dir")
        os.makedirs(self.temp)
        patcher = mock.patch.object(tempfile, "tempdir", self.temp)
        patcher.start()
        self.addCleanup(patcher.stop)
        # the token file is the login: a Windows host where agy is logged in has the
        # Credential Manager entry, which would win over it (feature/agy-windows-login)
        patcher = mock.patch("revali.engines.agy.windows_login", lambda: False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.raw_path = os.path.join(self.tmp, "review.raw.json")

    def play(self, *entries):
        self.scenario({"agy": list(entries)})
        idx = self.scenario_path + ".agy_idx"
        if os.path.isfile(idx):
            os.remove(idx)

    def sessions(self):
        return self.fake_calls("agy")

    def engine(self):
        cfg = EngineCfg(
            name="agy",
            tiers=["gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"],
            effort="high",
            tier_effort={"gemini-4-carbon": "medium"},
        )
        return get_engine("agy", cfg)

    def request(self, **kw):
        values = dict(
            role="reviewer",
            prompt=BODY,
            schema_text='{"type": "object"}',
            model="gemini-4-carbon",
            fallback_model="",
            effort="medium",
            budget_usd=0.0,
            timeout_s=1200,
            cwd=self.repo,
            raw_path=self.raw_path,
            may_write=["tests"],
            shell_allow=list(SHELL_ALLOW),
            user_context=False,
            budget_tokens=500000,
        )
        values.update(kw)
        return EngineRequest(**values)

    def run_session(self, *entries, **kw):
        self.play(*entries)
        return self.engine().run(self.request(**kw))

    def stopped(self, *entries, **kw):
        """The Stop a session ends on."""
        self.play(*entries)
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request(**kw))
        return cm.exception

    def raw(self):
        with open(self.raw_path, encoding="utf-8") as fh:
            return fh.read()

    def cancel_once_started(self, count=1, delay=1.0):
        """An event that is set `delay` seconds after the stub recorded its `count`th
        session."""
        cancel = threading.Event()

        def watch():
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                try:
                    if len(self.sessions()) >= count:
                        break
                except ValueError:  # a line of the log half written
                    pass
                time.sleep(0.05)
            time.sleep(delay)
            cancel.set()

        threading.Thread(target=watch, daemon=True).start()
        return cancel


class StandardInput(AgyCase):
    """AC-2"""

    def test_the_prompt_is_one_json_line_on_standard_input(self):
        prompt = 'Review "this" & that | 100% done\nsecond line\n' + "x" * 50000
        schema = '{"type": "object", "properties": {"ok": {"type": "integer"}}}'
        result = self.run_session(ANSWER, prompt=prompt, schema_text=schema)
        self.assertEqual(result.data, {"ok": 1})
        (call,) = self.sessions()
        argv = call["argv"]
        # neither the prompt nor the schema is on the command line
        self.assertFalse([a for a in argv if "x" * 200 in a or "second line" in a])
        self.assertFalse([a for a in argv if '"properties"' in a])
        self.assertTrue(call["stdin"].endswith("\n"))
        self.assertEqual(call["stdin"].count("\n"), 1, "one line")
        line = json.loads(call["stdin"])
        self.assertEqual(sorted(line), ["event", "message"])
        self.assertEqual(line["event"], "user")
        self.assertEqual(sorted(line["message"]), ["content", "role"])
        self.assertEqual(line["message"]["role"], "user")
        self.assertTrue(line["message"]["content"].endswith(prompt))
        self.assertEqual(flag(call, "--input-format"), "stream-json")
        self.assertEqual(flag(call, "--output-format"), "stream-json")
        self.assertEqual(flag(call, "--model"), "gemini-4-carbon")
        self.assertEqual(flag(call, "--effort"), "medium")
        # the schema is a file of the session: an argument besides the settings names one
        home = real(call["home"])
        files = [
            os.path.relpath(real(a), home).replace("\\", "/")
            for a in argv
            if real(a).startswith(home + os.sep) and a != flag(call, "--settings")
        ]
        self.assertTrue(files, argv)
        for name in files:
            self.assertIn(name, call["home_files"])

    def test_the_effort_is_passed_whatever_the_model_is_called(self):
        """AC-1, round 1 F6: a model id that ends in a level still gets the role's effort."""
        self.run_session(ANSWER, model="gemini-4-neon-xhigh", effort="high")
        (call,) = self.sessions()
        self.assertEqual(flag(call, "--model"), "gemini-4-neon-xhigh")
        self.assertIn("--effort", call["argv"])
        self.assertEqual(flag(call, "--effort"), "high")


class ToolPolicy(AgyCase):
    """AC-9"""

    def policy(self, **kw):
        """What the engine put above the prompt."""
        self.run_session({"structured_output": {}, "step_tokens": [10]}, **kw)
        text = content(self.sessions()[-1])
        self.assertTrue(text.endswith(BODY), text[-200:])
        return text[: -len(BODY)]

    def test_a_reviewer_is_told_what_may_run(self):
        text = self.policy()
        self.assertTrue(text.strip(), "a policy stands above the prompt")
        for prefix in SHELL_ALLOW:
            self.assertIn(prefix, text)
        self.assertIn("HEAD~1", text)
        self.assertIn("file tools", text)
        self.assertGreaterEqual(int(PROMPT_VERSION), 25)

    def test_the_characters_are_the_hooks(self):
        with mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.WINDOWS_CHARS):
            windows = self.policy()
        self.assertIn("HEAD~1", windows)
        # feature/agy-windows-login AC-5: ^ and % pass on Windows now, @ and , do not
        self.assertEqual([c for c in "^@,%" if says_refused(windows, c)], list("@,"))
        with mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.POSIX_CHARS):
            posix = self.policy()
        self.assertIn("HEAD~1", posix)
        self.assertEqual([c for c in "^@,%" if says_refused(posix, c)], [])
        # a character only this test's hook allows is named too
        with mock.patch.object(agy_hook, "SHELL_CHARS", " -_./:=~+#"):
            self.assertIn("`#`", self.policy())

    def test_the_policy_says_what_the_hook_on_this_platform_does(self):
        text = self.policy()
        policy = {"workspace": self.repo, "shell_allow": ["git log"], "may_read": [self.repo]}

        def denied(line):
            return bool(agy_hook.decide("run_command", {"CommandLine": line}, policy))

        self.assertFalse(denied("git log HEAD~1"))
        refuses = [char for char in "^@,%" if denied("git log a%sb" % char)]
        self.assertEqual([c for c in "^@,%" if says_refused(text, c)], refuses)

    def test_a_read_only_session_is_told_that_no_command_may_run(self):
        text = self.policy(read_only=True, may_write=[], shell_allow=[])
        self.assertRegex(text, r"(?i)no shell command may run")
        self.assertNotIn("git diff", text)
        self.assertNotIn("HEAD~1", text)

    def test_the_policy_names_the_tools_a_session_reads_and_writes_with(self):
        """Round 1 F1: a Reviewer writes its tests with the writing tools, which the hook
        allows under the test directory, so the policy may not call them refused."""
        text = self.policy()
        for tool in agy_hook.FILE_TOOLS + agy_hook.WRITE_TOOLS:
            self.assertIn(tool, text)
        self.assertIn("tests", text, "where it may write")
        # what the policy offers is what the hook allows this session
        policy = {
            "workspace": self.repo,
            "shell_allow": list(SHELL_ALLOW),
            "may_read": [self.repo],
            "may_write": [os.path.join(self.repo, "tests")],
        }
        for tool in agy_hook.WRITE_TOOLS:
            args = {"Path": "tests/test_review_new.py"}
            self.assertEqual(agy_hook.decide(tool, args, policy), "", tool)
        # a read-only session still reads, and is not offered a tool that writes
        read_only = self.policy(read_only=True, may_write=[], shell_allow=[])
        for tool in agy_hook.FILE_TOOLS:
            self.assertIn(tool, read_only)
        for tool in agy_hook.WRITE_TOOLS:
            told_no = re.search(r"(?i)\bno\b[^.]*\bwrit", read_only) is not None
            self.assertTrue(tool not in read_only or told_no, read_only)


class SessionHome(AgyCase):
    """AC-3"""

    def test_what_it_holds_and_that_it_is_the_sessions_only(self):
        own = os.path.join(self.user, ".gemini", "GEMINI.md")
        with open(own, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("the user's own rules\n")
        before = dict(os.environ)
        for user_context in (False, True):
            self.run_session(ANSWER, user_context=user_context)
        without, with_own = self.sessions()
        digest = hashlib.sha256(SECRET.encode()).hexdigest()
        for call in (without, with_own):
            home = call["home"]
            self.assertTrue(home)
            self.assertNotEqual(real(home), real(self.user))
            self.assertTrue(real(home).startswith(real(self.temp) + os.sep), home)
            self.assertEqual(call["userprofile"], home)
            self.assertEqual(call["no_update"], "true")
            self.assertEqual(call["token_sha256"], digest)
            if os.name != "nt":
                self.assertEqual(call["token_mode"], "0o600")
            self.assertIn("/".join(TOKEN), call["home_files"])
            self.assertTrue([f for f in call["home_files"] if f.endswith("hooks.json")])
            self.assertTrue(real(flag(call, "--settings")).startswith(real(home) + os.sep))
            self.assertIn("policy", call, "the hook's policy is in the home")
            self.assertFalse(os.path.exists(home), "removed after the answer")
        self.assertNotIn(".gemini/GEMINI.md", without["home_files"])
        self.assertIn(".gemini/GEMINI.md", with_own["home_files"])
        self.assertNotEqual(without["home"], with_own["home"])
        self.assertEqual(os.listdir(self.temp), [])
        # for the session only: revali's own environment is as it was
        self.assertEqual(dict(os.environ), before)

    def test_it_is_removed_on_every_way_out(self):
        error = {
            "status": "ERROR",
            "exit": 1,
            "step_tokens": [5],
            "stderr": 'AGY_ERROR: {"reason": "x"}\n',
        }
        over = {"structured_output": {}, "step_tokens": [400, 400, 400, 400], "sleep_each": 0.5}
        ways = [
            ("an answer", ANSWER, {}),
            ("an error", error, {}),
            ("a timeout", AGY_TIMEOUT, {}),
            ("a token budget stop", over, {"budget_tokens": 1000}),
            ("a cancel", dict(ANSWER, sleep=30), None),
        ]
        for count, (way, entry, kw) in enumerate(ways, 1):
            with self.subTest(way=way):
                if kw is None:
                    kw = {"cancel": self.cancel_once_started(count)}
                self.play(entry)
                try:
                    self.engine().run(self.request(**kw))
                    ended = "an answer"
                except Stop:
                    ended = "a stop"
                self.assertEqual(ended, "an answer" if way == "an answer" else "a stop")
                calls = self.sessions()
                self.assertEqual(len(calls), count)
                self.assertTrue(calls[-1]["home"])
                self.assertFalse(os.path.exists(calls[-1]["home"]))
                self.assertEqual(os.listdir(self.temp), [])

    def test_the_token_is_in_no_output(self):
        entry = dict(ANSWER, stderr="some warning\n")
        result = self.run_session(entry)
        self.assertNotIn(SECRET, result.raw)
        self.assertNotIn(SECRET, self.raw())
        stop = self.stopped({"status": "ERROR", "exit": 1, "stderr": "AGY_ERROR: {}\n"})
        self.assertNotIn(SECRET, stop.message)
        self.assertNotIn(SECRET, self.raw())

    def test_a_token_agy_echoes_is_taken_out(self):
        """Round 1 F5: the token file's text, or a token inside its JSON, that agy prints on
        standard error, on standard output or in its result's error reaches neither the raw
        output file nor the error message."""
        access = "ya29.a0-review-access-0123456789abcdef"
        refresh = "1//0g-review-refresh-0123456789abcdef"
        as_json = json.dumps({"access_token": access, "refresh_token": refresh, "expiry": 1})
        for text, echoes in ((SECRET, [SECRET]), (as_json, [access, refresh])):
            with open(self.token, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            for echoed in echoes:
                with self.subTest(echoed=echoed, where="beside an answer"):
                    entry = dict(ANSWER, stderr="warning: sent %s\n" % echoed)
                    result = self.run_session(entry)
                    self.assertEqual(result.data, {"ok": 1})
                    self.assertNotIn(echoed, result.raw)
                    self.assertNotIn(echoed, self.raw())
                    self.assertIn("warning: sent", self.raw(), "the rest is kept")
                failures = {
                    "standard error": {
                        "status": "ERROR",
                        "exit": 1,
                        "stderr": "auth failed for %s\n" % echoed,
                    },
                    "standard output": {"exit": 1, "raw_stdout": "x %s\n" % echoed},
                    "the result's error": {
                        "status": "ERROR",
                        "exit": 1,
                        "error": "rejected %s" % echoed,
                        "step_tokens": [1],
                    },
                }
                for where, entry in failures.items():
                    with self.subTest(echoed=echoed, where=where):
                        stop = self.stopped(entry)
                        self.assertNotIn(echoed, stop.message)
                        self.assertIn(self.raw_path, stop.message)
                        self.assertNotIn(echoed, self.raw())

    def test_a_home_that_stays_is_reported_without_its_token(self):
        """Round 1 F3: a removal that leaves the home behind is said, in the run log or, for
        a session without one, on standard error; the token copy is gone all the same."""
        for way in ("on standard error", "in the run log"):
            with self.subTest(way=way):
                self.play(ANSWER)
                log = mock.Mock() if way == "in the run log" else None
                err = io.StringIO()
                with mock.patch.object(shutil, "rmtree"), contextlib.redirect_stderr(err):
                    result = self.engine().run(self.request(), log)
                self.assertEqual(result.data, {"ok": 1})
                home = self.sessions()[-1]["home"]
                self.assertTrue(os.path.isdir(home), "the removal did nothing")
                self.assertFalse(os.path.exists(os.path.join(home, *TOKEN)))
                if log is None:
                    said = [line for line in err.getvalue().splitlines() if home in line]
                else:
                    # the command line names the home too; that is not the report
                    texts = [str(a) for c in log.method_calls for a in c.args]
                    said = [t for t in texts if home in t and not t.startswith("$ ")]
                self.assertTrue(said, "nothing says that %s was left behind" % home)

    def test_a_home_that_stays_after_a_failure_while_filling_it_is_reported(self):
        """Round 2 F3: the session stops before agy starts, on a schema that cannot be
        written as UTF-8, after the token copy was made; a home that then cannot be removed
        is reported as one left after a session is, and its token copy is gone."""
        unwritable = '{"type": "object", "title": "\ud800"}'
        for way in ("on standard error", "in the run log"):
            with self.subTest(way=way):
                self.play(ANSWER)
                before = set(os.listdir(self.temp))
                started = len(self.sessions())
                log = mock.Mock() if way == "in the run log" else None
                err = io.StringIO()
                with mock.patch.object(shutil, "rmtree"), contextlib.redirect_stderr(err):
                    with self.assertRaises((UnicodeError, Stop)):
                        self.engine().run(self.request(schema_text=unwritable), log)
                self.assertEqual(len(self.sessions()), started, "agy did not start")
                left = sorted(set(os.listdir(self.temp)) - before)
                self.assertEqual(len(left), 1, "the removal did nothing, so the home stays")
                home = os.path.join(self.temp, left[0])
                self.assertTrue(os.path.isdir(home))
                self.assertFalse(os.path.exists(os.path.join(home, *TOKEN)))
                # the home's own name, which no other line of the session holds
                if log is None:
                    said = [line for line in err.getvalue().splitlines() if left[0] in line]
                else:
                    texts = [str(a) for c in log.method_calls for a in c.args]
                    said = [t for t in texts if left[0] in t and not t.startswith("$ ")]
                self.assertTrue(said, "nothing says that %s was left behind" % home)

    def test_without_a_login_no_session_starts(self):
        os.remove(self.token)
        self.play(ANSWER)
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request())
        self.assertRegex(cm.exception.message, r"(?i)log(ged)? in")
        self.assertEqual(self.sessions(), [])
        self.assertEqual(os.listdir(self.temp), [])


class Settings(AgyCase):
    """AC-4"""

    def test_a_reviewer_and_a_read_only_session(self):
        self.run_session(ANSWER)
        self.run_session(ANSWER, read_only=True, may_write=[], shell_allow=[])
        reviewer, read_only = self.sessions()
        for call in (reviewer, read_only):
            self.assertEqual(call["settings"]["agentMode"], "")
            self.assertEqual(call["settings"]["toolPermission"], "request-review")
            for rule in ("read_url(*)", "execute_url(*)", "mcp(*)"):
                self.assertIn(rule, rules(call, "deny"))
        allow = rules(reviewer, "allow")
        for prefix in SHELL_ALLOW:
            # the platform's rule: a prefix rule off Windows, a regex: rule on Windows
            # (agy-windows-command-regex; tests/test_engine_agy_cmdrule.py checks both)
            self.assertIn(agy.command_rule(prefix), allow)
        writes = [r for r in allow if r.startswith("write_file(")]
        self.assertEqual(len(writes), 1, allow)
        folder = writes[0][len("write_file(") : -1]
        self.assertEqual(real(os.path.join(self.repo, folder)), real(self.repo + "/tests"))
        self.assertNotIn("write_file(*)", rules(reviewer, "deny"))
        self.assertNotIn("command(*)", rules(reviewer, "deny"))
        self.assertIn("write_file(*)", rules(read_only, "deny"))
        self.assertIn("command(*)", rules(read_only, "deny"))
        granted = [
            r for r in rules(read_only, "allow") if r.startswith(("command(", "write_file("))
        ]
        self.assertEqual(granted, [])


class HookAndResume(AgyCase):
    """AC-5, AC-6"""

    def test_the_hook_decides_each_call_and_a_refused_turn_is_resumed(self):
        target = os.path.join(self.repo, "tests", "test_review_hook.py")
        allowed = [
            {"tool": "run_command", "args": {"CommandLine": "%s HEAD~1 -- src/calc.py" % p}}
            for p in SHELL_ALLOW
        ]
        allowed += [
            {"tool": "read_file", "args": {"Path": "src/calc.py"}},
            {"tool": "read_file", "args": {"Path": os.path.join(self.repo, "src", "calc.py")}},
            {"tool": "list_dir", "args": {"Path": "."}},
            {"tool": "grep_search", "args": {"Path": "src", "Query": "def"}},
            {"tool": "write_file", "args": {"Path": target}, "content": "# by the session\n"},
        ]
        denied = [
            {"tool": "read_file", "args": {"Path": os.path.join(self.tmp, "elsewhere.txt")}},
            {"tool": "read_file", "args": {"Path": self.token}},
            {"tool": "list_dir", "args": {"Path": ".."}},
            {"tool": "grep_search", "args": {"Path": self.temp, "Query": "token"}},
            {"tool": "write_file", "args": {"Path": "src/calc.py"}, "content": "broken"},
            {"tool": "run_command", "args": {"CommandLine": "git push"}},
        ]
        result = self.run_session(
            {
                "calls": allowed + denied,
                "denied_actions": [{"action": "command"}],
                "step_tokens": [50],
            },
            {"structured_output": {"ok": 1}, "step_tokens": [70], "total_tokens": 75},
        )
        first, second = self.sessions()
        # AC-5: the hook, started as hooks.json says, allowed and denied what it should
        self.assertEqual(
            [d["decision"] for d in first["decisions"]],
            ["allow"] * len(allowed) + ["deny"] * len(denied),
            json.dumps(first["decisions"]),
        )
        self.assertEqual([real(p) for p in first["policy"]["may_read"]], [real(self.repo)])
        self.assertTrue(os.path.isfile(target))
        self.assertNotIn("broken", self.read("src/calc.py"))
        by_hook = [d["tool"] for d in result.denials if isinstance(d, dict) and d.get("tool")]
        self.assertEqual(by_hook, [c["tool"] for c in denied])
        by_agy = [d for d in result.denials if isinstance(d, dict) and d.get("action")]
        self.assertEqual([d["action"] for d in by_agy], ["command"])
        # AC-6: resumed once, in the same conversation, and both turns' tokens count
        self.assertEqual(result.data, {"ok": 1})
        self.assertEqual(result.tokens, 125)
        self.assertNotIn("--conversation", first["argv"])
        started = json.loads(self.raw().splitlines()[0])
        self.assertEqual(started["event"], "init")
        self.assertEqual(flag(second, "--conversation"), started["conversation_id"])
        self.assertIn("command", content(second))

    def test_a_second_refusal_stops_the_session(self):
        refused = {"denied_actions": [{"action": "write_file"}], "step_tokens": [40]}
        stop = self.stopped(refused, refused, refused)
        self.assertIn("write_file", stop.message)
        self.assertEqual(stop.tokens, 80)
        self.assertEqual(len(self.sessions()), 2, "resumed once, not twice")
        self.assertEqual(os.listdir(self.temp), [])


class TokenBudget(AgyCase):
    """AC-7"""

    def test_past_the_budget_the_session_is_stopped(self):
        entry = {
            "structured_output": {"ok": 1},
            "step_tokens": [400, 400, 400, 400],
            "sleep_each": 0.5,
        }
        stop = self.stopped(entry, budget_tokens=1000)
        self.assertNotIsInstance(stop, SessionCancelled)
        self.assertIn("token budget", stop.message)
        self.assertRegex(stop.message, r"1,?200")
        self.assertEqual(stop.tokens, 1200)

    def test_at_the_budget_it_answers_with_the_results_count_and_no_cost(self):
        entry = {"structured_output": {"ok": 1}, "step_tokens": [500, 500], "total_tokens": 987}
        result = self.run_session(entry, budget_tokens=1000)
        self.assertEqual(result.data, {"ok": 1})
        self.assertEqual(result.tokens, 987)
        self.assertEqual(result.cost, 0)


class Endings(AgyCase):
    """AC-8"""

    def test_agy_ends_it_at_its_timeout(self):
        stop = self.stopped(AGY_TIMEOUT, timeout_s=1200)
        # the claude engine's words for a session past its timeout
        self.assertEqual(stop.message, "reviewer session timed out after 20 minutes")
        self.assertEqual(stop.tokens, 900)

    def test_a_cancel(self):
        self.play(dict(ANSWER, step_tokens=[60], sleep=30))
        started = time.monotonic()
        with self.assertRaises(SessionCancelled) as cm:
            self.engine().run(self.request(cancel=self.cancel_once_started()))
        self.assertLess(time.monotonic() - started, 25)
        self.assertEqual(cm.exception.tokens, 60)

    def test_another_error_quotes_agys_line_and_names_the_raw_output(self):
        line = 'AGY_ERROR: {"status":"RESOURCE_EXHAUSTED","reason":"quota"}'
        entry = {"status": "ERROR", "exit": 1, "step_tokens": [5], "stderr": line + "\n"}
        stop = self.stopped(entry)
        self.assertNotIsInstance(stop, SessionCancelled)
        self.assertIn(line, stop.message)
        self.assertNotIn("timed out", stop.message)
        self.assertIn(self.raw_path, stop.message)
        self.assertTrue(os.path.isfile(self.raw_path))
        self.assertEqual(stop.tokens, 5)

    def test_a_non_zero_exit_is_not_an_answer(self):
        entry = dict(ANSWER, step_tokens=[7], exit=2, stderr="fatal: something broke\n")
        stop = self.stopped(entry)
        self.assertIn(self.raw_path, stop.message)
        self.assertEqual(stop.tokens, 7)

    def test_an_error_line_beside_an_answer_stops_the_session(self):
        """Round 1 F7: any other AGY_ERROR line stops the session, exit 0 and an answer or
        not."""
        line = 'AGY_ERROR: {"status":"INTERNAL","reason":"stream"}'
        stop = self.stopped(dict(ANSWER, step_tokens=[5], stderr=line + "\n"))
        self.assertNotIsInstance(stop, SessionCancelled)
        self.assertIn(line, stop.message)
        self.assertIn(self.raw_path, stop.message)
        self.assertEqual(stop.tokens, 5)

    def test_the_timeout_is_the_sessions_not_each_turns(self):
        """Round 1 F2: a resumed turn gets what is left of the session's timeout, and a
        session with nothing left stops as timed out instead of resuming. The stub's first
        turn takes 2 s, so a slow machine only leaves less."""
        refused = {"denied_actions": [{"action": "command"}], "step_tokens": [30], "sleep": 2}
        result = self.run_session(refused, ANSWER, timeout_s=600)
        self.assertEqual(result.data, {"ok": 1})
        first, second = self.sessions()
        self.assertEqual(print_timeout(first), 600)
        self.assertLessEqual(print_timeout(second), 599)
        self.assertGreater(print_timeout(second), 0)
        stop = self.stopped(refused, ANSWER, timeout_s=1)
        self.assertNotIsInstance(stop, SessionCancelled)
        # the claude engine's words for a session past its timeout
        self.assertEqual(stop.message, "reviewer session timed out after 0 minutes")
        self.assertEqual(stop.tokens, 30)
        self.assertEqual(len(self.sessions()), 3, "not resumed")
        self.assertEqual(os.listdir(self.temp), [])


if __name__ == "__main__":
    unittest.main()
