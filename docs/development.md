# Development

The commands for working on revali itself: its test suite and the scripts in `tools/`.

```
python tests/run_parallel.py                        # the suite, one worker per CPU (-j N, or RUN_PARALLEL_JOBS=N); --shard K/N runs one of N parts; --durations-out tests/durations.json refreshes the class times that balance them
python tests/run_parallel.py tests.test_pipeline    # a module, a class or a test, as for unittest
python -m unittest discover -s tests -t .           # the same tests, serially
python tests/fixtures/make_sample_repo.py "<dir>"   # throwaway sample project
python tools/backfill_archive.py owner/name         # rebuild the archive of PRs merged before archive_dir existed
python tools/review_bench.py --dry-run              # the reviewer benchmark over bench/cases/; without --dry-run it spends and needs --budget-usd (or --budget-tokens, bench/README.md)
python tools/bench_case.py --list <repo archive>    # the rounds a benchmark case can be built from (bench/README.md)
python tools/doc_audit.py --dry-run                 # the documentation audit; without --dry-run it spends and needs --budget-usd (docs/releasing.md)
```

Tests use a fake `gh` (via `REVALI_GH_CMD`) and real `git`, each test in its own copy of a fixture
repository (built once per process), which is why the parallel runner exists.
