"""After revali was upgraded between two rounds, the later round's files name the prompt version
that ran it (AC-6), and state.json names the revali that wrote it last (AC-7)."""

import json
import os
import tempfile
import unittest

from revali import EXIT_ACTION, EXIT_OK, PROMPT_VERSION, STATE_VERSION, VERSION
from revali.state import State
from tests.helpers import RepoCase, approve_response, claude_entry, rmtree_force, run_cli

OLDER = {"version": 12, "revali_version": "0.0.7", "prompt_version": "7"}
FINDING = {
    "id": "F1",
    "file": "src/calc.py",
    "line": 3,
    "severity": "high",
    "kind": "correctness",
    "text": "mul ignores negative numbers",
    "suggestion": "handle them",
}


def read_json(path):
    with open(path, "r", encoding="utf-8", newline="") as fh:
        return json.load(fh)


def write_json(path, data):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh)


class AnUpgradeBetweenRounds(RepoCase):
    def contents(self, *names):
        found = []
        for name in names:
            with open(os.path.join(self.rdir(), name), "rb") as fh:
                found.append(fh.read())
        return found

    def test_the_later_round_names_its_own_prompt_version(self):
        self.claude(claude_entry(approve_response(verdict="CHANGES_REQUESTED", findings=[FINDING])))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)
        # the state as an older revali, with the layout before `tokens`, would have left it
        path = State.path(self.rdir())
        data = dict(read_json(path), **OLDER)
        del data["tokens"]
        write_json(path, data)
        first = self.contents("review-1.md", "review-1.json")

        self.write("src/more.py", "X = 1\n")
        self.commit_all("fix")
        resolved = [{"id": "F1", "status": "resolved", "note": "handled"}]
        self.claude(claude_entry(approve_response(previous_findings=resolved)))
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)

        text = self.contents("review-2.md")[0].decode("utf-8")
        header = [ln for ln in text.splitlines() if ln.startswith("prompt_version:")]
        self.assertEqual(header, ["prompt_version: %s" % PROMPT_VERSION])
        meta = read_json(os.path.join(self.rdir(), "review-2.json"))["meta"]
        self.assertEqual(meta["prompt_version"], PROMPT_VERSION)
        self.assertEqual(self.contents("review-1.md", "review-1.json"), first)
        state = read_json(path)
        self.assertEqual(state["prompt_version"], PROMPT_VERSION)
        self.assertEqual(state["revali_version"], VERSION)
        self.assertEqual(len(state["rounds"]), 2)


class EverySave(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="revali state ")
        self.addCleanup(rmtree_force, self.dir)

    def older(self, **fields):
        write_json(State.path(self.dir), dict(OLDER, branch="feature/mul", fixes=2, **fields))
        return State.load(self.dir)

    def assert_written_by_this_revali(self):
        raw = read_json(State.path(self.dir))
        self.assertEqual(
            (raw["version"], raw["revali_version"], raw["prompt_version"]),
            (STATE_VERSION, VERSION, PROMPT_VERSION),
        )
        self.assertEqual((raw["branch"], raw["fixes"]), ("feature/mul", 2))

    def test_save(self):
        self.older().save(self.dir)
        self.assert_written_by_this_revali()

    def test_a_change_of_stage(self):
        self.older().set_stage(self.dir, "stopped", "stopped by the user", 1)
        self.assert_written_by_this_revali()

    def test_a_second_save_after_the_fields_were_changed(self):
        state = self.older()
        state.save(self.dir)
        state.prompt_version, state.revali_version = "7", "0.0.7"
        state.save(self.dir)
        self.assert_written_by_this_revali()
