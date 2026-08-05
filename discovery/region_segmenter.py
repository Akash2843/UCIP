"""
discovery/region_segmenter.py — Phase 3 page segmentation: tag site chrome
(header/nav/footer and any structurally fixed/sticky nav-like bar) directly
in the live DOM so every downstream generic scan (dom_scanner.py,
generic_variant_scanner.py, generic_feature_scanner.py) can exclude it with
one shared selector, instead of scanning the whole document and picking up
navigation links, footer social icons, or cookie banners as if they were
vehicle-configurator components.

Two independent signals are combined, neither manufacturer-specific:
  1. Semantic landmarks — <header>/<nav>/<footer>/[role=banner|navigation|
     contentinfo] — the standards-based way any framework marks chrome.
  2. Structural fixed/sticky bars — a purely geometric fallback for sites
     that build their nav out of a plain <div> with no semantic tag/role:
     position:fixed/sticky, spanning most of the viewport width, anchored
     to the very top or bottom, with several clickable descendants.

Never assumes a specific configurator region exists, and never depends on
any manufacturer/site-specific selector to work.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

# Any generic scanner can exclude chrome with exactly this one selector —
# the single source of truth for "what counts as chrome" across the
# discovery engine.
CHROME_SELECTOR = (
    "[data-mcap-chrome], header, nav, footer, "
    "[role='banner'], [role='navigation'], [role='contentinfo']"
)

_SEGMENT_JS = r"""
function tagChrome(el, reason) {
    if (!el.hasAttribute('data-mcap-chrome')) el.setAttribute('data-mcap-chrome', reason);
}

let landmarkCount = 0;
document.querySelectorAll(
    "header, nav, footer, [role='banner'], [role='navigation'], [role='contentinfo']"
).forEach(el => { tagChrome(el, 'landmark'); landmarkCount += 1; });

let structuralCount = 0;
document.querySelectorAll('div, section, aside, header, nav, footer').forEach(el => {
    if (el.hasAttribute('data-mcap-chrome')) return;
    let style;
    try { style = getComputedStyle(el); } catch (e) { return; }
    if (style.position !== 'fixed' && style.position !== 'sticky') return;
    const rect = el.getBoundingClientRect();
    if (rect.width < window.innerWidth * 0.5) return;
    if (rect.height <= 0 || rect.height > 140) return;
    const nearTop = rect.top <= 20;
    const nearBottom = (window.innerHeight - rect.bottom) <= 20;
    if (!nearTop && !nearBottom) return;
    if (el.querySelectorAll("a, button, [role='button']").length < 3) return;
    tagChrome(el, 'structural');
    structuralCount += 1;
});

let configuratorRegion = 'body';
const canvases = [...document.querySelectorAll('canvas')];
if (canvases.length) {
    let common = canvases[0].parentElement;
    for (const c of canvases.slice(1)) {
        while (common && !common.contains(c)) common = common.parentElement;
    }
    if (common) {
        configuratorRegion = common.tagName.toLowerCase() +
            (common.id ? '#' + common.id : '') +
            (common.className ? '.' + String(common.className).trim().split(/\s+/).join('.') : '');
    }
}

return {
    landmark_count: landmarkCount,
    structural_chrome_count: structuralCount,
    configurator_region: configuratorRegion,
};
"""


@dataclass
class RegionMap:
    landmark_count: int = 0
    structural_chrome_count: int = 0
    configurator_region: str = "body"

    def to_dict(self) -> Any:
        return {
            "landmark_count": self.landmark_count,
            "structural_chrome_count": self.structural_chrome_count,
            "total_chrome_elements": self.landmark_count + self.structural_chrome_count,
            "configurator_region": self.configurator_region,
        }


def segment(js_exec: Callable[[str], object]) -> RegionMap:
    """Tag chrome elements live in the DOM and return a summary. Never
    raises — a probe that can't run just means nothing gets tagged, so
    downstream scans fall back to their existing (untagged) behavior."""
    try:
        raw = js_exec(_SEGMENT_JS)
    except Exception:
        raw = None
    if not isinstance(raw, dict):
        return RegionMap()
    return RegionMap(
        landmark_count=int(raw.get("landmark_count") or 0),
        structural_chrome_count=int(raw.get("structural_chrome_count") or 0),
        configurator_region=str(raw.get("configurator_region") or "body"),
    )
