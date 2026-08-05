"""
discovery/url_variant_scanner.py — cross-page (URL-based) variant/trim
picker detection.

Live validation against a real site (Tata Motors' configurator) exposed a
kind of variant relationship no existing tier can see: some configurators
put each model/trim on its OWN page — the only thing distinguishing them
is a query-parameter value in the URL — rather than switching state
within one loaded page via a click. Every existing tier
(pattern_library, generic_variant_scanner, api_variant_picker) assumes
variants live inside a single page load; none of them can discover a
picker whose "options" are really sibling pages.

This scanner looks for the structural signature of that pattern: a
cluster of same-tag+class `<a href>` elements sharing the same URL path
and the same set of query-parameter names, but differing in the VALUE of
exactly one of those parameters (the "variant axis"), each with distinct
visible text. Scored by the same generic vocabulary
generic_variant_scanner.py already uses (variant/trim/version/grade/
configuration/pack/model) — never a manufacturer-specific parameter name
like "modelId" — so a real picker outranks an unrelated same-shaped link
cluster (e.g. a "related articles" list) when several exist on the page.

Only ever tried as the LAST discovery tier (see discovery/
variant_discovery.py): every candidate this scanner finds still requires
full-page-navigation behavioral verification before being trusted
(discovery/url_variant_picker.py) — a structurally plausible cluster is
not enough on its own, exactly like every other heuristic tier.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from discovery import js_snippets

_SCAN_JS_BODY = r"""
/* __UCIP_URL_VARIANT_SCAN__ */
const KEYWORDS = ['variant', 'trim', 'version', 'grade', 'configuration', 'pack', 'model'];
const MIN_SCORE = 1;   // zero keyword/context signal is never trusted
const MAX_CLUSTER = 60;
const MIN_OPTIONS = 2; // a picker needs at least 2 real options

function parseHref(raw) {
    try {
        const u = new URL(raw, location.href);
        if (u.origin !== location.origin) return null;   // cross-site links are never a variant axis
        const params = {};
        for (const [k, v] of u.searchParams.entries()) params[k] = v;
        return { path: u.pathname, params: params, href: u.href };
    } catch (e) { return null; }
}

function nearbyHeadingText(el) {
    let cur = el, hay = '';
    for (let i = 0; i < 6 && cur; i++) {
        cur = cur.parentElement;
        if (!cur) break;
        const own = [...cur.childNodes]
            .filter(n => n.nodeType === Node.TEXT_NODE || /^(H[1-6]|B|STRONG|LABEL|LEGEND|SPAN|P)$/.test(n.tagName || ''))
            .map(n => (n.textContent || '').trim())
            .join(' ');
        if (own && own.length <= 80) hay += ' ' + own;
    }
    return hay.toLowerCase();
}

function keywordScore(el) {
    const ctx = el.closest(
        "[class*='variant'],[class*='trim'],[class*='model'],[id*='variant'],[id*='trim'],[id*='model']"
    ) ? 1 : 0;
    const hay = (
        (el.getAttribute('class') || '') + ' ' +
        (el.getAttribute('id') || '') + ' ' +
        (el.getAttribute('aria-label') || '') + ' ' +
        nearbyHeadingText(el)
    ).toLowerCase();
    let score = ctx;
    KEYWORDS.forEach(k => { if (hay.includes(k)) score += 1; });
    return score;
}

// Group same-tag+class links by (path, sorted query-key set) — candidates
// for "the same kind of link, differing only by value".
const groups = {};
document.querySelectorAll('a[href]').forEach(el => {
    if (!isVisible(el) || isChrome(el)) return;
    const text = normText(el);
    if (!text || text.length < 1 || text.length > 60) return;
    const parsed = parseHref(el.getAttribute('href'));
    if (!parsed || !Object.keys(parsed.params).length) return;   // no query params → no axis to vary
    const keySig = Object.keys(parsed.params).sort().join(',');
    const sig = el.tagName + '|' + (el.getAttribute('class') || '').trim() + '|' + parsed.path + '|' + keySig;
    (groups[sig] = groups[sig] || []).push({ el, text, parsed });
});

const candidates = [];
Object.keys(groups).forEach(sig => {
    const entries = groups[sig];
    if (entries.length < MIN_OPTIONS || entries.length > MAX_CLUSTER) return;

    // Find a query key whose VALUE differs across entries while every
    // other shared key stays constant OR also varies in lockstep (some
    // sites move two parameters together for a single logical axis).
    const keys = Object.keys(entries[0].parsed.params);
    let axisKeys = [];
    keys.forEach(k => {
        const values = new Set(entries.map(e => e.parsed.params[k]));
        if (values.size >= MIN_OPTIONS) axisKeys.push(k);
    });
    if (!axisKeys.length) return;   // every param is identical across the group — not a variant axis

    // Distinct hrefs AND distinct visible text both required — identical
    // text everywhere isn't a real picker (mirrors generic_variant_scanner).
    const texts = entries.map(e => e.text);
    if (new Set(texts).size < MIN_OPTIONS) return;
    const hrefs = entries.map(e => e.parsed.href);
    if (new Set(hrefs).size < MIN_OPTIONS) return;

    let score = 0;
    entries.forEach(e => { score += keywordScore(e.el); });
    // The axis parameter name itself is generic-vocabulary evidence too
    // (e.g. a key literally called "variant" or "trim") — never a
    // manufacturer-specific name check, just the same shared vocabulary.
    axisKeys.forEach(k => {
        KEYWORDS.forEach(kw => { if (k.toLowerCase().includes(kw)) score += 2; });
    });

    candidates.push({
        entries, score, axisKeys, count: entries.length,
    });
});

const scored = candidates.filter(c => c.score >= MIN_SCORE);
if (!scored.length) return null;

scored.sort((a, b) => b.score - a.score || Math.abs(a.count - 5) - Math.abs(b.count - 5));
const best = scored[0];

best.entries.forEach((e, i) => e.el.setAttribute('data-mcap-url-variant', String(i)));

return {
    texts: best.entries.map(e => e.text),
    hrefs: best.entries.map(e => e.parsed.href),
    axis_params: best.axisKeys,
    count: best.count,
    score: best.score,
};
"""

_SCAN_JS = js_snippets.NORM_TEXT_JS + js_snippets.VISIBLE_JS + js_snippets.CHROME_JS + _SCAN_JS_BODY


def scan(js_exec: Callable[[str], Any]) -> Optional[Dict[str, Any]]:
    """Run the cross-page variant-link scan. Never raises — returns None
    if nothing scores as a plausible candidate or the page can't be
    inspected."""
    try:
        result = js_exec(_SCAN_JS)
        return result if isinstance(result, dict) else None
    except Exception:
        return None
