"""
perf/progress.py — shared progress-callback protocol (UCIP Performance
Monitor V1).

One mechanism, reused by BOTH runner.execution_engine.ExecutionEngine
(Validation Mode) and perf.engine.PerformanceEngine (Performance Monitor) —
not two different GUI communication paths. Shape matches
ExecutionEngine._notify()'s existing signature exactly:
Callable[[variant, module, pct], None]. ExecutionEngine itself is
unmodified; this module only gives the same shape a name other callers can
share.
"""
from __future__ import annotations

from typing import Callable, Optional

ProgressCallback = Callable[[str, str, float], None]


class ProgressReporter:
    """Wraps an optional ProgressCallback. Mirrors ExecutionEngine._notify's
    exact swallow-on-exception behavior so a broken GUI callback can never
    interrupt either engine."""

    def __init__(self, callback: Optional[ProgressCallback] = None) -> None:
        self._callback = callback

    def notify(self, variant: str, module: str, pct: Optional[float]) -> None:
        if self._callback is None:
            return
        try:
            self._callback(variant, module, pct or 0.0)
        except Exception:
            pass
