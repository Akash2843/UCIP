"""
reports/summary.py — single source of truth for run-summary math.

Fixes audit defects D8 and D11 in one place so the JSON reporter, HTML
reporter, CLI launcher, and GUI can never disagree again:

  D8  — SKIP is not FAIL. `failed` counts only rows whose status is "FAIL";
        previously HTML/JSON derived it as `total - passed`, so every SKIP
        (a "didn't apply" signal by platform policy) was reported as a
        failure on any site where some capability legitimately didn't apply.
  D11 — Once-per-run synthetic rows (e.g. VARIANT_COMPARE) are not
        variants. They are counted in their own `once_per_run` bucket and
        excluded from the variant totals, so "1 variant run" is never
        displayed as "2".

Pass rate is computed over *decided* results (PASS + FAIL) only: skipped
work can neither pass nor fail, so including it in the denominator would
understate the health of a run exactly on the unfamiliar sites where skips
are most common. When nothing was decided at all the rate is reported as
"n/a" rather than a misleading 0% or 100%.

WARNING (Step 5, Functional Outcome roadmap): a distinct bucket, not folded
into `skipped`. Before this bucket existed, a WARNING-status variant would
silently have landed in `skipped` purely because `skipped` was computed as
a remainder (`len(main) - passed - failed`) — quietly relabeling "FOVE found
a real, unconfirmed discrepancy" as "didn't apply", exactly the silent-miss
class this whole project exists to prevent. Excluded from the pass_rate
denominator for the same reason `skipped` already is: a WARNING is neither
a confirmed pass nor a confirmed fail.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Sequence


@dataclass
class RunSummary:
    total_variants: int = 0
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    warned: int = 0                        # see module docstring — Step 5
    pass_rate: str = "n/a"                 # e.g. "66.7%" or "n/a"
    once_per_run: List[Dict[str, str]] = field(default_factory=list)
    failed_total: int = 0                  # FAILs including synthetic rows —
                                           # drives exit codes: a failing
                                           # once-per-run step still fails the run

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_variants": self.total_variants,
            "passed": self.passed,
            "failed": self.failed,
            "skipped": self.skipped,
            "warned": self.warned,
            "pass_rate": self.pass_rate,
            "once_per_run_steps": self.once_per_run,
        }


def summarize(results: Sequence[Any]) -> RunSummary:
    """Compute the canonical summary from VariantResult-shaped objects
    (anything with .status, .variant_name and an optional .synthetic)."""
    main = [r for r in results if not getattr(r, "synthetic", False)]
    once = [r for r in results if getattr(r, "synthetic", False)]

    passed = sum(1 for r in main if r.status == "PASS")
    failed = sum(1 for r in main if r.status == "FAIL")
    warned = sum(1 for r in main if r.status == "WARNING")
    skipped = len(main) - passed - failed - warned

    decided = passed + failed
    pass_rate = f"{(passed / decided * 100):.1f}%" if decided else "n/a"

    return RunSummary(
        total_variants=len(main),
        passed=passed,
        failed=failed,
        skipped=skipped,
        warned=warned,
        pass_rate=pass_rate,
        once_per_run=[
            {"name": r.variant_name, "status": r.status} for r in once
        ],
        failed_total=sum(1 for r in results if r.status == "FAIL"),
    )
