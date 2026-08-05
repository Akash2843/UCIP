"""
discovery/js_snippets.py — shared, byte-identical JS primitives spliced
into every generic discovery scanner's payload (Phase 8 Medium: duplicate
clustering JS, 2026-08).

isVisible()/normText()/isChrome() were independently retyped, verbatim,
into discovery/generic_variant_scanner.py, generic_feature_scanner.py,
url_variant_scanner.py, and selector_recipe.py — and reimplemented a
FIFTH time in discovery/dom_scanner.py, which hardcoded its own literal
copy of region_segmenter.CHROME_SELECTOR's selector string instead of
importing it. That divergence was already real, not hypothetical: a
future addition to CHROME_SELECTOR (e.g. a new landmark pattern for an
unfamiliar site's chrome) would silently reach 4 of 5 copies and miss
dom_scanner.py's hardcoded one. Centralizing here makes that class of
drift structurally impossible going forward.

Each scanner still dispatches its own scan as one standalone, isolated
script (there is no shared JS module system across separate
page.evaluate() calls) — so "sharing" means every consumer concatenates
these same Python string constants into its own payload before sending,
not a runtime import. JS function declarations are hoisted within their
enclosing scope, so where a consumer splices these relative to its own
logic is never behaviorally significant.

Deliberately NOT extracted here (out of scope for this change): the
KEYWORDS/nearbyHeadingText/keywordScore scoring block shared by
generic_variant_scanner.py/url_variant_scanner.py, and the clickable +
pointer-cursor-fallback clustering algorithm shared by
generic_variant_scanner.py/generic_feature_scanner.py/dom_scanner.py —
both carry deliberate, per-use-case tuning (e.g. generic_feature_scanner's
swatch/text-less handling, url_variant_scanner's broader keyword-context
selector) that a shared primitive would need to parametrize without
altering any consumer's current live behavior.
"""
from __future__ import annotations

from discovery.region_segmenter import CHROME_SELECTOR

VISIBLE_JS = r"""
function isVisible(el) {
    return !!(el.offsetParent !== null || el.getClientRects().length);
}
"""

NORM_TEXT_JS = r"""
function normText(el) {
    return (el.innerText || el.textContent || '').trim();
}
"""

_CHROME_JS_TEMPLATE = r"""
function isChrome(el) {
    // Site navigation/header/footer chrome — including anything
    // discovery/region_segmenter.py already tagged as a structurally
    // fixed/sticky nav bar with no semantic tag/role — is never a
    // vehicle-configurator component. Excluding it before scoring means
    // an unrelated nav-link/footer cluster can't win by default just
    // because it's the only repeated-element cluster found on the page.
    return !!el.closest("__CHROME_SELECTOR__");
}
"""

# Baked in once, here, from the single source of truth — every consumer
# gets the current selector automatically; none can silently drift.
CHROME_JS = _CHROME_JS_TEMPLATE.replace("__CHROME_SELECTOR__", CHROME_SELECTOR)
