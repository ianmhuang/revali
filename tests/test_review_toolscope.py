"""Review tests for fix/tool-preflight-resume: a resumed bench stays on the cases its run was
started on (AC-1 to AC-3), and tools/review_bench.py and tools/doc_audit.py check the
sessions' scope before a session (AC-4, AC-5). Offline: the fake claude answers, and the
user's Claude Code settings live in the test's own CLAUDE_CONFIG_DIR. The fixture's session
cap is $1.00 and each fake session costs $0.50."""

import contextlib
import io
import json
import os
import shutil

from tests.helpers import claude_entry
from tests.test_bench_tool import BenchCase, answer, bench, finding
from tests.test_doc_audit import DOCS, AuditCase, audit, entry

SECRET = "/opt/keys/print-the-key"
LOGIN = {"apiKeyHelper": SECRET, "env": {"ANTHROPIC_BASE_URL": "https://gateway.invalid"}}


def write_settings(text):
    folder = os.environ["CLAUDE_CONFIG_DIR"]
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "settings.json"), "w", encoding="utf-8") as fh:
        fh.write(text)


def write_user_config(home, text):
    with open(os.path.join(home, "config.toml"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def note_lines(out):
    return [line for line in out.splitlines() if line.startswith("note: ")]


class Bench(BenchCase):
    def setUp(self):
        super().setUp()
        self.claude(claude_entry(answer(finding())))

    def resume(self, *names, budget="10"):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = bench.main(["--resume", self.out, "--budget-usd", budget] + list(names))
        return code, buf.getvalue()

    def results_path(self):
        return os.path.join(self.out, "results.json")

    def results(self):
        with open(self.results_path(), encoding="utf-8") as fh:
            data = json.load(fh)
        return data, {c["case"]: c for c in data["cases"]}

    def raw(self):
        with open(self.results_path(), encoding="utf-8") as fh:
            return fh.read()

    def put(self, data):
        with open(self.results_path(), "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def dirs(self, *names):
        return [os.path.abspath(os.path.join(self.cases, n)) for n in names]

    def sessions(self):
        return len(self.fake_calls("claude"))


class AC1TheChosenCases(Bench):
    def test_a_resume_without_names_stays_on_the_cases_the_run_named(self):
        for name in ("a-one", "b-two", "c-three"):
            self.make_case(name)
        # a-one spends $0.50; $0.50 + c-three's $1.00 cap passes $1.20
        code, out, cases, results = self.run_bench("a-one", "c-three", budget="1.2")
        self.assertEqual(code, 1, out)
        self.assertEqual(cases["a-one"]["outcome"], "caught-strict", out)
        self.assertEqual(cases["c-three"]["outcome"], "not-run", out)
        self.assertEqual(results["selected"], self.dirs("a-one", "c-three"))
        self.assertTrue(all(os.path.isabs(d) for d in results["selected"]))
        self.assertEqual(self.sessions(), 1)
        self.make_case("d-new")  # added to the case directory since: not a case of the run
        code, out = self.resume()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.sessions(), 2)  # c-three only
        data, cases = self.results()
        self.assertEqual(sorted(cases), ["a-one", "c-three"])
        self.assertEqual(cases["c-three"]["outcome"], "caught-strict")
        self.assertNotIn("b-two", out)
        self.assertNotIn("d-new", out)
        kept = next(line for line in out.splitlines() if line.startswith("a-one"))
        self.assertIn("kept from the earlier run", kept)
        self.assertEqual(data["selected"], self.dirs("a-one", "c-three"))

    def test_a_chosen_case_that_no_longer_loads_does_not_stop_the_others(self):
        for name in ("a-one", "b-two", "c-three"):
            self.make_case(name)
        code, out, cases, results = self.run_bench("a-one", "b-two", "c-three", budget="1.2")
        self.assertEqual(cases["b-two"]["outcome"], "not-run", out)
        # what a run killed before it reached c-three leaves: chosen, no entry yet
        results["cases"] = [c for c in results["cases"] if c["case"] != "c-three"]
        self.put(results)
        shutil.rmtree(os.path.join(self.cases, "c-three"))
        code, out = self.resume()  # no name was given: nothing to refuse
        self.assertEqual(code, 1, out)
        self.assertEqual(self.sessions(), 2)  # b-two
        data, cases = self.results()
        self.assertEqual(cases["a-one"]["outcome"], "caught-strict", out)
        self.assertEqual(cases["b-two"]["outcome"], "caught-strict", out)
        self.assertEqual(cases["c-three"]["outcome"], "malformed", out)
        self.assertEqual(data["selected"], self.dirs("a-one", "b-two", "c-three"))


class AC2NamedCasesJoin(Bench):
    def test_the_cases_a_resume_names_join_the_selection(self):
        for name in ("a-one", "b-two", "c-three", "d-four"):
            self.make_case(name)
        code, out, cases, results = self.run_bench("a-one")
        self.assertEqual(code, 0, out)
        self.assertEqual(results["selected"], self.dirs("a-one"))
        # $0.50 spent: b-two runs ($1.50 <= $1.90), then $1.00 + c-three's cap passes $1.90
        code, out = self.resume("b-two", "c-three", budget="1.9")
        self.assertEqual(code, 1, out)
        data, cases = self.results()
        self.assertEqual(cases["b-two"]["outcome"], "caught-strict", out)
        self.assertEqual(cases["c-three"]["outcome"], "not-run", out)
        self.assertEqual(data["selected"], self.dirs("a-one", "b-two", "c-three"))
        self.assertEqual(self.sessions(), 2)
        code, out = self.resume()  # no names: the three of the run, never d-four
        self.assertEqual(code, 0, out)
        self.assertEqual(self.sessions(), 3)
        data, cases = self.results()
        self.assertEqual(sorted(cases), ["a-one", "b-two", "c-three"])
        self.assertNotIn("d-four", out)
        self.assertEqual(data["selected"], self.dirs("a-one", "b-two", "c-three"))

    def test_naming_a_case_of_the_selection_again_is_not_named_twice(self):
        for name in ("a-one", "b-two"):
            self.make_case(name)
        code, out, cases, results = self.run_bench("a-one", "b-two", budget="1.2")
        self.assertEqual(cases["b-two"]["outcome"], "not-run", out)
        code, out = self.resume("b-two")
        self.assertEqual(code, 0, out)
        self.assertNotIn("named twice", out)
        data, cases = self.results()
        self.assertEqual(data["selected"], self.dirs("a-one", "b-two"))
        self.assertEqual(cases["b-two"]["outcome"], "caught-strict")

    def test_a_case_chosen_by_path_and_named_again_stays_one_case_of_the_run(self):
        elsewhere = os.path.join(self.tmp, "elsewhere")
        inside, self.cases = self.cases, elsewhere
        self.make_case("b-two")  # outside the case directories
        self.cases = inside
        self.make_case("a-one")
        self.make_case("b-two")  # the same name inside them
        by_path = os.path.join(elsewhere, "b-two")
        code, out, cases, results = self.run_bench(by_path, "a-one")
        self.assertEqual(code, 0, out)
        chosen = [os.path.abspath(by_path)] + self.dirs("a-one")
        self.assertEqual(results["selected"], chosen)
        code, out = self.resume("b-two")  # already a case of the run, under that name
        self.assertEqual(code, 0, out)
        self.assertEqual(self.results()[0]["selected"], chosen)
        code, out = self.resume()  # the selection still loads: one b-two, not two
        self.assertEqual(code, 0, out)
        self.assertEqual(self.sessions(), 2)
        data, cases = self.results()
        self.assertEqual(sorted(cases), ["a-one", "b-two"])
        self.assertEqual(data["selected"], chosen)

    def test_a_chosen_case_named_in_another_letter_case_leaves_the_run_resumable(self):
        for name in ("a-one", "b-two"):
            self.make_case(name)
        code, out, cases, results = self.run_bench("a-one", "b-two", budget="1.2")
        self.assertEqual(cases["b-two"]["outcome"], "not-run", out)
        chosen = self.dirs("a-one", "b-two")
        self.assertEqual(results["selected"], chosen)
        before = self.raw()
        code, out = self.resume("B-Two")
        if not os.path.isdir(os.path.join(self.cases, "B-Two")):
            # a file system that tells the two apart: no such case, and nothing joins the run
            self.assertEqual(code, 1, out)
            self.assertIn("no case B-Two", out)
            self.assertEqual(self.raw(), before)
            return
        self.assertNotIn("named twice", out)
        code, out = self.resume()  # the directory is in the run once: nothing to refuse
        self.assertNotIn("named twice", out)
        self.assertEqual(code, 0, out)
        data, cases = self.results()
        self.assertEqual(cases["b-two"]["outcome"], "caught-strict", out)
        if os.path.normcase("B") == "b":  # the platform compares paths without case
            self.assertEqual(data["selected"], chosen)


class AC3EveryCase(Bench):
    def stopped_run_of_every_case(self):
        for name in ("a-one", "b-two"):
            self.make_case(name)
        code, out, cases, results = self.run_bench(budget="1.2")
        self.assertEqual(cases["b-two"]["outcome"], "not-run", out)
        return results

    def test_a_run_without_names_records_null_and_resumes_every_case(self):
        results = self.stopped_run_of_every_case()
        self.assertIn("selected", results)
        self.assertIsNone(results["selected"])
        self.make_case("c-added")
        code, out = self.resume()
        self.assertEqual(code, 0, out)
        data, cases = self.results()
        self.assertEqual(sorted(cases), ["a-one", "b-two", "c-added"])
        self.assertEqual(self.sessions(), 3)
        self.assertIn("selected", data)
        self.assertIsNone(data["selected"])

    def test_a_selection_of_another_type_is_refused_and_the_file_left_alone(self):
        results = self.stopped_run_of_every_case()
        for bad in ("a-one", 5, True, {"a-one": 1}, [1], ["a-one", None]):
            with self.subTest(selected=bad):
                self.put(dict(results, selected=bad))
                before = self.raw()
                code, out = self.resume()
                self.assertEqual(code, 1, out)
                self.assertIn("not a benchmark results.json", out)
                self.assertEqual(self.raw(), before)
        self.assertEqual(self.sessions(), 1)
        # the same file without the key is one written before the selection: every case
        old = dict(results)
        del old["selected"]
        self.put(old)
        self.make_case("c-added")
        code, out = self.resume()
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(self.results()[1]), ["a-one", "b-two", "c-added"])


class AC4BenchScope(Bench):
    def assert_none_ran(self, code, out, cases, names):
        self.assertEqual(code, 1, out)
        self.assertEqual(self.sessions(), 0)
        for name in names:
            self.assertEqual(cases[name]["outcome"], "not-run", out)
            self.assertEqual((cases[name]["cost"], cases[name]["charged"]), (0, 0))

    def test_a_checklist_that_is_not_a_file_stops_every_case_until_fixed(self):
        self.make_case("a-one")
        self.make_case("b-two")
        missing = os.path.join(self.tmp, "gone", "my-checklist.md").replace("\\", "/")
        write_user_config(self.home, 'checklist = "%s"\n' % missing)
        code, out, cases, _ = self.run_bench()
        self.assert_none_ran(code, out, cases, ("a-one", "b-two"))
        for name in ("a-one", "b-two"):
            self.assertIn("my-checklist.md", cases[name]["message"])
            self.assertIn("not a file", cases[name]["message"])
        write_user_config(self.home, "")
        code, out = self.resume()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.sessions(), 2)
        self.assertEqual([c["outcome"] for c in self.results()[1].values()], ["caught-strict"] * 2)

    def test_login_settings_stop_the_sessions_that_would_lose_them(self):
        self.make_case("a-one")
        self.make_case("b-two")
        write_settings(json.dumps(LOGIN))
        code, out, cases, _ = self.run_bench("--no-user-context")
        self.assert_none_ran(code, out, cases, ("a-one", "b-two"))
        message = cases["a-one"]["message"]
        for part in ("settings.json", "apiKeyHelper", "env.ANTHROPIC_BASE_URL", "user_context"):
            self.assertIn(part, message)
        self.assertEqual(cases["b-two"]["message"], message)
        self.assertNotIn(SECRET, json.dumps(cases) + out)  # the keys, never their values
        # with the user's settings loaded nothing is lost: a new run goes through
        self.out = os.path.join(self.tmp, "out-user-context")
        code, out, cases, _ = self.run_bench("--user-context")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.sessions(), 2)

    def test_the_configuration_of_each_case_is_what_is_checked(self):
        keeps = self.make_case("a-keeps")
        self.make_case("b-loses")
        self.make_case("c-later")
        config = self.read("revali.toml") + "\n"
        self.assertIn("[review]\n", config)
        config = config.replace("[review]\n", "[review]\nuser_context = true\n", 1)
        with open(os.path.join(keeps, "revali.toml"), "w", encoding="utf-8", newline="") as fh:
            fh.write(config)
        write_settings(json.dumps(LOGIN))
        code, out, cases, _ = self.run_bench()
        self.assertEqual(code, 1, out)
        self.assertEqual(cases["a-keeps"]["outcome"], "caught-strict", out)
        self.assertEqual(self.sessions(), 1)  # a-keeps only
        for name in ("b-loses", "c-later"):
            self.assertEqual(cases[name]["outcome"], "not-run", out)
            self.assertIn("apiKeyHelper", cases[name]["message"])
            self.assertEqual(cases[name]["charged"], 0)

    def test_a_dry_run_reports_the_problem(self):
        self.make_case("a-one")
        self.make_case("b-two")
        write_settings(json.dumps(LOGIN))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = bench.main(["--cases", self.cases, "--out", self.out, "--dry-run"])
        self.assertEqual(code, 1, buf.getvalue())
        _, cases = self.results()
        for name in ("a-one", "b-two"):
            self.assertEqual(cases[name]["outcome"], "not-run", buf.getvalue())
            self.assertIn("apiKeyHelper", cases[name]["message"])
        self.assertEqual(self.sessions(), 0)

    def test_settings_that_cannot_be_checked_are_noted_once(self):
        self.make_case("a-one")
        self.make_case("b-two")
        write_settings("{this is not json")
        code, out, cases, _ = self.run_bench()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.sessions(), 2)
        notes = note_lines(out)
        self.assertEqual(len(notes), 1, out)
        self.assertIn("settings.json", notes[0])


