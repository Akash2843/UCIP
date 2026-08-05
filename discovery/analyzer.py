"""
discovery/analyzer.py — the "Understand First" entry point.

Called once per browser session right after the configurator loads and
before any validation runs. Phase 4: the flow is an explicit
DiscoveryPipeline of named, timed phases — stabilize → website
fingerprinting → region segmentation → runtime-API detection → semantic
discovery (with the opt-in Learning Mode cache) → variant discovery →
component enrichment — whose PhaseRecords ride on the blueprint into
reports and the Self-Evaluation artifact.

Variant discovery inherently requires opening the variant panel (a click),
which is picker territory, not pure DOM inspection — so it's supplied by
the caller as `discover_variants`, keeping this package decoupled from
page objects. discovery.variant_discovery.discover() (what every real
caller passes in) already tries adapters, the generic DOM tier, and a
runtime-API tier itself, with multi-channel verification — so the raw
runtime-API variant_list fallback below only applies when no
discover_variants callback was supplied at all, never as a second,
unverified override of what discover_variants already decided.
"""
from __future__ import annotations

import time
from typing import Callable, List, Optional

from playwright.sync_api import Page

from config.settings import Settings
from discovery import (
    blueprint_cache,
    component_classifier,
    framework_detector,
    one3d_prober,
    region_segmenter,
)
from discovery.blueprint import Component, WebsiteBlueprint
from discovery.pipeline import DiscoveryPipeline, PipelineContext
from discovery.webgl import bridge as webgl_bridge
from utils.waits import SmartWait

# Optional, off-by-default observability (docs/FLIGHT_RECORDER_DESIGN.md).
# No-op that costs one dict lookup when disabled.
from diagnostics.hooks import on_blueprint_mismatch


# ── Phase functions ──────────────────────────────────────────────────────────
def _phase_stabilize(ctx: PipelineContext) -> str:
    ctx.logger.info("Analyzing configurator — waiting for stable state…", module="DISCOVERY")
    SmartWait(ctx.driver, ctx.timeout, should_stop=ctx.should_stop).for_full_stable_state()
    # Interstitials (cookie banners, guide overlays, pickers) block every
    # probe and click behind them — clear before discovery scans the page.
    from discovery import overlay_guard
    cleared = overlay_guard.clear_blockers(ctx.driver, ctx.logger)
    return "page reached stable state" + ("" if cleared else " (blocking overlay persists)")


def _phase_fingerprint(ctx: PipelineContext) -> str:
    ctx.logger.info("Detecting website architecture…", module="DISCOVERY")
    info = framework_detector.detect(webgl_bridge.make_js_exec(ctx.driver))
    ctx.data["framework"] = info
    summary = (
        f"frameworks={info.frameworks or ['unknown']} "
        f"shadow_dom_hosts={info.shadow_dom_hosts} "
        f"canvases={info.canvases} (webgl={info.webgl_canvases})"
    )
    ctx.logger.info(f"Architecture: {summary}", module="DISCOVERY")
    return summary


def _phase_segment(ctx: PipelineContext) -> str:
    ctx.logger.info("Segmenting page regions…", module="DISCOVERY")
    region = region_segmenter.segment(webgl_bridge.make_js_exec(ctx.driver))
    ctx.data["region"] = region
    summary = (
        f"{region.landmark_count} landmark + {region.structural_chrome_count} "
        f"structural chrome; configurator region: {region.configurator_region}"
    )
    ctx.logger.info(f"Chrome tagged: {summary}", module="DISCOVERY")
    return summary


def _phase_runtime_api(ctx: PipelineContext) -> str:
    ctx.logger.info("Scanning for runtime configurator APIs…", module="DISCOVERY")
    info = one3d_prober.probe(webgl_bridge.make_js_exec(ctx.driver))
    ctx.data["one3d"] = info
    if info.present:
        summary = (
            f"window.{info.global_name or info.alias} "
            f"(vocabulary score={info.score})"
        )
        ctx.logger.info(f"Runtime API detected: {summary}", module="DISCOVERY")
        return summary
    ctx.logger.info("No runtime API found — proceeding on DOM discovery alone", module="DISCOVERY")
    return "no runtime API"


