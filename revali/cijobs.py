"""CI jobs that got no machine: GitHub Actions ends a job it finds no runner for as cancelled or
failed, without a step. Such a job says nothing about the change, so `revali merge` starts its
workflow run again instead of taking it for a failure."""

import json
import os
import re
import time
from typing import Dict, List, Optional, Tuple

from revali.procs import ProcError, one_line, resolve, run_retry
from revali.state import RunLog

RECORD = "ci-no-machine.jsonl"  # in the branch's logs: one line per attempt without a machine
AGAIN_WAIT_S = 60  # between two reruns of one workflow run, doubled each time
AGAIN_WAIT_MAX_S = 900
_LINK = re.compile(r"/actions/runs/(\d+)/job/(\d+)")
_FIELDS = {
    "jobs": "{status, conclusion, created_at, completed_at, steps: (.steps // [] | length)}",
    "runs": "{status, run_attempt}",
}


def times(count: int) -> str:
    return "%d time%s" % (count, "" if count == 1 else "s")


def _ask(kind: str, number: str, cwd: str, log: Optional[RunLog]) -> Tuple[Optional[dict], str]:
    """(the job or the workflow run as GitHub has it, "") or (None, why not)."""
    path = "repos/{owner}/{repo}/actions/%s/%s" % (kind, number)
    try:
        res = run_retry(
            resolve("gh") + ["api", path, "--jq", _FIELDS[kind]],
            cwd=cwd,
            log=log.detail if log else None,
            timeout=120,
        )
        found = json.loads(res.stdout) if res.ok else None
    except (ProcError, ValueError) as exc:
        return None, one_line(str(exc), 300)
    if not isinstance(found, dict):
        return None, one_line(res.text, 300) or "exit %d" % res.returncode
    return found, ""


def _start_again(number: str, cwd: str, log: Optional[RunLog]) -> str:
    """Start the jobs of a workflow run that did not pass again; "" or why it did not work."""
    try:
        res = run_retry(
            resolve("gh") + ["run", "rerun", number, "--failed"],
            cwd=cwd,
            log=log.detail if log else None,
            timeout=120,
        )
    except ProcError as exc:
        return one_line(str(exc), 300)
    return "" if res.ok else one_line(res.text, 300) or "exit %d" % res.returncode


class NoMachine:
    """What one `revali merge` knows about the checks that got no machine."""

    def __init__(self, cwd: str, log: Optional[RunLog], logs_dir: str):
        self.cwd, self.log, self.logs_dir = cwd, log, logs_dir
        self.again: Dict[str, int] = {}  # check name -> how often it was started again
        self._jobs: Dict[str, bool] = {}  # job id -> whether it ended without a step
        # workflow run -> (the attempt that was started again, when, how often so far)
        self._runs: Dict[str, Tuple[int, float, int]] = {}

    def _say(self, text: str) -> None:
        if self.log:
            self.log.stage("merge", text)

    @staticmethod
    def pause(count: int) -> float:
        """Seconds between rerun `count` and the next one."""
        return min(AGAIN_WAIT_S * 2 ** (count - 1), AGAIN_WAIT_MAX_S) if count else 0

    def label(self, name: str) -> str:
        count = self.again.get(name, 0)
        return "no machine" + (", started again %s" % times(count) if count else "")

    def sort(self, failed: List[dict]) -> Tuple[List[str], List[str]]:
        """(the names that failed, the names without a result) of the checks gh lists as failed
        or cancelled. When all of them are without a result, their runs are started again."""
        idle = [c for c in failed if self._no_step(c)]
        bad = [c for c in failed if c not in idle]
        if not bad:
            bad = self._requeue(idle)
        names = [[str(c.get("name", "?")) for c in group] for group in (bad, idle)]
        return names[0], [n for n in names[1] if n not in names[0]]

    def _no_step(self, check: dict) -> bool:
        m = _LINK.search(str(check.get("link") or ""))
        if not m:
            return False  # another CI than GitHub Actions
        number = m.group(2)
        if number not in self._jobs:
            job, why = _ask("jobs", number, self.cwd, self.log)
            if job is None:
                name = check.get("name", "?")
                self._say("could not tell whether %s got a machine: %s" % (name, why))
                return False
            self._jobs[number] = job.get("status") == "completed" and job.get("steps") == 0
            if self._jobs[number]:
                self._record(check, m.group(1), number, job)
        return self._jobs[number]

    def _record(self, check: dict, run: str, number: str, job: dict) -> None:
        if not self.logs_dir:
            return
        row = {"check": check.get("name", "?"), "run": run, "job": number}
        row.update({k: job.get(k) for k in ("created_at", "completed_at")})
        try:
            os.makedirs(self.logs_dir, exist_ok=True)
            path = os.path.join(self.logs_dir, RECORD)
            with open(path, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(row) + "\n")
        except OSError as exc:
            self._say("warning: could not write %s: %s" % (RECORD, exc))

    def _requeue(self, idle: List[dict]) -> List[dict]:
        """Start each finished workflow run of `idle` again, once per attempt; the checks for
        which that did not work."""
        by_run: Dict[str, List[dict]] = {}
        for c in idle:
            by_run.setdefault(_LINK.search(c["link"]).group(1), []).append(c)
        bad = []
        for number, checks in by_run.items():
            why = self._requeue_run(number, [str(c.get("name", "?")) for c in checks])
            if why:
                names = ", ".join(str(c.get("name", "?")) for c in checks)
                self._say("could not start %s again: %s" % (names, why))
                bad += checks
        return bad

    def _requeue_run(self, number: str, names: List[str]) -> str:
        found, why = _ask("runs", number, self.cwd, self.log)
        if found is None:
            return why
        attempt = found.get("run_attempt")
        last, when, count = self._runs.get(number, (None, 0.0, 0))
        if found.get("status") != "completed" or attempt == last:
            return ""  # its other jobs still run, or the rerun does not show yet
        if time.monotonic() - when < self.pause(count):
            return ""
        why = _start_again(number, self.cwd, self.log)
        if why:
            # a first try that timed out may have worked all the same
            now, _ = _ask("runs", number, self.cwd, self.log)
            if not now or now.get("run_attempt") == attempt:
                return why
        self._runs[number] = (attempt, time.monotonic(), count + 1)
        for name in names:
            self.again[name] = self.again.get(name, 0) + 1
        self._say("no machine took %s; started again (time %d)" % (", ".join(names), count + 1))
        return ""
