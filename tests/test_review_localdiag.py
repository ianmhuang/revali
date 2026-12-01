"""Reviewer acceptance tests for fix/local-merged-output, AC-3 and AC-5.

AC-3: a failed `local` step writes 300 lines to standard error and then one line to standard
output; the diagnosis prompt's "Output of the failed step (last 200 lines)" contains that
last line. The whole pipeline runs on the real local runner (a worktree of the fixture
repository, a child Python as `new_test`). On the base branch the step's text is standard
output followed by standard error, so the 200 lines are warnings 100 to 299 and the summary
line is gone. AC-5: PROMPT_VERSION is 21 or later."""

import unittest

from revali import EXIT_ACTION, PROMPT_VERSION
from tests.fixtures.make_sample_repo import LOCAL_NEW_TEST, PY, toml_str
from tests.helpers import RepoCase, claude_entry, run_cli

RDIR = ".revali/feature__mul"
PROMPT = RDIR + "/logs/prompt-diagnose-1.md"
STEP_LOG = RDIR + "/logs/validate-r1-new_test.log"
HEADING = "## Output of the failed step (last 200 lines)"
NEXT_HEADING = "## The same test files on the base branch"
WARNINGS = 300
SUMMARY = "RESULT: 1 failed, 0 passed [printed last, on standard output]"

# 300 flushed lines on standard error, then the summary on standard output; exit 1 is "the
# tests ran and one failed", which the smoke run leaves to validation
LOUD = """import sys

for i in range(%d):
    print("warning %%03d on stderr" %% i, file=sys.stderr, flush=True)
print(%r, flush=True)
sys.exit(1)
""" % (WARNINGS, SUMMARY)


def warning(i):
    return "warning %03d on stderr" % i


def diagnosis():
    return {
        "summary": "the new test fails.",
        "cause": "code",
        "introduced_by": "unknown",
        "failures": [
            {
                "test": "loud.py",
                "cause": "code",
                "introduced_by": "unknown",
                "note": "one failure",
            }
        ],
        "recommendation": "fix the failure",
    }


class SummaryAfterLongStderr(RepoCase):
    """AC-3"""

    def test_the_last_stdout_line_is_in_the_diagnosis_prompt(self):
        self.use_real_local_runner()
        self.write("loud.py", LOUD)
        before = self.read("revali.toml")
        after = before.replace(
            "new_test = %s" % toml_str(LOCAL_NEW_TEST),
            "new_test = %s" % toml_str(PY + " loud.py"),
        )
        self.assertNotEqual(before, after)  # the fixture's line was found
        self.write("revali.toml", after)
        self.commit_all("a loud new_test")
        self.claude(claude_entry(), claude_entry(diagnosis(), write_tests=False))

        code, out = run_cli(["run", "--foreground"])
        self.assertEqual(code, EXIT_ACTION, out)

        prompt = self.read(PROMPT)
        self.assertIn(HEADING, prompt)
        section = prompt.split(HEADING)[1].split(NEXT_HEADING)[0]
        self.assertIn(SUMMARY, section)
        # the 200 lines are the last the step printed: 199 warnings, then the summary
        shown = [ln for ln in section.splitlines() if ln.strip() and ln.strip() != "```"]
        self.assertEqual(shown[-1], SUMMARY)
        self.assertEqual(len(shown), 200, shown[:3])
        self.assertEqual(shown[0], warning(WARNINGS - 199))
        self.assertEqual(shown[-2], warning(WARNINGS - 1))
        self.assertNotIn(warning(WARNINGS - 200), section)

        # the diagnosis session was sent that prompt
        sent = self.fake_calls("claude")[-1]["prompt"]
        self.assertIn(HEADING, sent)
        self.assertIn(SUMMARY, sent.split(HEADING)[1].split(NEXT_HEADING)[0])

        # the step log the prompt was cut from ends with the same line
        log = [ln for ln in self.read(STEP_LOG).splitlines() if ln.strip()]
        self.assertEqual(log[1], "(exit 1)")
        self.assertEqual(log[2], warning(0))
        self.assertEqual(log[-1], SUMMARY)


class Version(unittest.TestCase):
    def test_prompt_version_moved_to_21(self):
        # AC-5: 21 for this change; a later bump keeps this true
        self.assertGreaterEqual(int(PROMPT_VERSION), 21)


if __name__ == "__main__":
    unittest.main()
