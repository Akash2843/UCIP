"""
reports/unknown_components.py — detailed Unknown Interactive Component
reporting (CLAUDE.md's "Interactive Component Discovery / Unknown
components" mandate: never silently ignore something discovered but
unclassified).

Purely a reporting enhancement: for every discovered component still stuck
in a generic, unresolved fallback kind (reports.self_evaluation's own
_UNKNOWN_KINDS — interactive_cluster/feature_cluster), builds one detailed
diagnostic entry from data ALREADY captured at discovery time. Never
triggers new capture, never changes discovery/classification/execution/
validation behavior. Degrades to [] whenever there's nothing to report.

Per field:
  * kind/label/confidence/count/region/evidence — direct from the
    Component dataclass, unchanged.
  * dom_location — selectors["recipe"] (discovery.selector_recipe's
    re-derivable tag+class+text description) when present, else the raw
    CSS selector, else None. Never fabricated.
  * screenshot_reference — best-effort correlation against the Flight
    Recorder's on-disk snapshot index for THIS run (diagnostics/
    flight_recorder.py + diagnostics/storage.py), matched loosely by
    module/check_name against this component's kind/label. Read-only —
    never triggers a new capture. Returns None whenever
    flight_recorder.enabled is false (the default) or nothing already
    correlates, which is the common case today: no discovery-time call
    site fires diagnostics.hooks.on_unknown_component() yet, so no
    snapshot is ever tagged specifically for an unknown component. This
    is a best-effort correlation, not a guaranteed exact match — a
    coincidental FAIL/LOW_CONFIDENCE snapshot for the same kind/label
    could be referenced instead of a dedicated one.
  * reason_unresolved / recommendation — deterministic strings derived
    from the component's own kind/confidence/semantic_kind plus the
    (read-only) discovery.generic_capability_confirmation config state —
    never a guess beyond what's already knowable from existing data.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from reports.self_evaluation import _UNKNOWN_KINDS


def _dom_location(component: Any) -> Optional[Dict[str, Any]]:
    selectors = getattr(component, "selectors", None) or {}
    recipe = selectors.get("recipe")
    if isinstance(recipe, dict):
        return {"source": "recipe", **recipe}
    css = selectors.get("css")
    if css:
        return {"source": "css_selector", "css": css}
    return None


def _load_snapshot_index() -> Optional[List[Dict[str, Any]]]:
    """Best-effort read of the current run's Flight Recorder snapshot
    index. None when flight_recorder is disabled, no run_id is available,
    or the index file doesn't exist — never raises."""
    try:
        from config.settings import Settings
        if not Settings().flight_recorder_enabled:
            return None
        from diagnostics import storage
        from diagnostics.flight_recorder import get_recorder

        run_id = get_recorder()._run_id
        idx_path = storage.run_dir(run_id) / "snapshots_index.json"
        if not idx_path.exists():
            return None
        rows = json.loads(idx_path.read_text(encoding="utf-8"))
        return rows if isinstance(rows, list) else None
    except Exception:
        return None


def _screenshot_reference(component: Any, index_rows: Optional[List[Dict[str, Any]]]) -> Optional[str]:
    if not index_rows:
        return None
    try:
        from diagnostics import storage
        from diagnostics.flight_recorder import get_recorder

        run_id = get_recorder()._run_id
        label_hint = (getattr(component, "label", "") or "").lower()
        kind = getattr(component, "kind", "")

        for row in index_rows:
            module_match = row.get("module") == kind
            label_match = bool(label_hint) and label_hint in str(row.get("check_name", "")).lower()
            if not (module_match or label_match):
                continue
            snap_dir = storage.run_dir(run_id) / str(row.get("dir", ""))
            manifest_path = snap_dir / "manifest.json"
            if not manifest_path.exists():
                continue
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            shot = (manifest.get("captures") or {}).get("screenshot") or {}
            detail = shot.get("detail")
            if shot.get("ok") and isinstance(detail, dict) and detail.get("file"):
                return str(Path("diagnostics") / "snapshots" / run_id / str(row.get("dir", "")) / detail["file"])
        return None
    except Exception:
        return None


