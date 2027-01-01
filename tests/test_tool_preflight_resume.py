"""M3.49.8: a resumed bench stays on the cases its run was started on (AC-1..3), and
tools/review_bench.py and tools/doc_audit.py run `revali run`'s checks of the sessions' scope
before a session (AC-4, AC-5), as the documents say (AC-6). Offline: the fixture repository
is the case's and the audited repository, the fake claude answers, and the user's Claude
Code settings live in the test's own CLAUDE_CONFIG_DIR."""

import contextlib
import io
import json
import os
import shutil
import sys
from unittest import mock

from tests.helpers import ROOT, claude_entry
from tests.test_bench_tool import BenchCase, answer, bench, finding
from tests.test_doc_audit import DOCS, AuditCase, audit, entry

LOGIN = {"apiKeyHelper": "/usr/local/bin/get-key", "env": {"ANTHROPIC_BASE_URL": "x"}}


def write_settings(data=None, raw=None):
    folder = os.environ["CLAUDE_CONFIG_DIR"]
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "settings.json"), "w", encoding="utf-8") as fh:
        fh.write(raw if raw is not None else json.dumps(data))


def user_config(home, text):
    with open(os.path.join(home, "config.toml"), "w", encoding="utf-8") as fh:
        fh.write(text)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8", newline="") as fh:
        return " ".join(fh.read().split())


class BenchResume(BenchCase):
    def resume(self, *names, budget="10"):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = bench.main(["--resume", self.out, "--budget-usd", budget] + list(names))
        return code, out.getvalue()

    def results(self):
        with open(os.path.join(self.out, "results.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        return data, {c["case"]: c for c in data["cases"]}

    def case_path(self, name):
        return os.path.abspath(os.path.join(self.cases, name))

    def sessions(self):
        return len(self.fake_calls("claude"))


class AC1ResumeKeepsTheChosenCases(BenchResume):
    def test_a_resume_without_names_runs_only_the_chosen_cases(self):
        for name in ("a-one", "b-two", "c-three"):
            self.make_case(name)
        self.claude(claude_entry(answer(finding())))
        # $0.50 spent + the $1.00 cap passes $1.20: b-two is left to the resume
        code, out, cases, results = self.run_bench("a-one", "b-two", budget="1.2")
        self.assertEqual(code, 1, out)
        self.assertEqual(cases["b-two"]["outcome"], "not-run", out)
        self.assertEqual(results["selected"], [self.case_path("a-one"), self.case_path("b-two")])
        self.assertEqual(self.sessions(), 1)
        code, out = self.resume()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.sessions(), 2)  # b-two only
        data, cases = self.results()
        self.assertEqual(list(cases), ["a-one", "b-two"])
        self.assertNotIn("c-three", out)
        self.assertEqual(cases["b-two"]["outcome"], "caught-strict")
        self.assertIn("kept from the earlier run", out)
        self.assertEqual(data["selected"], results["selected"])

    def test_a_case_whose_directory_is_named_by_path_is_kept_too(self):
        outside = os.path.join(self.tmp, "elsewhere")
        self.cases, cases_dir = outside, self.cases
        self.make_case("b-two")  # outside the case directories
        self.cases = cases_dir
        self.make_case("c-three")
        self.claude(claude_entry(answer(finding())))
        b = os.path.join(outside, "b-two")
        code, out, cases, results = self.run_bench(b, "c-three", budget="1.2")
        self.assertEqual(cases["c-three"]["outcome"], "not-run", out)
        self.assertEqual(results["selected"], [os.path.abspath(b), self.case_path("c-three")])
        code, out = self.resume()
        self.assertEqual(code, 0, out)
        self.assertEqual(list(self.results()[1]), ["b-two", "c-three"])


class AC2NamedCasesJoinTheSelection(BenchResume):
    def test_a_named_case_joins_and_a_later_resume_covers_both(self):
        for name in ("a-one", "b-two", "c-three"):
            self.make_case(name)
        self.claude(claude_entry(answer(finding())))
        code, out, cases, results = self.run_bench("a-one")
        self.assertEqual(code, 0, out)
        code, out = self.resume("c-three")
        self.assertEqual(code, 0, out)
        data, cases = self.results()
        self.assertEqual(data["selected"], [self.case_path("a-one"), self.case_path("c-three")])
        self.assertEqual(self.sessions(), 2)
        code, out = self.resume()  # both have a result: nothing runs, b-two is not added
        self.assertEqual(code, 0, out)
        self.assertEqual(self.sessions(), 2)
        data, cases = self.results()
        self.assertEqual(list(cases), ["a-one", "c-three"])
        self.assertIn("caught: strict 2/2", out)

    def test_a_case_already_chosen_is_not_named_twice(self):
        for name in ("a-one", "b-two"):
            self.make_case(name)
        self.claude(claude_entry(answer(finding())))
        self.run_bench("a-one", "b-two", budget="1.2")
        code, out = self.resume("b-two")
        self.assertEqual(code, 0, out)
        self.assertNotIn("named twice", out)
        data, cases = self.results()
        self.assertEqual(data["selected"], [self.case_path("a-one"), self.case_path("b-two")])
        self.assertEqual(cases["b-two"]["outcome"], "caught-strict")


class AC3EveryCase(BenchResume):
    def stopped_whole_run(self):
        for name in ("a-one", "b-two"):
            self.make_case(name)
        self.claude(claude_entry(answer(finding())))
        code, out, cases, results = self.run_bench(budget="1.2")
        self.assertEqual(cases["b-two"]["outcome"], "not-run", out)
        self.assertIn("selected", results)
        self.assertIsNone(results["selected"])
        self.make_case("c-new")

    def test_a_run_of_every_case_resumes_every_case_new_ones_included(self):
        self.stopped_whole_run()
        code, out = self.resume()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.sessions(), 3)
        data, cases = self.results()
        self.assertEqual(sorted(cases), ["a-one", "b-two", "c-new"])
        self.assertIsNone(data["selected"])

    def test_a_file_from_before_the_selection_resumes_as_today(self):
        self.stopped_whole_run()
        data, _ = self.results()
        del data["selected"]
        with open(os.path.join(self.out, "results.json"), "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        code, out = self.resume()
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(self.results()[1]), ["a-one", "b-two", "c-new"])

    def test_a_selection_of_the_wrong_type_is_refused(self):
        self.stopped_whole_run()
        path = os.path.join(self.out, "results.json")
        data, _ = self.results()
        for bad in ("a-one", [1], {"a": 1}, [None], []):  # [] : review round 1 F3
            data["selected"] = bad
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
            with open(path, encoding="utf-8") as fh:
                before = fh.read()
            code, out = self.resume()
            self.assertEqual(code, 1, (bad, out))
            self.assertIn("not a benchmark results.json", out)
            with open(path, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), before)
        self.assertEqual(self.sessions(), 1)


