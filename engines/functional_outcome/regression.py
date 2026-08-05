"""
engines/functional_outcome/regression.py — Regression Intelligence Engine.

Follows reports/self_evaluation.py's exact contract: derived entirely
from what the platform already recorded (VariantResult.modules), costs
nothing beyond a cheap file append/read, and never fails a run. Reads
nothing from a live driver — this engine has no browser dependency at
all, which is deliberate: it's the lowest-risk, most foundational slice
of the Functional Defect Detection work, built and reviewable before any
new browser-facing capture is added.

Granularity (day one): one OutcomeRecord per (variant, module) — matches
what every existing plugin already reports (a module-level PASS/FAIL/
SKIP) without requiring any plugin to change. Per-selected-value
granularity (e.g. "colors:Red" instead of just "colors") becomes
possible once a plugin opts into richer capture in a later step; this
engine already carries the field and will use it the moment it's
populated, so no future schema change is needed.

Every entry point below is safe to call unconditionally and never raises.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Sequence

from engines.functional_outcome import baseline_store
from engines.functional_outcome.confidence import (
    DEFECT_CONFIRMED,
    Evidence,
    score,
)

# A module-level status is treated as a coarse confidence proxy when the
# module itself didn't compute one (nothing in today's plugin output
# does) — PASS/FAIL are full-confidence facts about what was observed;
# SKIP/ERROR carry no correctness signal either way.
_STATUS_CONFIDENCE = {"PASS": 1.0, "FAIL": 1.0, "SKIP": 0.0, "ERROR": 0.0}


def _default_run_id() -> str:
    """Second-granularity alone let two runs generated within the same
    wall-clock second collide on the exact same run_id (found via Step 6
    reporting tests generating two reports back to back — realistic for
    rapid successive runs, e.g. a quick CI re-run or two report calls in
    one test). A collided run_id makes find_regressions()'s own
    exclude_run_id filter exclude the FIRST run's just-written outcome
    from its own history lookup, producing a false "no regression found"
    silently. Microsecond suffix makes a same-run_id collision require
    two calls within the same microsecond — not realistic for anything
    that does I/O, as every caller here does."""
    now = time.time()
    return time.strftime("%Y%m%dT%H%M%S", time.localtime(now)) + f"{int((now % 1) * 1e6):06d}"


def extract_outcomes(
    results: Sequence[Any], site_url: str, run_id: str,
) -> List[baseline_store.OutcomeRecord]:
    """Flatten every non-synthetic variant's modules into OutcomeRecords.
    Synthetic rows (e.g. VARIANT_COMPARE) are skipped — they don't
    represent a real discovered capability instance to regress against.
    Never raises: a malformed result is skipped, not fatal."""
    out: List[baseline_store.OutcomeRecord] = []
    for r in results or []:
        try:
            if getattr(r, "synthetic", False):
                continue
            variant = getattr(r, "variant_name", "") or ""
            modules = getattr(r, "modules", None) or {}
            for module_name, mod in modules.items():
                status = str((mod or {}).get("status", "")) if isinstance(mod, dict) else ""
                if not status:
                    continue
                out.append(baseline_store.OutcomeRecord(
                    site_url=site_url,
                    capability_kind=module_name,
                    status=status,
                    confidence=_STATUS_CONFIDENCE.get(status, 0.0),
                    reason=str((mod or {}).get("error") or ""),
                    variant=variant,
                    run_id=run_id,
                    timestamp=time.time(),
                ))
        except Exception:
            continue
    return out


def _regression_evidence(current: baseline_store.OutcomeRecord,
                          prior: baseline_store.OutcomeRecord) -> Optional[Evidence]:
    """One prior-vs-current comparison -> Evidence, or None if nothing
    changed. A regression is only ever ONE independent signal here (this
    step has no second, corroborating channel yet) — score() therefore
    can only ever reach NOT_EVALUABLE or DEFECT_CONFIRMED depending on
    how the caller weights it, never FUNCTIONALLY_CONSISTENT from this
    single source; see evaluate()'s docstring for why that's the honest
    behaviour for a single-signal detector, not a bug."""
    if prior.status == current.status:
        if prior.confidence - current.confidence > 0.3:
            return Evidence(
                source="confidence_drop", weight=0.5, supports_defect=True,
                detail=f"confidence {prior.confidence:.2f} -> {current.confidence:.2f}",
            )
        return None
    if prior.status == "PASS" and current.status in ("FAIL", "ERROR"):
        return Evidence(
            source="status_regression", weight=1.0, supports_defect=True,
            detail=f"was {prior.status} (run {prior.run_id}), now {current.status}",
        )
    if prior.status == "PASS" and current.status == "SKIP":
        return Evidence(
            source="capability_disappeared", weight=0.5, supports_defect=True,
            detail=f"was {prior.status} (run {prior.run_id}), now SKIP — "
                   "capability may have become undiscoverable or unsupported",
        )
    return None


def find_regressions(
    current_outcomes: Sequence[baseline_store.OutcomeRecord],
    site_url: str,
    exclude_run_id: str,
    store_dir=None,
) -> List[Dict[str, Any]]:
    """For each current outcome, compare against its single most recent
    prior recording of the same (site, capability, variant). Never
    raises — a lookup failure just means that outcome has no baseline to
    compare against (skipped, not reported as a false regression).

    High Priority #2 (2026-08): reads this site's ledger once, up front,
    and reuses it for every outcome below via load_history()'s `records`
    parameter — every outcome here queries the SAME site's SAME ledger,
    which record_outcomes() (see evaluate()) only writes to AFTER this
    whole loop finishes, so there is nothing to gain from re-reading it
    once per outcome. `all_records` is a plain local variable: it lives
    only for this one call and is never cached across evaluate()
    invocations, runs, or processes."""
    all_records = baseline_store.load_all_records(site_url, store_dir)
    findings: List[Dict[str, Any]] = []
    for current in current_outcomes:
        try:
            history = baseline_store.load_history(
                site_url=site_url,
                capability_kind=current.capability_kind,
                selected_value=current.selected_value,
                limit=1,
                exclude_run_id=exclude_run_id,
                store_dir=store_dir,
                records=all_records,
            )
            # Same-variant history only — a different variant's outcome
            # for this capability isn't a meaningful baseline for this one.
            history = [h for h in history if h.variant == current.variant]
            if not history:
                continue
            prior = history[0]
            evidence = _regression_evidence(current, prior)
            if evidence is None:
                continue
            # Uses the shared confirm-weight bar, not the evidence's own
            # weight — a hard status_regression (weight 1.0) clears it
            # alone; a softer confidence_drop/capability_disappeared
            # (weight 0.5) does NOT, and is reported honestly as
            # NOT_EVALUABLE rather than an inflated confirmed regression.
            result = score([evidence])
            findings.append({
                "capability_kind": current.capability_kind,
                "variant": current.variant,
                "selected_value": current.selected_value,
                "prior_run_id": prior.run_id,
                "prior_status": prior.status,
                "current_status": current.status,
                "confidence_result": result.to_dict(),
            })
        except Exception:
            continue
    return findings


def evaluate(
    results: Sequence[Any],
    blueprint: Any = None,
    plan: Any = None,
    run_id: Optional[str] = None,
    store_dir=None,
) -> Dict[str, Any]:
    """Regression Intelligence's self_evaluation.py-style entry point:
    derive everything from results/blueprint, persist this run's
    outcomes (so future runs have a baseline), diff against the last
    recorded run. Never raises — degrades to an empty, honest section on
    any failure rather than breaking the caller's report generation.

    A single status-flip is real, first-class evidence here (not a weak
    signal needing corroboration) — "this exact capability, on this
    exact variant, was PASS last run and is FAIL now" is already a
    strong, specific, independently-verifiable fact, unlike a fuzzy
    behavioural signal. That's why _regression_evidence's weights are
    high (0.5-1.0) rather than treated as one of several weak channels.
    """
    try:
        site_url = getattr(blueprint, "url", "") or ""
        rid = run_id or _default_run_id()

        if not site_url:
            return {
                "engine": "regression_intelligence",
                "evaluable": False,
                "reason": "no site_url available (blueprint missing or empty)",
                "regressions": [],
            }

        current_outcomes = extract_outcomes(results, site_url, rid)
        regressions = find_regressions(current_outcomes, site_url, exclude_run_id=rid,
                                        store_dir=store_dir)
        written = baseline_store.record_outcomes(current_outcomes, store_dir=store_dir)

        confirmed = [f for f in regressions
                     if f["confidence_result"]["verdict"] == DEFECT_CONFIRMED]

        return {
            "engine": "regression_intelligence",
            "evaluable": True,
            "run_id": rid,
            "capabilities_tracked": len(current_outcomes),
            "outcomes_recorded": written,
            "regressions_found": len(confirmed),
            "regressions": regressions,
        }
    except Exception as exc:
        return {
            "engine": "regression_intelligence",
            "evaluable": False,
            "reason": f"evaluation raised: {exc}",
            "regressions": [],
        }