def _reason_and_recommendation(component: Any) -> (str, str):
    kind = getattr(component, "kind", "")
    semantic_kind = (getattr(component, "semantic_kind", "") or "").strip()

    if kind == "interactive_cluster":
        reason = (
            "Matched only the generic structural census (tag+class census in "
            "discovery/dom_scanner.py) — no pattern-library selector and no "
            "semantic vocabulary term resolved it to a named capability."
        )
        if semantic_kind:
            reason += f" Best-effort semantic guess: '{semantic_kind}'."
            recommendation = (
                f"If this control repeats across sites/runs, consider adding a "
                f"dedicated pattern or vocabulary entry for kind '{semantic_kind}'. "
                "It is still existence-validated in the meantime (no action needed "
                "for correctness, only for richer coverage)."
            )
        else:
            recommendation = (
                "No semantic guess was inferred from its label/evidence — "
                "review discovery.feature_vocabulary's vocabulary list for a "
                "gap before adding a dedicated pattern. Still existence-"
                "validated in the meantime."
            )
        return reason, recommendation

    if kind == "feature_cluster":
        from config.settings import Settings
        from discovery.generic_capability_confirmation import CONFIRMABLE_KINDS

        enabled = Settings().discovery_generic_capability_confirmation_enabled
        if not enabled:
            reason = (
                "Matched a keyword-scored feature cluster (discovery/"
                "generic_feature_scanner.py) but discovery.generic_capability_"
                "confirmation.enabled is off — no behavioral confirmation "
                "attempt was made this run."
            )
            recommendation = (
                "Enable discovery.generic_capability_confirmation.enabled and "
                "re-run to attempt behavioral confirmation for this candidate "
                f"(guessed kind: '{semantic_kind or 'none'}')."
            )
            return reason, recommendation

        if semantic_kind not in CONFIRMABLE_KINDS:
            reason = (
                f"Matched a keyword-scored feature cluster (best-effort semantic "
                f"guess: '{semantic_kind or 'none'}'), which is not one of the "
                "kinds discovery.generic_capability_confirmation.CONFIRMABLE_"
                "KINDS supports — no confirmation attempt was possible for "
                "this candidate."
            )
            recommendation = (
                f"If '{semantic_kind or 'this cluster'}' repeats across sites, "
                "it needs its own confirmation module (mirroring discovery/"
                "slider_confirmation.py's dedicated ground-truth-read "
                "approach) rather than the shared click-and-multi-channel-"
                "verify mechanism."
            )
            return reason, recommendation

        reason = (
            f"Matched a keyword-scored feature cluster (guessed kind: "
            f"'{semantic_kind}') and a behavioral confirmation click was "
            "attempted, but no independently observable state change was "
            "confirmed (discovery.generic_capability_confirmation.confirm())."
        )
        recommendation = (
            "Review whether this control has any independently observable "
            "side effect at all (text/aria/dom_shape/canvas/mutations/"
            "resources/url) — if not, it may need a dedicated verification "
            "channel rather than the shared multi-channel engine."
        )
        return reason, recommendation

    return "Unresolved for an unrecognized reason.", "Review this component manually."


def build_section(blueprint: Any) -> List[Dict[str, Any]]:
    """One diagnostic entry per still-unresolved generic component.
    [] when blueprint is None or nothing is unresolved. Never raises."""
    if blueprint is None:
        return []
    try:
        components = list(getattr(blueprint, "components", None) or [])
    except Exception:
        return []

    unresolved = [c for c in components if getattr(c, "kind", None) in _UNKNOWN_KINDS]
    if not unresolved:
        return []

    index_rows = _load_snapshot_index()

    entries: List[Dict[str, Any]] = []
    for c in unresolved:
        reason, recommendation = _reason_and_recommendation(c)
        entries.append({
            "kind": c.kind,
            "label": c.label,
            "confidence": round(c.confidence, 2),
            "count": c.count,
            "region": c.region,
            "evidence": list(c.evidence or []),
            "dom_location": _dom_location(c),
            "screenshot_reference": _screenshot_reference(c, index_rows),
            "reason_unresolved": reason,
            "recommendation": recommendation,
        })
    return entries
