"""Time this job's shard with 1, 2 and 3 workers per CPU on one machine, and list what failed.

The order changes with the shard number, so that no setting always runs first.
"""

import os
import re
import subprocess
import sys
import time

cpus = os.cpu_count() or 1
turn = int((os.environ.get("RUN_PARALLEL_SHARD") or "1/1").split("/")[0]) % 3
times = [1, 2, 3]
fails = {}
for k in times[turn:] + times[:turn]:
    start = time.time()
    cmd = [sys.executable, "tests/run_parallel.py", "-j", str(k * cpus), *sys.argv[1:]]
    try:
        res = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200
        )
        text = res.stdout + res.stderr
    except subprocess.TimeoutExpired:
        text = "TIMEOUT"
    took = time.time() - start
    ran = re.findall(r"^Ran .*\(shard.*", text, re.M)
    found = re.findall(r"^(?:FAIL|ERROR): (\S+ \([^)]*\))", text, re.M)
    fails[k] = set(found)
    odd = re.findall(r"^(?:OK|FAILED)\b.*|^TIMEOUT$", text, re.M)[-1:]
    print(
        "JOBS x%d workers %d: %.1f s" % (k, k * cpus, took),
        ran[-1:],
        len(fails[k]),
        odd,
        flush=True,
    )
for name in sorted(set().union(*fails.values())):
    print("FAILED-IN", "".join(str(k) for k in times if name in fails[k]), name)
