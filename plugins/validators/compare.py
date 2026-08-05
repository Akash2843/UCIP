"""
Compare plugin — runs once per variant (frequency defaults to
"per_variant"), so every discovered variant gets its own compare-page
validation instead of a single combined pass sharing up to 3 variants at
the end of the run. For each variant it reopens the variant panel, adds
that variant plus one companion to the compare tray via the shared
VariantPage (context["vp"]) — the site's Compare button only renders once
≥2 variants are in the tray — then hands off to the untouched ComparePage
for the actual page validation (thumbnails, table, videos, feature strip).

priority=95 is the highest of any per-variant plugin (see plugins/base.py),
so compare always runs last within a variant's step list; the existing
between-variant reset (ExecutionEngine._reset_for_next) already cleans up
whatever the compare page left on screen before the next variant's checks
begin — the same fallback-safe reset compare already relied on when it ran
once for the whole run.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from discovery.blueprint import Component
from config.settings import Settings
from pages.compare_page import ComparePage
from plugins.base import CapabilityRequirement, PreconditionResult, ValidationPlugin
from plugins.registry import register_plugin


def _picker_supports_compare(vp) -> bool:
    """Capability protocol first (Phase 2); legacy attr for transitional
    pickers; attr-less legacy pickers keep the old assume-yes default."""
    if hasattr(vp, "supports"):
        return bool(vp.supports("compare"))
    return bool(getattr(vp, "supports_compare", True))


def _pick_companion(variant: str, target_variants: List[str]) -> Optional[str]:
    """Every variant needs a companion in the tray to make the site's
    Compare button appear at all. Picks the NEXT variant in discovered
    order, wrapping around to the first once the last variant is reached
    -- a circular round that exercises Compare exactly once per variant
    (A->B, B->C, C->D, D->A), never all-pairs, never nested, never a
    hardcoded name. The companion exists only to activate the Compare
    functionality — comparison data between variants is not what's being
    validated. Returns None when there's no other variant to pair with
    (fewer than 2 discovered, or `variant` isn't in the list)."""
    if not target_variants or variant not in target_variants:
        return None
    idx = target_variants.index(variant)
    next_variant = target_variants[(idx + 1) % len(target_variants)]
    return next_variant if next_variant != variant else None


@register_plugin
class ComparePlugin(ValidationPlugin):
    kinds = ["compare"]
    name = "compare"
    priority = 95
    # frequency left at the ValidationPlugin default ("per_variant") —
    # compare now runs inside every variant's own step list.
    # Comparing variants only makes sense when variant selection itself was
    # discovered — enforced by the precondition gate against the blueprint.
    requires = [CapabilityRequirement(kind="variants")]

    def precheck(self, driver, component: Component,
                 context: Optional[Dict[str, Any]] = None) -> PreconditionResult:
        """Capability gate: compare may only execute when the picker
        DECLARES a compare capability and ≥2 variants will run this run —
        checked by the precondition gate before run() is ever called."""
        context = context or {}
        vp = context.get("vp")
        target_variants: List[str] = context.get("target_variants") or []
        if vp is None:
            return PreconditionResult(False, "no variant picker in context")
        if len(target_variants) < 2:
            return PreconditionResult(
                False, f"only {len(target_variants)} variant(s) will run — compare needs ≥2")
        if not _picker_supports_compare(vp):
            return PreconditionResult(
                False, "picker declares no compare capability")
        return PreconditionResult(True)

    def run(self, driver, logger, component: Component, variant: str = "",
            context: Optional[Dict[str, Any]] = None) -> Any:
        context = context or {}
        vp = context.get("vp")
        target_variants: List[str] = context.get("target_variants") or []

        # Defensive re-checks (the precondition gate normally filters these).
        if vp is None or len(target_variants) < 2:
            logger.info(
                f"Skipping compare for {variant} — only {len(target_variants)} variant(s) "
                "will run this run; the site's Compare button needs at least 2 to appear",
                module="compare",
            )
            return [{"name": "variant_compare", "status": "SKIP"}]

        if not _picker_supports_compare(vp):
            logger.info(
                "Skipping variant compare — the discovered picker declares "
                "no compare capability",
                module="compare",
            )
            return [{"name": "variant_compare", "status": "SKIP"}]

        companion = _pick_companion(variant, target_variants)
        if companion is None:
            logger.info(
                f"Skipping compare for {variant} — no other variant available as a companion",
                module="compare",
            )
            return [{"name": "variant_compare", "status": "SKIP"}]

        cfg = Settings()
        try:
            vp.open_panel()
            vp.open_change_variant_dialog()
            vp.reset_filters()
        except Exception as pre_exc:
            logger.warning(
                f"Compare pre-reset failed ({pre_exc}) — attempting hard refresh",
                module="compare",
            )
            from pages import LaunchPage
            from utils.waits import SmartWait
            driver.goto(cfg.url)
            # Smart settle instead of the old fixed 8 s: page ready →
            # network idle → DOM settled → canvas stable, returning as
            # soon as the page actually finishes (same migration already
            # applied to ExecutionEngine._reset_for_next's identical
            # hard-refresh-recovery fallback).
            SmartWait(driver, cfg.timeout).for_full_stable_state(timeout=30)
            LaunchPage(driver, logger)._wait_for_configurator()
            vp.open_panel()
            vp.open_change_variant_dialog()
            vp.reset_filters()

        compare_variants = [variant, companion]
        logger.info(
            f"Adding {len(compare_variants)} variant(s) to compare: {compare_variants}",
            module="compare",
        )

        added: List[str] = []
        for v_name in compare_variants:
            if vp.add_to_compare(v_name, variant=variant):
                added.append(v_name)

        if not added:
            return [{
                "name": "compare_add", "status": "FAIL",
                "reason": "No variants could be added to compare",
            }]

        if len(added) < 2:
            logger.info(
                f"Only {len(added)} variant(s) could be added to compare — "
                "skipping compare-page validation",
                module="compare",
            )
            return [{"name": "variant_compare", "status": "SKIP"}]

        cp = ComparePage(driver, logger)
        compare_result = cp.validate_compare(added, variant=variant)

        checks = []
        for key, val in compare_result.items():
            if key.endswith("_reason"):
                continue
            if isinstance(val, bool):
                checks.append({"name": key, "status": "PASS" if val else "FAIL"})
        return checks
