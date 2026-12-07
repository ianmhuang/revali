"""Review tests for feature/agy-read-limits, AC-2 and AC-3: what the agy hook lets a
file-reading tool read. AC-2: only inside the `may_read` directories, which are the workspace
alone when the policy has no such key. AC-3: not a directory that holds a `hidden` one, since
a search rooted there would walk into it. Black box: `agy_hook.decide` over a temporary
workspace and session home, and the script started the way agy starts it; nothing is read."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from revali.engines import agy_hook
from tests.helpers import rmtree_force

HOOK = os.path.abspath(agy_hook.__file__)
FILE_TOOLS = ("read_file", "view_file", "list_dir", "grep_search", "find_by_name")
SEARCH_TOOLS = ("list_dir", "grep_search", "find_by_name")


class LimitCase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali review readlimits "))
        self.addCleanup(rmtree_force, self.tmp)
        self.ws = os.path.join(self.tmp, "repo")
        self.home = os.path.join(self.tmp, "home")
        for folder in ("src", "tests"):
            os.makedirs(os.path.join(self.ws, folder))
        os.makedirs(self.home)
        self.log = os.path.join(self.home, "denials.jsonl")
        # as the hook's policy was before this change: no `may_read`
        self.policy = {
            "workspace": self.ws,
            "shell_allow": ["git diff", "git log", "git show"],
            "may_write": [os.path.join(self.ws, "tests")],
            "read_only": False,
            "hidden": [self.home],
            "denials": self.log,
        }

    def decide(self, name, args, **changed):
        reason = agy_hook.decide(name, args, dict(self.policy, **changed))
        self.assertIsInstance(reason, str)
        return reason

    def assertAllowed(self, reason, what=None):
        self.assertEqual(reason, "", what)

    def assertDenied(self, reason, what=None):
        self.assertNotEqual(reason.strip(), "", what)

    def policies(self):
        """The policies under which a session reads the workspace alone."""
        return (
            ("no may_read key", {}),
            ("may_read is the workspace", {"may_read": [self.ws]}),
            ("read-only session", {"may_read": [self.ws], "read_only": True}),
        )


class ReadsStayInTheWorkspace(LimitCase):
    """AC-2"""

    def test_a_path_outside_the_workspace_is_denied_with_a_reason_that_names_it(self):
        paths = (
            os.path.join(self.tmp, "other-repo", "x"),
            "../other-repo/x",
            "tests/../../other-repo/x.py",
            "./../other-repo",
            os.path.join(self.ws, "..", "other-repo", "x"),
            # a sibling whose name starts with the workspace's
            os.path.join(self.tmp, "repo-old", "x.py"),
            "../repo-old/x.py",
            os.path.join(os.path.abspath(os.sep), "etc", "passwd"),
            os.path.join(os.path.expanduser("~"), ".ssh", "id_rsa"),
        )
        for label, changed in self.policies():
            for tool in FILE_TOOLS:
                for path in paths:
                    reason = self.decide(tool, {"Path": path}, **changed)
                    self.assertDenied(reason, (label, tool, path))
                    self.assertIn(path, reason, (label, tool))

    def test_the_home_directory_spelled_with_a_tilde(self):
        for tool in FILE_TOOLS:
            reason = self.decide(tool, {"Path": "~/.ssh/id_rsa"})
            self.assertDenied(reason, tool)
            self.assertIn("~/.ssh/id_rsa", reason, tool)

    def test_a_path_inside_the_workspace_is_allowed(self):
        paths = (
            "src/x.py",
            "./src/x.py",
            "tests/../src/x.py",
            ".",
            "src",
            self.ws,
            os.path.join(self.ws, "a", "b.py"),
        )
        for label, changed in self.policies():
            for tool in FILE_TOOLS:
                for path in paths:
                    self.assertAllowed(
                        self.decide(tool, {"Path": path}, **changed), (label, tool, path)
                    )

    def test_a_read_tool_without_a_path_stays_allowed(self):
        for label, changed in self.policies():
            for tool in FILE_TOOLS:
                for args in ({}, {"Query": "TODO"}):
                    self.assertAllowed(self.decide(tool, args, **changed), (label, tool, args))
            self.assertAllowed(self.decide("finish", {}, **changed), label)

    def test_another_argument_that_names_a_location_is_limited_too(self):
        outside = os.path.join(self.tmp, "other-repo", "x")
        for args in (
            {"Path": "src/x.py", "AbsolutePath": outside},
            {"SearchDirectory": "../other-repo", "Path": "src"},
        ):
            self.assertDenied(self.decide("grep_search", args), args)

    def test_every_may_read_directory_may_be_read(self):
        extra = os.path.join(self.tmp, "extra")
        changed = {"may_read": [self.ws, extra]}
        for path in (os.path.join(extra, "x"), "../extra/x", extra, "src/x.py", self.ws):
            self.assertAllowed(self.decide("read_file", {"Path": path}, **changed), path)
        for path in (os.path.join(self.tmp, "other", "x"), "../other/x", "../extra-old/x"):
            reason = self.decide("read_file", {"Path": path}, **changed)
            self.assertDenied(reason, path)
            self.assertIn(path, reason)
        # only under the policy that names it
        self.assertDenied(self.decide("read_file", {"Path": os.path.join(extra, "x")}))

    def test_what_may_read_does_not_name_is_not_read(self):
        # the workspace is readable when the key is missing, not on top of what the key lists
        changed = {"may_read": [os.path.join(self.ws, "src")]}
        self.assertAllowed(self.decide("read_file", {"Path": "src/x.py"}, **changed))
        reason = self.decide("read_file", {"Path": "tests/t.py"}, **changed)
        self.assertDenied(reason)
        self.assertIn("tests/t.py", reason)

    def test_a_path_is_resolved_before_it_is_checked(self):
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        out_link = os.path.join(self.ws, "out")
        in_link = os.path.join(self.ws, "inner")
        try:
            os.symlink(outside, out_link, target_is_directory=True)
            os.symlink(os.path.join(self.ws, "src"), in_link, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest("no symbolic link here: %s" % exc)
        for tool in ("read_file", "list_dir", "grep_search"):
            for path in ("out", "out/secret.txt", os.path.join(out_link, "secret.txt")):
                self.assertDenied(self.decide(tool, {"Path": path}), (tool, path))
            # a link that stays inside the workspace still reads
            self.assertAllowed(self.decide(tool, {"Path": "inner/x.py"}), tool)

    @unittest.skipUnless(os.name == "nt", "Windows ignores case in file names")
    def test_the_workspace_in_another_case_is_still_the_workspace(self):
        path = os.path.join(self.ws.upper(), "src", "x.py")
        self.assertAllowed(self.decide("read_file", {"Path": path}))


class RootsThatHoldAHiddenDirectory(LimitCase):
    """AC-3"""

    def above(self):
        """A session whose workspace, which it may read, is the directory above its home."""
        return {"workspace": self.tmp, "may_read": [self.tmp]}

    def test_a_root_above_the_session_home_is_denied_though_it_may_be_read(self):
        for tool in FILE_TOOLS:
            for path in (self.tmp, ".", "repo/..", "home/..", self.tmp + os.sep):
                reason = self.decide(tool, {"Path": path}, **self.above())
                self.assertDenied(reason, (tool, path))

    def test_a_search_without_a_path_is_rooted_at_the_workspace(self):
        for tool in SEARCH_TOOLS:
            self.assertDenied(self.decide(tool, {}, **self.above()), tool)
            self.assertDenied(self.decide(tool, {"Query": "token"}, **self.above()), tool)

    def test_finish_reads_nothing_so_no_root_is_checked_for_it(self):
        """Round 1 F1: `finish` carries no path and reads no file, so it stays allowed under
        the policies that deny a file tool without a path."""
        for changed in (
            self.above(),
            {"hidden": [self.home, os.path.join(self.ws, "private")]},
            {"may_read": [os.path.join(self.tmp, "elsewhere")]},
        ):
            self.assertAllowed(self.decide("finish", {}, **changed), changed)
            self.assertAllowed(self.decide("finish", {"Summary": "done"}, **changed), changed)
            for tool in SEARCH_TOOLS:
                self.assertDenied(self.decide(tool, {}, **changed), (tool, changed))

    def test_a_root_beside_the_session_home_is_allowed(self):
        for tool in FILE_TOOLS:
            for path in ("repo", self.ws, "repo/src", "repo/src/x.py", "notes.txt"):
                reason = self.decide(tool, {"Path": path}, **self.above())
                self.assertAllowed(reason, (tool, path))

    def test_a_readable_directory_above_the_session_home(self):
        # as the system's temporary directory would be: readable, and an ancestor of the home
        changed = {"may_read": [self.ws, self.tmp]}
        for tool in SEARCH_TOOLS:
            for path in (self.tmp, "..", "src/../.."):
                self.assertDenied(self.decide(tool, {"Path": path}, **changed), (tool, path))
            for args in ({"Path": "."}, {"Path": "src"}, {"Path": "../other"}, {}):
                self.assertAllowed(self.decide(tool, args, **changed), (tool, args))

    def test_every_ancestor_of_a_hidden_directory_counts(self):
        deep = os.path.join(self.tmp, "a", "b", "home")
        changed = dict(self.above(), hidden=[deep])
        for tool in SEARCH_TOOLS:
            for path in (".", "a", "a/b", os.path.join(self.tmp, "a")):
                self.assertDenied(self.decide(tool, {"Path": path}, **changed), (tool, path))
            for path in ("a/c", "a/b/other", "a/b/home-old", "repo"):
                self.assertAllowed(self.decide(tool, {"Path": path}, **changed), (tool, path))

    def test_every_hidden_directory_counts(self):
        private = os.path.join(self.ws, "pkg", "private")
        for hidden in ([self.home, private], [private, self.home]):
            for tool in SEARCH_TOOLS:
                for path in (".", "pkg", "pkg/private", "pkg/private/key", self.ws):
                    reason = self.decide(tool, {"Path": path}, hidden=hidden)
                    self.assertDenied(reason, (tool, path))
                for path in ("src", "pkg/public", "pkg/private-notes"):
                    reason = self.decide(tool, {"Path": path}, hidden=hidden)
                    self.assertAllowed(reason, (tool, path))
        # only under the policy that hides it
        self.assertAllowed(self.decide("list_dir", {"Path": "pkg"}))

    def test_a_workspace_beside_the_session_home_is_searched_as_before(self):
        for tool in SEARCH_TOOLS:
            for args in ({}, {"Path": "."}, {"Path": self.ws}, {"Path": "tests/.."}):
                self.assertAllowed(self.decide(tool, args), (tool, args))

    def test_a_hidden_directory_that_cannot_be_compared_is_a_denial(self):
        """A path that cannot be resolved raises ValueError; whether a root holds the hidden
        directory cannot be told then, whatever the root."""
        real = os.path.realpath
        home = os.path.normcase(self.home)

        def realpath(path, *args, **kw):
            if os.path.normcase(os.path.normpath(os.fspath(path))) == home:
                raise ValueError("a character the file system cannot take")
            return real(path, *args, **kw)

        with mock.patch.object(agy_hook.os.path, "realpath", side_effect=realpath):
            for tool in SEARCH_TOOLS:
                self.assertDenied(self.decide(tool, {"Path": "."}), tool)
                self.assertDenied(self.decide(tool, {"Path": "."}, **self.above()), tool)

    @unittest.skipUnless(os.name == "nt", "a device path is a Windows spelling")
    def test_a_device_spelling_of_a_root_above_the_session_home(self):
        for prefix in ("\\\\?\\", "//?/"):
            for tool in SEARCH_TOOLS:
                reason = self.decide(tool, {"Path": prefix + self.tmp}, **self.above())
                self.assertDenied(reason, (tool, prefix))


class TheScript(LimitCase):
    """AC-2 and AC-3 through the script, as agy starts it: `<python> agy_hook.py <policy>`
    with the call on standard input."""

    def hook(self, name, args, **changed):
        policy_path = os.path.join(self.home, "policy.json")
        with open(policy_path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(dict(self.policy, **changed), fh)
        res = subprocess.run(
            [sys.executable, "-I", HOOK, policy_path],
            input=json.dumps({"toolCall": {"name": name, "args": args}}),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=self.tmp,
            timeout=120,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertIsInstance(out, dict, res.stdout)
        return out

    def recorded(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8", newline="") as fh:
            return [json.loads(line) for line in fh.read().splitlines()]

    def test_a_read_outside_the_workspace_is_denied_and_recorded(self):
        for changed in ({}, {"may_read": [self.ws]}):
            out = self.hook("read_file", {"Path": "../other-repo/x.py"}, **changed)
            self.assertEqual(out.get("decision"), "deny", changed)
            self.assertIn("../other-repo/x.py", out.get("reason", ""), changed)
            allowed = self.hook("read_file", {"Path": "src/x.py"}, **changed)
            self.assertEqual(allowed, {"decision": "allow"}, changed)
            self.assertEqual(self.hook("list_dir", {}, **changed), {"decision": "allow"})
        rows = self.recorded()
        self.assertEqual([row["tool"] for row in rows], ["read_file", "read_file"])
        self.assertIn("../other-repo/x.py", rows[0]["reason"])

    def test_a_search_rooted_above_the_session_home_is_denied_and_recorded(self):
        above = {"workspace": self.tmp, "may_read": [self.tmp]}
        out = self.hook("grep_search", {"Path": ".", "Query": "token"}, **above)
        self.assertEqual(out.get("decision"), "deny")
        self.assertNotEqual(out.get("reason", "").strip(), "")
        allowed = self.hook("grep_search", {"Path": "repo", "Query": "token"}, **above)
        self.assertEqual(allowed, {"decision": "allow"})
        self.assertEqual([row["tool"] for row in self.recorded()], ["grep_search"])


if __name__ == "__main__":
    unittest.main()
