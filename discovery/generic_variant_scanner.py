"""
discovery/generic_variant_scanner.py — configurator-agnostic variant/trim
picker detection.

Runs only when the known Nexa/Arena pattern (pages/variant_page.py) finds
no ".variant" cards — never assumes a different site uses the same DOM
convention. Looks for four generic shapes a variant/trim picker commonly
takes on any React, Angular, Vue, or plain-HTML configurator — cards,
chips, tiles, thumbnails and plain buttons all collapse into shape (1):

  1. A cluster of repeated clickable-looking elements (button/a/li/
     role=button/card-ish class, OR any plain element whose *computed*
     cursor is 'pointer' — a framework-agnostic clickability signal that
     survives sites that build rows out of unlabeled <div>s, e.g. Bootstrap/
     Angular "trans-box" trim rows) that share a tag+class signature, each
     with distinct short text — a card, chip, tile, or thumbnail grid.
  2. A native <select> whose options are few and whose name/id/aria-label
     hints at "variant"/"trim"/"grade"/"model"/"version".
  3. A radio-input group (grouped by shared `name`) whose associated
     <label> texts differ — the classic "radio group" trim/variant picker.
  4. A tab strip ([role='tab'] or class*='tab') with a plausible variant
     count whose labels differ.

Candidates are scored by keyword proximity — checked against the element's
own class/id/aria-label AND a short heading/label/strong text sitting a few
ancestors above it (e.g. "Select Creta Variant" above a row of trim cards) —
so a genuine variant/trim picker outranks an unrelated repeated-element
cluster (e.g. a colour swatch list) when several exist on the page. Cluster
size is capped at MAX_CLUSTER (60), not the old fixed 20 — a real
dealership-style trim x fuel x transmission matrix routinely exceeds 20
rows. The winning elements are tagged with a `data-mcap-variant-*` marker
attribute directly in the live DOM so discovery and later selection agree
on exactly the same elements without having to reverse-engineer a CSS
selector from an arbitrary class name.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from discovery import js_snippets

_SCAN_JS_BODY = r"""
const KEYWORDS = ['variant', 'trim', 'version', 'grade', 'configuration', 'pack', 'model'];
const MIN_SCORE = 1;  // a candidate with zero keyword/context signal is never trusted
// Real-world dealership-style configurators routinely cross the old 20-item
// cap (e.g. a trim x fuel x transmission matrix) — 20 was an arbitrary guess,
// not a structural limit of what a variant/trim picker can look like.
const MAX_CLUSTER = 60;

// A short, non-clickable text node (heading/label/legend/strong) sitting a
// few ancestors above a repeated cluster ("Select Creta Variant" above a row
// of trim cards) is a very common real-world convention for naming what a
// list below it is — independent of any class/id naming scheme. Checked in
// addition to (never instead of) the element's own class/id/aria-label.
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
        "[class*='variant'],[class*='trim'],[id*='variant'],[id*='trim']"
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

const candidates = [];

// 1. Repeated clickable-looking clusters, grouped by tag+class signature.
// Two tiers merged into one candidate pool: (a) conventional
// button/link/list-item/onclick/card-ish-class markup, and (b) ANY element
// whose *computed* cursor is 'pointer' — the one framework-agnostic signal
// that survives regardless of whether a site names its rows "card", "item",
// "trans-box", or nothing at all. Tier (b) is checked once per tag+class
// group (not per element) to stay cheap on a large page.
const clickableSel = "button, a, li, [role='button'], [role='listitem'], " +
    "[onclick], [class*='card'], [class*='item'], [class*='option']";
const groups = {};
document.querySelectorAll(clickableSel).forEach(el => {
    if (!isVisible(el) || isChrome(el)) return;
    const text = normText(el);
    if (!text || text.length < 1 || text.length > 60) return;
    const sig = el.tagName + '|' + (el.getAttribute('class') || '').trim();
    (groups[sig] = groups[sig] || []).push(el);
});

