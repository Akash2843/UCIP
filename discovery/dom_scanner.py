"""
discovery/dom_scanner.py — generic, configurator-agnostic DOM crawl.

Runs when (or wherever) pattern_library candidates don't confirm a
component, so a configurator built on a different component library can
still be discovered. Never assumes vehicle/manufacturer conventions — only
generic structural signals: ARIA roles, common class-name keywords, native
input types, and grouping by shared `name`/parent.

Returns raw clusters; discovery/component_classifier.py turns these into
Component records and discards anything that overlaps elements a
pattern_library match already claimed.
"""
from __future__ import annotations

from typing import Any, Callable, Dict

from discovery import js_snippets

# Single JS payload — far cheaper than looping individual find_element calls
# over a WebGL-heavy page.
_SCAN_JS_BODY = r"""
function classesOf(el) {
    return (el.getAttribute('class') || '').toLowerCase();
}

const out = {
    radio_groups: {},   // name -> count
    toggle_buttons: [], // [{selector, tooltip, source}]
    tabs: 0,
    carousels: 0,
    sliders: 0,
    dropdowns: 0,
    galleries: 0,
    videos: 0,
    modals: 0,
    buttons_total: 0,
};

// Radio groups (colors, filters, etc.) grouped by shared `name`.
document.querySelectorAll("input[type='radio'][name]").forEach(el => {
    if (!isVisible(el) || isChrome(el)) return;
    const name = el.getAttribute('name');
    out.radio_groups[name] = (out.radio_groups[name] || 0) + 1;
});

// Buttons carrying a tooltip-target attribute look like toggle controls
// (the same convention DoorsPage/LightsPage/etc. rely on) even when the
// class name itself doesn't match a known pattern.
document.querySelectorAll('button[tooltip-target]').forEach(el => {
    if (!isVisible(el) || isChrome(el)) return;
    out.toggle_buttons.push({
        tooltip: el.getAttribute('tooltip-target') || '',
        classes: classesOf(el),
        source: 'tooltip-target',
    });
});

// Standards-based toggle signal: aria-pressed / role="switch" is the
// generic (non-manufacturer-specific) way any framework marks a two-state
// control, independent of whatever proprietary attribute/class it also uses.
// Only usable if it carries a real label — a placeholder can't be turned
// back into a CSS selector for the plugin that verifies it later.
document.querySelectorAll("[aria-pressed], [role='switch']").forEach(el => {
    if (!isVisible(el) || isChrome(el)) return;
    const label = (el.getAttribute('aria-label') || el.getAttribute('title') || '').trim();
    if (!label) return;
    out.toggle_buttons.push({
        tooltip: label,
        classes: classesOf(el),
        source: 'aria',
    });
});

// Universal Discovery Increment 3: a third, broader signal for sites
// that adopted neither the tooltip-target convention above nor ARIA
// state attributes — a plain <button title="Open Door"> is arguably the
// single most common way the web has labeled an icon-only control.
// Deliberately vocabulary-blind here (returns every candidate; whether
// its title/aria-label text actually names a toggle-flavored capability
// is a semantic decision made once, in Python, by component_classifier.
// py via discovery.feature_vocabulary.infer_semantic_kind() — this scan
// never embeds vocabulary knowledge, matching every other structural
// signal above). Excludes anything already caught by the two tiers
// above so the same element is never reported three times.
document.querySelectorAll(
    "button, [role='button'], [onclick], input[type='button']"
).forEach(el => {
    if (!isVisible(el) || isChrome(el)) return;
    if (el.hasAttribute('tooltip-target')) return;
    if (el.hasAttribute('aria-pressed') || el.getAttribute('role') === 'switch') return;
    const label = (el.getAttribute('title') || el.getAttribute('aria-label') || '').trim();
    if (!label) return;
    out.toggle_buttons.push({
        tooltip: label,
        classes: classesOf(el),
        source: 'title',
    });
});

// Tabs
out.tabs = [...document.querySelectorAll(
    "[role='tab'], [class*='tab-'], [class*='-tab']"
)].filter(el => !isChrome(el)).length;

// Carousels / galleries (distinct: a "gallery" groups images/thumbnails,
// a "carousel" is a generic sliding-panel widget — both common on
// configurator media sections, kept separate so reports aren't ambiguous).
out.carousels = [...document.querySelectorAll(
    "[class*='carousel'], [class*='swiper'], [class*='slick']"
)].filter(el => !isChrome(el)).length;
out.galleries = [...document.querySelectorAll(
    "[class*='gallery'], [class*='thumbnail-list'], [class*='thumb-list']"
)].filter(el => !isChrome(el)).length;

// Range sliders
out.sliders = [...document.querySelectorAll(
    "input[type='range'], [role='slider']"
)].filter(el => !isChrome(el)).length;

// Dropdowns
out.dropdowns = [...document.querySelectorAll(
    "select, [role='listbox'], [role='combobox']"
)].filter(el => !isChrome(el)).length;

// Video players (native <video> or a common embedded-player convention)
out.videos = [...document.querySelectorAll(
    "video, iframe[src*='youtube'], iframe[src*='vimeo'], [class*='video-player']"
)].filter(el => !isChrome(el)).length;

// Popups / modals / dialogs — visible ones only (isVisible already filters
// out the countless display:none modal containers every SPA ships).
document.querySelectorAll(
    "[role='dialog'], [class*='modal'], [class*='popup']"
).forEach(el => { if (isVisible(el) && !isChrome(el)) out.modals += 1; });

out.buttons_total = document.querySelectorAll('button').length;

// Interactive-control census — the discovery-completeness net. Every
// clickable control outside the chrome gets counted, clustered by
// tag+class structure, and labeled from aria/title/text — so a
// configurator built from bare icon buttons with no recognizable class
// vocabulary still has ALL of its controls discovered and reported,
// instead of being invisible to the structural pattern checks above.
out.interactive_clusters = [];
(function () {
    const seen = new Set();
    const groups = {};

    function labelOf(el) {
        return (el.getAttribute('aria-label') || el.getAttribute('title') ||
                (el.innerText || '').trim()).slice(0, 40);
    }
    function record(el) {
        if (!isVisible(el) || isChrome(el)) return;
        if (el.hasAttribute('tooltip-target')) return;         // toggle census owns these
        if (el.hasAttribute('aria-pressed') || el.getAttribute('role') === 'switch') return;
        if (seen.has(el)) return;
        seen.add(el);
        const cls = (el.getAttribute('class') || '').trim();
        const sig = el.tagName + '|' + cls;
        (groups[sig] = groups[sig] || {tag: el.tagName, class: cls,
                                       count: 0, labels: []}).count += 1;
        const label = labelOf(el);
        if (label && groups[sig].labels.length < 5 &&
            !groups[sig].labels.includes(label)) {
            groups[sig].labels.push(label);
        }
    }

    document.querySelectorAll(
        "button, [role='button'], [onclick], input[type='button'], " +
        "input[type='submit'], a[href='#'], a[href='javascript:void(0)']"
    ).forEach(record);

    // Pointer-cursor fallback (checked once per tag+class group, cheap):
    // bare <div>/<span> controls with no button semantics at all.
    const pointerGroups = {};
    document.querySelectorAll('div, span').forEach(el => {
        if (!isVisible(el) || isChrome(el) || seen.has(el)) return;
        if (el.querySelector("button, a, input, select")) return;
        const cls = (el.getAttribute('class') || '').trim();
        if (!cls) return;
        const sig = el.tagName + '|' + cls;
        (pointerGroups[sig] = pointerGroups[sig] || []).push(el);
    });
    Object.keys(pointerGroups).forEach(sig => {
        const els = pointerGroups[sig];
        if (els.length > 60) return;
        let style;
        try { style = getComputedStyle(els[0]); } catch (e) { return; }
        if (style.cursor !== 'pointer') return;
        els.forEach(record);
    });

    out.interactive_clusters = Object.values(groups)
        .filter(g => g.count >= 1 && (g.labels.length || g.count >= 2))
        .sort((a, b) => b.count - a.count)
        .slice(0, 15);
})();

return out;
"""

_SCAN_JS = js_snippets.VISIBLE_JS + js_snippets.CHROME_JS + _SCAN_JS_BODY


def scan(js_exec: Callable[[str], Any]) -> Dict[str, Any]:
    """Run the generic structural scan. Never raises — returns {} on error."""
    try:
        result = js_exec(_SCAN_JS)
        return result if isinstance(result, dict) else {}
    except Exception:
        return {}
