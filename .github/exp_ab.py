"""python ab.py <rep count> <arm> ... : time the same tests in every arm on one machine.
An arm is name:saved:tempdir; an empty tempdir keeps the one that is there."""

import json
import os
import re
import statistics as S
import subprocess
import sys
import tempfile
import time

MODS = ["test_merge_after_refusal", "test_required_checks", "test_archive_on_merge"]
MODS += ["test_review_titlemerge"]
reps = int(sys.argv[1])
arms = [a.split(":", 2) for a in sys.argv[2:]]
T = {}
bad = {}
for r in range(reps):
    for name, saved, temp in (arms if r % 2 == 0 else arms[::-1]):
        fd, stats = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)
        env = dict(os.environ, EXP_SAVED=saved, EXP_STATS=stats)
        env.pop("RUN_PARALLEL_SHARD", None)
        if temp:
            env.update(TEMP=temp, TMP=temp, TMPDIR=temp)
        t = time.time()
        p = subprocess.run(
            [
                sys.executable,
                "tests/run_parallel.py",
                *os.environ.get("AB_ARGS", "").split(),
                *["tests." + m for m in MODS],
            ],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        T.setdefault(name, []).append(time.time() - t)
        bad.setdefault(name, set()).update(
            re.findall(r"^(?:FAIL|ERROR): .*", p.stdout + p.stderr, re.M)
        )
        tot = {}
        for line in open(stats, encoding="utf-8"):
            for k, v in json.loads(line).items():
                tot[k] = tot.get(k, 0) + v
        os.remove(stats)
        print(
            "AB",
            name,
            "rep",
            r + 1,
            "%.1f s" % T[name][-1],
            (re.findall(r"^Ran .*", p.stdout + p.stderr, re.M) or ["?"])[-1],
            {k: round(v, 1) for k, v in tot.items()},
            flush=True,
        )
for n, v in T.items():
    print("AB-TOTAL", n, "median %.1f s" % S.median(v), "failed", sorted(bad[n])[:10])
