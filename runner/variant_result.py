"""
runner/variant_result.py — VariantResult, the per-variant outcome record.

Extracted from runner/execution_engine.py (High Priority #3, 2026-08):
this is a pure data/result model with no method that calls back into
ExecutionEngine — reports/json_reporter.py, reports/html_reporter.py,
gui/app.py, and engines/functional_outcome/regression.py already import
it standalone, with no need for ExecutionEngine's Playwright/threading
machinery. execution_engine.py re-exports this name unchanged so every
existing `from runner.execution_engine import VariantResult` keeps
working exactly as before.
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional


class VariantResult:
    """Accumulates the outcome of a single variant run."""

    def __init__(self, variant_name: str, browser_id: int = 0, synthetic: bool = False) -> None:
        self.variant_name  = variant_name
        self.browser_id    = browser_id
        # True for once-per-run step rows (e.g. VARIANT_COMPARE) that are not
        # real discovered variants — reporters count these separately so a
        # synthetic row never inflates the variant totals.
        self.synthetic     = synthetic
        self.start_time    = datetime.now()
        self.end_time: Optional[datetime] = None
        self.status: str   = "PENDING"
        self.error: Optional[str] = None
        # {module_name: {"status", "duration_s", "checks", "js_errors", "error"}}
        self.modules: Dict[str, dict] = {}
        self.js_errors: List[str]     = []   # aggregated across all modules

    def add_module(
        self,
        name: str,
        status: str,
        duration_s: float,
        checks: list,
        js_errors: list,
        error: Optional[str] = None,
    ) -> None:
        self.modules[name] = {
            "status":     status,
            "duration_s": round(duration_s, 3),
            "checks":     checks,
            "js_errors":  js_errors,
            "error":      error,
        }
        self.js_errors.extend(js_errors)

    def finish(self, status: str, error: Optional[str] = None) -> None:
        self.end_time = datetime.now()
        self.status   = status
        self.error    = error

    @property
    def duration_seconds(self) -> float:
        if self.end_time:
            return (self.end_time - self.start_time).total_seconds()
        return 0.0

    def to_dict(self) -> dict:
        return {
            "variant":    self.variant_name,
            "browser_id": self.browser_id,
            "synthetic":  self.synthetic,
            "status":     self.status,
            "duration_s": round(self.duration_seconds, 2),
            "start":      self.start_time.isoformat(),
            "end":        self.end_time.isoformat() if self.end_time else None,
            "error":      self.error,
            "js_errors":  self.js_errors,
            "modules":    self.modules,
        }
