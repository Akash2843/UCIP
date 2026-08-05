"""
reports/self_evaluation.py — the post-run Self-Evaluation artifact
(Phase 4, per the spec's Self-Evaluation lifecycle step).

Computed after every run from what the platform itself recorded: the
blueprint (discovery + phase records), the plan (capability matrix), and
the results. Everything here is derived — no new probing — so it costs
nothing and can never fail a run.

Sections:
  * discovery   — component counts by source/kind, confidence profile
  * variants    — discovered vs executed, sources, implicit-run flag
  * execution   — module PASS/FAIL/SKIP/WARNING totals, inconclusive count
  * capability  — supported vs unsupported vs unmatched, plugin coverage
  * phases      — the lifecycle timeline with per-phase timing
  * quality     — false-positive candidates (low-confidence discoveries
                  whose validation FAILed → likely misclassification) and
                  false-negative candidates (inconclusive verifications →
                  possibly real but unobservable)
  * recommendations — actionable strings for strengthening the ENGINE
                  (never a specific website), plus the plan's own
  * coverage    — Discovery Coverage Analyzer (CLAUDE.md's named primary
                  success metric): Discovery/Verification/Execution/
                  Interaction/Plugin Coverage % plus a Confidence Score,
                  derived entirely from the discovery/plan/execution data
                  already computed above — no new probing, never changes
                  what ran or what passed/failed. Present only when both
                  `blueprint` and `plan` are supplied (same degrade-
                  gracefully convention as "discovery"/"capability").
                  Per-component "Unknown Interactive Component" reporting
                  (location/DOM path/screenshot/reason/recommendation) is
                  deliberately out of scope here — this only computes the
                  aggregate percentages from data already recorded.
"""
from __future__ import annotations

from typing import Any, Dict, List, Sequence

LOW_CONFIDENCE = 0.6

# The two generic, never-resolved fallback kinds discovery falls back to
# when it can't classify an interactive element into a real semantic kind
# (component_classifier.py's own "existence-only" buckets) — the platform's
# actual stand-in for CLAUDE.md's "unknown component" until the richer
# per-item Unknown Interactive Component report exists.
_UNKNOWN_KINDS = frozenset({"interactive_cluster", "feature_cluster"})

# dom_baseline is an always-on environment/infra check (DOM ready state, JS
# console errors) — never a discovered UI control, so it's excluded from
# every "interactive component" coverage denominator below.
_NON_INTERACTIVE_KINDS = frozenset({"dom_baseline"})

# Component.confidence tiers (discovery/blueprint.py's own docstring):
# 1.0 behavior-verified, 0.9 pattern/DOM-confirmed, 0.4-0.7 heuristic guess.
# "Verified" means discovery independently confirmed the classification,
# not just inferred it from a keyword/structural heuristic.
_VERIFIED_CONFIDENCE_FLOOR = 0.9

# Runtime execution statuses that mean "this capability was actually
# interacted with and observed" (a real click/toggle/read happened),
# as opposed to SKIP (the precondition gate declined to even try).
_INTERACTED_STATUSES = frozenset({"PASS", "FAIL", "WARNING"})


def _module_rows(results: Sequence[Any]) -> List[Dict[str, Any]]:
    rows = []
    for r in results:
        for name, mod in (getattr(r, "modules", None) or {}).items():
            rows.append({"variant": r.variant_name, "module": name,
                         "status": mod.get("status"),
                         "checks": mod.get("checks") or []})
    return rows


