"""Review tests for feature/agy-preflight: what `preflight`, `run --dry-run` and `run` check
for a role on agy before anything is pushed.

`agy` is a stand-in of this file's own (REVALI_AGY_CMD): it answers `agy --version` and
`agy models` from a JSON file beside it and records every invocation, so the tests see how
often agy was asked and that no session was started. The user's home is the directory
tests/test_review_agysession.AgyCase makes (HOME and USERPROFILE), holding the login token.

AC-1: agy missing, or its login token file missing, stops every entry, once per run.
AC-2: the version is noted; one that cannot be read stops nothing. AC-3: `<model>-<effort>`
must be listed by `agy models`, asked once per preflight. AC-4: a model id that carries its
effort level is refused. AC-5: the notes on `cache_ttl = "5m"` and on a fallback model.
Round 2: a listing that fails is asked and reported once for both roles, the `cache_ttl`
note is made once, and a model agy lists without effort levels is not called unlisted.
"""

import json
import os
import shutil
import sys
import unittest
from unittest import mock

from revali import EXIT_ERROR, EXIT_OK
from tests.helpers import _quote, git, run_cli
from tests.test_review_agysession import AgyCase

ENTRIES = (["preflight"], ["run", "--dry-run"], ["run", "--foreground"])
ON_AGY = '[review]\nengine = "agy"\nbudget_tokens = 1000\n'
VALIDATE_ON_AGY = '[validate]\nengine = "agy"\nbudget_tokens = 1000\n'
QUERIES = (["models"], ["--version"])
LISTED = (
    "gemini-4-neon-high",
    "gemini-4-neon-xhigh",
    "gemini-4-neon-medium",
    "gemini-4-neon-low",
    "gemini-4-carbon-medium",
    "gemini-4-carbon-high",
    "gemini-4-carbon-low",
    "gemini-helium-high",
    "gemini-helium-xhigh",
    "gemini-helium-medium",
    "gemini-helium-low",
    "gemini-4-hydrogen-high",
    "gemini-4-hydrogen-xhigh",
    "gemini-4-hydrogen-medium",
    "gemini-4-hydrogen-low",
)
CLI = """import json
import os
import sys

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "cli.json")) as fh:
    cfg = json.load(fh)
args = sys.argv[1:]
with open(cfg["log"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")
if args[:1] == ["--version"]:
    sys.stdout.write(cfg["version_out"])
    sys.exit(cfg["version_exit"])
if args[:1] == ["models"]:
    sys.stdout.write(cfg["models_out"])
    sys.stderr.write(cfg["models_err"])
    sys.exit(cfg["models_exit"])
sys.exit(97)  # a session: these tests expect none
"""


def listing(ids, extra=()):
    """What `agy models` prints: the line agy 1.5.25 opens with, then one line per model,
    its id first and its display name after it; `extra` are lines given as written."""
    lines = ["Fetching available models..."]
    lines += ["%s\t%s" % (i, i.replace("-", " ").title()) for i in ids]
    lines += list(extra)
    return "\n".join(lines) + "\n"