class AC5AuditSettings(AuditCase):
    def test_login_settings_stop_the_audit_before_anything_is_written(self):
        write_settings(json.dumps(LOGIN))
        for argv in (["--budget-usd", "10"], ["--dry-run"]):
            with self.subTest(argv=argv):
                code, out = self.run_audit(*argv)
                self.assertEqual(code, 1, out)
                for part in ("settings.json", "apiKeyHelper", "user_context"):
                    self.assertIn(part, out)
                self.assertNotIn(SECRET, out)
                self.assertFalse(os.path.exists(self.out))
        self.assertEqual(self.calls(), [])
        # [review] user_context = true keeps the settings: the same command runs
        write_user_config(self.home, "[review]\nuser_context = true\n")
        code, out = self.run_audit("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isfile(os.path.join(self.out, "results.json")))

    def test_a_resume_is_stopped_and_the_run_left_as_it_was(self):
        self.claude(entry())
        # the first document spends $0.50; $0.50 + the $1.00 cap passes $1.20
        code, out = self.run_audit(
            "--budget-usd", "1.2", "--doc-usd", "1", "--only", DOCS[0], DOCS[1]
        )
        self.assertEqual(code, 1, out)
        calls = len(self.calls())
        self.assertEqual(calls, 1, out)
        path = os.path.join(self.out, "results.json")
        with open(path, encoding="utf-8") as fh:
            before = fh.read()
        write_settings(json.dumps(LOGIN))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = audit.main(["--resume", self.out, "--budget-usd", "10"])
        self.assertEqual(code, 1, buf.getvalue())
        self.assertIn("apiKeyHelper", buf.getvalue())
        self.assertEqual(len(self.calls()), calls)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), before)

    def test_settings_that_cannot_be_checked_are_noted_and_no_checklist_is_checked(self):
        write_settings("{this is not json")
        # the auditor's prompt has no checklist: a missing one is not the audit's business
        missing = os.path.join(self.tmp, "gone", "my-checklist.md").replace("\\", "/")
        write_user_config(self.home, 'checklist = "%s"\n' % missing)
        self.claude(*[entry() for _ in DOCS])
        code, out = self.run_audit("--budget-usd", "10")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.calls()), len(DOCS))
        notes = note_lines(out)
        self.assertEqual(len(notes), 1, out)
        self.assertIn("settings.json", notes[0])
