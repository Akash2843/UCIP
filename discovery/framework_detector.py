"""
discovery/framework_detector.py — best-effort website architecture
fingerprinting: "Detect Website Architecture" in the Understand First flow.

Never required by anything downstream — capability discovery and
execution never branch on the result — this exists purely to be recorded
in the Website Blueprint and surfaced in reports, so a human (or a future
adapter) can see *what kind of thing* MCAP just analyzed. Detection is
read-only DOM/global inspection; nothing here clicks or waits.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List

_DETECT_JS = r"""
const out = {
    frameworks: [],
    shadow_dom_hosts: 0,
    lazy_loaded_images: 0,
    canvases: 0,
    webgl_canvases: 0,
    iframes: 0,
};

function has(sel) { try { return !!document.querySelector(sel); } catch (e) { return false; } }

// React
if (window.React || window.__REACT_DEVTOOLS_GLOBAL_HOOK__ ||
    has('[data-reactroot]') || has('#root') || has('#__next')) {
    out.frameworks.push('React');
}
// Vue
if (window.Vue || window.__VUE__ || window.__VUE_DEVTOOLS_GLOBAL_HOOK__ ||
    has('[data-v-app]') || has('#app')) {
    out.frameworks.push('Vue');
}
// Angular
if (window.ng || window.getAllAngularRootElements || has('[ng-version]')) {
    out.frameworks.push('Angular');
}
// Svelte
if (has('[class*="svelte-"]')) out.frameworks.push('Svelte');
// jQuery (legacy sites still commonly ship it alongside a configurator widget)
if (window.jQuery || window.$) out.frameworks.push('jQuery');

// Shadow DOM usage
try {
    out.shadow_dom_hosts = [...document.querySelectorAll('*')]
        .filter(el => !!el.shadowRoot).length;
} catch (e) {}

// Lazy-loaded images (native loading=lazy or a common data-src convention)
out.lazy_loaded_images = document.querySelectorAll(
    "img[loading='lazy'], img[data-src], img[data-lazy-src]"
).length;

out.canvases = document.querySelectorAll('canvas').length;
out.iframes = document.querySelectorAll('iframe').length;

// WebGL usage — guarded per-canvas; a canvas without a context yet simply
// reports false rather than forcing one into existence.
try {
    out.webgl_canvases = [...document.querySelectorAll('canvas')].filter(c => {
        try {
            return !!(c.getContext('webgl2') || c.getContext('webgl') || c.getContext('experimental-webgl'));
        } catch (e) { return false; }
    }).length;
} catch (e) {}

return out;
"""


@dataclass
class FrameworkInfo:
    frameworks: List[str] = field(default_factory=list)
    shadow_dom_hosts: int = 0
    lazy_loaded_images: int = 0
    canvases: int = 0
    webgl_canvases: int = 0
    iframes: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "frameworks": self.frameworks or ["unknown"],
            "shadow_dom_hosts": self.shadow_dom_hosts,
            "lazy_loaded_images": self.lazy_loaded_images,
            "canvases": self.canvases,
            "webgl_canvases": self.webgl_canvases,
            "iframes": self.iframes,
        }


def detect(js_exec: Callable[[str], Any]) -> FrameworkInfo:
    """Best-effort architecture fingerprint. Never raises — an empty/failed
    probe just means 'unknown', not an error."""
    try:
        raw = js_exec(_DETECT_JS)
    except Exception:
        raw = None
    if not isinstance(raw, dict):
        return FrameworkInfo()
    return FrameworkInfo(
        frameworks=list(raw.get("frameworks") or []),
        shadow_dom_hosts=int(raw.get("shadow_dom_hosts") or 0),
        lazy_loaded_images=int(raw.get("lazy_loaded_images") or 0),
        canvases=int(raw.get("canvases") or 0),
        webgl_canvases=int(raw.get("webgl_canvases") or 0),
        iframes=int(raw.get("iframes") or 0),
    )
