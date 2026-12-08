"""Review tests for feature/agy-windows-login: where the agy engine finds agy's login.

The stub (tests/fixtures/fake_bin/agy_stub.py) stands in for `agy`; AgyCase gives the test a
user home of its own (HOME and USERPROFILE) that holds the token file. The platform is played
with `agy.ON_WINDOWS` and the Credential Manager with `agy.has_credential`, the one question
the engine asks it, so the tests also see which target is asked for. The real Credential
Manager is asked on Windows only, and only for a target that does not exist.

AC-1: with the entry `gemini:antigravity`, preflight, `run --dry-run` and `run` report no
login problem with or without the token file, and a session's home holds no token. AC-2:
without the entry the token file is used; with neither, every entry stops with exit 1, naming
both once, and a session stops before agy runs. AC-3: off Windows the file is required, the
message is the one from before, and the Credential Manager is never asked. AC-4: the question
is whether the entry exists, and a failure is "no entry". AC-6: both turns of a session run
with HOME and USERPROFILE set to the session's home.
"""

import hashlib
import os
import re
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK
from revali.engines import agy
from revali.preflight import Stop
from tests.helpers import TEST_REVIEW_MUL, approve_response, git, run_cli
from tests.test_review_agysession import ANSWER, SECRET, TOKEN, AgyCase, real

# the engine's own question, taken before a fixture replaces it with "no entry"
ASK_WINDOWS = getattr(agy, "windows_login", None)
TARGET = "gemini:antigravity"
TOKEN_FILE = "/".join(TOKEN)
ENTRIES = (["preflight"], ["run", "--dry-run"], ["run", "--foreground"])
REVIEW_ON_AGY = '[review]\nengine = "agy"\nbudget_tokens = 500000\n'
BOTH_ON_AGY = REVIEW_ON_AGY + '[validate]\nengine = "agy"\nbudget_tokens = 200000\n'
REFUSED = {"denied_actions": [{"action": "command"}], "step_tokens": [30]}


