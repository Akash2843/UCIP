"""
diagnostics/capture/mutation_capture.py — a generic, page-wide mutation
summary. Lazily installs one MutationObserver on <body> (subtree, class/
style/attribute changes only, capped ring buffer) the first time it's
needed on a given page, then drains it on every capture. No selector or
component knowledge required — this is why it's "generic": it watches
whatever changed, rather than a specific element the caller must name.

Idempotent: safe to call install repeatedly (checks a window flag first).
"""
from __future__ import annotations

from typing import Any, Dict
from pathlib import Path

_RING_SIZE = 300

_INSTALL_SCRIPT = f"""
() => {{
if (!window.__ucip_fr_mutation_installed) {{
    window.__ucip_fr_mutation_installed = true;
    window.__ucip_fr_mutation_log = [];
    const ring = window.__ucip_fr_mutation_log;
    const cap = {_RING_SIZE};
    const obs = new MutationObserver((mutations) => {{
        for (const m of mutations) {{
            let path = '';
            try {{
                const t = m.target;
                path = (t.tagName || '') + (t.id ? '#' + t.id : '') +
                       (t.className && typeof t.className === 'string' ? '.' + t.className.trim().split(/\\s+/).join('.') : '');
            }} catch (e) {{}}
            ring.push({{
                t: performance.now(),
                type: m.type,
                attr: m.attributeName || null,
                target: path.slice(0, 200)
            }});
            if (ring.length > cap) ring.shift();
        }}
    }});
    obs.observe(document.body, {{
        attributes: true, attributeFilter: ['class', 'style'],
        subtree: true
    }});
    window.__ucip_fr_mutation_obs = obs;
}}
return true;
}}
"""

_DRAIN_SCRIPT = """
() => {
// Truncate the SAME array in place (log.length = 0), never reassign
// window.__ucip_fr_mutation_log to a new array -- the observer's closure
// captured `ring` as a reference to this exact array object at install
// time, so a reassignment here would silently orphan it, and every
// mutation after the first drain would vanish into an array nothing
// reads again.
const log = window.__ucip_fr_mutation_log || [];
const copy = log.slice();
log.length = 0;
return copy;
}
"""


def capture(driver: Any, out_dir: Path, event: Any) -> Dict[str, Any]:
    driver.evaluate(_INSTALL_SCRIPT)
    entries = driver.evaluate(_DRAIN_SCRIPT) or []
    return {
        "note": "installed lazily on first use; entries are since the previous drain, "
                "not the whole page lifetime",
        "count": len(entries),
        "entries": entries,
    }
