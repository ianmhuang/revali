"""feature/agy-windows-login (M3.28.4a): where the agy engine finds agy's login.

On Windows agy keeps its login in the Credential Manager (generic credential
`gemini:antigravity`), not in the token file, and a session with its own HOME and USERPROFILE
logs in through it (analysis M3.28.4). The tests play either platform with `agy.ON_WINDOWS`
and the Credential Manager with `agy.windows_login`; the real Credential Manager is asked only
for a target that does not exist. AC-5 (the characters) is in tests/test_agy_hook.py,
tests/test_engine_agy.py and tests/test_review_agysession.py."""

import os
import re
import unittest
import uuid
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK
from revali.engines import agy
from revali.preflight import Stop
from tests.helpers import run_cli
from tests.test_engine_agy import SECRET, StubCase

ENTRIES = (["preflight"], ["run", "--dry-run"], ["run", "--foreground"])
BOTH_ON_AGY = (
    '[review]\nengine = "agy"\nbudget_tokens = 1000\n'
    '[validate]\nengine = "agy"\nbudget_tokens = 1000\n'
)
TOKEN_FILE = "/".join(agy.TOKEN_PATH)
NO_ENTRY = "and the Windows Credential Manager holds no gemini:antigravity"


class LoginCase(StubCase):
    def platform(self, windows: bool, credential):
        """`credential` is the Credential Manager's answer, or a Mock to see it asked."""
        login = credential if callable(credential) else (lambda: credential)
        for patcher in (
            mock.patch.object(agy, "ON_WINDOWS", windows),
            mock.patch.object(agy, "windows_login", login),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def token(self):
        return os.path.join(self.user, *agy.TOKEN_PATH)

    def remove_token(self):
        os.remove(self.token())

    def run_once(self):
        self.agy({"structured_output": {"ok": 1}, "step_tokens": [10]})
        result = self.engine().run(self.request())
        self.assertEqual(result.data, {"ok": 1})
        return self.sessions()[-1]

    def stops_every_entry(self, expected):
        before = len(self.sessions())
        for argv in ENTRIES:
            with self.subTest(argv=argv):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_ERROR, out)
                self.assertIn(expected, out)
                self.assertEqual(out.count("agy is not logged in"), 1, out)
        self.assertEqual(len(self.sessions()), before)


class WindowsCredential(LoginCase):
    """AC-1, AC-4"""

    def test_preflight_takes_the_credential_with_or_without_the_file(self):
        self.platform(True, True)
        self.user_config(BOTH_ON_AGY)
        for with_file in (True, False):
            if not with_file:
                self.remove_token()
            for argv in (["preflight"], ["run", "--dry-run"]):
                with self.subTest(with_file=with_file, argv=argv):
                    code, out = run_cli(argv)
                    self.assertEqual(code, EXIT_OK, out)
                    self.assertNotIn("not logged in", self.logged(out))

    def test_a_session_runs_with_nothing_copied(self):
        self.platform(True, True)
        for with_file in (True, False):
            with self.subTest(with_file=with_file):
                if not with_file:
                    self.remove_token()
                call = self.run_once()
                self.assertNotIn(TOKEN_FILE, call["home_files"])
                self.assertNotIn("token_sha256", call)
                self.assertTrue([f for f in call["home_files"] if f.endswith("hooks.json")])
                self.assertNotIn(SECRET, self.raw())
        self.assertEqual(self.homes_left(), [])


class WindowsWithoutCredential(LoginCase):
    """AC-2"""

    def test_the_token_file_is_used_as_before(self):
        self.platform(True, False)
        self.user_config(BOTH_ON_AGY)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        call = self.run_once()
        self.assertIn(TOKEN_FILE, call["home_files"])
        self.assertIn("token_sha256", call)

    def test_neither_stops_every_entry_naming_both_once(self):
        self.platform(True, False)
        self.user_config(BOTH_ON_AGY)
        self.remove_token()
        self.stops_every_entry(
            "agy is not logged in (%s not found %s); run `agy` once and log in"
            % (self.token(), NO_ENTRY)
        )

    def test_a_session_without_either_stops_before_agy_runs(self):
        self.platform(True, False)
        self.remove_token()
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request())
        self.assertEqual(cm.exception.exit_code, EXIT_ERROR)
        self.assertRegex(
            cm.exception.message,
            r"^agy is not logged in: %s cannot be read \([^)]*\) %s; run `agy` once and log in$"
            % (re.escape(self.token()), re.escape(NO_ENTRY)),
        )
        self.assertEqual(self.sessions(), [])
        self.assertEqual(self.homes_left(), [])


class Elsewhere(LoginCase):
    """AC-3: the token file only; the Credential Manager is never asked"""

    def setUp(self):
        super().setUp()
        self.asked = mock.Mock(return_value=True)
        self.platform(False, self.asked)

    def test_the_file_is_required_and_copied(self):
        self.user_config(BOTH_ON_AGY)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        call = self.run_once()
        self.assertIn(TOKEN_FILE, call["home_files"])
        self.remove_token()
        self.stops_every_entry(
            "agy is not logged in (%s not found); run `agy` once and log in" % self.token()
        )
        with self.assertRaises(Stop) as cm:
            self.engine().run(self.request())
        # round 1 F2: the session's own message is the one it had before this change
        self.assertRegex(
            cm.exception.message,
            r"^agy is not logged in: %s cannot be read \([^)]*\); run `agy` once and log in$"
            % re.escape(self.token()),
        )
        self.asked.assert_not_called()


class TheQuestion(unittest.TestCase):
    """AC-4: only whether the entry exists, and any failure is "no entry" """

    @unittest.skipIf(os.name == "nt", "off Windows")
    def test_off_windows_there_is_no_credential_manager(self):
        self.assertFalse(agy.has_credential(agy.CREDENTIAL_TARGET))

    @unittest.skipUnless(os.name == "nt", "the real Credential Manager")
    def test_a_target_that_does_not_exist(self):
        self.assertFalse(agy.has_credential("revali-test-%s" % uuid.uuid4().hex))

    @unittest.skipUnless(os.name == "nt", "the Windows API")
    def test_a_failure_is_no_entry(self):
        import ctypes

        for error in (OSError("no advapi32"), AttributeError("no CredReadW")):
            with self.subTest(error=error):
                with mock.patch.object(ctypes, "WinDLL", side_effect=error):
                    self.assertFalse(agy.has_credential(agy.CREDENTIAL_TARGET))


class TheSessionsEnvironment(LoginCase):
    """AC-6: HOME and USERPROFILE are the session's own, in a resumed turn too"""

    def test_both_turns(self):
        for windows, credential in ((False, False), (True, True), (True, False)):
            with self.subTest(windows=windows, credential=credential):
                with (
                    mock.patch.object(agy, "ON_WINDOWS", windows),
                    mock.patch.object(agy, "windows_login", lambda c=credential: c),
                ):
                    refused = {"denied_actions": [{"action": "command"}], "step_tokens": [30]}
                    self.agy(refused, {"structured_output": {}, "step_tokens": [10]})
                    before = len(self.sessions())
                    self.engine().run(self.request())
                first, second = self.sessions()[before:]
                for call in (first, second):
                    self.assertTrue(call["home"].startswith(self.temp), call["home"])
                    self.assertEqual(call["userprofile"], call["home"])
                self.assertEqual(first["home"], second["home"])
        self.assertEqual(self.homes_left(), [])