class LoginCase(AgyCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"
        self.asked = []

    def platform(self, windows, entries=()):
        """Plays the platform and a Credential Manager that holds `entries` (None: it says
        yes to every target). Every target asked for lands in `self.asked`."""

        def has_credential(target):
            self.asked.append(target)
            return entries is None or target in entries

        for patcher in (
            mock.patch.object(agy, "ON_WINDOWS", windows),
            mock.patch.object(agy, "has_credential", has_credential),
            mock.patch.object(agy, "windows_login", ASK_WINDOWS),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def user_config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def logged(self, out):
        """What a command printed and what it wrote to the branch's log."""
        path = os.path.join(self.rdir(), "logs", "revali.log")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                out += fh.read()
        return out

    def stops_every_entry(self):
        """Every entry stops with exit 1 before any session; what each printed."""
        pushed = git(["ls-remote", "origin"], self.repo)
        outs = []
        for argv in ENTRIES:
            with self.subTest(argv=argv):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_ERROR, out)
                outs.append(out)
        self.assertEqual(self.sessions(), [], "no agy session")
        self.assertEqual(self.fake_calls("claude"), [], "no claude session")
        self.assertEqual(git(["ls-remote", "origin"], self.repo), pushed, "nothing was pushed")
        return outs

    def assert_own_home(self, call):
        home = call["home"]
        self.assertTrue(home)
        self.assertTrue(real(home).startswith(real(self.temp) + os.sep), home)
        self.assertEqual(call["userprofile"], home)
        self.assertTrue([f for f in call["home_files"] if f.endswith("hooks.json")])

    def assert_no_token(self, call):
        self.assertNotIn(TOKEN_FILE, call["home_files"])
        self.assertNotIn("token_sha256", call)
        self.assertFalse([f for f in call["home_files"] if "oauth-token" in f], call["home_files"])

    def assert_token_copied(self, call):
        self.assertIn(TOKEN_FILE, call["home_files"])
        self.assertEqual(call["token_sha256"], hashlib.sha256(SECRET.encode()).hexdigest())


class CredentialEntry(LoginCase):
    """AC-1, AC-4, AC-6: Windows, and the Credential Manager holds the entry"""

    def test_preflight_and_dry_run_report_no_login_problem(self):
        self.platform(True, {TARGET})
        self.user_config(BOTH_ON_AGY)
        for with_file in (True, False):
            if not with_file:
                os.remove(self.token)
            for argv in (["preflight"], ["run", "--dry-run"]):
                with self.subTest(with_file=with_file, argv=argv):
                    code, out = run_cli(argv)
                    self.assertEqual(code, EXIT_OK, out)
                    self.assertNotIn("not logged in", self.logged(out))
        # the entry asked for is the generic credential agy keeps, and no other
        self.assertEqual(set(self.asked), {TARGET})

    def test_another_entry_is_not_the_login(self):
        """Only `gemini:antigravity` counts: any other entry leaves the token file required."""
        self.platform(True, {"gemini:other", "antigravity"})
        self.user_config(BOTH_ON_AGY)
        os.remove(self.token)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("not logged in", out)

    def test_a_run_reaches_its_session_without_a_token_file(self):
        self.platform(True, {TARGET})
        os.remove(self.token)
        self.user_config(REVIEW_ON_AGY)
        self.play(
            {
                "structured_output": approve_response(),
                "step_tokens": [1000, 2000],
                "model": "gemini-4-carbon-medium",
                "calls": [
                    {
                        "tool": "write_file",
                        "args": {"Path": "tests/test_review_mul.py"},
                        "content": TEST_REVIEW_MUL,
                    }
                ],
            }
        )
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("not logged in", self.logged(out))
        (call,) = self.sessions()
        self.assert_own_home(call)
        self.assert_no_token(call)
        self.assertFalse(os.path.exists(call["home"]), "the session home is removed")

    def test_a_session_copies_nothing_in_either_turn(self):
        self.platform(True, {TARGET})
        for with_file in (True, False):
            with self.subTest(with_file=with_file):
                if not with_file:
                    os.remove(self.token)
                before = len(self.sessions())
                result = self.run_session(REFUSED, ANSWER)
                self.assertEqual(result.data, {"ok": 1})
                first, second = self.sessions()[before:]
                for call in (first, second):
                    self.assert_own_home(call)
                    self.assert_no_token(call)
                    self.assertFalse(os.path.exists(call["home"]), "removed after the answer")
                self.assertEqual(first["home"], second["home"])
                self.assertNotIn(SECRET, result.raw)
                self.assertNotIn(SECRET, self.raw())
        self.assertEqual(os.listdir(self.temp), [])


class NoCredentialEntry(LoginCase):
    """AC-2, AC-6: Windows, and the Credential Manager holds no such entry"""

    def test_the_token_file_is_the_login_and_is_copied(self):
        self.platform(True)
        self.user_config(BOTH_ON_AGY)
        for argv in (["preflight"], ["run", "--dry-run"]):
            with self.subTest(argv=argv):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_OK, out)
                self.assertNotIn("not logged in", self.logged(out))
        result = self.run_session(REFUSED, ANSWER)
        self.assertEqual(result.data, {"ok": 1})
        first, second = self.sessions()
        for call in (first, second):
            self.assert_own_home(call)
            self.assert_token_copied(call)
        self.assertEqual(first["home"], second["home"])
        self.assertIn(TARGET, self.asked, "the Credential Manager was asked first")
        self.assertEqual(os.listdir(self.temp), [])

    def test_neither_stops_every_entry_naming_both_once(self):
        self.platform(True)
        self.user_config(BOTH_ON_AGY)
        os.remove(self.token)
        for out in self.stops_every_entry():
            self.assertIn("not logged in", out)
            self.assertIn(self.token, out)
            self.assertIn("Credential Manager", out)
            self.assertIn(TARGET, out)
            # once per run, though both roles are on agy
            self.assertEqual(out.count(self.token), 1, out)
            self.assertEqual(out.count("Credential Manager"), 1, out)

    def test_a_session_without_either_stops_before_agy_runs(self):
        self.platform(True)
        os.remove(self.token)
        self.play(ANSWER)
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request())
        self.assertEqual(cm.exception.exit_code, EXIT_ERROR)
        message = cm.exception.message
        self.assertIn("not logged in", message)
        self.assertIn(self.token, message)
        self.assertIn("Credential Manager", message)
        self.assertIn(TARGET, message)
        self.assertEqual(self.sessions(), [], "agy did not run")
        self.assertEqual(os.listdir(self.temp), [])


