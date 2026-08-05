"""
discovery/runtime_api/detector.py — universal runtime-API detection.

Replaces the legacy alias-list detection (a hardcoded ["t","one3d","One3D"]
list that additionally required a `.toggleDoors` function to exist — audit
L4: an API without doors was invisible, and only one vendor's globals were
ever considered).

Detection here is a pure heuristic over the live page: every own property
of `window` whose value is an object/function gets its method surface
enumerated (own + prototype chain, capped) and scored against a generic
vehicle-configurator verb–noun vocabulary. An object whose methods include
things like changeVariant / toggleLights / getColorList — whatever it is
called and whoever built it — scores high; standard browser globals score
~0 because verb+noun pairing is required, not bare verbs. Candidates at or
above the threshold are returned ranked, best first.

The winner is additionally mirrored onto window.ONE3D when found under a
different name — a transitional shim for the legacy One3DAPIValidator and
any pre-Phase-3 consumer that still addresses that literal; new code uses
RuntimeApiInfo.global_name instead.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, List

# Minimum verb+noun method matches for a global to count as a
# configurator API — one accidental match never qualifies a random SDK.
MIN_SCORE = 3

_DETECT_JS = r"""
/* __UCIP_API_DETECT__ */
const VERB = '(toggle|change|set|select|load|switch|show|hide|rotate|zoom|get|apply|update|play)';
const NOUN = '(door|light|sunroof|roof|mirror|orvm|wheel|rim|colou?r|variant|trim|grade|camera|view|env|scene|background|interior|exterior|vehicle|car|model|hotspot|accessor|animation|paint)';
const PAIR = new RegExp(VERB + '.*' + NOUN + '|' + NOUN + '.*' + VERB, 'i');

const SKIP_NAME = new RegExp(
    '^(window|self|globalThis|document|navigator|location|history|screen|frames|' +
    'top|parent|opener|console|performance|crypto|caches|indexedDB|' +
    'localStorage|sessionStorage|speechSynthesis|styleMedia|visualViewport|' +
    'customElements|clientInformation|external|origin|event|chrome|' +
    'on[a-z]+|webkit.*|moz.*|ms[A-Z].*)$'
);

// Wall-clock budget for the whole scan, not a fixed object count. Confirmed
// live: a real runtime API can sit past object #1256 of 1303 total window
// globals on a heavily-instrumented commercial page (dozens of ad/analytics/
// CDN vendors) -- a fixed count cap (formerly 800) made the scan structurally
// blind to it regardless of how long the caller was willing to wait, since
// the object was never even reached, let alone scored. A time budget adapts
// to however many globals a given page/session actually has instead of
// guessing a count that a future page can just as easily exceed again.
const SCAN_BUDGET_MS = 400;
const MAX_NAMES_PER_OBJ = 400;
const MAX_PROTO_DEPTH = 3;

function methodScore(obj) {
    const seen = new Set();
    let score = 0, methods = 0;
    let cur = obj;
    for (let depth = 0; depth < MAX_PROTO_DEPTH && cur && cur !== Object.prototype
             && cur !== Function.prototype; depth++) {
        let names;
        try { names = Object.getOwnPropertyNames(cur); } catch (e) { break; }
        for (const n of names) {
            if (seen.size >= MAX_NAMES_PER_OBJ) break;
            if (seen.has(n) || n === 'constructor') continue;
            seen.add(n);
            let isFn = false;
            try { isFn = typeof obj[n] === 'function'; } catch (e) { continue; }
            if (!isFn) continue;
            methods += 1;
            if (PAIR.test(n)) score += 1;
        }
        try { cur = Object.getPrototypeOf(cur); } catch (e) { break; }
    }
    return { score, methods };
}

const results = [];
let names;
try { names = Object.getOwnPropertyNames(window); } catch (e) { names = []; }
let inspected = 0;
const scanStart = performance.now();
for (const name of names) {
    if (performance.now() - scanStart >= SCAN_BUDGET_MS) break;
    if (SKIP_NAME.test(name)) continue;
    let value;
    try { value = window[name]; } catch (e) { continue; }
    if (value === null || value === undefined) continue;
    const t = typeof value;
    if (t !== 'object' && t !== 'function') continue;
    if (value === window || value === document) continue;
    inspected += 1;
    const { score, methods } = methodScore(value);
    if (score >= __MIN_SCORE__) {
        results.push({ name: name, score: score, method_count: methods });
    }
}
results.sort((a, b) => b.score - a.score);
return results.slice(0, 3);
"""

_ALIAS_JS = (
    "/* __UCIP_API_ALIAS__ */ "
    "try { if (typeof window.ONE3D === 'undefined') "
    "window.ONE3D = window[__GLOBAL_NAME__]; return true; } "
    "catch (e) { return false; }"
)


@dataclass
class ApiCandidate:
    name: str
    score: int
    method_count: int


def detect(js_exec: Callable[[str], Any], min_score: int = MIN_SCORE) -> List[ApiCandidate]:
    """Scan the page's globals for configurator-API-shaped objects.
    Returns candidates ranked best-first; empty list when nothing scores.
    Never raises."""
    script = _DETECT_JS.replace("__MIN_SCORE__", json.dumps(int(min_score)))
    try:
        raw = js_exec(script)
    except Exception:
        return []
    if not isinstance(raw, list):
        return []
    out: List[ApiCandidate] = []
    for item in raw:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        out.append(ApiCandidate(
            name=str(item["name"]),
            score=int(item.get("score") or 0),
            method_count=int(item.get("method_count") or 0),
        ))
    return out


def ensure_legacy_alias(js_exec: Callable[[str], Any], global_name: str) -> None:
    """Transitional: mirror the discovered global onto window.ONE3D so
    pre-Phase-3 consumers that address the literal keep working. Never
    overwrites an existing window.ONE3D and never raises."""
    if not global_name or global_name == "ONE3D":
        return
    script = _ALIAS_JS.replace("__GLOBAL_NAME__", json.dumps(global_name))
    try:
        js_exec(script)
    except Exception:
        pass
