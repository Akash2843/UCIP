"""
discovery/generic_feature_scanner.py — Phase 6 "Universal Feature
Discovery": finds repeated clickable-element clusters that look like a
named vehicle-configurator feature picker (colors, environment, interior,
views, accessories, gallery, ...) purely from generic English vocabulary
(discovery.feature_vocabulary) matched against class/id/aria-label/text —
never a predefined manufacturer selector. Reuses the same clustering/
scoring/chrome-exclusion approach already proven by
discovery.generic_variant_scanner, generalized across every vocabulary
entry at once instead of a single "variant" one.

Only used for vocabulary entries not already confirmed by a
pattern_library match (component_classifier.py passes the already-claimed
kinds in) — this is discovery for a *differently-built* configurator, not
a replacement for the trusted Nexa pattern path.

Deliberately does NOT try to reuse the specific colors/environment/interior
plugins for what it finds here — those plugins (ColorPage/EnvironmentPage/
...) assume a specific internal DOM convention (e.g. a radio input nested
inside each color label) that a generically-discovered cluster has no
guarantee of matching, and forcing the match would risk a false FAIL
rather than a clean result. Winning clusters are instead tagged and
reported under the safe, structure-agnostic "feature_cluster" kind
(validated by plugins.validators.generic_component's existing
presence-count check) — existence is confirmed universally; deep
per-color/per-environment validation still requires either a pattern
match or a dedicated plugin.
"""
from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional, Set

from discovery import js_snippets
from discovery.feature_vocabulary import FEATURE_VOCABULARY

_SCAN_JS_TEMPLATE = r"""
const VOCAB = __VOCAB_JSON__;

function hay(el) {
    return (
        (el.getAttribute('class') || '') + ' ' +
        (el.getAttribute('id') || '') + ' ' +
        (el.getAttribute('aria-label') || '')
    ).toLowerCase();
}
function scoreFor(text, synonyms) {
    let score = 0;
    synonyms.forEach(w => { if (text.includes(w)) score += 1; });
    return score;
}

// Real-world feature clusters (a trim/accessory row list, say) can exceed
// the old fixed cap — not a structural limit, just an arbitrary guess.
const MAX_CLUSTER = 60;

const clickableSel = "button, a, li, [role='button'], [role='listitem'], " +
    "[onclick], [class*='card'], [class*='item'], [class*='option'], [class*='swatch']";
const groups = {};
document.querySelectorAll(clickableSel).forEach(el => {
    if (!isVisible(el) || isChrome(el)) return;
    const text = normText(el);
    if (text.length > 60) return;
    const sig = el.tagName + '|' + (el.getAttribute('class') || '').trim();
    (groups[sig] = groups[sig] || []).push(el);
});

// Same framework-agnostic fallback generic_variant_scanner.py uses: any
// plain element whose *computed* cursor is 'pointer' is a candidate too,
// checked once per tag+class group to stay cheap.
const pointerGroups = {};
document.querySelectorAll('div, span, p').forEach(el => {
    if (!isVisible(el) || isChrome(el)) return;
    const cls = (el.getAttribute('class') || '').trim();
    const sig = el.tagName + '|' + cls;
    if (groups[sig]) return;
    const text = normText(el);
    if (text.length > 60) return;
    if (el.querySelector("button, a, input, select, textarea")) return;
    (pointerGroups[sig] = pointerGroups[sig] || []).push(el);
});
Object.keys(pointerGroups).forEach(sig => {
    const els = pointerGroups[sig];
    if (els.length < 2 || els.length > MAX_CLUSTER) return;
    let style;
    try { style = getComputedStyle(els[0]); } catch (e) { return; }
    if (style.cursor !== 'pointer') return;
    groups[sig] = els;
});

const results = [];
Object.keys(VOCAB).forEach(kind => {
    const synonyms = VOCAB[kind];
    let best = null;
    Object.keys(groups).forEach(sig => {
        const els = groups[sig];
        if (els.length < 2 || els.length > MAX_CLUSTER) return;
        const texts = els.map(normText);
        const distinctTexts = new Set(texts.filter(Boolean));
        let score = 0;
        els.forEach(el => { score += scoreFor(hay(el), synonyms); });
        const container = els[0].parentElement;
        if (container) score += scoreFor(hay(container), synonyms);
        // Swatches (colors) commonly carry no distinguishing text at all —
        // only accept a text-less cluster when the vocabulary word came
        // from the class/id/aria-label itself (score > 0), never from
        // bare repetition alone.
        if (distinctTexts.size < 2 && score === 0) return;
        if (score < 1) return;
        if (!best || score > best.score) best = { els, score, count: els.length };
    });
    if (best) results.push({ kind, score: best.score, count: best.count, els: best.els });
});

results.forEach(r => {
    r.els.forEach((el, j) => el.setAttribute('data-mcap-feature-' + r.kind, String(j)));
});

// Recipes (Phase 5): the re-derivable description of each tagged cluster
// so the tag can be re-applied after a re-render or cache restore.
return results.map(r => ({
    kind: r.kind, score: r.score, count: r.count,
    recipe: {
        attr: 'data-mcap-feature-' + r.kind,
        tag: r.els[0].tagName,
        class: (r.els[0].getAttribute('class') || '').trim(),
    },
}));
"""


def scan(js_exec: Callable[[str], Any], exclude_kinds: Optional[Set[str]] = None) -> List[Dict[str, Any]]:
    """Cluster-scan for any FEATURE_VOCABULARY kind not already confirmed
    by a pattern_library match. Never raises — returns [] on any failure
    or if every vocabulary kind is already claimed."""
    exclude_kinds = exclude_kinds or set()
    vocab = {k: v for k, v in FEATURE_VOCABULARY.items() if k not in exclude_kinds}
    if not vocab:
        return []

    script = (
        js_snippets.NORM_TEXT_JS + js_snippets.VISIBLE_JS + js_snippets.CHROME_JS +
        _SCAN_JS_TEMPLATE.replace("__VOCAB_JSON__", json.dumps(vocab))
    )
    try:
        result = js_exec(script)
    except Exception:
        return []
    return result if isinstance(result, list) else []
