"""
engines/historical_intelligence/trends.py -- pure functions over one
identity's chronological RunRecord history (Stage 2). Every function here
assumes `records` is already sorted ascending by timestamp (assessor.py's
responsibility, done once) and never mutates its input.

"resolved" is deliberately scoped to "present in the run immediately
before the latest, absent from the latest" -- not "ever seen, now gone at
any point in history". The narrower definition is the honest one: claiming
something was "fixed" based on a gap of arbitrary length between recent
runs would be a confidence claim this project explicitly refuses to
fabricate (see reports/summary.py's own "prefer n/a over a misleading
number" precedent, applied here to trend claims instead of pass rates).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from engines.historical_intelligence.loader import RunRecord


def pass_rate_pct(passed: int, failed: int) -> Optional[float]:
    """Same decided-results-only convention as reports/summary.py's
    RunSummary.pass_rate -- skipped/warned work can neither pass nor fail,
    so it's excluded from the denominator rather than understating health."""
    decided = passed + failed
    if decided <= 0:
        return None
    return round(passed / decided * 100, 1)


def stability_trend(records: List[RunRecord]) -> List[Dict[str, Any]]:
    """One point per analyzed run -- true even for a single-run history
    (a one-point trend is still a real, non-fabricated fact)."""
    return [
        {
            "timestamp": r.timestamp.isoformat(),
            "total_variants": r.total_variants,
            "passed": r.passed,
            "failed": r.failed,
            "skipped": r.skipped,
            "warned": r.warned,
            "pass_rate_pct": pass_rate_pct(r.passed, r.failed),
        }
        for r in records
    ]


def _first_seen_map(records: List[RunRecord]) -> Dict[str, datetime]:
    seen: Dict[str, datetime] = {}
    for r in records:
        for sig in r.issues:
            if sig not in seen:
                seen[sig] = r.timestamp
    return seen


def _last_seen_map(records: List[RunRecord]) -> Dict[str, datetime]:
    seen: Dict[str, datetime] = {}
    for r in records:
        for sig in r.issues:
            seen[sig] = r.timestamp
    return seen


def _category_map(records: List[RunRecord]) -> Dict[str, str]:
    categories: Dict[str, str] = {}
    for r in records:
        categories.update(r.issue_categories)
    return categories


def new_recurring_resolved(
    records: List[RunRecord],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Requires >=2 runs -- with only one run there is no "prior" to
    compare against, so all three lists are correctly empty rather than
    treating a single run's issues as trivially "new"."""
    if len(records) < 2:
        return [], [], []

    latest = records[-1]
    previous = records[-2]
    prior_signatures: set = set()
    for r in records[:-1]:
        prior_signatures |= r.issues

    new_sigs = latest.issues - prior_signatures
    recurring_sigs = latest.issues & prior_signatures
    resolved_sigs = previous.issues - latest.issues

    first_seen = _first_seen_map(records)
    categories = _category_map(records)

    new_issues = [
        {"signature": sig, "category": categories.get(sig), "first_seen": first_seen[sig].isoformat()}
        for sig in sorted(new_sigs)
    ]
    recurring_issues = [
        {
            "signature": sig,
            "category": categories.get(sig),
            "occurrences": sum(1 for r in records if sig in r.issues),
            "first_seen": first_seen[sig].isoformat(),
            "last_seen": latest.timestamp.isoformat(),
        }
        for sig in sorted(recurring_sigs)
    ]
    resolved_issues = [
        {
            "signature": sig,
            "category": categories.get(sig),
            "last_seen_failing": previous.timestamp.isoformat(),
            "resolved_in": latest.timestamp.isoformat(),
        }
        for sig in sorted(resolved_sigs)
    ]
    return new_issues, recurring_issues, resolved_issues


def frequency_table(records: List[RunRecord]) -> List[Dict[str, Any]]:
    """Occurrence count per signature across every analyzed run, sorted
    most-frequent first. Meaningful even for a single-run history (every
    signature simply shows occurrences=1)."""
    if not records:
        return []

    counts: Dict[str, int] = {}
    for r in records:
        for sig in r.issues:
            counts[sig] = counts.get(sig, 0) + 1
    categories = _category_map(records)
    total = len(records)

    return [
        {"signature": sig, "category": categories.get(sig), "occurrences": count, "runs_analyzed": total}
        for sig, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def comparison(records: List[RunRecord]) -> Optional[Dict[str, Any]]:
    """Latest-vs-previous single-run diff. None when fewer than 2 runs
    exist -- there is nothing to compare yet."""
    if len(records) < 2:
        return None

    latest, previous = records[-1], records[-2]
    latest_rate = pass_rate_pct(latest.passed, latest.failed)
    previous_rate = pass_rate_pct(previous.passed, previous.failed)
    delta = (
        round(latest_rate - previous_rate, 1)
        if latest_rate is not None and previous_rate is not None
        else None
    )

    return {
        "previous_run": previous.timestamp.isoformat(),
        "latest_run": latest.timestamp.isoformat(),
        "added": sorted(latest.issues - previous.issues),
        "removed": sorted(previous.issues - latest.issues),
        "previous_pass_rate_pct": previous_rate,
        "latest_pass_rate_pct": latest_rate,
        "pass_rate_delta_pct": delta,
    }
