# Development

The commands for working on revali itself: its test suite and the scripts in `tools/`.

```
python tests/run_parallel.py                        # the suite, one worker per CPU (-j N, or RUN_PARALLEL_JOBS=N); --shard K/N runs one of N parts; --durations-out FILE records the class times that balance them
python tests/run_parallel.py tests.test_pipeline    # a module, a class or a test, as for unittest
python -m unittest discover -s tests -t .           # the same tests, serially
python tests/fixtures/make_sample_repo.py "<dir>"   # throwaway sample project
python tools/backfill_archive.py owner/name         # rebuild the archive of PRs merged before archive_dir existed
python tools/review_bench.py --dry-run              # the reviewer benchmark over bench/cases/; without --dry-run it spends and needs --budget-usd (or --budget-tokens, bench/README.md)
python tools/bench_case.py --list <repo archive>    # the rounds a benchmark case can be built from (bench/README.md)
python tools/doc_audit.py --dry-run                 # the documentation audit; without --dry-run it spends and needs --budget-usd (docs/releasing/audit.md)
```

Tests use a fake `gh` (via `REVALI_GH_CMD`) and real `git`, each test in its own copy of a fixture
repository (built once per process), which is why the parallel runner exists.

In a test built on `RepoCase` ([tests/helpers.py](../tests/helpers.py)):

- revali's calls of the fake `gh` start no process: the test process answers them with the code the program
  runs. A test that sets another `REVALI_GH_CMD`, or replaces `subprocess.run` or `subprocess.Popen`, gets what
  it asked for.
- revali does not take the 3-second pause before it tries a failed `git` or `gh` command again. A test of the
  pause itself sets `real_pause = True` on its class. The pause before a repeated `wsl.exe` call is another one
  and stays: such a test sets `wsl_retry_wait_s = 0`.

## revali's own CI

revali's own CI ([.github/workflows/test.yml](../.github/workflows/test.yml)) runs lint and the suite on Linux,
Windows and macOS on every push, and `revali merge` waits for it as it waits for any project's checks.

Every leg runs as jobs in parallel, each one shard of the suite (`RUN_PARALLEL_SHARD=K/N`, the same as
`tests/run_parallel.py --shard K/N`), which together run every test once on each:

| System | Jobs | What is different there |
|---|---|---|
| Ubuntu | two for each Python version | two workers per CPU; lint runs on the first 3.x job only |
| Windows | eleven | the tests' temporary files go to `RUNNER_TEMP`, on a faster drive than `TEMP`, where short (8.3) file names are turned on; the real `git.exe` is before Git for Windows' launcher on PATH, which saves a process on every git call |
| macOS | five | two workers per CPU; GNU coreutils are installed first, since the sandbox runs each step under `timeout` |

- The 20 jobs, 5 of them macOS, are all a free GitHub account runs at once, so two runs at the same time wait
  for each other.
- The shards are balanced by recorded seconds per test class: [tests/durations.json](../tests/durations.json)
  for Windows, [tests/durations-linux.json](../tests/durations-linux.json) for Ubuntu and macOS. Starting a
  process costs so much more on Windows that one file cannot serve all three. `RUN_PARALLEL_DURATIONS` names
  the file a run uses, the Windows one by default. The runner's docstring says how to refresh both.
- [tests/test_time_budget.py](../tests/test_time_budget.py) fails when the seconds recorded on Windows add up to
  more than the suite's budget.
- revali's own `revali.toml` raises `checks_timeout_min` above the job's `timeout-minutes`; its comment has the
  measured times.
- A leg's time depends on the runner it lands on, so every leg prints the CPU model and the logical processor
  count before the suite ([.github/runner_facts.py](../.github/runner_facts.py)).

## Measuring the Reviewer

How often the reviewer finds a bug it is known to have found before is measured by
[tools/review_bench.py](../tools/review_bench.py), which replays archived review rounds as a first round;
[bench/README.md](../bench/README.md) says how to run it and build a case.