class PreflightCase(AgyCase):
    def setUp(self):
        super().setUp()
        os.environ["REVALI_POLL_SECONDS"] = "0.01"
        self.cli_dir = os.path.join(self.tmp, "cli")
        os.makedirs(self.cli_dir)
        self.cli_log = os.path.join(self.cli_dir, "calls.jsonl")
        script = os.path.join(self.cli_dir, "cli.py")
        with open(script, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(CLI)
        os.environ["REVALI_AGY_CMD"] = "%s %s" % (_quote(sys.executable), _quote(script))
        self.cli()

    def cli(self, **kw):
        """How the stand-in answers from now on."""
        cfg = {
            "log": self.cli_log,
            "version_out": "1.5.25\n",
            "version_exit": 0,
            "models_out": listing(LISTED),
            "models_err": "",
            "models_exit": 0,
        }
        cfg.update(kw)
        with open(os.path.join(self.cli_dir, "cli.json"), "w", encoding="utf-8") as fh:
            json.dump(cfg, fh)

    def cli_calls(self):
        if not os.path.isfile(self.cli_log):
            return []
        with open(self.cli_log, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def asked(self, *argv):
        return len([c for c in self.cli_calls() if c == list(argv)])

    def user_config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def log_text(self):
        """What the branch's log holds."""
        path = os.path.join(self.rdir(), "logs", "revali.log")
        if not os.path.isfile(path):
            return ""
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def logged(self, out):
        """What a command printed and what it wrote to the branch's log."""
        return out + self.log_text()

    def stops_every_entry(self, *expected):
        """Every entry stops with exit 1 and says each of `expected`; no session ran."""
        outs = []
        for argv in ENTRIES:
            with self.subTest(argv=argv):
                code, out = run_cli(argv)
                self.assertEqual(code, EXIT_ERROR, out)
                for text in expected:
                    self.assertIn(text, out)
                outs.append(out)
        self.assertEqual([c for c in self.cli_calls() if c not in QUERIES], [], "no agy session")
        self.assertEqual(self.fake_calls("claude"), [], "no claude session")
        return outs


class EngineItself(PreflightCase):
    """AC-1, AC-2"""

    def test_agy_that_cannot_be_resolved_stops_every_entry(self):
        self.user_config(ON_AGY)
        del os.environ["REVALI_AGY_CMD"]
        real = shutil.which

        def which(name, *args, **kw):
            return None if name == "agy" else real(name, *args, **kw)

        pushed = git(["ls-remote", "origin"], self.repo)
        with mock.patch("shutil.which", which):
            self.stops_every_entry("the agy engine needs the Antigravity CLI")
        self.assertEqual(git(["ls-remote", "origin"], self.repo), pushed, "nothing was pushed")

    def test_a_missing_login_token_is_named_once_for_both_roles(self):
        self.user_config(ON_AGY + VALIDATE_ON_AGY)
        os.remove(self.token)
        pushed = git(["ls-remote", "origin"], self.repo)
        outs = self.stops_every_entry(self.token, "log in")
        for out in outs:
            self.assertRegex(out, r"run `agy` once")
        # once per run, not once per role
        self.assertEqual(outs[0].count(self.token), 1, outs[0])
        self.assertEqual(git(["ls-remote", "origin"], self.repo), pushed, "nothing was pushed")

    def test_the_version_is_noted(self):
        self.user_config(ON_AGY)
        self.cli(version_out="9.8.7-review\n")
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertIn("9.8.7-review", self.logged(out))

    def test_a_version_that_cannot_be_read_stops_nothing(self):
        self.user_config(ON_AGY)
        self.cli(version_out="", version_exit=3)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertRegex(self.logged(out), r"(?i)version[^\n]*unknown")


class ModelsAgyOffers(PreflightCase):
    """AC-3"""

    def test_an_effort_agy_does_not_list_for_the_model(self):
        self.user_config(ON_AGY + 'model = "gemini-4-carbon"\neffort = "xhigh"\n')
        for out in self.stops_every_entry("gemini-4-carbon", "xhigh"):
            self.assertIn("reviewer", out.lower())
            self.assertIn("it takes high, low, medium", out)

    def test_a_model_agy_does_not_list(self):
        self.user_config(ON_AGY + 'model = "gemini-4-argon"\n')
        for out in self.stops_every_entry("gemini-4-argon"):
            self.assertIn("reviewer", out.lower())
            self.assertNotIn("it takes", out)

    def test_the_effort_is_the_resolved_one(self):
        """`effort = "auto"` (the default) is `medium` for gemini-4-carbon and `high` for
        gemini-4-neon, so those are the ids looked for."""
        self.user_config(ON_AGY + 'model = "gemini-4-carbon"\n')
        offered = ["gemini-4-carbon-high", "gemini-4-carbon-low", "gemini-4-neon-high"]
        self.cli(models_out=listing(offered))
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("gemini-4-carbon", out)
        self.assertIn("medium", out)
        self.assertIn("it takes high, low", out)
        self.cli(models_out=listing(["gemini-4-carbon-medium", "gemini-4-neon-medium"]))
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        # `run --reviewer-model`: the model of this run is the one checked
        code, out = run_cli(["run", "--dry-run", "--reviewer-model", "gemini-4-neon"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("gemini-4-neon", out)
        self.assertIn("high", out)
        self.assertIn("it takes medium", out)

    def test_an_id_is_the_first_word_of_a_line_that_starts_with_no_space(self):
        self.user_config(ON_AGY + 'model = "gemini-4-carbon"\n')
        indented = "  gemini-4-carbon-medium  Gemini 4 Carbon Medium"
        self.cli(models_out=listing(["gemini-4-carbon-high"], extra=[indented]))
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("it takes high", out)
        # the same id at the start of a line, after the line agy opens with, is listed
        self.cli(models_out=listing(["gemini-4-carbon-high", "gemini-4-carbon-medium"]))
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)

    def test_asked_once_for_both_roles_and_again_by_the_next_preflight(self):
        self.user_config(ON_AGY + VALIDATE_ON_AGY)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        self.assertEqual(self.asked("models"), 1)
        # agy has dropped the Reviewer's model since: the next preflight asks, and stops
        # (feature/agy-ladder-docs r1 F1: the Reviewer's `auto` model is neon on the new ladder)
        self.cli(models_out=listing([m for m in LISTED if "neon" not in m]))
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertEqual(self.asked("models"), 2)
        self.assertIn("gemini-4-neon", out)

    def test_a_listing_that_fails_stops_with_its_exit_code_and_first_line(self):
        self.user_config(ON_AGY)
        said = "error: not signed in\nsecond line of detail\n"
        self.cli(models_out="", models_err=said, models_exit=7)
        for out in self.stops_every_entry("error: not signed in", "logged in"):
            self.assertRegex(out, r"exit\w*\s+(code\s+)?7\b")
            self.assertNotIn("second line of detail", out)

    def test_a_listing_with_no_output_stops(self):
        self.user_config(ON_AGY)
        self.cli(models_out="")
        self.stops_every_entry("logged in")

    def test_a_listing_that_fails_is_asked_once_for_both_roles(self):
        """AC-3's "once per preflight, whatever the number of roles" holds when the listing
        fails too: agy is asked once, and the failure is reported once."""
        self.user_config(ON_AGY + VALIDATE_ON_AGY)
        self.cli(models_out="", models_err="error: not signed in\n", models_exit=7)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertEqual(self.asked("models"), 1)
        self.assertEqual(out.count("error: not signed in"), 1, out)

    def test_a_model_agy_lists_without_effort_levels(self):
        """Round 1 F3: agy lists the model itself, so the refusal does not say it is not
        listed; it says how to run it, and that way passes."""
        bare = "gemini-pro-orchestrator"
        self.cli(models_out=listing(list(LISTED) + [bare + "-neon", bare]))
        self.user_config(ON_AGY + 'model = "%s"\n' % bare)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertIn("reviewer", out.lower())
        self.assertIn(bare, out)
        self.assertNotIn("does not list", out)
        self.assertNotIn("it takes", out)
        self.assertIn('effort = ""', out)
        # with no effort the id looked for is the model's own, which agy lists
        self.user_config(ON_AGY + 'model = "%s"\neffort = ""\n' % bare)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)


class EffortInTheId(PreflightCase):
    """AC-4"""

    def test_a_model_written_with_its_level_is_refused(self):
        # agy lists this very id, so the listing is not what refuses it
        self.user_config(ON_AGY + 'model = "gemini-4-neon-xhigh"\n')
        for out in self.stops_every_entry("gemini-4-neon-xhigh"):
            self.assertRegex(out, r"gemini-4-neon(?![\w-])")  # the id to write instead
            self.assertRegex(out, r"effort\W+xhigh")

    def test_the_reviewer_model_of_a_run_is_refused_too(self):
        self.user_config(ON_AGY)
        code, out = run_cli(["run", "--dry-run", "--reviewer-model", "gemini-4-carbon-high"])
        self.assertEqual(code, EXIT_ERROR, out)
        self.assertRegex(out, r"gemini-4-carbon(?![\w-])")
        self.assertRegex(out, r"effort\W+high")


class Notes(PreflightCase):
    """AC-5"""

    @staticmethod
    def fallback_notes(text):
        return [line for line in text.splitlines() if "fallback" in line and "agy" in line]

    def test_the_5m_cache_and_a_fallback_model_are_noted_and_stop_nothing(self):
        # the defaults: cache_ttl = "5m", and a diagnosis whose fallback is the tiers below
        self.user_config(ON_AGY + VALIDATE_ON_AGY)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        log = self.logged(out)
        self.assertIn("cache_ttl", log)
        self.assertTrue(self.fallback_notes(log), log)

    def test_the_cache_note_is_made_once_though_both_roles_are_on_agy(self):
        # round 1 F2: one setting, one note, whatever the number of sessions it is checked for
        self.user_config(ON_AGY + VALIDATE_ON_AGY)
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)

        def cache_notes(text):
            return [line for line in text.splitlines() if "cache_ttl" in line and "agy" in line]

        # where the note is shown: what the command printed, else the branch's log
        found = cache_notes(out) or cache_notes(self.log_text())
        self.assertEqual(len(found), 1, found)

    def test_nothing_is_noted_without_those_settings(self):
        # a Reviewer has no fallback model, and the cache is left to the engine
        self.user_config(ON_AGY + 'cache_ttl = "default"\n')
        code, out = run_cli(["preflight"])
        self.assertEqual(code, EXIT_OK, out)
        log = self.logged(out)
        self.assertNotIn("cache_ttl", log)
        self.assertEqual(self.fallback_notes(log), [])
        self.assertEqual(self.asked("models"), 1)  # the session was checked all the same


if __name__ == "__main__":
    unittest.main()
