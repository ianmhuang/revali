"""feature/ci AC-6: the GitHub Actions workflow, pinned against its text (no YAML library)."""

import os
import re
import subprocess
import sys
import tempfile
import textwrap
import tomllib
import unittest

from tests.helpers import FAKE_BIN, ROOT, rmtree_force

if FAKE_BIN not in sys.path:
    sys.path.insert(0, FAKE_BIN)

import hostbash  # noqa: E402  (the bash the suite's stubs use: Git Bash on Windows)

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "test.yml")


def read(*parts: str) -> str:
    with open(os.path.join(ROOT, *parts), "r", encoding="utf-8", newline="") as fh:
        return fh.read()


WORKFLOW_TEXT = read(".github", "workflows", "test.yml")


def block(text: str, key: str) -> str:
    """The lines under a top-level `key:` up to the next top-level key."""
    m = re.search(r"^%s:[^\n]*\n((?:[ \t]+[^\n]*\n|\n)*)" % re.escape(key), text, re.M)
    if not m:
        raise AssertionError("no top-level %r in the workflow" % key)
    return m.group(1)


def legs(text: str):
    """The matrix `include` entries as dicts of their string values."""
    include = text.split("include:", 1)[1].split("steps:", 1)[0]
    out = []
    for item in re.split(r"^\s*- ", include, flags=re.M)[1:]:
        leg = {}
        for key, value in re.findall(r"^\s*(\w+):\s*(.+?)\s*$", "  " + item, re.M):
            leg[key] = value.strip("\"'")
        out.append(leg)
    return out


