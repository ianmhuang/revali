"""`revali stats`: what history.jsonl says about how the pipeline is doing."""

import argparse
import datetime
import re
from collections import defaultdict
from typing import Dict, List, Optional

from revali.state import read_history

TERMINAL = ("ready_to_merge", "merged", "needs_human")
BY = ("month", "version", "model", "kind")
UNKNOWN = "(unknown)"
CAUSES = ("test", "code", "env", "unknown")  # of a failed validation, as a diagnosis names them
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


def _first_model(history: List[dict]) -> str:
    """The model of the first review round: `models` lists them as they came in."""
    for r in history:
        models = r.get("models")
        if isinstance(models, list) and models and isinstance(models[0], str):
            return models[0]
    return ""


def _kind(history: List[dict]) -> str:
    """The last `kind:` a row names, or "" when they are all from before the field."""
    kinds = [r["kind"] for r in history if isinstance(r.get("kind"), str)]
    return kinds[-1] if kinds else ""


def _group(history: List[dict], by: str) -> tuple:
    """(sort key, label) of the group the pipeline is in: by its first row for a month or a
    version, else by `_first_model` or `_kind`; by repository when `by` is empty."""
    if not by:
        label = history[0].get("repo") or "(unknown repo)"
        return (0, label), label
    if by in ("model", "kind"):
        label = _first_model(history) if by == "model" else _kind(history)
        return ((0, label), label) if label else ((1,), UNKNOWN)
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
    """One table row per group of `_group`; months and versions oldest first."""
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
    quality: bool = False,
) -> str:
    if not rows:
        return "no runs recorded yet"
    everything = kept = histories(rows)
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
    if quality:
        return "\n".join(lead + [counts, ""] + quality_table(kept, everything, by))
    table = trend(kept, by) if by else _by_repo(runs)
    return "\n".join(lead + [counts, ""] + table + _totals(runs))


def quality_table(kept: List[List[dict]], everything: List[List[dict]], by: str) -> List[str]:
    """`--quality`: one table row per group of `_group`, then the lines on escaped bugs.
    `everything` is the whole history: a fix outside `kept` still names a pull request in it."""
    groups: Dict[tuple, List[List[dict]]] = defaultdict(list)
    for history in kept:
        groups[_group(history, by)].append(history)
    escaped = _escaped(everything)
    out = [
        "| %s | runs | passed in one round | failed validations by cause | criteria without a "
        "test | test lines per code line | reviewer test lines per criterion | escaped bugs |"
        % (by or "repo"),
        "|---|---|---|---|---|---|---|---|",
    ]
    for (_, label), members in sorted(groups.items()):
        cells = [
            str(len(members)),
            _one_round(members),
            _causes(members),
            _sums(members, "acs_untested", "acs", "%d/%d"),
            _sums(members, "test_lines", "code_lines"),
            _sums(members, "reviewer_test_lines", "acs"),
            _escapes(members, escaped),
        ]
        out.append("| %s | %s |" % (label, " | ".join(cells)))
    shown = {_pull(history) for history in kept}
    inside = [fix for target, fixes in escaped.items() if target in shown for fix in fixes]
    chosen = {id(history) for history in kept}
    outside = sum(
        id(fix) in chosen for target in escaped if target not in shown for fix in escaped[target]
    )
    return out + _escape_lines(inside, outside)


def _pull(history: List[dict]) -> tuple:
    """(repository in lower case, pull request number)."""
    repo, _, number = _key(history[0])
    return str(repo).lower(), number


def _count(value) -> Optional[int]:
    """A whole number from 0 up, or None."""
    return value if type(value) is int and value >= 0 else None


def _recorded(history: List[dict]) -> bool:
    """Some row is from a revali that records what `--quality` shows."""
    return bool(_kind(history))


def _all_rounds(history: List[dict]) -> int:
    """The review rounds of a pipeline in all. `rounds` counts from 1 again after a rebase or
    `revali reset`, so the rounds of each count are added up."""
    total = 0
    before: dict = {}
    for r in history:
        if before and _restarted(before, r):
            total += int(before.get("rounds", 0))
        before = r
    return total + int(before.get("rounds", 0))


