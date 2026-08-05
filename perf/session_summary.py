"""
perf/session_summary.py — pure, derived Session Summary statistics for a
completed PerfSessionResult (UCIP Performance Monitor Version 1 Dashboard).

Read-only aggregation over a single already-completed session's own
records — no cross-session comparison, no history read-back, no
regression detection (Version 2/3 concerns, out of scope here). Separate
from reports/summary.py (Validation Mode's own RunSummary) — not touched,
not reused, no shared state.

summarize_session() is the original, frozen-shape entry point (its return
dict is asserted field-for-field by tests/unit/test_perf_session_summary.py
and must never change). Everything below it is additive: further pure
derivations over the same PerfSessionResult/PerfFunctionRecord fields, added
to feed the expanded Performance Monitor Dashboard
(gui/pages/performance_page.py) without collecting a single new signal —
every value here is arithmetic/labelling over fields that already exist in
perf/schema.py.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from perf.schema import PerfFunctionRecord, PerfSessionResult


def _stats(values: List[float]) -> Dict[str, Optional[float]]:
    if not values:
        return {"avg": None, "min": None, "max": None}
    return {"avg": sum(values) / len(values), "min": min(values), "max": max(values)}


def summarize_session(result: PerfSessionResult) -> Dict[str, Any]:
    """Aggregate stats over result.records. Never raises; missing/None
    signals are simply excluded from the relevant stat, never guessed."""
    records = result.records
    variants = sorted({r.variant for r in records})
    duration_ms_values = [r.duration_ms for r in records]
    fps_values = [
        r.fps["fps"] for r in records
        if r.fps and r.fps.get("fps") is not None
    ]
    memory_values = [
        r.memory["used_js_heap_size"] for r in records
        if r.memory and r.memory.get("used_js_heap_size") is not None
    ]

    return {
        "total_functions": len(records),
        "total_errors": sum(1 for r in records if r.error),
        "variants": variants,
        "variant_count": len(variants),
        "session_duration_s": result.ended_at - result.started_at,
        "duration_ms": _stats(duration_ms_values),
        "fps": _stats(fps_values),
        "memory_used_bytes": _stats(memory_values),
    }


# ══════════════════════════════════════════════════════════════════════════
# Additive helpers — Dashboard expansion (Version 1). None of these change
# summarize_session()'s behavior or shape; each is a further pure derivation
# over PerfSessionResult/PerfFunctionRecord fields that already exist.
# ══════════════════════════════════════════════════════════════════════════

def execution_matrix(result: PerfSessionResult) -> Dict[str, Any]:
    """Per-variant x per-module execution breakdown, derived purely from
    result.records (the "Execution Summary"/"Execution Matrix" Dashboard
    section) — a grouped VIEW over already-collected records, not a new
    collected metric.

    Returns {"variants": [...], "modules": [...], "cells": {variant: {module:
    {"count", "failed", "passed", "status" ("PASS"/"FAIL"),
    "total_duration_ms", "avg_duration_ms", "avg_fps", "avg_memory_mb"}}}}.
    avg_fps/avg_memory_mb are averaged only over records in that cell that
    actually carried a non-None .fps["fps"]/.memory["used_js_heap_size"]
    (None, never 0, when none did — the same "excluded, not guessed"
    discipline summarize_session() already uses). A record counts as
    failed when its .error is truthy; a cell with any failed record is
    "FAIL". Variants/modules lists are sorted for a stable, deterministic
    table layout regardless of record arrival order.
    """
    cells: Dict[str, Dict[str, Dict[str, Any]]] = {}
    variants: set = set()
    modules: set = set()

    r: PerfFunctionRecord
    for r in result.records:
        variants.add(r.variant)
        modules.add(r.module)
        cell = cells.setdefault(r.variant, {}).setdefault(r.module, {
            "count": 0, "failed": 0, "total_duration_ms": 0.0,
            "_fps_values": [], "_memory_values": [],
        })
        cell["count"] += 1
        if r.error:
            cell["failed"] += 1
        cell["total_duration_ms"] += r.duration_ms
        if r.fps and r.fps.get("fps") is not None:
            cell["_fps_values"].append(r.fps["fps"])
        if r.memory and r.memory.get("used_js_heap_size") is not None:
            cell["_memory_values"].append(r.memory["used_js_heap_size"])

    for variant_cells in cells.values():
        for cell in variant_cells.values():
            cell["passed"] = cell["count"] - cell["failed"]
            cell["status"] = "FAIL" if cell["failed"] else "PASS"
            cell["avg_duration_ms"] = (
                cell["total_duration_ms"] / cell["count"] if cell["count"] else 0.0
            )
            fps_values = cell.pop("_fps_values")
            memory_values = cell.pop("_memory_values")
            cell["avg_fps"] = sum(fps_values) / len(fps_values) if fps_values else None
            cell["avg_memory_mb"] = (
                (sum(memory_values) / len(memory_values)) / (1024 * 1024) if memory_values else None
            )

    return {
        "variants": sorted(variants),
        "modules": sorted(modules),
        "cells": cells,
    }


def aggregate_network(result: PerfSessionResult) -> Dict[str, Any]:
    """Sum request_count/failed_count and merge by_resource_type counters
    across ALL records' .network dicts (the "Network & Assets" Dashboard
    section). Records with no .network are simply excluded — if no record
    ever carried network data, request/failed counts are None (never
    collected) rather than a misleading 0."""
    total_requests = 0
    total_failed = 0
    by_resource_type: Dict[str, int] = {}
    any_present = False

    for r in result.records:
        net = r.network
        if not net:
            continue
        any_present = True
        total_requests += net.get("request_count") or 0
        total_failed += net.get("failed_count") or 0
        for kind, count in (net.get("by_resource_type") or {}).items():
            by_resource_type[kind] = by_resource_type.get(kind, 0) + (count or 0)

    return {
        "request_count": total_requests if any_present else None,
        "failed_count": total_failed if any_present else None,
        "by_resource_type": by_resource_type,
    }


def time_to_first_measurement(result: PerfSessionResult) -> Optional[float]:
    """Seconds between session start and the first captured record — pure
    subtraction of two already-existing timestamps. Deliberately NOT called
    "Page Load Time": no Navigation Timing API measurement is ever taken by
    this engine, so the label must never overclaim one. None when the
    session has no records."""
    if not result.records:
        return None
    return result.records[0].started_at - result.started_at


def last_non_null_field(result: PerfSessionResult, field: str) -> Optional[Dict[str, Any]]:
    """The most-recent non-null value of the given PerfFunctionRecord field
    (e.g. "device" or "renderer") across result.records, scanned from the
    end. None if no record ever carried that field."""
    for r in reversed(result.records):
        val = getattr(r, field, None)
        if val:
            return val
    return None


def fps_stability_label(
    avg: Optional[float], minimum: Optional[float], maximum: Optional[float],
) -> str:
    """Qualitative "Stable"/"Variable" label for an fps avg/min/max triple —
    a display label only, not a new schema field. Spread ratio
    ((max - min) / avg) below ~0.15 reads as "Stable". "—" when there is
    nothing to judge (no fps data at all, or a non-positive average)."""
    if avg is None or minimum is None or maximum is None or avg <= 0:
        return "—"
    spread_ratio = (maximum - minimum) / avg
    return "Stable" if spread_ratio < 0.15 else "Variable"


# Common browser/OS tokens, checked in order (most-specific first) so e.g. a
# Chrome UA (which also contains "Safari/...") is not misclassified as
# Safari. Pure regex, no external dependency.
_BROWSER_PATTERNS = (
    ("Edge", r"Edg/([\d.]+)"),
    ("Opera", r"OPR/([\d.]+)"),
    ("Chrome", r"Chrome/([\d.]+)"),
    ("Firefox", r"Firefox/([\d.]+)"),
    ("Safari", r"Version/([\d.]+).*Safari"),
)
_OS_PATTERNS = (
    ("Windows 11/10", r"Windows NT 10\.0"),
    ("Windows 8.1", r"Windows NT 6\.3"),
    ("Windows 8", r"Windows NT 6\.2"),
    ("Windows 7", r"Windows NT 6\.1"),
    ("macOS", r"Mac OS X ([\d_]+)"),
    ("Android", r"Android ([\d.]+)"),
    ("iOS", r"(?:iPhone|iPad|iPod).*?OS ([\d_]+)"),
    ("Linux", r"Linux"),
)


def per_variant_totals(result: PerfSessionResult) -> List[Dict[str, Any]]:
    """Roll-up of execution_matrix()'s per-module cells to one row per
    variant (the Results workspace's "Per Variant Results") — total
    functions/errors/duration for that variant across every module it
    touched. A summary VIEW over the same already-computed matrix, not a
    second collected metric. Sorted by variant name for a stable order."""
    matrix = execution_matrix(result)
    rows: List[Dict[str, Any]] = []
    for variant in matrix["variants"]:
        cells = matrix["cells"].get(variant, {})
        functions = sum(c["count"] for c in cells.values())
        errors = sum(c["failed"] for c in cells.values())
        total_duration_ms = sum(c["total_duration_ms"] for c in cells.values())
        rows.append({
            "variant": variant,
            "functions": functions,
            "errors": errors,
            "total_duration_ms": total_duration_ms,
        })
    return rows


def per_variant_performance(result: PerfSessionResult) -> List[Dict[str, Any]]:
    """Per-variant avg duration/FPS/memory, pooled directly over
    result.records grouped by variant (the "Per Variant Comparison"
    Dashboard widget) — a further pure derivation over already-collected
    record fields, exactly like per_variant_totals()/execution_matrix()
    above; no new signal, no re-collection. Unlike execution_matrix()'s
    per (variant, module) cells, this pools every record for a variant
    regardless of module — the variant-level view per_variant_totals()
    already established for functions/errors/duration, extended here to
    fps/memory. avg_fps/avg_memory_mb follow the same "excluded, not
    guessed" discipline as execution_matrix(): a variant with no record
    carrying a given field gets None for that stat, never a fabricated 0.
    Sorted by variant name for a stable, deterministic order."""
    buckets: Dict[str, Dict[str, list]] = {}
    for r in result.records:
        bucket = buckets.setdefault(r.variant, {"duration": [], "fps": [], "memory": []})
        bucket["duration"].append(r.duration_ms)
        if r.fps and r.fps.get("fps") is not None:
            bucket["fps"].append(r.fps["fps"])
        if r.memory and r.memory.get("used_js_heap_size") is not None:
            bucket["memory"].append(r.memory["used_js_heap_size"])

    rows: List[Dict[str, Any]] = []
    for variant in sorted(buckets):
        b = buckets[variant]
        rows.append({
            "variant": variant,
            "avg_duration_ms": sum(b["duration"]) / len(b["duration"]) if b["duration"] else None,
            "avg_fps": sum(b["fps"]) / len(b["fps"]) if b["fps"] else None,
            "avg_memory_mb": (
                (sum(b["memory"]) / len(b["memory"])) / (1024 * 1024) if b["memory"] else None
            ),
        })
    return rows


def failed_records(result: PerfSessionResult) -> List[Dict[str, Any]]:
    """Every record whose .error is truthy, in original order (the Results
    workspace's "Errors" list) — a filtered VIEW over result.records, not a
    new collected signal. Empty list when nothing failed."""
    return [
        {
            "variant": r.variant, "module": r.module,
            "error": r.error, "started_at": r.started_at,
        }
        for r in result.records if r.error
    ]


def parse_user_agent(user_agent: Optional[str]) -> Dict[str, str]:
    """Best-effort, pure-regex parse of a device.user_agent string into a
    human-readable {"browser", "os"} label pair for the "Device Information"
    Dashboard section — no new library, no re-collection; the field being
    parsed (device.user_agent) already exists in perf/schema.py today.
    Falls back to "Unknown" rather than guessing when nothing matches."""
    if not user_agent:
        return {"browser": "Unknown", "os": "Unknown"}

    browser = "Unknown"
    for name, pattern in _BROWSER_PATTERNS:
        m = re.search(pattern, user_agent)
        if m:
            browser = f"{name} {m.group(1)}"
            break

    os_name = "Unknown"
    for name, pattern in _OS_PATTERNS:
        m = re.search(pattern, user_agent)
        if not m:
            continue
        if name in ("macOS", "iOS") and m.groups():
            os_name = f"{name} {m.group(1).replace('_', '.')}"
        else:
            os_name = name
        break

    return {"browser": browser, "os": os_name}
