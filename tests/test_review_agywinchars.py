"""Review tests for feature/agy-windows-login AC-5: the characters a command line may hold on
Windows, in the hook and in the tool policy above the prompt.

The hook's Windows set is played with `agy_hook.SHELL_CHARS = agy_hook.WINDOWS_CHARS`, so the
tests run on every platform; on Windows the script is also started the way agy starts it.
`^` and `%` pass (`git log --format=%h -3 HEAD^`), `@` and `,` stay refused, the policy names
`@` and `,` as refused and no longer `^` and `%`, and PROMPT_VERSION is at least 27.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from revali import PROMPT_VERSION
from revali.engines import agy_hook
from tests.helpers import rmtree_force
from tests.test_review_agysession import BODY, AgyCase, content

HOOK = os.path.abspath(agy_hook.__file__)
PASS = (
    "git log --format=%h -3 HEAD^",
    "git show HEAD^",
    "git log --format=%H -1",
    "git diff HEAD^ HEAD -- src",
)
REFUSED = (
    "git diff @a",
    "git show HEAD@1",
    "git diff a.py,b.py",
    "git log --format=%h,%an -3",
)


def refused_list(text):
    """The clause of the policy that ends on "refused", in its sentence about commands:
    "(`HEAD~1` works; `@`, `,` are refused)" gives " `@`, `,` are "."""
    found = re.search(r"([^;(]*)\brefused\b", text)
    return found.group(1) if found else ""


class HookCase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali review winchars "))
        self.addCleanup(rmtree_force, self.tmp)
        self.ws = os.path.join(self.tmp, "repo")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(os.path.join(self.ws, "src"))
        os.makedirs(self.home)
        self.policy = {
            "workspace": self.ws,
            "shell_allow": ["git diff", "git log", "git show"],
            "may_write": [os.path.join(self.ws, "tests")],
            "may_read": [self.ws],
            "read_only": False,
            "hidden": [self.home],
            "denials": os.path.join(self.home, "denials.jsonl"),
        }


class WindowsSet(HookCase):
    """AC-5: what the hook decides with the Windows characters"""

    def decide(self, line):
        with mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.WINDOWS_CHARS):
            return agy_hook.decide("run_command", {"CommandLine": line}, self.policy)

    def test_caret_and_percent_pass(self):
        for line in PASS:
            self.assertEqual(self.decide(line), "", line)

    def test_at_and_comma_stay_refused(self):
        for line in REFUSED:
            reason = self.decide(line)
            self.assertIsInstance(reason, str, line)
            self.assertNotEqual(reason.strip(), "", line)


@unittest.skipUnless(os.sep == "\\", "the script takes the Windows set on Windows only")
class ScriptOnWindows(HookCase):
    """AC-5: the script as agy starts it, on the platform itself"""

    def hook(self, line):
        policy_path = os.path.join(self.home, "policy.json")
        with open(policy_path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(self.policy, fh)
        res = subprocess.run(
            [sys.executable, "-I", HOOK, policy_path],
            input=json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": line}}}),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=self.tmp,
            timeout=120,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)

    def test_caret_and_percent_pass(self):
        for line in PASS:
            self.assertEqual(self.hook(line), {"decision": "allow"}, line)

    def test_at_and_comma_stay_refused(self):
        for line in REFUSED:
            self.assertEqual(self.hook(line).get("decision"), "deny", line)


class PolicyOnWindows(AgyCase):
    """AC-5: the tool policy at the top of the prompt, with the Windows characters"""

    def policy_text(self):
        with mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.WINDOWS_CHARS):
            self.run_session({"structured_output": {}, "step_tokens": [10]})
        text = content(self.sessions()[-1])
        self.assertTrue(text.endswith(BODY), text[-200:])
        return text[: -len(BODY)]

    def test_it_names_at_and_comma_as_refused_and_no_longer_caret_and_percent(self):
        text = self.policy_text()
        clause = refused_list(text)
        for char in "@,":
            self.assertIn("`%s`" % char, clause, text)
        for char in "^%":
            self.assertNotIn("`%s`" % char, clause, text)
            # they are named among what a command may hold instead
            self.assertIn("`%s`" % char, text)
        self.assertIn("HEAD~1", text)

    def test_what_it_calls_refused_is_what_the_hook_refuses(self):
        text = self.policy_text()
        clause = refused_list(text)
        policy = {"workspace": self.repo, "shell_allow": ["git log"], "may_read": [self.repo]}
        with mock.patch.object(agy_hook, "SHELL_CHARS", agy_hook.WINDOWS_CHARS):
            refuses = [
                char
                for char in "^@,%"
                if agy_hook.decide("run_command", {"CommandLine": "git log a%sb" % char}, policy)
            ]
        self.assertEqual(refuses, list("@,"))
        self.assertEqual([c for c in "^@,%" if "`%s`" % c in clause], refuses)

    def test_the_prompt_version_moved(self):
        self.assertGreaterEqual(int(PROMPT_VERSION), 27)


if __name__ == "__main__":
    unittest.main()
