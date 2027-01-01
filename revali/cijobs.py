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
LOST = "lost"  # the bucket of a check that was started again and is not listed
_LINK = re.compile(r"/actions/runs/(\d+)/job/(\d+)")
_FIELDS = {
    # steps stays null when the answer has none: that is not the same as no step
    "jobs": "{status, created_at, completed_at, steps: (.steps | if . then length else . end)}",
    "runs": "{status, run_attempt}",
}


def _name(check: dict) -> str:
    return str(check.get("name", "?"))


def _ids(check: dict) -> Tuple[str, str]:
    """(workflow run, job) from a check's link; ("", "") for another CI than GitHub Actions."""
    m = _LINK.search(str(check.get("link") or ""))
    return (m.group(1), m.group(2)) if m else ("", "")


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
    """What one `revali merge` knows about the checks that got no machine. A check is told by
    its workflow run and its name: two workflows may use one name."""

    def __init__(self, cwd: str, log: Optional[RunLog], logs_dir: str):
        self.cwd, self.log, self.logs_dir = cwd, log, logs_dir
        # (workflow run, check name) -> how often that run was started again
        self.again: Dict[Tuple[str, str], int] = {}
        self._jobs: Dict[str, bool] = {}  # job id -> whether it ended without a step
        # workflow run -> (the attempt that was started again, when, how often by this merge)
        self._runs: Dict[str, Tuple[int, float, int]] = {}

    def _say(self, text: str) -> None:
        if self.log:
            self.log.stage("merge", text)

    @staticmethod
    def pause(count: int) -> float:
        """Seconds between rerun `count` and the next one."""
        return min(AGAIN_WAIT_S * 2 ** (count - 1), AGAIN_WAIT_MAX_S) if count else 0

    def count(self, check: dict) -> int:
        return self.again.get((_ids(check)[0], _name(check)), 0)

    def label(self, check: dict) -> str:
        """What is said about a check without a result, in the brackets after its name."""
        state = "not reported" if check.get("bucket") == LOST else "no machine"
        count = self.count(check)
        return state + (", started again %s" % times(count) if count else "")

    def lost(self, checks: List[dict]) -> List[dict]:
        """The checks that were started again and that `checks` does not list."""
        listed = {(_ids(c)[0], _name(c)) for c in checks}
        return [
            {"name": name, "bucket": LOST, "link": "/actions/runs/%s/job/0" % run}
            for run, name in self.again
            if (run, name) not in listed
        ]

    def sort(self, failed: List[dict]) -> Tuple[List[dict], List[dict]]:
        """(those that failed, those without a result) of the checks gh lists as failed or
        cancelled. When all of them are without a result, their runs are started again."""
        idle = [c for c in failed if self._no_step(c)]
        bad = [c for c in failed if c not in idle]
        if not bad:
            bad = self._requeue(idle)
        return bad, [c for c in idle if c not in bad]

    def _no_step(self, check: dict) -> bool:
        run, number = _ids(check)
        if not number:
            return False
        if number not in self._jobs:
            job, why = _ask("jobs", number, self.cwd, self.log)
            if job is not None and not isinstance(job.get("steps"), int):
                job, why = None, "no steps in GitHub's answer"
            if job is None:
                self._say("could not tell whether %s got a machine: %s" % (_name(check), why))
                return False
            self._jobs[number] = job.get("status") == "completed" and job["steps"] == 0
            if self._jobs[number]:
                self._record(check, run, number, job)
        return self._jobs[number]

    def _record(self, check: dict, run: str, number: str, job: dict) -> None:
        """One line per job, also when a second `revali merge` meets it again."""
        if not self.logs_dir:
            return
        row = {"check": _name(check), "run": run, "job": number}
        row.update({k: job.get(k) for k in ("created_at", "completed_at")})
        path = os.path.join(self.logs_dir, RECORD)
        try:
            os.makedirs(self.logs_dir, exist_ok=True)
            with open(path, "a+", encoding="utf-8", newline="\n") as fh:
                fh.seek(0)
                if '"job": "%s"' % number not in fh.read():
                    fh.write(json.dumps(row) + "\n")
        except OSError as exc:
            self._say("warning: could not write %s: %s" % (RECORD, exc))

    def _requeue(self, idle: List[dict]) -> List[dict]:
        """Start each finished workflow run of `idle` again, once per attempt; the checks for
        which that did not work."""
        by_run: Dict[str, List[dict]] = {}
        for c in idle:
            by_run.setdefault(_ids(c)[0], []).append(c)
        bad = []
        for run, checks in by_run.items():
            names = [_name(c) for c in checks]
            why = self._requeue_run(run, names)
            if why:
                self._say("could not start %s again: %s" % (", ".join(names), why))
                bad += checks
        return bad

    def _requeue_run(self, run: str, names: List[str]) -> str:
        found, why = _ask("runs", run, self.cwd, self.log)
        if found is None:
            return why
        attempt = found.get("run_attempt")
        if not isinstance(attempt, int):
            return "no run_attempt in GitHub's answer"
        last, when, count = self._runs.get(run, (0, 0.0, 0))
        if found.get("status") != "completed" or attempt == last:
            return ""  # its other jobs still run, or the rerun does not show yet
        if time.monotonic() - when < self.pause(count):
            return ""
        why = _start_again(run, self.cwd, self.log)
        if why:
            # a first try that timed out may have worked all the same
            now, _ = _ask("runs", run, self.cwd, self.log)
            if not now or now.get("run_attempt") == attempt:
                return why
        self._runs[run] = (attempt, time.monotonic(), count + 1)
        for name in names:
            self.again[(run, name)] = attempt  # attempt n is the run started again n - 1 times
        self._say("no machine took %s; started again (time %d)" % (", ".join(names), attempt))
        return ""