class Workflow(unittest.TestCase):
    def setUp(self):
        self.text = read(".github", "workflows", "test.yml")

    def test_push_is_the_only_trigger(self):
        # AC-1
        on = block(self.text, "on")
        self.assertEqual(re.findall(r"^  (\w+):", on, re.M), ["push"])
        code = "\n".join(ln for ln in self.text.splitlines() if not ln.lstrip().startswith("#"))
        self.assertNotIn("pull_request", code)

    def test_read_only_token_and_superseded_runs_cancelled(self):
        # AC-1
        self.assertEqual(block(self.text, "permissions").split(), ["contents:", "read"])
        concurrency = block(self.text, "concurrency")
        self.assertIn("github.ref", concurrency)
        self.assertRegex(concurrency, r"cancel-in-progress:\s*true")

    def test_matrix_legs(self):
        # AC-2; ci/windows-job AC-1 added the Windows leg; ci-windows-shards AC-3 runs it as
        # four shards, ci-shard-time AC-6 as six; macos-ci AC-2 adds macOS as two,
        # macos-three-shards AC-1 makes it three; ubuntu-shards AC-1 runs each Ubuntu leg
        # as two; ci-windows-8-shards AC-1 runs Windows as eight; ci-faster-jobs AC-1 runs
        # Windows as eleven and macOS as five
        target = tomllib.loads(read("pyproject.toml"))["tool"]["black"]["target-version"]
        self.assertEqual(target, ["py311"])
        self.assertEqual(
            [(leg["os"], leg["python"]) for leg in legs(self.text)],
            [("ubuntu-latest", "3.11")] * 2
            + [("ubuntu-latest", "3.x")] * 2
            + [("windows-latest", "3.x")] * 11
            + [("macos-latest", "3.x")] * 5,
        )
        self.assertRegex(self.text, r"fail-fast:\s*false")

    def test_the_shards_of_each_system_cover_the_suite_once(self):
        # renamed from test_the_windows_shards_cover_the_suite_once (macos-ci review F2)
        # ci-windows-shards AC-3, AC-4: shards 1..N of one N, each once, only on Windows;
        # the suite step hands the leg's shard to the runner, and the job name shows it.
        # macos-ci AC-2: macOS the same way, as two; macos-three-shards AC-1: as three.
        # ci-windows-8-shards AC-1: Windows as eight; ci-faster-jobs AC-1: Windows as eleven,
        # macOS as five
        for system, n in (("windows", 11), ("macos", 5)):
            these = [leg for leg in legs(self.text) if leg["os"].startswith(system)]
            self.assertEqual({leg.get("shards") for leg in these}, {str(n)}, system)
            self.assertEqual(
                sorted(int(leg["shard"]) for leg in these), list(range(1, n + 1)), system
            )
        # ubuntu-shards AC-1: each Ubuntu Python version as two (the Ubuntu legs ran the
        # whole suite, and this test checked that they had no shard)
        ubuntu = [leg for leg in legs(self.text) if leg["os"].startswith("ubuntu")]
        for python in ("3.11", "3.x"):
            these = [leg for leg in ubuntu if leg["python"] == python]
            self.assertEqual({leg.get("shards") for leg in these}, {"2"}, python)
            self.assertEqual(sorted(int(leg["shard"]) for leg in these), [1, 2], python)
        self.assertEqual(len(ubuntu), 4)
        job = block(block(self.text, "jobs"), "  test")
        self.assertRegex(
            job.split("steps:", 1)[0],
            r"RUN_PARALLEL_SHARD: \$\{\{ matrix\.shard && "
            r"format\('\{0\}/\{1\}', matrix\.shard, matrix\.shards\) \|\| '' \}\}",
        )
        self.assertIn(
            "format(' / shard {0} of {1}', matrix.shard, matrix.shards)", job.splitlines()[0]
        )

    def test_a_broken_shard_list_fails_the_coverage_check(self):
        # ci-windows-shards AC-4: the check above, fed a workflow whose shards are wrong
        good = self.text
        broken = {
            "a shard missing": good.replace("shard: 11\n", "shard: 3\n"),
            "two Ns": good.replace("shards: 11\n", "shards: 5\n", 1),
            # macos-ci AC-2; macos-three-shards AC-1: the macOS shards are 1..N of N
            "a macOS shard missing": good.replace(
                "shard: 5\n            shards: 5\n", "shard: 2\n            shards: 5\n"
            ),
            "two macOS Ns": good.replace("shards: 5\n", "shards: 2\n", 1),
            # ubuntu-shards AC-1
            "a Ubuntu 3.11 shard missing": good.replace(
                'python: "3.11"\n            shard: 2\n', 'python: "3.11"\n            shard: 1\n'
            ),
            "two Ubuntu Ns": good.replace("shards: 2\n", "shards: 3\n", 1),
            "a Ubuntu leg on the whole suite": good.replace(
                "lint: true\n            shard: 1\n            shards: 2\n", "lint: true\n"
            ),
        }
        for what, text in broken.items():
            with self.subTest(what=what):
                self.assertNotEqual(text, good)
                self.text = text
                with self.assertRaises(AssertionError):
                    self.test_the_shards_of_each_system_cover_the_suite_once()
        self.text = good

    def test_macos_gets_gnu_coreutils_before_the_suite(self):
        # macos-ci AC-2: the sandbox runs each step under coreutils `timeout`, which macOS
        # lacks; only the macOS jobs install it, and its gnubin goes on PATH
        steps = re.split(r"^      - ", self.text.split("    steps:\n", 1)[1], flags=re.M)
        names = [step.split("\n", 1)[0] for step in steps]
        at = names.index("name: GNU coreutils")
        self.assertLess(at, names.index("name: suite"))
        step = steps[at]
        self.assertIn("if: runner.os == 'macOS'", step)
        self.assertIn("brew install coreutils", step)
        self.assertIn('echo "$(brew --prefix coreutils)/libexec/gnubin" >> "$GITHUB_PATH"', step)
        self.assertEqual(self.text.count("brew install"), 1)

    def test_a_hung_leg_ends_before_merge_stops_waiting(self):
        # ci/windows-job AC-2: the job's timeout-minutes is below revali's own
        # checks_timeout_min (75); the defaults other projects get stay at 30
        job = block(block(self.text, "jobs"), "  test")
        timeouts = re.findall(r"^    timeout-minutes:\s*(\d+)\s*$", job, re.M)
        self.assertEqual(len(timeouts), 1, "one timeout-minutes on the test job")
        wait = tomllib.loads(read("revali.toml"))["merge"]["checks_timeout_min"]
        self.assertEqual(wait, 75)
        self.assertLess(int(timeouts[0]), wait)
        for rel in (("defaults.toml",), ("templates", "revali.toml")):
            with self.subTest(path="/".join(rel)):
                self.assertEqual(tomllib.loads(read(*rel))["merge"]["checks_timeout_min"], 30)

    def test_one_leg_lints_with_the_projects_lint_line(self):
        # AC-3; ubuntu-shards AC-1: the first of the two Ubuntu 3.x jobs
        lint = tomllib.loads(read("revali.toml"))["project"]["lint"]
        self.assertEqual(
            [
                (leg["os"], leg["python"], leg.get("shard"))
                for leg in legs(self.text)
                if leg.get("lint") == "true"
            ],
            [("ubuntu-latest", "3.x", "1")],
        )
        steps = self.text.split("steps:", 1)[1]
        lint_step = steps.split("- name: lint\n", 1)[1].split("- ", 1)[0]
        self.assertEqual(re.findall(r"^\s*run: (.*)$", lint_step, re.M), [lint])
        for name in ("install lint tools", "lint"):
            with self.subTest(step=name):
                step = steps.split("- name: %s\n" % name, 1)[1].split("- ", 1)[0]
                self.assertIn("if: matrix.lint", step)
        self.assertEqual(self.text.count("pip install"), 1)

    def test_every_leg_runs_the_suite_as_readme_says(self):
        # AC-4
        command = "python tests/run_parallel.py"
        self.assertIn(command + "  ", read("docs", "development.md"))
        suite = self.text.split("- name: suite\n", 1)[1]
        self.assertNotIn("if:", suite)
        # the step is the command and, since M3.96.3.4.4, the class times it takes: nothing
        # else. `windows && '' || 'x'` would give 'x' on every system: '' is false there
        lines = [ln.strip() for ln in suite.splitlines() if ln.strip()]
        self.assertEqual(
            [ln for ln in lines if not ln.startswith("#")],
            [
                "env:",
                "RUN_PARALLEL_DURATIONS: "
                "${{ runner.os != 'Windows' && 'durations-linux.json' || '' }}",
                "run: %s" % command,
            ],
        )
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "tests", "durations-linux.json")))

    def test_no_git_identity_is_configured(self):
        # AC-5: the suite sets its own identity; the workflow does not
        self.assertNotIn("user.email", self.text)
        self.assertNotIn("user.name", self.text)