def _restarted(before: dict, row: dict) -> bool:
    """`row` counts its rounds anew. With the same number in both rows it does when the round
    of `before` had its result already and `row` ended another one: with another result, or
    for more money. A Reviewer session that stopped before its round ended costs money too, so
    the cost says so only in the row of a run that ended with a result. A round approved but
    not validated is continued for nothing, unless the validation fails and is diagnosed: such
    a failure after a restart is not told apart, and counts as the same round."""
    count, rounds = int(before.get("rounds", 0)), int(row.get("rounds", 0))
    if rounds != count:
        return rounds < count
    was, now = before.get("last_verdict"), row.get("last_verdict")
    spent = row.get("stage") in ("needs_action", "ready_to_merge") and any(
        row.get(key) != before.get(key) for key in ("cost_usd", "tokens")
    )
    if count and was == "APPROVE":
        return now == "PASS" and spent
    if not count or was not in ROUND_RESULTS:
        return False
    return now != was or spent or (_ended_ready(before) and _ended_ready(row))


def _ended_ready(row: dict) -> bool:
    """A run that ended ready to merge, not a later stop of `revali merge`."""
    return row.get("stage") == "ready_to_merge" and row.get("exit") == 0


def _one_round(members: List[List[dict]]) -> str:
    passed = [h for h in members if any(r.get("stage") in ("ready_to_merge", "merged") for r in h)]
    return _rate(sum(_all_rounds(h) == 1 for h in passed), len(passed))


def _causes(members: List[List[dict]]) -> str:
    found = dict.fromkeys(CAUSES, 0)
    members = [h for h in members if _recorded(h)]
    if not members:
        return "-"
    for r in (r for h in members for r in h):
        causes = r.get("failed_causes")
        for cause in causes if isinstance(causes, list) else []:
            found[cause if isinstance(cause, str) and cause in found else "unknown"] += 1
    rounds = sum(_all_rounds(h) for h in members)
    return "%s (%d round%s)" % (
        ", ".join("%s %d" % item for item in found.items()),
        rounds,
        "" if rounds == 1 else "s",
    )


def _sums(members: List[List[dict]], part: str, whole: str, form: str = "") -> str:
    """The sum of `part` over the sum of `whole`, each from the last row of a pipeline that
    holds both: as `form`, else divided."""
    parts = wholes = 0
    for history in members:
        pairs = [(_count(r.get(part)), _count(r.get(whole))) for r in history]
        pairs = [pair for pair in pairs if None not in pair]
        if pairs:
            parts += pairs[-1][0]
            wholes += pairs[-1][1]
    if not wholes:
        return "-"
    return form % (parts, wholes) if form else "%.1f" % (parts / wholes)


def _escaped(everything: List[List[dict]]) -> Dict[tuple, List[List[dict]]]:
    """The merged fixes of each pull request that brought a bug in."""
    found: Dict[tuple, List[List[dict]]] = defaultdict(list)
    for history in everything:
        number = _last(history, "escaped_from", _count)
        if number and history[-1].get("stage") == "merged":
            found[_pull(history)[0], number].append(history)
    return found


def _last(history: List[dict], field: str, read):
    """What `read` makes of `field` in the last row of a run that was ready to merge: a field
    the author has taken out since is not given. None without such a row."""
    written = [r for r in history if "acs" in r or "escaped_from" in r]
    return read(written[-1].get(field)) if written else None


def _escapes(members: List[List[dict]], escaped: Dict[tuple, List[List[dict]]]) -> str:
    """Escaped bugs out of the merged changes of the group."""
    count = merged = 0
    for history in members:
        fixes = len(escaped.get(_pull(history), ()))
        count += fixes
        merged += bool(fixes) or history[-1].get("stage") == "merged"
    if not count and not any(_recorded(h) for h in members):
        return "-"
    return _rate(count, merged)


def _escape_lines(inside: List[List[dict]], outside: int) -> List[str]:
    """Under the table: how the bugs counted in it were found, and those it cannot place."""
    out = []
    if inside:
        ways: Dict[str, int] = defaultdict(int)
        for fix in inside:
            ways[_last(fix, "found_by", lambda v: v if isinstance(v, str) else None) or ""] += 1
        missing = ways.pop("", 0)
        named = ["%s %d" % item for item in sorted(ways.items())]
        gaps = [
            _last(fix, "ac_gap", lambda v: v if isinstance(v, bool) else None) for fix in inside
        ]
        gaps = [gap for gap in gaps if gap is not None]
        out.append(
            "escaped bugs found by: %s; a criterion was wrong or missing: %d of %d"
            % (
                ", ".join(named + (["not given %d" % missing] if missing else [])),
                sum(gaps),
                len(gaps),
            )
        )
    if outside:
        out.append("escaped bugs from a pull request that is not in the table: %d" % outside)
    return [""] + out if out else []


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
    print(
        summarise(
            read_history(path),
            by=args.by,
            since=args.since,
            repo=args.repo,
            quality=args.quality,
        )
    )
    return 0