def _phase_semantic(ctx: PipelineContext) -> str:
    """Semantic component discovery, with the opt-in Learning Mode cache.

    A cache hit must survive THREE live validations before being trusted
    (Phase 5 hardening — audit D7):
      1. DOM + framework signatures match (as before);
      2. every recipe-bearing component re-tags successfully on the live
         page (the data-mcap tags never exist on a fresh load — without
         re-tagging, cached generic components were guaranteed false
         results);
      3. a spot check confirms a few pattern components' selectors still
         find elements.
    Any failure falls through to a fresh full discovery (which then
    overwrites the stale entry via the persistence phase)."""
    use_cache = ctx.use_cache
    if use_cache is None:
        use_cache = Settings().learning_mode_enabled
    ctx.data["use_cache"] = use_cache

    framework_info = ctx.data.get("framework")
    one3d_info = ctx.data.get("one3d")
    components: Optional[List[Component]] = None
    framework_signature = blueprint_cache.compute_framework_signature(framework_info)
    dom_signature = ""
    cache_dir = None

    if use_cache:
        from discovery import selector_recipe

        cache_dir = Settings().cache_dir
        dom_signature = blueprint_cache.compute_dom_signature(webgl_bridge.make_js_exec(ctx.driver))
        entry = blueprint_cache.load(
            cache_dir, ctx.driver.url, Settings().learning_mode_max_age_hours
        )
        if entry and blueprint_cache.is_valid(entry, dom_signature, framework_signature):
            candidates = entry.deserialize_components()
            resolved, failed = selector_recipe.re_resolve_components(ctx.driver, candidates)
            spot_ok = selector_recipe.spot_check_pattern_components(ctx.driver, candidates)
            if failed or not spot_ok:
                reason = (
                    f"{len(failed)} cached component(s) no longer resolve on the "
                    f"live page" if failed else "pattern spot check failed"
                )
                ctx.logger.warning(
                    f"Learning Mode: cache entry invalidated by live validation "
                    f"({reason}) — running fresh discovery",
                    module="DISCOVERY",
                )
            else:
                components = candidates
                ctx.data["cache_entry"] = entry
                ctx.logger.info(
                    f"Learning Mode: reusing cached component map "
                    f"(component_signature={entry.component_signature}, "
                    f"{len(components)} component(s), {resolved} re-tagged "
                    f"from recipes, cached "
                    f"{(time.time() - entry.cached_at) / 3600:.1f}h ago)",
                    module="DISCOVERY",
                )

    ctx.data["dom_signature"] = dom_signature
    ctx.data["framework_signature"] = framework_signature
    ctx.data["cache_dir"] = cache_dir

    if components is not None:
        ctx.data["components"] = components
        return f"cache hit — {len(components)} component(s) reused (live-validated)"

    ctx.logger.info("Running full DOM component discovery…", module="DISCOVERY")
    components = component_classifier.classify(
        ctx.driver, one3d_info, logger=ctx.logger, discovery_only=ctx.discovery_only)
    ctx.logger.info(
        f"Discovered {len(components)} component(s): {[c.kind for c in components]}",
        module="DISCOVERY",
    )
    ctx.data["components"] = components
    ctx.data["fresh_discovery"] = True
    return f"{len(components)} component(s) discovered"


def _phase_variants(ctx: PipelineContext) -> str:
    variants: List[str] = []
    one3d_info = ctx.data.get("one3d")

    if ctx.discover_variants:
        try:
            variants = ctx.discover_variants()
        except Exception as exc:
            ctx.data["variants"] = []
            ctx.logger.warning(f"Variant discovery failed: {exc}", module="DISCOVERY")
            raise

    if not variants and one3d_info is not None and one3d_info.variant_list \
            and ctx.discover_variants is None:
        ctx.logger.info("Falling back to runtime-API-reported variant list", module="DISCOVERY")
        variants = one3d_info.variant_list

    ctx.data["variants"] = variants
    return f"{len(variants)} variant(s)"


