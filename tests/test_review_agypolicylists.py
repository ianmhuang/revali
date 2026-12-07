"""Review tests for feature/agy-engine-3, the hook's policy (revali/engines/agy_hook.py).

AC-14: a policy whose `may_read`, `hidden`, `may_write` or `shell_allow` is present but is
not a list of strings denies every call, with a reason naming the key; a missing or null
key keeps its meaning. AC-15: a read tool without a path, denied because the workspace is
not among the `may_read` directories, gets a reason of its own.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

from revali.engines import agy_hook
from tests.helpers import rmtree_force

HOOK = os.path.abspath(agy_hook.__file__)
KEYS = ("may_read", "hidden", "may_write", "shell_allow")
CALLS = [
    ("read_file", {"Path": "a.py"}),
    ("list_dir", {"Path": "src"}),
    ("write_file", {"Path": "tests/x.py"}),
    ("run_command", {"CommandLine": "git log"}),
]


class HookCase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali hook "))
        self.addCleanup(rmtree_force, self.tmp)
        self.ws = os.path.join(self.tmp, "repo")
        for name in ("src", "tests"):
            os.makedirs(os.path.join(self.ws, name))
        with open(os.path.join(self.ws, "a.py"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("x = 1\n")
        # a string policy list is read from the directory the hook runs in
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.ws)

    def policy(self, **kw):
        policy = {
            "workspace": self.ws,
            "shell_allow": ["git log"],
            "may_write": [os.path.join(self.ws, "tests")],
            "may_read": [self.ws],
            "hidden": [os.path.join(self.tmp, "session home")],
            "read_only": False,
        }
        for key, value in kw.items():
            if value is MISSING:
                del policy[key]
            else:
                policy[key] = value
        return policy

    def decide(self, name, args, **kw):
        return agy_hook.decide(name, args, self.policy(**kw))


MISSING = object()


class ListsOfStrings(HookCase):
    """AC-14"""

    def test_the_policy_as_revali_writes_it_allows_the_calls(self):
        for name, args in CALLS:
            self.assertEqual(self.decide(name, args), "", name)

    def test_a_key_that_is_not_a_list_of_strings_denies_every_call(self):
        bad_values = [".", self.ws, "git log", "", [self.ws, 3], [None], {"a": "b"}, 7, True]
        for key in KEYS:
            for bad in bad_values:
                for name, args in CALLS + [("finish", {}), ("search_web", {"query": "q"})]:
                    reason = self.decide(name, args, **{key: bad})
                    self.assertTrue(reason, (key, bad, name))
                    if name != "search_web":  # a tool no session has may keep its own reason
                        self.assertIn(key, reason, (key, bad, name))
                        self.assertIn("list", reason, (key, bad, name))

    def test_a_missing_or_null_key_keeps_its_meaning(self):
        outside = os.path.join(self.tmp, "elsewhere.txt")
        for absent in (None, MISSING):
            with self.subTest(absent="null" if absent is None else "missing"):
                # may_read: the workspace
                self.assertEqual(self.decide("read_file", {"Path": "a.py"}, may_read=absent), "")
                self.assertEqual(self.decide("list_dir", {}, may_read=absent), "")
                reason = self.decide("read_file", {"Path": outside}, may_read=absent)
                self.assertIn("outside the repository", reason)
                # hidden: nothing
                for name, args in CALLS:
                    self.assertEqual(self.decide(name, args, hidden=absent), "", name)
                # may_write: nowhere
                reason = self.decide("write_file", {"Path": "tests/x.py"}, may_write=absent)
                self.assertTrue(reason)
                self.assertNotIn("is not a list", reason)
                self.assertEqual(self.decide("read_file", {"Path": "a.py"}, may_write=absent), "")
                # shell_allow: no command
                reason = self.decide("run_command", {"CommandLine": "git log"}, shell_allow=absent)
                self.assertTrue(reason)
                self.assertNotIn("is not a list", reason)
                self.assertEqual(self.decide("read_file", {"Path": "a.py"}, shell_allow=absent), "")

    def test_the_script_denies_and_records_it(self):
        """As agy starts the hook: the policy file as its argument, the call on standard
        input, from the workspace."""
        denials = os.path.join(self.tmp, "denials.jsonl")
        path = os.path.join(self.tmp, "policy.json")
        for key, bad, name, args in (
            ("may_read", ".", "read_file", {"Path": "a.py"}),
            ("may_write", ".", "write_file", {"Path": "tests/x.py"}),
            ("hidden", "x", "list_dir", {"Path": "src"}),
        ):
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(self.policy(denials=denials, **{key: bad}), fh)
            res = subprocess.run(
                [sys.executable, HOOK, path],
                input=json.dumps({"toolCall": {"name": name, "args": args}}),
                capture_output=True,
                text=True,
                encoding="utf-8",
                cwd=self.ws,
                timeout=120,
            )
            answer = json.loads(res.stdout)
            self.assertEqual(answer["decision"], "deny", (key, res.stdout, res.stderr))
            self.assertIn(key, answer["reason"])
        with open(denials, encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual([row["tool"] for row in rows], ["read_file", "write_file", "list_dir"])


class WholeRepositoryReason(HookCase):
    """AC-15"""

    def test_a_read_tool_without_a_path_gets_a_reason_of_its_own(self):
        only_src = [os.path.join(self.ws, "src")]
        for tool in ("list_dir", "grep_search", "find_by_name", "read_file"):
            reason = self.decide(tool, {}, may_read=only_src)
            self.assertTrue(reason, tool)
            self.assertIn("whole repository", reason, tool)
            self.assertIn("may not read", reason, tool)
            self.assertIn("name a path", reason, tool)
            self.assertNotIn("outside the repository", reason, tool)
        # inside what it may read, a path is allowed
        self.assertEqual(self.decide("list_dir", {"Path": "src"}, may_read=only_src), "")
        # with the workspace readable, no path is needed
        self.assertEqual(self.decide("list_dir", {}), "")

    def test_the_reason_for_a_path_outside_the_repository_is_unchanged(self):
        outside = os.path.join(self.tmp, "elsewhere.txt")
        want = "%s is outside the repository; read files there only" % outside
        for may_read in ([self.ws], [os.path.join(self.ws, "src")]):
            reason = self.decide("read_file", {"Path": outside}, may_read=may_read)
            self.assertIn(want, reason)


if __name__ == "__main__":
    unittest.main()
