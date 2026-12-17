"""`revali stats`: what history.jsonl says about how the pipeline is doing."""

import argparse
import datetime
import re
from collections import defaultdict
from typing import Dict, List, Optional

from revali.state import read_history

TERMINAL = ("ready_to_merge", "merged", "needs_human")
BY = ("month", "version")
UNKNOWN = "(unknown)"
# what `last_verdict` can say once round 1, and the validation after it, has a result; an
# APPROVE row is a run that ended between the two, and a later row has the result
ROUND_RESULTS = ("CHANGES_REQUESTED", "NEEDS_INFO", "PASS", "FAIL")
_DATE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})(?=[T ]|$)")
_VERSION = re.compile(r"([0-9]{1,9}(?:\.[0-9]{1,9})*)((?:[-+].*)?)")


def row_date(row: dict) -> Optional[datetime.date]:
    """The date written in the row's `at`, in the zone it was written in; None when there
    is none to read."""
    found = _DATE.match(str(row.get("at") or ""))
    if not found:
        return None
    try:
        return datetime.date(*(int(part) for part in found.groups()))
    except ValueError:  # 2026-02-30
        return None


def since_date(text: str) -> datetime.date:
    """The argparse type of `--since`."""
    day = row_date({"at": text}) if len(text) == len("YYYY-MM-DD") else None
    if day is None:
        raise argparse.ArgumentTypeError("%r is not a date written YYYY-MM-DD" % text)
    return day


def repo_name(text: str) -> str:
    """The argparse type of `--repo`: an empty value is an unset shell variable, say."""
    if not text.strip():
        raise argparse.ArgumentTypeError("the repository name is empty")
    return text


def _key(row: dict) -> tuple:
    return (row.get("repo") or "(unknown repo)", row.get("branch") or "", int(row.get("pr") or 0))


def histories(rows: List[dict]) -> List[List[dict]]:
    """The rows of each pipeline (repo, branch, PR), in the order they were written."""
    found: Dict[tuple, List[dict]] = {}
    for r in rows:
        found.setdefault(_key(r), []).append(r)
    return list(found.values())


def pipelines(rows: List[dict]) -> List[dict]:
    """Collapse history rows into one record per pipeline (repo, branch, PR).

    Every stop writes a row (needs_action, ready_to_merge, merged...), and the
    counters and cost in each row are cumulative, so the last row of a pipeline
    is its current state. `fallback` and `merged_outside` are kept if any row set them."""
    return [_collapse(history) for history in histories(rows)]


def _collapse(history: List[dict]) -> dict:
    last = dict(history[-1])
    if len(history) > 1:
        for flag in ("fallback", "merged_outside"):
            last[flag] = any(bool(r.get(flag)) for r in history)
    return last


def first_round(history: List[dict]) -> str:
    """How the pipeline's first round ended, or "" when no row says."""
    for r in history:
        if r.get("rounds") == 1 and r.get("last_verdict") in ROUND_RESULTS:
            return r["last_verdict"]
    return ""


def _group(history: List[dict], by: str) -> tuple:
    """(sort key, label) of the group the pipeline's first row puts it in."""
    if by == "month":
        day = row_date(history[0])
        if day is not None:
            label = "%04d-%02d" % (day.year, day.month)
            return (0, label), label
    else:
        label = str(history[0].get("revali_version") or "")
        found = _VERSION.fullmatch(label)
        if found:
            numbers = tuple(int(part) for part in found.group(1).split("."))
            # 1.0.0-rc.1 comes before 1.0.0
            return (0, numbers, not found.group(2), label), label
    return (1,), UNKNOWN


def trend(kept: List[List[dict]], by: str) -> List[str]:
    """One table row per month or version, oldest first."""
    groups: Dict[tuple, List[List[dict]]] = defaultdict(list)
    for history in kept:
        groups[_group(history, by)].append(history)
    with_tokens = any(_tokens(history[-1]) for history in kept)
    header = (
        "| %s | runs | first round changes requested | first round failed validation "
        "| first-try pass | mean rounds | cost |" % by
    )
    out = [
        header + (" tokens without a price |" if with_tokens else ""),
        "|---|---|---|---|---|---|---|" + ("---|" if with_tokens else ""),
    ]
    for (_, label), members in sorted(groups.items()):
        results = [result for result in map(first_round, members) if result]
        items = [_collapse(history) for history in members]
        first_try, mean_rounds, cost = _figures(items)
        out.append(
            "| %s | %d | %s | %s | %s | %s | $%.2f |"
            % (
                label,
                len(items),
                _rate(results.count("CHANGES_REQUESTED"), len(results)),
                _rate(results.count("FAIL"), len(results)),
                first_try,
                mean_rounds,
                cost,
            )
            + (" {:,} |".format(sum(_tokens(r) for r in items)) if with_tokens else "")
        )
    return out