class AC4BenchScopeChecks(BenchResume):
    def two_cases(self):
        self.make_case("a-one")
        self.make_case("b-two")

    def assert_stopped(self, code, out, cases, text):
        self.assertEqual(code, 1, out)
        self.assertEqual(self.sessions(), 0)
        for name in ("a-one", "b-two"):
            self.assertEqual(cases[name]["outcome"], "not-run", out)
            self.assertIn(text, cases[name]["message"])
            self.assertEqual((cases[name]["charged"], cases[name]["cost"]), (0, 0))

    def test_a_checklist_that_is_not_a_file_stops_before_any_session(self):
        self.two_cases()
        missing = os.path.join(self.tmp, "no-such-checklist.md").replace("\\", "/")
        user_config(self.home, 'checklist = "%s"\n' % missing)
        self.claude(claude_entry(answer(finding())))
        code, out, cases, _ = self.run_bench()
        self.assert_stopped(code, out, cases, "which is not a file")
        self.assertIn("no-such-checklist.md", cases["a-one"]["message"])
        user_config(self.home, "")
        code, out = self.resume()  # fixed: the resume runs them
        self.assertEqual(code, 0, out)
        self.assertEqual(self.sessions(), 2)

    def test_login_settings_stop_with_the_message_revali_run_gives(self):
        from revali.config import EngineCfg
        from revali.engines.claude import ClaudeEngine

        self.two_cases()
        write_settings(LOGIN)
        self.claude(claude_entry(answer(finding())))
        code, out, cases, _ = self.run_bench()
        expected, _ = ClaudeEngine(EngineCfg(name="claude")).preflight_problems(False)
        self.assertEqual(len(expected), 1)
        self.assert_stopped(code, out, cases, expected[0])
        self.assertNotIn("/usr/local/bin/get-key", json.dumps(cases))

    def test_user_context_given_keeps_the_settings_and_runs(self):
        self.two_cases()
        write_settings(LOGIN)
        self.claude(claude_entry(answer(finding())))
        code, out, cases, _ = self.run_bench("--user-context")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.sessions(), 2)

    def test_the_case_configuration_decides(self):
        self.make_case("a-one")
        write_settings(LOGIN)
        user_config(self.home, "[review]\nuser_context = true\n")
        self.claude(claude_entry(answer(finding())))
        code, out, cases, _ = self.run_bench()
        self.assertEqual(code, 0, out)
        code, out, cases, _ = self.run_bench("--no-user-context")
        self.assertEqual(cases["a-one"]["outcome"], "not-run", out)
        self.assertIn("apiKeyHelper", cases["a-one"]["message"])

    def test_a_dry_run_reports_it(self):
        self.two_cases()
        write_settings(LOGIN)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = bench.main(["--cases", self.cases, "--out", self.out, "--dry-run"])
        self.assertEqual(code, 1, out.getvalue())
        data, cases = self.results()
        self.assertEqual(cases["a-one"]["outcome"], "not-run")
        self.assertIn("apiKeyHelper", cases["a-one"]["message"])
        self.assertFalse(os.path.exists(os.path.join(self.out, "a-one", "prompt.md")))

    def test_an_unreadable_settings_file_is_noted_once_and_the_run_goes_on(self):
        self.two_cases()
        write_settings(raw="{not json")
        self.claude(claude_entry(answer(finding())))
        code, out, cases, _ = self.run_bench()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.sessions(), 2)
        notes = [line for line in out.splitlines() if line.startswith("note: ")]
        self.assertEqual(len(notes), 1, out)
        self.assertIn("not checked for login settings", notes[0])