class OffWindows(LoginCase):
    """AC-3, AC-6: the token file only; a Credential Manager that would say yes is not asked"""

    def setUp(self):
        super().setUp()
        self.platform(False, None)

    def test_the_file_is_the_login_and_is_copied(self):
        self.user_config(BOTH_ON_AGY)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertNotIn("not logged in", self.logged(out))
        result = self.run_session(REFUSED, ANSWER)
        self.assertEqual(result.data, {"ok": 1})
        first, second = self.sessions()
        for call in (first, second):
            self.assert_own_home(call)
            self.assert_token_copied(call)
        self.assertEqual(first["home"], second["home"])
        self.assertEqual(self.asked, [])

    def test_a_missing_file_stops_with_the_message_from_before(self):
        self.user_config(BOTH_ON_AGY)
        os.remove(self.token)
        want = "agy is not logged in (%s not found); run `agy` once and log in" % self.token
        for out in self.stops_every_entry():
            self.assertIn(want, out)
            self.assertEqual(out.count("not logged in"), 1, out)
            self.assertNotIn("Credential Manager", out)
            self.assertNotIn(TARGET, out)
        self.play(ANSWER)
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request())
        self.assertEqual(cm.exception.exit_code, EXIT_ERROR)
        # the session's own message is also the one from before the change (round 1 F2)
        self.assertRegex(
            cm.exception.message,
            r"^agy is not logged in: %s cannot be read \(.*\); run `agy` once and log in$"
            % re.escape(self.token),
        )
        self.assertNotIn("Credential Manager", cm.exception.message)
        self.assertEqual(self.sessions(), [], "agy did not run")
        self.assertEqual(self.asked, [], "the Credential Manager is never asked")


class FakeAdvapi:
    """advapi32 as the question sees it: CredReadW finds the entry or does not."""

    def __init__(self, found):
        self.CredReadW = mock.Mock(return_value=1 if found else 0)
        self.CredFree = mock.Mock(return_value=None)


class TheQuestion(unittest.TestCase):
    """AC-4: only whether the entry exists; a failure of the check is "no entry" """

    @unittest.skipIf(os.name == "nt", "off Windows there is no Credential Manager")
    def test_off_windows_the_answer_is_no(self):
        self.assertIs(agy.has_credential(TARGET), False)

    @unittest.skipUnless(os.name == "nt", "asks the real Credential Manager")
    def test_a_target_that_does_not_exist_is_no_entry(self):
        self.assertIs(agy.has_credential("revali-review-no-such-credential-5b1f0c9e"), False)

    @unittest.skipUnless(os.name == "nt", "the Windows API")
    def test_an_api_that_is_missing_is_no_entry(self):
        import ctypes

        for error in (OSError("advapi32 cannot be loaded"), AttributeError("no CredReadW")):
            with self.subTest(error=error):
                with mock.patch.object(ctypes, "WinDLL", side_effect=error):
                    self.assertIs(agy.has_credential(TARGET), False)

    @unittest.skipUnless(os.name == "nt", "the Windows API")
    def test_the_api_is_asked_for_the_generic_entry_and_its_record_is_freed(self):
        import ctypes

        for found in (False, True):
            with self.subTest(found=found):
                lib = FakeAdvapi(found)
                with mock.patch.object(ctypes, "WinDLL", return_value=lib):
                    self.assertIs(agy.has_credential(TARGET), found)
                lib.CredReadW.assert_called_once()
                args = lib.CredReadW.call_args.args
                self.assertEqual(args[0], TARGET)
                self.assertEqual(args[1], 1, "CRED_TYPE_GENERIC")
                # an error from the API frees nothing; a record handed back is freed
                self.assertEqual(lib.CredFree.call_count, 1 if found else 0)


if __name__ == "__main__":
    unittest.main()
