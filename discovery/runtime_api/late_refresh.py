"""
discovery/runtime_api/late_refresh.py — single-shot late re-probe for a
slow-attaching runtime API.

Extracted from runner/execution_engine.py::_maybe_refresh_runtime_api()
(High Priority #3, 2026-08): the detection/enumeration logic itself is
Runtime API Discovery, not per-browser-session orchestration — it
belongs beside its sibling code in discovery/runtime_api/detector.py and
discovery/one3d_inventory.py, not inside the execution engine. The
engine still owns WHEN to call this (once per module boundary, only
while nothing has been found yet) and how to PUBLISH the result (a
single atomic attribute assignment) — see ExecutionEngine.
_maybe_refresh_runtime_api(), which now just calls probe() below and
assigns the result.

Discovery's own bounded retry window (discovery/one3d_prober.py) can't
always outlast a slow-attaching runtime API under a software-rendered
(headless) 3D engine — observed live: several minutes of real attach
delay against a much shorter bounded budget on one site, even though the
exact same URL attached instantly under normal GPU rendering. This is a
single non-blocking detect() call (no retry loop of its own) — cheap
enough to call at every module boundary, self-terminating the instant it
succeeds, and a no-op forever after on a genuinely DOM-only site.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from discovery import one3d_inventory
from discovery.blueprint import RuntimeApiInfo
from discovery.runtime_api import detector


def probe(js_exec: Callable[[str], Any]) -> Optional[RuntimeApiInfo]:
    """One single-shot detect+enumerate attempt. Returns a fully-formed
    RuntimeApiInfo when a candidate is found (inventory is best-effort —
    detection alone is enough for a non-None result even if enumeration
    fails), or None when nothing was found or the driver raised. Never
    raises — a failed probe here is simply "try again at the next module
    boundary", never a run-ending error."""
    try:
        candidates = detector.detect(js_exec)
    except Exception:
        return None
    if not candidates:
        return None

    best = candidates[0]
    inventory = None
    try:
        detector.ensure_legacy_alias(js_exec, best.name)
        inventory = one3d_inventory.enumerate_api(js_exec, global_name=best.name)
    except Exception:
        pass

    return RuntimeApiInfo(
        present=True,
        global_name=best.name,
        alias=best.name,
        detection="heuristic_scan_late",
        score=best.score,
        inventory=inventory,
    )