class ReviewRound1(BenchResume):
    def test_a_name_chosen_by_path_and_named_again_is_recorded_once(self):  # F1
        outside = os.path.join(self.tmp, "elsewhere")
        self.cases, cases_dir = outside, self.cases
        self.make_case("b-two")
        self.cases = cases_dir
        self.make_case("a-one")
        self.make_case("b-two")  # the same name in the case directories
        self.claude(claude_entry(answer(finding())))
        b = os.path.join(outside, "b-two")
        code, out, cases, results = self.run_bench(b, "a-one")
        self.assertEqual(code, 0, out)
        self.resume("b-two")
        data, _ = self.results()
        self.assertEqual(data["selected"], [os.path.abspath(b), self.case_path("a-one")])
        code, out = self.resume()
        self.assertEqual(code, 0, out)
        self.assertNotIn("two directories", out)

    def test_a_name_in_another_case_reaching_a_chosen_directory_is_not_added(self):
        # review round 2 F1: on Windows `B-Two` is `b-two`; where `_key` keeps the case
        # (macOS ignores case too, but normcase does not fold it) it is a case of its own
        for name in ("a-one", "b-two"):
            self.make_case(name)
        self.claude(claude_entry(answer(finding())))
        self.run_bench("a-one", "b-two", budget="1.2")
        recorded = self.results()[0]["selected"]
        upper = os.path.join(self.cases, "B-Two")
        reaches = bench._key(upper) == bench._key(self.case_path("b-two"))  # round 3 F1
        selected = bench._selection(recorded, [upper], True, True)
        if reaches:
            self.assertEqual(selected, recorded)
        else:  # another key, another case: no later resume sees it twice
            self.assertEqual(selected, recorded + [os.path.abspath(upper)])
        # whatever the file system, the same directory given again is never added twice
        same = os.path.join(self.cases, ".", "b-two")
        self.assertEqual(bench._selection(recorded, [same], True, True), recorded)

    def test_a_chosen_case_gone_before_the_run_reached_it_is_malformed(self):  # F2
        for name in ("a-one", "b-two", "c-three"):
            self.make_case(name)
        self.claude(claude_entry(answer(finding())))
        self.run_bench("a-one", "b-two", "c-three", budget="1.2")
        path = os.path.join(self.out, "results.json")
        data, _ = self.results()
        data["cases"] = [c for c in data["cases"] if c["case"] != "c-three"]  # never reached
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        shutil.rmtree(os.path.join(self.cases, "c-three"))
        code, out = self.resume()
        self.assertEqual(code, 1, out)
        self.assertNotIn("no case c-three", out)
        _, cases = self.results()
        self.assertEqual(cases["b-two"]["outcome"], "caught-strict")
        self.assertEqual(cases["c-three"]["outcome"], "malformed")

    def test_the_note_comes_before_the_first_session(self):  # F4
        self.make_case("a-one")
        write_settings(raw="{not json")
        self.claude(claude_entry(answer(finding())))
        seen = []
        real = bench.spawn_reviewer

        def spawn(*a, **kw):
            seen.append(sys.stdout.getvalue())
            return real(*a, **kw)

        with mock.patch.object(bench, "spawn_reviewer", spawn):
            code, out, cases, _ = self.run_bench()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(seen), 1)
        self.assertIn("note: ", seen[0])
        self.assertIn("not checked for login settings", seen[0])
        self.assertEqual(out.count("note: "), 1)