const pointerGroups = {};
document.querySelectorAll('div, span, p').forEach(el => {
    if (!isVisible(el) || isChrome(el)) return;
    const cls = (el.getAttribute('class') || '').trim();
    const sig = el.tagName + '|' + cls;
    if (groups[sig]) return;  // already a tier-(a) candidate group
    // Cheap pre-filter before any getComputedStyle call: skip elements
    // whose own text is empty/too long, or that wrap further clickable
    // controls themselves (that's a section wrapper, not a single option).
    const text = normText(el);
    if (!text || text.length < 1 || text.length > 80) return;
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

Object.keys(groups).forEach(sig => {
    const els = groups[sig];
    if (els.length < 2 || els.length > MAX_CLUSTER) return;
    const texts = els.map(normText);
    if (new Set(texts).size < 2) return;  // identical text everywhere isn't a picker
    let score = 0;
    els.forEach(el => { score += keywordScore(el); });
    candidates.push({ kind: 'cards', els, texts, score, count: els.length });
});

// 2. <select> dropdowns.
document.querySelectorAll('select').forEach(sel => {
    if (!isVisible(sel)) return;
    // Skip the conventional empty-value placeholder ("Choose...", "Select
    // a trim") — it's never a real option, just a prompt.
    const opts = [...sel.options]
        .filter(o => o.value !== '')
        .map(o => (o.textContent || '').trim())
        .filter(Boolean);
    if (opts.length < 2 || opts.length > MAX_CLUSTER) return;
    const hay = (
        (sel.getAttribute('name') || '') + ' ' +
        (sel.getAttribute('id') || '') + ' ' +
        (sel.getAttribute('aria-label') || '')
    ).toLowerCase();
    let score = 0;
    KEYWORDS.forEach(k => { if (hay.includes(k)) score += 2; });  // name match is a stronger signal
    candidates.push({ kind: 'select', el: sel, texts: opts, score, count: opts.length });
});

// 3. Radio-input groups (name-grouped), keyed off associated <label> text.
function labelFor(input) {
    if (input.id) {
        const byFor = document.querySelector(`label[for="${CSS.escape(input.id)}"]`);
        if (byFor) return normText(byFor);
    }
    const parentLabel = input.closest('label');
    if (parentLabel) return normText(parentLabel);
    return (input.value || '').trim();
}
const radioGroups = {};
document.querySelectorAll("input[type='radio'][name]").forEach(el => {
    if (!isVisible(el)) return;
    (radioGroups[el.getAttribute('name')] = radioGroups[el.getAttribute('name')] || []).push(el);
});
Object.keys(radioGroups).forEach(name => {
    const els = radioGroups[name];
    if (els.length < 2 || els.length > MAX_CLUSTER) return;
    const texts = els.map(labelFor);
    if (new Set(texts).size < 2) return;
    let score = 0;
    KEYWORDS.forEach(k => { if (name.toLowerCase().includes(k)) score += 2; });
    candidates.push({ kind: 'radio', els, texts, score, count: els.length });
});

// 4. Tab strips.
const tabEls = [...document.querySelectorAll("[role='tab'], [class*='tab-'], [class*='-tab']")]
    .filter(el => isVisible(el) && !isChrome(el));
if (tabEls.length >= 2 && tabEls.length <= MAX_CLUSTER) {
    const texts = tabEls.map(normText);
    if (new Set(texts.filter(Boolean)).size >= 2) {
        let score = 0;
        tabEls.forEach(el => { score += keywordScore(el); });
        candidates.push({ kind: 'tabs', els: tabEls, texts, score, count: tabEls.length });
    }
}

// A candidate with no keyword/context signal at all (score 0) is
// indistinguishable from an arbitrary repeated-element cluster (e.g. a
// site's top-nav links) — never trust it just because it's the only
// cluster found on the page.
const scored = candidates.filter(c => c.score >= MIN_SCORE);
if (!scored.length) return null;

// Highest keyword score wins; ties broken by proximity to a typical trim-count (~5).
scored.sort((a, b) => b.score - a.score || Math.abs(a.count - 5) - Math.abs(b.count - 5));
const best = scored[0];

// Alongside the ephemeral tag, record a re-derivable RECIPE (tag name +
// exact class signature + option texts / radio-group name) so the same
// elements can be re-found and re-tagged after a framework re-render or
// a Learning Mode cache restore (discovery/selector_recipe.py).
let recipe = null;
if (best.kind === 'cards' || best.kind === 'tabs') {
    const attr = best.kind === 'cards' ? 'data-mcap-variant-card' : 'data-mcap-variant-tab';
    best.els.forEach((el, i) => el.setAttribute(attr, String(i)));
    recipe = {
        attr: attr,
        tag: best.els[0].tagName,
        class: (best.els[0].getAttribute('class') || '').trim(),
        texts: best.texts,
    };
} else if (best.kind === 'radio') {
    best.els.forEach((el, i) => el.setAttribute('data-mcap-variant-radio', String(i)));
    recipe = {
        attr: 'data-mcap-variant-radio',
        radio_name: best.els[0].getAttribute('name') || '',
    };
} else {
    best.el.setAttribute('data-mcap-variant-select', '1');
    recipe = {
        attr: 'data-mcap-variant-select',
        tag: 'SELECT',
        class: (best.el.getAttribute('class') || '').trim(),
    };
}
return { kind: best.kind, texts: best.texts, count: best.count,
         score: best.score, recipe: recipe };
"""

_SCAN_JS = js_snippets.NORM_TEXT_JS + js_snippets.VISIBLE_JS + js_snippets.CHROME_JS + _SCAN_JS_BODY


def scan(js_exec: Callable[[str], Any]) -> Optional[Dict[str, Any]]:
    """Run the generic variant-picker scan. Never raises — returns None
    if nothing scores as a plausible candidate or the page can't be
    inspected (e.g. mid-navigation)."""
    try:
        result = js_exec(_SCAN_JS)
        return result if isinstance(result, dict) else None
    except Exception:
        return None