def _phase_persist(ctx: PipelineContext) -> str:
    """Learning Mode persistence (Phase 5): after a fresh discovery, save
    the components WITH the full artifact set (framework fingerprint,
    runtime-API summary, variant names, region summary). On a cache hit,
    compare the cached variant names against the live ones — drift is
    logged as an engine-observability signal, never silently absorbed."""
    use_cache = ctx.data.get("use_cache")
    if not use_cache:
        return "learning mode disabled"

    entry = ctx.data.get("cache_entry")
    variants = ctx.data.get("variants") or []

    if entry is not None:
        cached_names = (entry.artifacts or {}).get("variant_names") or []
        if cached_names and variants and cached_names != variants:
            ctx.logger.info(
                f"Learning Mode: variant drift vs cache — cached "
                f"{cached_names} vs live {variants}",
                module="DISCOVERY",
            )
            on_blueprint_mismatch(
                "learning_persistence",
                reason=f"cached variant names {cached_names} != live {variants}",
                driver=getattr(ctx, "driver", None),
            )
            return "cache hit — variant drift detected and logged"
        return "cache hit — artifacts consistent"

    dom_signature = ctx.data.get("dom_signature") or \
        blueprint_cache.compute_dom_signature(webgl_bridge.make_js_exec(ctx.driver))
    framework = ctx.data.get("framework")
    one3d = ctx.data.get("one3d")
    region = ctx.data.get("region")
    artifacts = {
        "framework": framework.to_dict() if framework else None,
        "runtime_api": one3d.to_dict() if one3d else None,
        "region": region.to_dict() if region else None,
        "variant_names": list(variants),
    }
    blueprint_cache.save(
        ctx.data.get("cache_dir") or Settings().cache_dir,
        ctx.driver.url,
        dom_signature,
        ctx.data.get("framework_signature") or "",
        ctx.data.get("components") or [],
        artifacts=artifacts,
    )
    return "blueprint + artifacts persisted"


def _phase_enrich(ctx: PipelineContext) -> str:
    """A "variants" capability may have been found only after classify()
    ran (e.g. the generic or runtime-API tier found them, which classify()
    has no visibility into) — without this, real discovered variants would
    never get a "variants" PlanStep and the per-variant loop would
    silently revalidate the same page state on every iteration."""
    variants = ctx.data.get("variants") or []
    components = ctx.data.get("components") or []
    if variants and not any(c.kind == "variants" for c in components):
        components.append(Component(
            kind="variants", source="heuristic", count=len(variants), label="VARIANT",
            confidence=1.0, verification_method="behavioral_verification",
            evidence=["variant selection verified during discovery"],
        ))
        return "injected verified 'variants' capability component"
    return "nothing to enrich"


# ── Entry point (stable since v2; +discovery_only is additive/default- ──────
# preserving — Universal Discovery Increment 2b, see PipelineContext) ────────
def analyze(
    driver: Page,
    logger,
    timeout: int = 30,
    discover_variants: Optional[Callable[[], List[str]]] = None,
    use_cache: Optional[bool] = None,
    discovery_only: bool = True,
    should_stop: Optional[Callable[[], bool]] = None,
) -> WebsiteBlueprint:
    ctx = PipelineContext(
        driver=driver, logger=logger, timeout=timeout,
        discover_variants=discover_variants, use_cache=use_cache,
        discovery_only=discovery_only, should_stop=should_stop,
    )
    pipeline = DiscoveryPipeline([
        ("stabilize", _phase_stabilize),
        ("website_fingerprinting", _phase_fingerprint),
        ("region_segmentation", _phase_segment),
        ("runtime_api_detection", _phase_runtime_api),
        ("semantic_discovery", _phase_semantic),
        ("variant_discovery", _phase_variants),
        ("component_enrichment", _phase_enrich),
        ("learning_persistence", _phase_persist),
    ])
    records = pipeline.run(ctx)

    from discovery.blueprint import RuntimeApiInfo

    blueprint = WebsiteBlueprint(
        url=driver.url,
        title=driver.title(),
        variants=ctx.data.get("variants") or [],
        components=ctx.data.get("components") or [],
        one3d=ctx.data.get("one3d") or RuntimeApiInfo(),
        framework=ctx.data.get("framework"),
        region=ctx.data.get("region"),
        phase_records=records,
    )
    logger.info(
        f"Blueprint ready — {len(blueprint.variants)} variant(s), "
        f"{len(blueprint.components)} component(s), "
        f"{sum(1 for r in records if r.status == 'ok')}/{len(records)} phases ok",
        module="DISCOVERY",
    )
    return blueprint
