"""
reports/developer_mode.py — Developer Mode artifact dump (Phase 6, per the
spec's Developer/Production mode split).

Production Mode (default) shows only execution progress, PASS/FAIL,
reports, and logs — exactly today's output. Developer Mode
(config.json: "developer_mode": true) additionally renders every
discovery/planning artifact as text: the phase timeline, website
fingerprint, region map, runtime API inventory, variant map with
verification evidence, component tree with confidence, the Capability
Matrix, and the Plugin Compatibility Matrix. Pure rendering over data the
run already produced — no extra probing, never fails a run.
"""
from __future__ import annotations

from typing import List


def _line(items: List[str]) -> str:
    return "\n".join(items)


def render_text(blueprint=None, plan=None) -> str:
    """Render the full artifact set as plain text for console/log output."""
    out: List[str] = ["", "=" * 70, "  DEVELOPER MODE — DISCOVERY & PLANNING ARTIFACTS", "=" * 70]

    if blueprint is None and plan is None:
        out.append("  (no blueprint or plan available)")
        return _line(out)

    if blueprint is not None:
        out.append(f"URL      : {blueprint.url}")
        out.append(f"Title    : {blueprint.title}")

        out.append("\n-- Lifecycle Phases --")
        for r in blueprint.phase_records or []:
            mark = "OK " if r.status == "ok" else "FAIL"
            out.append(f"  [{mark}] {r.name:<28} {r.duration_s:>7.2f}s  {r.summary or r.error}")

        if blueprint.framework:
            fw = blueprint.framework.to_dict()
            out.append("\n-- Website Fingerprint --")
            out.append(f"  frameworks={fw['frameworks']}  canvases={fw['canvases']} "
                       f"(webgl={fw['webgl_canvases']})  shadow_dom={fw['shadow_dom_hosts']}  "
                       f"iframes={fw['iframes']}")

        if blueprint.region:
            rg = blueprint.region.to_dict()
            out.append("\n-- Region Map --")
            out.append(f"  chrome elements={rg['total_chrome_elements']} "
                       f"({rg['landmark_count']} landmark / {rg['structural_chrome_count']} structural)  "
                       f"configurator region: {rg['configurator_region']}")

        api = blueprint.runtime_api
        out.append("\n-- Runtime API --")
        if api and api.present:
            out.append(f"  window.{api.global_name or api.alias}  "
                       f"(detection={api.detection or 'n/a'}, score={api.score})")
            if api.inventory:
                inv = api.inventory.to_dict()
                out.append(f"  inventory: {inv['method_count']} method(s) — "
                           f"{', '.join(inv['methods'][:15])}"
                           f"{'…' if inv['method_count'] > 15 else ''}")
        else:
            out.append("  not detected — DOM discovery only")

        out.append("\n-- Variant Map --")
        if blueprint.variant_map:
            for name, meta in blueprint.variant_map.items():
                meta = meta or {}
                verification = meta.get("verification") or {}
                extra = ""
                if verification:
                    extra = (f"  verdict={verification.get('verdict')} "
                             f"confidence={verification.get('confidence')} "
                             f"channels={verification.get('channels_used')}")
                out.append(f"  {name:<30} source={meta.get('source', '?')}{extra}")
        else:
            out.append("  (empty)")

        out.append("\n-- Component Tree (confidence · verification method) --")
        for c in blueprint.components:
            out.append(f"  {c.kind:<18} {c.confidence:.2f} · "
                       f"{c.verification_method or c.source:<24} "
                       f"count={c.count:<4} {c.label}")

    if plan is not None:
        out.append("\n-- Capability Matrix --")
        for e in getattr(plan, "capability_matrix", None) or []:
            status = "SUPPORTED  " if e.supported else "UNSUPPORTED"
            reason = f"  ({e.reason})" if e.reason else ""
            out.append(f"  [{status}] {e.capability:<18} conf={e.confidence:.2f} "
                       f"via {e.verification_method:<24} plugin={e.required_plugin or '—'} "
                       f"[{e.frequency}]{reason}")

        out.append("\n-- Plugin Compatibility --")
        for p in getattr(plan, "plugin_compatibility", None) or []:
            matched = ", ".join(p["matched_kinds"]) or "—"
            out.append(f"  {p['plugin']:<20} matched: {matched}")

        if getattr(plan, "recommendations", None):
            out.append("\n-- Recommendations --")
            for rec in plan.recommendations:
                out.append(f"  • {rec}")

    out.append("=" * 70)
    return _line(out)
