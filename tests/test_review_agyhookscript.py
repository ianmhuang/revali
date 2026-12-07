"""Review tests for feature/agy-hook, AC-2 to AC-4: the hook started as a script,
`<python> agy_hook.py <policy.json>` with the call on standard input, from a directory outside
the repository; and what the hook's own test file imports. The script is found by its path, so
nothing of revali is imported here."""

import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest

from tests.helpers import rmtree_force

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(ROOT, "revali", "engines", "agy_hook.py")
HOOK_TESTS = os.path.join(ROOT, "tests", "test_agy_hook.py")


def call(name, args, key="args"):
    return {"toolCall": {"name": name, key: args}}


class ScriptCase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="revali review agyhook "))
        self.addCleanup(rmtree_force, self.tmp)
        self.ws = os.path.join(self.tmp, "repo")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(os.path.join(self.ws, "tests"))
        os.makedirs(self.home)
        self.log = os.path.join(self.home, "denials.jsonl")
        self.policy = {
            "workspace": self.ws,
            "shell_allow": ["git diff", "git log", "git show"],
            "may_write": [os.path.join(self.ws, "tests")],
            "read_only": False,
            "hidden": [self.home],
            "denials": self.log,
        }
        self.policy_path = os.path.join(self.home, "policy.json")
        with open(self.policy_path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(self.policy, fh)

    def write_policy(self, name, **changed):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(dict(self.policy, **changed), fh)
        return path

    def start(self, stdin, policy_path=None, flags=("-I",)):
        """The finished process; the call goes to standard input as UTF-8."""
        if not isinstance(stdin, str):
            stdin = json.dumps(stdin)
        return subprocess.run(
            [sys.executable, *flags, HOOK, policy_path or self.policy_path],
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=self.tmp,
            timeout=120,
        )

    def hook(self, stdin, policy_path=None, flags=("-I",)):
        """The script's answer: its standard output must be one JSON object."""
        res = self.start(stdin, policy_path, flags)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertIsInstance(out, dict, res.stdout)
        return out

    def assertDeny(self, out, what=None):
        self.assertEqual(set(out), {"decision", "reason"}, what)
        self.assertEqual(out["decision"], "deny", what)
        self.assertIsInstance(out["reason"], str, what)
        self.assertNotEqual(out["reason"].strip(), "", what)

    def recorded(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8", newline="") as fh:
            text = fh.read()
        self.assertNotIn("\r", text)
        self.assertTrue(text.endswith("\n"), repr(text))
        return [json.loads(line) for line in text.splitlines()]


class Answers(ScriptCase):
    """AC-2: one JSON object on standard output."""

    def test_an_allowed_call(self):
        for one in (
            call("read_file", {"Path": "src/calc.py"}),
            call("run_command", {"CommandLine": "git diff main...HEAD"}),
            call("write_file", {"Path": "tests/test_review_x.py"}),
        ):
            self.assertEqual(self.hook(one), {"decision": "allow"}, one)
        self.assertEqual(self.recorded(), [])

    def test_a_denied_call_carries_its_reason(self):
        out = self.hook(call("search_web", {"query": "q"}))
        self.assertDeny(out)
        self.assertIn("search_web", out["reason"])
        self.assertDeny(self.hook(call("run_command", {"CommandLine": "git push"})))
        self.assertDeny(self.hook(call("write_file", {"Path": "setup.py"})))
        token = os.path.join(self.home, "login", "token")
        self.assertDeny(self.hook(call("read_file", {"Path": token})))

    def test_parameters_in_place_of_args(self):
        allowed = call("write_file", {"Path": "tests/test_review_x.py"}, key="parameters")
        self.assertEqual(self.hook(allowed), {"decision": "allow"})
        allowed = call("run_command", {"CommandLine": "git log -3"}, key="parameters")
        self.assertEqual(self.hook(allowed), {"decision": "allow"})
        # the parameters are read, not skipped: the same tools with other values are denied
        self.assertDeny(self.hook(call("write_file", {"Path": "setup.py"}, key="parameters")))
        denied = call("run_command", {"CommandLine": "git push"}, key="parameters")
        self.assertDeny(self.hook(denied))
        hidden = call("read_file", {"Path": "../home/policy.json"}, key="parameters")
        self.assertDeny(self.hook(hidden))

    def test_every_denial_is_one_json_line_in_the_policys_file(self):
        first = self.hook(call("search_web", {"query": "q"}))
        self.assertEqual(self.hook(call("read_file", {"Path": "a.py"})), {"decision": "allow"})
        second = self.hook(call("run_command", {"CommandLine": "git push"}))
        third = self.hook(call("edit_file", {"Path": "setup.py"}, key="parameters"))
        rows = self.recorded()
        self.assertEqual(
            [row.get("tool") for row in rows], ["search_web", "run_command", "edit_file"]
        )
        self.assertEqual(
            [row.get("reason") for row in rows],
            [first["reason"], second["reason"], third["reason"]],
        )

    def test_the_file_named_by_the_policy_is_the_one_written(self):
        other = os.path.join(self.tmp, "elsewhere.jsonl")
        path = self.write_policy("policy2.json", denials=other)
        self.assertDeny(self.hook(call("search_web", {}), path))
        self.assertFalse(os.path.exists(self.log))
        with open(other, encoding="utf-8", newline="") as fh:
            rows = [json.loads(line) for line in fh.read().splitlines()]
        self.assertEqual([row["tool"] for row in rows], ["search_web"])


class NeverAnAllow(ScriptCase):
    """AC-2: without a policy or without a call the answer is a denial."""

    def test_a_missing_policy_file(self):
        missing = os.path.join(self.tmp, "none.json")
        for one in (
            call("read_file", {"Path": "a.py"}),
            call("finish", {}),
            call("run_command", {"CommandLine": "git diff"}),
        ):
            self.assertDeny(self.hook(one, missing), one)

    def test_a_policy_file_that_is_not_json(self):
        for text in ("", "{not json", "workspace = 1\n"):
            broken = os.path.join(self.tmp, "broken.json")
            with open(broken, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            for one in (call("read_file", {"Path": "a.py"}), call("finish", {})):
                self.assertDeny(self.hook(one, broken), (text, one))

    def test_standard_input_that_is_not_json(self):
        for stdin in ("", "not json", '{"toolCall": {"name": "read_file", '):
            self.assertDeny(self.hook(stdin), stdin)
        self.assertEqual(len(self.recorded()), 3)


class StillADecision(ScriptCase):
    """AC-2 after round 1 (F2, F5, F6): the inputs that ended without an answer, or with one
    for another path than the call's, now give one JSON object, and it is a denial."""

    def test_a_policy_that_is_json_but_not_an_object(self):
        odd = os.path.join(self.tmp, "odd.json")
        for text in ("[1]", '"x"', "3", "null", "true", "[]"):
            with open(odd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            for one in (call("read_file", {"Path": "a.py"}), call("finish", {})):
                self.assertDeny(self.hook(one, odd), (text, one))

    def test_a_nul_in_a_path(self):
        path = "tests/t" + chr(0) + ".py"
        for tool in ("read_file", "write_file"):
            self.assertDeny(self.hook(call(tool, {"Path": path})), tool)
        self.assertEqual([row["tool"] for row in self.recorded()], ["read_file", "write_file"])

    def test_the_call_is_read_as_utf8(self):
        # raw UTF-8 on standard input, not JSON escapes. On Windows `-X utf8=0` keeps Python
        # out of UTF-8 mode, so the code page would decode the call if the hook let it
        variants = [("-I",)]
        if os.name == "nt":
            variants.append(("-I", "-X", "utf8=0"))
        policy = self.write_policy(
            "policy-utf8.json",
            hidden=[os.path.join(self.tmp, "höme")],
            may_write=[os.path.join(self.ws, "tests ü")],
        )
        read = json.dumps(call("read_file", {"Path": "../höme/token"}), ensure_ascii=False)
        write = json.dumps(call("write_file", {"Path": "tests ü/t.py"}), ensure_ascii=False)
        self.assertIn("ö", read)
        for flags in variants:
            self.assertDeny(self.hook(read, policy, flags), flags)
            self.assertEqual(self.hook(write, policy, flags), {"decision": "allow"}, flags)

    def test_a_denial_the_log_cannot_take(self):
        log = os.path.join(self.tmp, "no such dir", "denials.jsonl")
        policy = self.write_policy("policy-nolog.json", denials=log)
        res = self.start(call("search_web", {"query": "q"}), policy)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertDeny(json.loads(res.stdout))
        # the engine cannot see this denial in the log, so the script says so
        self.assertNotEqual(res.stderr.strip(), "")
        self.assertFalse(os.path.exists(log))


class RoundTwo(ScriptCase):
    """AC-2 after round 2 (F8, F7): a call the script cannot read is still answered."""

    def test_a_call_nested_too_deep_to_parse(self):
        nested = "[" * 100000 + "]" * 100000
        stdin = '{"toolCall": {"name": "read_file", "args": {"Path": %s}}}' % nested
        self.assertDeny(self.hook(stdin))
        self.assertEqual(len(self.recorded()), 1)

    def test_a_command_in_the_session_home(self):
        line = "git diff token policy.json"
        self.assertEqual(
            self.hook(call("run_command", {"CommandLine": line})), {"decision": "allow"}
        )
        out = self.hook(call("run_command", {"CommandLine": line, "Cwd": self.home}))
        self.assertDeny(out)
        self.assertEqual([row["tool"] for row in self.recorded()], ["run_command"])


class RoundThree(ScriptCase):
    """AC-2 after round 3 (F9): a device spelling of a hidden path is answered with a
    denial and recorded, whether the hook can tell where it leads or not."""

    @unittest.skipUnless(os.name == "nt", "a device path is a Windows spelling")
    def test_a_device_path_to_the_session_home(self):
        # the policy file exists in the session home; the token does not
        token = os.path.join(self.home, "login", "token")
        paths = ["\\\\?\\" + self.policy_path, "\\\\?\\" + token, "\\\\.\\" + self.policy_path]
        for path in paths:
            self.assertDeny(self.hook(call("read_file", {"Path": path})), path)
        self.assertEqual([row["tool"] for row in self.recorded()], ["read_file"] * len(paths))
        self.assertEqual(self.hook(call("read_file", {"Path": "a.py"})), {"decision": "allow"})


class PlainScript(ScriptCase):
    """AC-3: standard library only, nothing from revali."""

    def test_isolated_and_without_site_packages(self):
        # -I: no script directory, no current directory and no PYTHONPATH on sys.path, so
        # revali cannot be imported from outside the repository; -S: no site-packages, so a
        # third-party package cannot be imported either. The working directory is the
        # temporary one.
        flags = ("-I", "-S")
        allowed = self.hook(call("list_dir", {"Path": "."}), flags=flags)
        self.assertEqual(allowed, {"decision": "allow"})
        self.assertDeny(self.hook(call("invoke_subagent", {}), flags=flags))
        self.assertDeny(self.hook(call("write_file", {"Path": "setup.py"}), flags=flags))
        self.assertEqual(len(self.recorded()), 2)


class OwnTestFile(unittest.TestCase):
    """AC-4: the hook's tests are a file of their own that uses no engine code."""

    def test_it_imports_nothing_of_revali_but_the_hook(self):
        with open(HOOK_TESTS, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, "a relative import")
                names.update("%s.%s" % (node.module, alias.name) for alias in node.names)
        of_revali = {n for n in names if n == "revali" or n.startswith("revali.")}
        self.assertTrue(of_revali, "the file does not import the hook")
        for name in sorted(of_revali):
            self.assertTrue(
                name == "revali.engines.agy_hook" or name.startswith("revali.engines.agy_hook."),
                name,
            )


if __name__ == "__main__":
    unittest.main()