class AC5DocAuditSettingsCheck(AuditCase):
    def test_login_settings_stop_before_anything_is_written(self):
        write_settings(LOGIN)
        for argv in (["--budget-usd", "10"], ["--dry-run"]):
            code, out = self.run_audit(*argv)
            self.assertEqual(code, 1, (argv, out))
            self.assertIn("apiKeyHelper", out)
            self.assertIn("user_context", out)
            self.assertNotIn("/usr/local/bin/get-key", out)
            self.assertFalse(os.path.exists(self.out), argv)
        self.assertEqual(self.calls(), [])

    def test_a_resume_is_stopped_too(self):
        self.claude(entry())
        # $0.50 spent + the $1.00 cap passes $1.20: the second document is left to a resume
        code, out = self.run_audit(
            "--budget-usd", "1.2", "--doc-usd", "1", "--only", DOCS[0], DOCS[1]
        )
        self.assertEqual(code, 1, out)
        before = len(self.calls())
        with open(os.path.join(self.out, "results.json"), encoding="utf-8") as fh:
            recorded = fh.read()
        write_settings(LOGIN)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = audit.main(["--resume", self.out, "--budget-usd", "10"])
        self.assertEqual(code, 1, buf.getvalue())
        self.assertIn("apiKeyHelper", buf.getvalue())
        self.assertEqual(len(self.calls()), before)
        with open(os.path.join(self.out, "results.json"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), recorded)

    def test_user_context_keeps_the_settings_and_runs(self):
        write_settings(LOGIN)
        user_config(self.home, "[review]\nuser_context = true\n")
        self.claude(*[entry() for _ in DOCS])
        code, out = self.run_audit("--budget-usd", "10")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.calls()), len(DOCS))

    def test_a_missing_checklist_does_not_stop_the_audit(self):
        missing = os.path.join(self.tmp, "no-such-checklist.md").replace("\\", "/")
        user_config(self.home, 'checklist = "%s"\n' % missing)
        code, out = self.run_audit("--dry-run")
        self.assertEqual(code, 0, out)

    def test_an_unreadable_settings_file_is_noted_and_the_run_goes_on(self):
        write_settings(raw="{not json")
        self.claude(*[entry() for _ in DOCS])
        code, out = self.run_audit("--budget-usd", "10")
        self.assertEqual(code, 0, out)
        notes = [line for line in out.splitlines() if line.startswith("note: ")]
        self.assertEqual(len(notes), 1, out)
        self.assertIn("not checked for login settings", notes[0])


class AC6Documented(BenchResume):
    def test_configuration_says_which_check_each_tool_runs(self):
        text = read("docs/configuration/models.md")
        self.assertNotIn("do not run this check", text)
        self.assertIn("run the same checks before their first session", text)
        self.assertIn("the settings check only, since its prompt has no checklist", text)

    def test_the_bench_documents_say_what_a_resume_runs(self):
        text = read("bench/README.md")
        self.assertIn("a resume without names runs only those", text)
        self.assertIn("records `selected` as `null`", text)
        self.assertIn("the checks `revali run` runs on the sessions' scope", text)
        doc = " ".join(bench.__doc__.split())
        self.assertIn("Without case names it runs the cases the run was started on", doc)
