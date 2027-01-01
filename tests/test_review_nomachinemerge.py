"""Review of feature/requeue-ci-without-machine, AC-5, AC-6 and AC-9 through the command:
`revali merge` with a check that got no machine, its exit code, whether `gh pr merge` ran, and the
record in the branch's logs. The fake gh answers; the branch is made ready once for both merges."""

import os
import unittest

from revali import EXIT_ERROR, EXIT_OK
from tests.helpers import RepoCase, claude_entry, run_cli

CREATED, ENDED = "2027-01-01T11:28:50Z", "2027-01-01T11:43:52Z"


def check(name, bucket, job):
    link = "https://github.example/me/sample/actions/runs/1/job/%d" % job
    return {"name": name, "state": bucket.upper(), "bucket": bucket, "link": link}


class MergeWithoutAMachine(RepoCase):
    def merges(self):
        return [c for c in self.fake_calls("gh") if c["argv"][:2] == ["pr", "merge"]]

    def records(self):
        """The lines in the branch's logs that have both times of the job."""
        logs = os.path.join(self.rdir(), "logs")
        found = []
        for name in os.listdir(logs):
            path = os.path.join(logs, name)
            if os.path.isfile(path):
                with open(path, encoding="utf-8", errors="replace") as fh:
                    found += [line for line in fh if CREATED in line and ENDED in line]
        return found

    def test_held_by_a_named_check_then_merged_without_the_other(self):
        os.environ["REVALI_POLL_SECONDS"] = "0.01"
        lines = '[merge]\nrequired_checks = ["linux"]\nchecks_timeout_min = 0'
        text = self.read("revali.toml")
        self.assertIn("[merge]", text)
        self.write("revali.toml", text.replace("[merge]", lines, 1))
        self.commit_all("merge settings")
        self.claude(claude_entry())
        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_OK, out)

        idle = {
            "status": "completed",
            "conclusion": "cancelled",
            "steps": 0,
            "created_at": CREATED,
            "completed_at": ENDED,
        }
        self.scenario(
            {
                "jobs": {"10": idle, "11": idle},
                "runs": {"1": {"status": "completed", "run_attempt": 1}},
                "checks": [check("linux", "cancel", 10), check("mac", "pass", 11)],
            }
        )
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("linux", out)
        self.assertEqual(self.merges(), [])
        self.assertTrue(any("linux" in line for line in self.records()), self.records())

        self.scenario({"checks": [check("linux", "pass", 10), check("mac", "cancel", 11)]})
        code, out = run_cli(["merge"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(len(self.merges()), 1)
        self.assertRegex(out, r"not verified.*\bmac\b")


if __name__ == "__main__":
    unittest.main()
