"""M3.49.2 AC-5: `tools/review_bench.py --user-context` / `--no-user-context` and
`--cache-ttl` choose the session scope for every case, are recorded in results.json, and a
resume keeps them. Offline, on the bench tests' fixture."""

import contextlib
import io
import json
import os

from tests.helpers import claude_entry
from tests.test_bench_tool import BenchCase, answer, bench, finding
from tests.test_review_sessionscope import sources_of


class Scope(BenchCase):
    def resume(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = bench.main(["--resume", self.out, "--budget-usd", "10"] + list(extra))
        return code, out.getvalue(), err.getvalue()

    def stop_after_first(self, *extra):
        self.make_case("a-one")
        self.make_case("b-two")
        self.claude(claude_entry(answer(finding())))
        code, out, cases, results = self.run_bench(*extra, budget="1.2")
        self.assertEqual(cases["b-two"]["outcome"], "not-run", out)
        return results

    def test_without_flags_the_new_defaults_apply_and_nothing_is_recorded(self):
        self.make_case("a-one")
        self.claude(claude_entry(answer(finding())))
        code, out, cases, results = self.run_bench()
        self.assertEqual(code, 0, out)
        call = self.fake_calls("claude")[0]
        self.assertEqual(sources_of(call["argv"]), "project,local")
        self.assertEqual(call.get("cache_5m"), "1")
        self.assertIsNone(results["user_context"])
        self.assertEqual(results["cache_ttl"], "")

    def test_the_previous_behaviour_is_one_command_line_away(self):
        self.make_case("a-one")
        self.claude(claude_entry(answer(finding())))
        code, out, cases, results = self.run_bench("--user-context", "--cache-ttl", "default")
        self.assertEqual(code, 0, out)
        call = self.fake_calls("claude")[0]
        self.assertIsNone(sources_of(call["argv"]))
        self.assertIsNone(call.get("cache_5m"))
        self.assertIs(results["user_context"], True)
        self.assertEqual(results["cache_ttl"], "default")

    def test_no_user_context_overrides_a_case_config(self):
        path = self.make_case("a-one")
        config = self.read("revali.toml") + "\n"
        config = config.replace("[review]\n", "[review]\nuser_context = true\n", 1)
        self.assertIn("user_context = true", config)
        with open(os.path.join(path, "revali.toml"), "w", encoding="utf-8", newline="") as fh:
            fh.write(config)
        self.claude(claude_entry(answer(finding())))
        code, out, cases, results = self.run_bench("--no-user-context")
        self.assertEqual(code, 0, out)
        self.assertEqual(sources_of(self.fake_calls("claude")[0]["argv"]), "project,local")
        self.assertIs(results["user_context"], False)

    def test_resume_keeps_the_recorded_scope(self):
        self.stop_after_first("--user-context", "--cache-ttl", "default")
        code, out, err = self.resume()
        self.assertEqual(code, 0, out + err)
        call = self.fake_calls("claude")[-1]
        self.assertIsNone(sources_of(call["argv"]))
        self.assertIsNone(call.get("cache_5m"))
        with open(os.path.join(self.out, "results.json"), encoding="utf-8") as fh:
            results = json.load(fh)
        self.assertIs(results["user_context"], True)
        self.assertEqual(results["cache_ttl"], "default")

    def test_resume_refuses_a_different_scope(self):
        self.stop_after_first("--user-context")
        calls = len(self.fake_calls("claude"))
        for extra, word in (
            (["--no-user-context"], "user context"),
            (["--cache-ttl", "5m"], "cache"),
        ):
            code, out, err = self.resume(*extra)
            self.assertEqual(code, 1, out + err)
            self.assertIn(word, err)
        self.assertEqual(len(self.fake_calls("claude")), calls)

    def test_a_results_file_from_before_the_scope_resumes_with_the_defaults(self):
        self.stop_after_first()
        path = os.path.join(self.out, "results.json")
        with open(path, encoding="utf-8") as fh:
            results = json.load(fh)
        del results["user_context"], results["cache_ttl"]
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(results, fh)
        code, out, err = self.resume()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(sources_of(self.fake_calls("claude")[-1]["argv"]), "project,local")

    def test_an_unknown_ttl_is_refused(self):
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                bench.main(["--dry-run", "--cache-ttl", "1h"])
