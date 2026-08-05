"""
discovery/generic_capability_confirmation.py — Universal Discovery
Increment 2b: behavioral confirmation for a generically-discovered
feature_cluster candidate (colors/environment/interior/views), promoting
it from the existence-only "feature_cluster" fallback to its own
dedicated "<kind>_generic" capability kind.

Increment 4 additionally reuses confirm()/restore() for two structural
kinds (tabs/galleries) that come from a different discovery path
(component_classifier._classify_generic()'s fixed-selector census, not
the keyword-scored feature_cluster path) — see that function's own
comments for why they get a separate config flag from
generic_capability_confirmation.enabled despite sharing this module.

Off by default (config.json: discovery.generic_capability_confirmation.
enabled) and, even when enabled, only ever reached for a NON-discovery-
only session — discovery.component_classifier.classify()'s own
`discovery_only` parameter (structurally threaded from
runner.execution_engine.ExecutionEngine.understand(), defaulting to
True) gates this, not just the config flag. A caller who wants pure
discovery (no interaction beyond what already happens today) gets
exactly that no matter how the config flag is set.

Reuses discovery.verification.VerificationEngine exactly as built for
generic variant/toggle confirmation elsewhere in the platform — never
modified here. One click per candidate kind; the caller
(component_classifier._classify_generic_features(), which may confirm
several candidates in one discovery pass) owns restoration timing via
restore() below, since reloading between every candidate would wipe the
data-mcap-feature-* tags the *other*, not-yet-processed candidates still
need.
"""
from __future__ import annotations

from discovery.verification import VerificationEngine

# Increment 2b's three L1 kinds (colors/environment/interior) — each has
# a rich, dedicated pattern-matched plugin but zero generic fallback to
# the SAME kind — plus Increment 4's "views" (identical shape/reasoning,
# reached via the same feature_cluster path) and "tabs"/"galleries"
# (identical N-way-cluster shape, reached via component_classifier.
# _classify_generic()'s separate structural census instead). Deliberately
# excludes accessories: this platform's own real-world validation
# campaign found no independently observable confirmation signal for
# add/remove even on a confirmed, real pattern-matched accessory (its
# runtime-API added-item list unchanged for a verified add) — shipping a
# generic confirmation gate for it today would bake in a known-bad
# verdict. Deliberately excludes carousels/sliders/dropdowns/modals/
# videos (Increment 4 adversarial review): each needs an interaction
# primitive other than "click and multi-channel-verify" — carousels
# without index dots, native <select>/[role=combobox] dropdowns, range
# sliders, and video playback state all need their own bespoke checks,
# and cross-origin video iframes cannot be interrogated at all. Adding a
# kind here without also giving it the right interaction primitive would
# silently misapply this one.
CONFIRMABLE_KINDS = frozenset({
    "colors", "environment", "interior", "views", "tabs", "galleries",
})

_CLICK_JS = (
    "([css]) => { const el = document.querySelector(css); "
    "if (!el) return false; el.click(); return true; }"
)


def confirm(driver, logger, kind: str, css: str) -> bool:
    """One click on the first element matching `css` (the discovery-
    time data-mcap-feature-<kind> tag), confirmed via the multi-channel
    VerificationEngine — the same engine that already confirms generic
    variant and toggle candidates elsewhere in the platform. Never
    clicks a second time and never restores the page itself — see
    restore() below.

    Returns True only on a positive multi-channel confirmation that did
    NOT navigate to a different URL (site navigation, not a feature
    control — mirrors discovery.variant_discovery's own navigation
    guard). Never raises."""
    if kind not in CONFIRMABLE_KINDS:
        return False
    try:
        engine = VerificationEngine(driver, logger=logger)
        before_url = driver.url

        def _click_candidate() -> bool:
            return bool(driver.evaluate(_CLICK_JS, [css]))

        result = engine.verify(_click_candidate)

        if driver.url != before_url:
            if logger:
                logger.warning(
                    f"Generic capability candidate '{kind}' rejected — "
                    "clicking it navigated to a different URL; that's "
                    "site navigation, not a feature control",
                    module="DISCOVERY",
                )
            return False

        if logger:
            logger.info(
                f"Generic capability confirmation for '{kind}': "
                f"{result.verdict.upper()} (confidence={result.confidence:.2f})",
                module="DISCOVERY",
            )
        return result.confirmed
    except Exception as exc:
        if logger:
            logger.warning(
                f"Generic capability confirmation for '{kind}' failed "
                f"(non-fatal — falls back to feature_cluster): {exc}",
                module="DISCOVERY",
            )
        return False


def restore(driver, logger, target_url: str) -> None:
    """Best-effort reload back to a pristine post-load state after one
    or more confirm() calls. classify() runs BEFORE variant discovery
    in the pipeline (discovery/analyzer.py's _phase_semantic precedes
    _phase_variants) — any leftover state from a confirmation click (an
    environment left on "night", a non-default color) must never leak
    into the next phase. Navigates back to `target_url` directly rather
    than a plain refresh() when a click rejected as navigation actually
    left the page, so the caller lands on the original discovery URL
    either way. Never fatal — a failure here is logged and every
    already-decided confirm()/reject verdict stands regardless."""
    from config.settings import Settings
    from utils.waits import SmartWait
    try:
        if driver.url != target_url:
            driver.goto(target_url)
        else:
            driver.reload()
        SmartWait(driver, Settings().timeout).for_full_stable_state()
    except Exception as exc:
        if logger:
            logger.warning(
                "Could not reload page after generic capability "
                f"confirmation (non-fatal): {exc}", module="DISCOVERY",
            )
