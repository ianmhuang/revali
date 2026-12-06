"""Reviewer's acceptance tests for AC-5: `tools/review_bench.py --user-context` /
`--no-user-context` and `--cache-ttl` choose what every case's session loads and which
prompt cache it writes, the run records them, and `--resume` keeps them. Offline, on the
bench tests' fixture: the fixture repository is the case and the fake claude answers."""

import contextlib
import io
import json
import os

from tests.helpers import claude_entry
from tests.test_bench_tool import BenchCase, answer, bench, finding

FLAG = "--setting-sources"


def sources(call):
    argv = call["argv"]
    return argv[argv.index(FLAG) + 1] if FLAG in argv else None


class BenchScope(BenchCase):
    def user_config(self, text):
        with open(os.path.join(self.home, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def stop_after_first(self, *extra):
        """Two cases and a budget that pays for one session: the second is left to a resume."""
        self.make_case("a-one")
        self.make_case("b-two")
        self.claude(claude_entry(answer(finding())))
        code, out, cases, results = self.run_bench(*extra, budget="1.2")
        self.assertEqual(cases["b-two"]["outcome"], "not-run", out)
        self.assertEqual(len(self.fake_calls("claude")), 1, out)
        return results

    def resume(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = bench.main(["--resume", self.out, "--budget-usd", "10"] + list(extra))
        return code, out.getvalue() + err.getvalue()

    def recorded(self):
        with open(os.path.join(self.out, "results.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def test_the_previous_behaviour_can_be_asked_for(self):
        self.make_case("a-one")
        self.claude(claude_entry(answer(finding())))
        code, out, cases, results = self.run_bench("--user-context", "--cache-ttl", "default")
        self.assertEqual(code, 0, out)
        calls = self.fake_calls("claude")
        self.assertEqual(len(calls), 1)
        self.assertNotIn(FLAG, calls[0]["argv"])
        self.assertNotIn("cache_5m", calls[0])
        self.assertIs(results["user_context"], True)
        self.assertEqual(results["cache_ttl"], "default")

    def test_the_new_behaviour_can_be_asked_for_over_the_configuration(self):
        self.user_config('[review]\nuser_context = true\ncache_ttl = "default"\n')
        self.make_case("a-one")
        self.claude(claude_entry(answer(finding())))
        code, out, cases, results = self.run_bench("--no-user-context", "--cache-ttl", "5m")
        self.assertEqual(code, 0, out)
        call = self.fake_calls("claude")[0]
        self.assertEqual(sources(call), "project,local")
        self.assertEqual(call.get("cache_5m"), "1")
        self.assertIs(results["user_context"], False)
        self.assertEqual(results["cache_ttl"], "5m")

    def test_each_flag_is_taken_alone(self):
        self.make_case("a-one")
        self.claude(claude_entry(answer(finding())))
        code, out, cases, results = self.run_bench("--cache-ttl", "default")
        self.assertEqual(code, 0, out)
        call = self.fake_calls("claude")[0]
        self.assertEqual(sources(call), "project,local")  # the default of [review] user_context
        self.assertNotIn("cache_5m", call)
        self.assertEqual(results["cache_ttl"], "default")

    def test_resume_keeps_what_the_first_invocation_gave(self):
        self.user_config("[review]\nuser_context = true\n")
        self.stop_after_first("--no-user-context", "--cache-ttl", "default")
        first = self.fake_calls("claude")[0]
        self.assertEqual(sources(first), "project,local")
        self.assertNotIn("cache_5m", first)
        code, out = self.resume()
        self.assertEqual(code, 0, out)
        calls = self.fake_calls("claude")
        self.assertEqual(len(calls), 2, out)
        self.assertEqual(sources(calls[1]), "project,local")
        self.assertNotIn("cache_5m", calls[1])
        results = self.recorded()
        self.assertIs(results["user_context"], False)
        self.assertEqual(results["cache_ttl"], "default")

    def test_resume_with_the_same_settings_given_again_runs(self):
        self.stop_after_first("--user-context", "--cache-ttl", "default")
        code, out = self.resume("--user-context", "--cache-ttl", "default")
        self.assertEqual(code, 0, out)
        calls = self.fake_calls("claude")
        self.assertEqual(len(calls), 2, out)
        self.assertNotIn(FLAG, calls[1]["argv"])
        self.assertNotIn("cache_5m", calls[1])

    def test_resume_refuses_another_setting(self):
        self.stop_after_first("--cache-ttl", "default")
        for extra in (["--cache-ttl", "5m"], ["--user-context"], ["--no-user-context"]):
            code, out = self.resume(*extra)
            self.assertEqual(code, 1, (extra, out))
        self.assertEqual(len(self.fake_calls("claude")), 1)
        self.assertEqual(self.recorded()["cache_ttl"], "default")
