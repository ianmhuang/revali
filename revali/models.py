"""Model selection: explicit names pass through, "auto" is relative to the Developer's model.

Tiers are an engine's ladder, weakest first (defaults.toml [engines.<name>] tiers).
"""

import re
from dataclasses import dataclass
from typing import Iterable, List, Optional

AUTO = "auto"
REVIEWER, DIAGNOSER = "reviewer", "diagnoser"


@dataclass
class Resolved:
    model: str
    fallback: str
    reason: str  # "" when the model was set explicitly
    limited: bool = False  # `reviewer_top` kept `auto` from picking a higher tier


def _normal(name: str) -> str:
    """A model name for ladder matching: lower case, each run of spaces, underscores and
    hyphens one hyphen, so a display name ("Gemini 4 Neon (Medium)") reads like an id."""
    return re.sub(r"[\s_-]+", "-", (name or "").strip().lower())


def tier_index(model: str, tiers: List[str]) -> Optional[int]:
    """Index of the tier whose name appears in the model id or display name; None when no
    tier matches. Case, spaces and underscores do not count (`_normal`)."""
    m = _normal(model)
    if not m:
        return None
    for i, tier in enumerate(tiers):
        t = _normal(tier)
        if m == t or t in m:
            return i
    return None


def on_foreign_ladder(model: str, ladders: Iterable[List[str]]) -> bool:
    return any(tier_index(model, tiers) is not None for tiers in ladders)


def against_author(model: str, author_model: str, tiers: List[str]) -> str:
    """Where `model` stands against the author's tier, for a reviewer the user picked."""
    mine, theirs = tier_index(model, tiers), tier_index(author_model, tiers)
    if mine is None:
        return "%s is not on the ladder" % model
    if theirs is None:
        return (
            "author model not given"
            if not author_model
            else "author %s is not on the ladder" % author_model
        )
    if mine > theirs:
        return "above author %s" % author_model
    if mine == theirs:
        return "the same tier as author %s" % author_model
    return "below author %s" % author_model


def resolve(
    role: str,
    requested: str,
    fallback_requested: str,
    author_model: str,
    tiers: List[str],
    foreign_ladders: Iterable[List[str]] = (),
    reviewer_top: str = "",
) -> Resolved:
    """Pick the model for a role.

    auto, reviewer: one tier above the author (top stays top; unknown or foreign author -> top),
    but none above `reviewer_top`, a name in `tiers` ("" = no limit).
    auto, diagnoser: one tier below the author (bottom stays bottom; unknown -> one below top).
    auto fallback: the tiers below the chosen one, strongest first ("" at the bottom); for
    the reviewer none: it runs on the model it was given or stops, and the user decides
    (PR #99 round 5, Ian 2026-11-19). An explicit fallback is used as written.
    """
    if not tiers:
        raise ValueError("engine has no tiers")
    top = len(tiers) - 1
    reason, limited = "", False
    if requested.strip().lower() == AUTO:
        idx = tier_index(author_model, tiers)
        highest = tiers.index(reviewer_top) if role == REVIEWER and reviewer_top else top
        if idx is None:
            if not author_model:
                why = "author model not given"
            elif on_foreign_ladder(author_model, foreign_ladders):
                why = "author %s is on another engine's ladder" % author_model
            else:
                why = "author model %s is not on the ladder" % author_model
            chosen = highest if role == REVIEWER else max(0, top - 1)
            limited = highest < top
            if chosen == top:
                using = "the top tier"
            elif role == REVIEWER:
                using = "reviewer_top %s" % reviewer_top
            else:
                using = "one below the top"
            reason = "auto: %s, using %s" % (why, using)
        elif role == REVIEWER and min(top, idx + 1) > highest:
            chosen, limited = highest, True
            reason = "auto: reviewer_top is %s (author %s)" % (reviewer_top, author_model)
        elif role == REVIEWER:
            chosen = min(top, idx + 1)
            reason = (
                "auto: one tier above author %s" % author_model
                if chosen > idx
                else "auto: author %s is already at the top" % author_model
            )
        else:
            chosen = max(0, idx - 1)
            reason = (
                "auto: one tier below author %s" % author_model
                if chosen < idx
                else "auto: author %s is already at the bottom" % author_model
            )
        model = tiers[chosen]
    else:
        model = requested.strip()

    if fallback_requested.strip().lower() == AUTO:
        j = tier_index(model, tiers)
        fallback = ",".join(reversed(tiers[:j])) if j and role != REVIEWER else ""
    else:
        fallback = fallback_requested.strip()
    return Resolved(model=model, fallback=fallback, reason=reason, limited=limited)
