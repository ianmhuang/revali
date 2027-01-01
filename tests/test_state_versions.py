"""The version fields of state.json and of a round's files after revali was upgraded between
two rounds (M3.95)."""

import json
import os
import tempfile
import unittest

from revali import EXIT_ACTION, EXIT_OK, PROMPT_VERSION, VERSION
from revali.state import STATE_VERSION, State
from tests.helpers import RepoCase, approve_response, claude_entry, rmtree_force, run_cli
from tests.test_pipeline import finding

OLD = {"revali_version": "0.0.1", "prompt_version": "1"}


class Saved(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="revali state ")
        self.addCleanup(rmtree_force, self.dir)

    def raw(self):
        with open(State.path(self.dir), encoding="utf-8") as fh:
            return json.load(fh)

    def test_a_save_names_the_running_revali(self):
        for version in (7, STATE_VERSION):
            with self.subTest(version=version):
                with open(State.path(self.dir), "w", encoding="utf-8") as fh:
                    json.dump(dict(OLD, version=version, branch="feature/mul", fixes=1), fh)
                state = State.load(self.dir)
                self.assertEqual(state.prompt_version, "1")  # loading alone changes nothing
                self.assertEqual(self.raw()["prompt_version"], "1")
                state.save(self.dir)
                raw = self.raw()
                self.assertEqual(raw["revali_version"], VERSION)
                self.assertEqual(raw["prompt_version"], PROMPT_VERSION)
                self.assertEqual(raw["version"], STATE_VERSION)
                self.assertEqual((raw["branch"], raw["fixes"]), ("feature/mul", 1))


class Round(RepoCase):
    def read_bytes(self, name):
        with open(os.path.join(self.rdir(), name), "rb") as fh:
            return fh.read()

    def meta(self, n):
        return json.loads(self.read_bytes("review-%d.json" % n))["meta"]["prompt_version"]

    def header(self, n):
        lines = self.read_bytes("review-%d.md" % n).decode("utf-8").splitlines()
        return [ln.split(": ")[1] for ln in lines if ln.startswith("prompt_version: ")]

    def age(self, name, change):
        path = os.path.join(self.rdir(), name)
        with open(path, encoding="utf-8", newline="") as fh:
            text = change(fh.read())
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)

    def test_the_second_round_names_the_revali_that_ran_it(self):
        refused = approve_response(verdict="CHANGES_REQUESTED", findings=[finding()])
        second = approve_response(
            previous_findings=[{"id": "F1", "status": "resolved", "note": "ok"}]
        )
        self.claude(claude_entry(refused))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)
        # as an older revali would have left the first round
        self.age("state.json", lambda text: json.dumps(dict(json.loads(text), **OLD)))
        now = "prompt_version: %s\n" % PROMPT_VERSION
        self.age("review-1.md", lambda text: text.replace(now, "prompt_version: 1\n"))
        first = (self.read_bytes("review-1.md"), self.read_bytes("review-1.json"))
        self.assertEqual(self.header(1), ["1"])
        self.write("src/more.py", "X = 1\n")
        self.commit_all("fix")
        self.claude(claude_entry(second))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.header(2), [PROMPT_VERSION])
        self.assertEqual(self.meta(2), PROMPT_VERSION)
        self.assertEqual((self.read_bytes("review-1.md"), self.read_bytes("review-1.json")), first)
        self.assertEqual(State.load(self.rdir()).prompt_version, PROMPT_VERSION)


if __name__ == "__main__":
    unittest.main()