# the step's `python` on a machine with CPUS processors; CPUS=broken: one that does not start
FAKE_PYTHON = """python() {
    [ "$CPUS" = broken ] && return 3
    "$REAL_PYTHON" -c "import os, sys; os.cpu_count = lambda: $CPUS; exec(sys.argv[2])" "$@" \\
        | tr -d '\\r'
}
"""


class SuiteEnvironment(unittest.TestCase):
    """ci-faster-jobs AC-3 to AC-5: what the steps before the suite write to GITHUB_ENV, which
    the suite step gets. Their scripts are run with bash, as the runner runs them."""

    def setUp(self):
        self.text = read(".github", "workflows", "test.yml")
        self.steps = re.split(r"^      - ", self.text.split("    steps:\n", 1)[1], flags=re.M)
        self.tmp = tempfile.mkdtemp(prefix="revali ci env ")
        self.addCleanup(rmtree_force, self.tmp)

    def step(self, writes):
        """The one step that writes the variable, which comes before the suite."""
        found = [i for i, step in enumerate(self.steps) if "%s=" % writes in step]
        self.assertEqual(len(found), 1, "steps that write %s" % writes)
        suite = [i for i, step in enumerate(self.steps) if step.startswith("name: suite\n")]
        self.assertLess(found[0], suite[0])
        return self.steps[found[0]]

    def written(self, step, prefix="", **env):
        """(exit code, lines in GITHUB_ENV) of the step's script."""
        bash = hostbash.find_bash()
        if not bash:
            self.skipTest(hostbash.missing_message())
        out = os.path.join(self.tmp, "github_env")
        open(out, "w").close()
        script = textwrap.dedent(step.split("run: |\n", 1)[1])
        res = subprocess.run(
            [bash, "-e", "-c", prefix + script],
            env=dict(os.environ, GITHUB_ENV=out.replace("\\", "/"), **env),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        with open(out, "r", encoding="utf-8") as fh:
            return res.returncode, fh.read().splitlines()

    def test_windows_puts_the_suites_temp_files_in_runner_temp(self):
        # AC-3
        step = self.step("TEMP")
        self.assertIn("if: runner.os == 'Windows'\n", step)
        self.assertEqual(
            self.written(step, RUNNER_TEMP="D:\\a\\_temp"),
            (0, ["TEMP=D:\\a\\_temp", "TMP=D:\\a\\_temp"]),
        )
        # and no other way to move them, for any system
        code = [ln for ln in self.text.splitlines() if not ln.lstrip().startswith("#")]
        self.assertEqual([ln for ln in code if re.search(r"\b(TEMP|TMP|TMPDIR):", ln)], [])

    def test_windows_has_short_file_names_there(self):
        # review round 1 F2: without them the tests of a short temp path skip
        names = [step.split("\n", 1)[0] for step in self.steps]
        at = names.index("name: short file names in RUNNER_TEMP")
        self.assertLess(at, names.index("name: suite"))
        self.assertIn("if: runner.os == 'Windows'\n", self.steps[at])
        self.assertIn(
            "run: fsutil 8dot3name set (Split-Path -Qualifier $env:RUNNER_TEMP) 0\n",
            self.steps[at],
        )

    def test_macos_and_ubuntu_run_two_workers_for_each_cpu(self):
        # AC-4; AC-5: not on Windows
        step = self.step("RUN_PARALLEL_JOBS")
        self.assertIn("if: runner.os != 'Windows'\n", step)
        for cpus, jobs in ((1, 2), (3, 6), (4, 8), (None, 2)):
            with self.subTest(cpus=cpus):
                self.assertEqual(
                    self.written(step, FAKE_PYTHON, CPUS=str(cpus), REAL_PYTHON=sys.executable),
                    (0, ["RUN_PARALLEL_JOBS=%d" % jobs]),
                )
        code = [ln for ln in self.text.splitlines() if not ln.lstrip().startswith("#")]
        self.assertEqual(len([ln for ln in code if "RUN_PARALLEL_JOBS" in ln]), 1)

    def test_a_count_that_fails_stops_the_job(self):
        # AC-4: an empty value would run one worker per CPU and say nothing
        step = self.step("RUN_PARALLEL_JOBS")
        code, lines = self.written(step, FAKE_PYTHON, CPUS="broken", REAL_PYTHON=sys.executable)
        self.assertNotEqual(code, 0)
        self.assertEqual(lines, [])


class Docs(unittest.TestCase):
    def test_the_comments_and_docs_give_the_jobs_of_each_system(self):
        # ci-faster-jobs AC-10
        count = {
            system: len([leg for leg in legs(WORKFLOW_TEXT) if leg["os"].startswith(system)])
            for system in ("windows", "macos")
        }
        words = {3: "three", 5: "five", 8: "eight", 11: "eleven"}
        windows, macos = words[count["windows"]], words[count["macos"]]
        comment = " ".join(WORKFLOW_TEXT.split("\nname:", 1)[0].replace("\n#", " ").split())
        self.assertIn("%s on Windows and %s on macOS" % (windows, macos), comment)
        runner = " ".join(read("tests", "run_parallel.py").split())
        self.assertIn("%s on Windows, %s on macOS" % (windows, macos), runner)
        guide = read("docs", "development.md")
        self.assertIn("| Windows | %s |" % windows, guide)
        self.assertIn("| macOS | %s |" % macos, guide)
        for where, text in (("workflow", comment), ("run_parallel.py", runner), ("docs", guide)):
            with self.subTest(where=where):
                self.assertIn("two workers per CPU", text)
                self.assertIn("RUNNER_TEMP", text)

    def test_conventions_and_workflow_doc_name_the_ci(self):
        # AC-7; macos-ci AC-6: macOS joined Linux and Windows (this test asserted that the
        # docs did not claim macOS while CI had no macOS leg)
        for rel in (("CONVENTIONS.md",), ("docs", "development.md")):
            with self.subTest(path="/".join(rel)):
                text = " ".join(read(*rel).split())
                self.assertIn("the suite on Linux, Windows and macOS on every push", text)
                self.assertIn("`revali merge` waits for it", text)
                self.assertIn("test.yml", text)
                self.assertNotIn("Linux and Windows on every push", text)

    def test_readme_says_where_ci_runs_and_what_a_mac_ssh_host_needs(self):
        # macos-ci AC-6; review round 1 F1: under Requirements
        text = read("README.md")
        requirements = text.split("\n## Requirements\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn(
            "- CI runs the suite on Linux, Windows and macOS hosts; no real review has run on "
            "macOS yet\n",
            requirements,
        )
        ssh = next(
            ln
            for ln in read("docs", "sandbox.md").splitlines()
            if ln.startswith('| `runner = "ssh"`')
        )
        self.assertIn("Homebrew's coreutils", ssh)
        self.assertIn("`gnubin`", ssh)
        self.assertIn("not verified end to end", ssh)

    def test_readme_within_its_cap(self):
        # AC-7; docs/readme-refresh AC-8 raised the cap from 170 to 200
        self.assertLessEqual(len(read("README.md").splitlines()), 200)


if __name__ == "__main__":
    unittest.main()