def _rate(count: int, total: int) -> str:
    return "%d/%d" % (count, total) if total else "-"


def _figures(items: List[dict]) -> tuple:
    """(first-try pass, mean rounds, cost) of some pipelines, the first two as printed."""
    passed = [r for r in items if r.get("stage") in ("ready_to_merge", "merged")]
    first_try = [r for r in passed if int(r.get("fixes", 0)) == 0]
    terminal = [r for r in items if r.get("stage") in TERMINAL]
    rounds = [int(r.get("rounds", 0)) for r in terminal if int(r.get("rounds", 0)) > 0]
    mean_rounds = ("%.1f" % (sum(rounds) / len(rounds))) if rounds else "-"
    cost = sum(float(r.get("cost_usd", 0) or 0) for r in items)
    return _rate(len(first_try), len(passed)), mean_rounds, cost


def _tokens(row: dict) -> int:
    try:
        return int(row.get("tokens") or 0)
    except (TypeError, ValueError):
        return 0


def summarise(
    rows: List[dict],
    by: str = "",
    since: Optional[datetime.date] = None,
    repo: Optional[str] = None,
) -> str:
    if not rows:
        return "no runs recorded yet"
    kept = histories(rows)
    lead = []
    if repo is not None:
        lead.append("repo %s" % repo)
        kept = [h for h in kept if str(h[0].get("repo") or "").lower() == repo.lower()]
    if since is not None:
        lead.append("started on or after %s" % since.isoformat())
        dated = [h for h in kept if row_date(h[0]) is not None]
        undated = len(kept) - len(dated)
        kept = [h for h in dated if row_date(h[0]) >= since]
    if lead:
        lead = ["only: " + ", ".join(lead)]
        if since is not None and undated:
            lead.append("left out, no readable date in the first row: %d" % undated)
        if not kept:
            return "\n".join(lead + ["no runs match"])
    runs = [_collapse(history) for history in kept]
    counts = "history rows: %d, pipelines: %d" % (sum(len(h) for h in kept), len(runs))
    table = trend(kept, by) if by else _by_repo(runs)
    return "\n".join(lead + [counts, ""] + table + _totals(runs))


def _by_repo(runs: List[dict]) -> List[str]:
    by_repo = defaultdict(list)
    for r in runs:
        by_repo[r.get("repo") or "(unknown repo)"].append(r)
    # tokens of sessions on an engine that reports no price: a column only when a run has some
    priced_only = not any(_tokens(r) for r in runs)
    header = (
        "| repo | runs | reached verdict | first-try pass | merged | needs human "
        "| fallback | mean rounds | cost |" + ("" if priced_only else " tokens without a price |")
    )
    out = [header, "|---|---|---|---|---|---|---|---|---|" + ("" if priced_only else "---|")]
    for repo, items in sorted(by_repo.items()):
        terminal = [r for r in items if r.get("stage") in TERMINAL]
        merged = [r for r in items if r.get("stage") == "merged"]
        human = [r for r in items if r.get("stage") == "needs_human"]
        fallback = [r for r in items if r.get("fallback")]
        first_try, mean_rounds, cost = _figures(items)
        out.append(
            "| %s | %d | %d | %s | %d | %d | %d | %s | $%.2f |"
            % (
                repo,
                len(items),
                len(terminal),
                first_try,
                len(merged),
                len(human),
                len(fallback),
                mean_rounds,
                cost,
            )
            + ("" if priced_only else " {:,} |".format(sum(_tokens(r) for r in items)))
        )
    return out


def _totals(runs: List[dict]) -> List[str]:
    """The lines under the table."""
    out = []
    models = defaultdict(int)
    for r in runs:
        for m in r.get("models", []) or []:
            models[m] += 1
    if models:
        out += [
            "",
            "models seen: " + ", ".join("%s (%d)" % (m, n) for m, n in sorted(models.items())),
        ]
    verdicts = defaultdict(int)
    for r in runs:
        verdicts[r.get("last_verdict") or "-"] += 1
    out += ["last verdicts: " + ", ".join("%s %d" % (k, v) for k, v in sorted(verdicts.items()))]
    issues = sum(int(r.get("issues", 0) or 0) for r in runs)
    out += ["issues opened: %d" % issues]
    outside = [r for r in runs if r.get("stage") == "merged" and r.get("merged_outside")]
    closed = [r for r in runs if r.get("stage") == "closed"]
    out += [
        "merged outside `revali merge`: %d, closed without merging: %d"
        % (len(outside), len(closed))
    ]
    return out


def cmd_stats(args) -> int:
    from revali.config import ConfigError, history_path, load_user_config

    try:
        path = history_path(load_user_config())
    except ConfigError:
        path = history_path(None)
    print("history: %s" % path)
    print(summarise(read_history(path), by=args.by, since=args.since, repo=args.repo))
    return 0
