"""
discovery/variant_discovery.py — variant discovery with a generic fallback.

Tries every registered Configurator Adapter (adapters/registry.py) first —
today that's just adapters.msil_nexa_adapter.MSILNexaAdapter, wrapping
pages.variant_page.VariantPage, so every site that already matches it
keeps working exactly as fast and reliably as before. If no adapter's
convention is found on the live DOM (a differently-built configurator),
falls through to a generic DOM-heuristic picker
(discovery.generic_variant_page.GenericVariantPage) — a repeated card/chip
cluster or a <select> dropdown that scores as a plausible variant/trim
picker, behaviorally confirmed before being trusted. If that also finds
nothing, falls through once more to a runtime-API-driven picker
(discovery.api_variant_picker) when the page exposes a ONE3D-style API
with a verified selection method. If even that finds nothing, falls
through one final time to a cross-page picker (discovery.
url_variant_picker) for configurators that put each model/trim on its own
URL rather than switching state within one page — never aborting the run
just because no in-page picker exists.

This is the single place all four strategies are tried and merged, so
every caller (ExecutionEngine's per-session discovery, ParallelRunner's
up-front chunking pass) always sees the same, most-complete result —
nothing here is assumed just because a pattern or adapter exists. Adding a
new manufacturer/configurator convention means adding a new adapter module
under adapters/ — this file never changes.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from config.settings import Settings
from discovery import api_variant_picker, one3d_prober, url_variant_picker
from discovery.generic_variant_page import GenericVariantPage
from discovery.verification import INCONCLUSIVE, VerificationEngine
from discovery.webgl import bridge as webgl_bridge
from pages.variant_page import VariantPage
from utils.waits import SmartWait

# Optional, off-by-default observability (docs/FLIGHT_RECORDER_DESIGN.md).
# No-op that costs one dict lookup when disabled.
from diagnostics.hooks import on_adapter_fallback


def discover(
    driver, logger, should_stop: Optional[Callable[[], bool]] = None,
) -> Tuple[object, List[str], Dict[str, Any]]:
    """Return (vp, variant_names, variant_map) — vp is whichever picker
    actually found variants, ready to be reused for selection/reset/
    compare; variant_map records, per variant name, which adapter/path
    found it (the Variant Map discovery artifact).

    `should_stop` (Stop-button fix, 2026-08), when given, is polled BETWEEN
    waterfall tiers only — never inside the adapter loop itself (MSIL's own
    matching-adapter path is unaffected either way, since a match returns
    immediately without ever reaching the generic/API/URL tiers below).
    Each of those fallback tiers can involve real page interaction (clicks,
    multi-channel verification, reloads) that adds up on a slow site; a
    None default (every pre-existing caller) preserves exact prior
    behavior."""
    import adapters  # noqa: F401  (import side effect: registers all adapters)
    from adapters.base import SniffContext
    from adapters.registry import AdapterRegistry

    # RESOLVED (2026-08-01, was a KNOWN, PRE-EXISTING GAP): SniffContext
    # (adapters/base.py) used to call driver.current_url/find_elements(By
    # ...)/execute_script directly against what is actually a Playwright
    # driver here — every one of its methods degraded to a safe default
    # (""/0/None) under its own try/except, so every adapter's sniff()
    # (today, only MSILNexaAdapter's, via ctx.css_count(...)) always
    # reported "no match", silently falling through to the generic/
    # heuristic tiers below even on a genuine MSIL/NEXA page. SniffContext
    # is now Playwright-native (query_selector_all/.url/.title()/evaluate)
    # — a real, matching page's adapter now correctly sniffs True and
    # MSILNexaAdapter.discover_variants() (which opens the panel via
    # VariantPage.open_panel()) wins ahead of the generic/API/URL tiers
    # below, exactly as this waterfall's own docstring above always
    # documented it should. See tests/regression/test_selenium_migration_
    # ratchet.py for the migration history.
    sniff_ctx = SniffContext(driver)
    fallback_vp: object = None
    for adapter in AdapterRegistry.all():
        # Phase 2 bounded sniff gate: an adapter whose convention isn't on
        # this page is skipped for the cost of a cheap DOM query — never a
        # page-object timeout. A sniff that raises is treated as no-match.
        sniff = getattr(adapter, "sniff", None)
        if callable(sniff):
            try:
                matched = bool(sniff(sniff_ctx))
            except Exception as exc:
                logger.warning(
                    f"Adapter '{adapter.name}' sniff raised: {exc} — skipped",
                    module="VARIANT",
                )
                continue
            if not matched:
                logger.info(
                    f"Adapter '{adapter.name}' sniff: convention not present — skipped",
                    module="VARIANT",
                )
                continue
        # Evidence-backed getter exclusion (Performance/Evidence-Quality
        # Investigation, 2026-08-03): an adapter whose convention just
        # matched may have already PROVEN, via direct measurement, that
        # specific runtime-API getters can never produce comparable FOVE
        # evidence (see ConfiguratorAdapter.known_unserializable_getters).
        # Seeding the shared registry here — before any VerificationEngine/
        # StateCapture is ever constructed for this driver — means FOVE
        # skips them from its very first capture, not just after paying
        # their cost once. Empty for every adapter that declares nothing;
        # this file and discovery/verification.py both stay site-agnostic.
        known_bad = getattr(adapter, "known_unserializable_getters", None)
        if known_bad:
            from discovery.verification import seed_unserializable_getters
            seed_unserializable_getters(driver, known_bad)
        try:
            vp, names = adapter.discover_variants(driver, logger)
        except Exception as exc:
            logger.warning(f"Adapter '{adapter.name}' raised: {exc}", module="VARIANT")
            continue
        if fallback_vp is None:
            fallback_vp = vp
        if names:
            variant_map = {name: {"source": adapter.name} for name in names}
            return vp, names, variant_map

    if should_stop and should_stop():
        logger.warning(
            "Variant discovery stopped by user before the generic/API/URL "
            "fallback tiers — no adapter had matched yet",
            module="VARIANT",
        )
        return (fallback_vp if fallback_vp is not None else VariantPage(driver, logger)), [], {}

    logger.info(
        "No adapter matched this configurator — falling back to generic "
        "DOM-heuristic variant discovery",
        module="VARIANT",
    )
    on_adapter_fallback("variant_discovery",
                        reason="no registered adapter's sniff matched this configurator",
                        driver=driver)
    gvp = GenericVariantPage(driver, logger)
    names = gvp.discover_variants()

    # A candidate cluster can look like a picker (repeated cards/tabs with
    # distinct text) without being one — e.g. a site's top navigation. Since
    # this generic path is heuristic (unlike the trusted adapter path
    # above), confirm with the cheapest possible signal that selecting an
    # option actually changes vehicle/spec/price/render state before
    # trusting it.
    verification: Optional[Dict[str, Any]] = None
    if names:
        verification = _behaviorally_confirmed(driver, logger, gvp, names)
        if verification is None:
            names = []

    if names:
        variant_map = {
            name: {"source": "generic_confirmed", "kind": gvp.kind,
                   "score": gvp.score, "verification": verification}
            for name in names
        }
        return gvp, names, variant_map

    if should_stop and should_stop():
        logger.warning(
            "Variant discovery stopped by user before the runtime-API/URL "
            "fallback tiers",
            module="VARIANT",
        )
        return (fallback_vp if fallback_vp is not None else VariantPage(driver, logger)), [], {}

    logger.info(
        "No DOM-based picker found either — probing for a runtime API that "
        "can report and select variants",
        module="VARIANT",
    )
    one3d_info = one3d_prober.probe(webgl_bridge.make_js_exec(driver))
    api_vp, api_names = api_variant_picker.discover(driver, logger, one3d_info)
    if api_names:
        api_verification = getattr(api_vp, "verification", None)
        variant_map = {
            name: {"source": "runtime_api", "alias": one3d_info.alias,
                   "verification": api_verification}
            for name in api_names
        }
        return api_vp, api_names, variant_map

    if should_stop and should_stop():
        logger.warning(
            "Variant discovery stopped by user before the URL fallback tier",
            module="VARIANT",
        )
        return (fallback_vp if fallback_vp is not None else VariantPage(driver, logger)), [], {}

    logger.info(
        "No runtime API picker found either — probing for a cross-page "
        "variant link cluster (each model/trim on its own URL)",
        module="VARIANT",
    )
    url_vp, url_names = url_variant_picker.discover(driver, logger)
    if url_names:
        url_verification = getattr(url_vp, "verification", None)
        variant_map = {
            name: {"source": "url_navigation", "verification": url_verification}
            for name in url_names
        }
        return url_vp, url_names, variant_map

    return (fallback_vp if fallback_vp is not None else VariantPage(driver, logger)), [], {}


def _restore_after_confirmation(driver, logger) -> None:
    """Best-effort cleanup after confirming the names[0] candidate (Finding
    4, 2026-07-18) — a reload returns the page to its own freshly-loaded
    state, so ExecutionEngine's first real variant selection is never a
    silent no-op re-click of what discovery already confirmed. Mirrors
    UrlVariantPicker's/ApiVariantPicker's own restoration discipline: never
    fatal, a failure here is logged and the already-validly-confirmed
    picker is used regardless of whether this cleanup succeeds."""
    try:
        driver.reload()
        SmartWait(driver, Settings().timeout).for_full_stable_state()
    except Exception as exc:
        logger.warning(
            "Could not reload page to clear generic-picker confirmation "
            f"state (non-fatal — the confirmed picker is still used): {exc}",
            module="VARIANT",
        )


def _behaviorally_confirmed(
    driver, logger, gvp: GenericVariantPage, names: List[str]
) -> Optional[Dict[str, Any]]:
    """At most 2 clicks, generic-fallback path only. Returns the
    verification evidence dict when the candidate is confirmed, or None
    when it must not be trusted.

    Two independent rules:
      * Navigation guard — if a click lands on a different URL, the cluster
        is site navigation, not a variant picker: reject regardless of any
        other evidence.
      * Multi-channel confirmation — a real variant/trim option must
        produce weighted evidence (runtime/DOM/network/text/ARIA/canvas)
        that state actually changed. One blind channel can no longer veto
        a real change, and idle animation noise can no longer fake one.
        An INCONCLUSIVE verdict (page offered no usable evidence) is
        reported as such and treated as not-confirmed: on this heuristic
        tier an unverifiable candidate is indistinguishable from a false
        positive, so it is never trusted — but the log says "inconclusive",
        not "rejected", so the report stays honest."""
    engine = VerificationEngine(driver, logger=logger)
    before_url = driver.url

    def _click_first() -> bool:
        return gvp.select_and_confirm(names[0])

    result = engine.verify(_click_first)
    if driver.url != before_url:
        logger.warning(
            "Generic variant candidate rejected — clicking it navigated to "
            f"a different URL ({driver.url}); that's site "
            "navigation, not a variant picker",
            module="VARIANT",
        )
        return None
    if result.confirmed:
        # Finding 4 (2026-07-18): confirming via names[0] leaves the page
        # showing exactly the variant ExecutionEngine's target_variants[0]
        # will select first — VariantsPlugin's later select(names[0]) then
        # re-clicks an already-active option, a genuine no-op that FOVE
        # (correctly, given honest inputs) reads as "nothing changed".
        # Restore here, matching UrlVariantPicker's own restoration
        # principle (return to a known-safe destination, never a fresh
        # unverified action) — names[1] has never been independently
        # confirmed in this branch, so clicking it (the original,
        # adversarially-rejected design) risked arbitrary unverified side
        # effects instead. A reload carries no such risk and needs no
        # second candidate to exist. Never needed when confirmation
        # succeeded via names[1] below — the page is already off names[0].
        _restore_after_confirmation(driver, logger)
        return result.to_dict()

    if len(names) >= 2:
        result = engine.verify(lambda: gvp.select_and_confirm(names[1]))
        if driver.url != before_url:
            logger.warning(
                "Generic variant candidate rejected — second click navigated "
                "away; not a variant picker",
                module="VARIANT",
            )
            return None
        if result.confirmed:
            return result.to_dict()

    if result.verdict == INCONCLUSIVE:
        logger.warning(
            "Verification Inconclusive for the generic variant candidate — "
            f"{result.failure_reason}; a heuristic candidate is only trusted "
            "on positive evidence, so it is not used",
            module="VARIANT",
        )
    else:
        logger.warning(
            "Generic variant candidate rejected — selecting it produced no "
            f"verified state change ({result.failure_reason}); not a real "
            "variant/trim picker (e.g. a repeated-card cluster)",
            module="VARIANT",
        )
    return None