def evaluate(results: Sequence[Any], blueprint=None, plan=None) -> Dict[str, Any]:
    main = [r for r in results if not getattr(r, "synthetic", False)]
    rows = _module_rows(results)

    statuses = [row["status"] for row in rows]
    inconclusive = sum(
        1 for row in rows for c in row["checks"]
        if isinstance(c, dict) and "inconclusive" in str(c.get("reason", "")).lower()
    )

    out: Dict[str, Any] = {
        "execution": {
            "variants_executed": len(main),
            "modules_run": len(rows),
            "modules_passed": statuses.count("PASS"),
            "modules_failed": statuses.count("FAIL"),
            "modules_skipped": statuses.count("SKIP"),
            "modules_warned": statuses.count("WARNING"),
            "inconclusive_checks": inconclusive,
        },
    }

    recommendations: List[str] = []
    executed_kinds = {row["module"] for row in rows}

    if blueprint is not None:
        components = blueprint.components
        by_source: Dict[str, int] = {}
        for c in components:
            by_source[c.source] = by_source.get(c.source, 0) + 1
        low_confidence = [
            {"kind": c.kind, "label": c.label, "confidence": round(c.confidence, 2)}
            for c in components if c.confidence < LOW_CONFIDENCE
        ]
        out["discovery"] = {
            "components_discovered": len(components),
            "by_source": by_source,
            "kinds": sorted(set(blueprint.kinds())),
            "avg_confidence": round(
                sum(c.confidence for c in components) / len(components), 2
            ) if components else 0.0,
            "low_confidence_components": low_confidence,
        }
        out["variants"] = {
            "discovered": len(blueprint.variants),
            "sources": sorted({
                str(v.get("source", "")) for v in (blueprint.variant_map or {}).values()
                if isinstance(v, dict)
            }),
            "implicit_run": any(
                isinstance(v, dict) and v.get("source") == "implicit_whole_page"
                for v in (blueprint.variant_map or {}).values()
            ),
        }
        out["phases"] = [r.to_dict() for r in (blueprint.phase_records or [])]

        # False-positive candidates: a LOW-confidence discovery whose
        # validation FAILed is more likely a misclassified component than
        # a broken site — flag it for engine improvement, not site blame.
        failed_kinds = {row["module"] for row in rows if row["status"] == "FAIL"}
        out["quality"] = {
            "false_positive_candidates": [
                c for c in low_confidence if c["kind"] in failed_kinds
            ],
            "false_negative_candidates_inconclusive": inconclusive,
        }
        if out["quality"]["false_positive_candidates"]:
            recommendations.append(
                "Low-confidence discoveries FAILed validation — review the "
                "heuristic that classified them (likely false positives): "
                f"{[c['kind'] for c in out['quality']['false_positive_candidates']]}"
            )
        if out["variants"]["implicit_run"]:
            recommendations.append(
                "No variant-selection UI could be discovered and verified — "
                "if this configurator visibly has variants, the discovery "
                "engine needs a stronger signal (candidate for a new "
                "detection heuristic, not a site-specific patch)."
            )

    if plan is not None:
        matrix = getattr(plan, "capability_matrix", None) or []
        supported = [e for e in matrix if e.supported]
        out["capability"] = {
            "capabilities_total": len(matrix),
            "supported": len(supported),
            "unsupported": [
                {"capability": e.capability, "reason": e.reason}
                for e in matrix if not e.supported
            ],
            "plugin_coverage": round(len(supported) / len(matrix), 2) if matrix else 0.0,
            "supported_but_never_executed": sorted(
                {e.capability for e in supported} - executed_kinds
            ),
        }
        recommendations.extend(getattr(plan, "recommendations", None) or [])

    if blueprint is not None and plan is not None:
        # Discovery Coverage Analyzer — see module docstring. Reuses
        # `components`, `matrix`, `supported`, `executed_kinds`, `rows`
        # already computed above; never re-derives or re-probes anything.
        interactive_components = [
            c for c in components if c.kind not in _NON_INTERACTIVE_KINDS
        ]
        total_interactive = len(interactive_components)

        kind_statuses: Dict[str, set] = {}
        for row in rows:
            kind_statuses.setdefault(row["module"], set()).add(row["status"])

        unknown_count = sum(
            1 for c in interactive_components if c.kind in _UNKNOWN_KINDS
        )
        verified_count = sum(
            1 for c in interactive_components
            if c.confidence >= _VERIFIED_CONFIDENCE_FLOOR
        )
        executed_count = sum(
            1 for c in interactive_components if c.kind in executed_kinds
        )
        interacted_count = sum(
            1 for c in interactive_components
            if kind_statuses.get(c.kind, set()) & _INTERACTED_STATUSES
        )
        untested_count = len(
            {e.capability for e in supported} - executed_kinds
        )

        def _pct(numerator: int) -> float:
            return round(numerator / total_interactive, 2) if total_interactive else 0.0

        out["coverage"] = {
            "total_interactive_components": total_interactive,
            "unknown_components": unknown_count,
            "untested_components": untested_count,
            "unsupported_components": len(matrix) - len(supported),
            "discovery_coverage": _pct(total_interactive - unknown_count),
            "verification_coverage": _pct(verified_count),
            "execution_coverage": _pct(executed_count),
            "interaction_coverage": _pct(interacted_count),
            "plugin_coverage": (
                round(len(supported) / len(matrix), 2) if matrix else 0.0
            ),
            "confidence_score": (
                round(sum(c.confidence for c in components) / len(components), 2)
                if components else 0.0
            ),
        }

    if inconclusive:
        recommendations.append(
            f"{inconclusive} check(s) ended inconclusive — the page offered "
            "insufficient evidence; consider adding evidence channels to the "
            "verification engine rather than loosening thresholds."
        )

    out["recommendations"] = recommendations
    return out
