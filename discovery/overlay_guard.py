"""
discovery/overlay_guard.py — universal blocking-overlay detection and
dismissal.

Live validation showed a whole failure class with one shape: something
opens a full-viewport layer (a help/guide overlay, an environment panel, a
cookie banner, a model-picker interstitial) and never closes it — every
subsequent interaction then "runs behind" it: clicks intercepted, elements
reported hidden, components skipped as not interactive.

This guard is purely structural — no site, vendor, or text vocabulary
beyond universal close-control conventions:

  * A BLOCKER is a visible fixed/absolute element covering most of the
    viewport that does NOT contain the 3D canvas (the configurator's own
    full-screen viewport must never be "dismissed") and is not a
    muted+looping preloader video (see below).
  * Dismissal tries, in order: a close-ish control near the blocker
    (aria-label/class contains close/dismiss, or a tiny ×/✕ button,
    searched in the blocker AND its parent — a bare media element can't
    contain a sibling close button as a descendant), a standard
    HTMLMediaElement 'ended' dispatch for a one-shot video, then the ESC
    key. Two attempts max; every action is logged; failure to dismiss is
    reported, never raised.

  * A PRELOADER is the opposite case: a muted, looping, autoplay
    full-viewport <video> — the universal browser convention for a
    decorative/loading clip (hero banners, splash screens). It is never
    a "click to continue" modal (real interstitials are essentially
    never both muted AND looping) and has no close control to find —
    the correct response is to WAIT for it to be removed/hidden by the
    page's own loading logic, never to try dismissing it. See
    wait_for_preloader_clear().

Called cheaply (one JS round-trip when the page is clean) after launch
stabilization and before each capability step.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Optional

_DETECT_JS = r"""
() => {
/* __UCIP_OVERLAY_DETECT__ */
const vw = window.innerWidth, vh = window.innerHeight;

function isBlocking(el) {
    if (!el || el === document.body || el === document.documentElement) return false;
    let style;
    try { style = getComputedStyle(el); } catch (e) { return false; }
    if (style.position !== 'fixed' && style.position !== 'absolute') return false;
    if (style.display === 'none' || style.visibility === 'hidden') return false;
    if (parseFloat(style.opacity || '1') < 0.05) return false;
    const r = el.getBoundingClientRect();
    if (r.width < vw * 0.6 || r.height < vh * 0.6) return false;
    // The configurator's own full-screen 3D viewport is never a blocker.
    if (el.querySelector('canvas')) return false;
    if (el.closest && el.closest('[data-mcap-chrome]')) return false;
    // A muted, looping <video> is the universal browser convention for a
    // decorative/preloader background clip (hero banners, loading
    // screens) — never a "click to continue" modal, which is virtually
    // never both muted AND looping. There is nothing to click through;
    // wait_for_preloader_clear() below is the correct readiness gate for
    // this pattern instead of treating it as dismissible.
    if (el.tagName === 'VIDEO' && el.muted && el.loop) return false;
    return true;
}

// Whatever is stacked at the viewport center is what intercepts clicks.
let el = document.elementFromPoint(vw / 2, vh / 2);
let blocker = null;
while (el && el !== document.body) {
    if (isBlocking(el)) { blocker = el; break; }
    el = el.parentElement;
}
if (!blocker) return null;

blocker.setAttribute('data-ucip-blocker', '1');
return {
    tag: blocker.tagName,
    class: (blocker.getAttribute('class') || '').slice(0, 120),
    id: blocker.id || '',
};
}
"""

_DISMISS_JS = r"""
() => {
/* __UCIP_OVERLAY_DISMISS__ */
const blocker = document.querySelector('[data-ucip-blocker]');
if (!blocker) return 'gone';

function visible(el) {
    return !!(el.offsetParent !== null || el.getClientRects().length);
}

// The blocker itself is only ONE candidate root to search for a close
// control. A leaf media element (a full-viewport <video> splash) cannot
// contain child elements at all — any skip/close button for it is a
// SIBLING inside a shared wrapper, not a descendant. Searching the
// blocker's parent as well (still a small, local subtree — never the
// whole document) finds that sibling without weakening the "must look
// close-labeled" safety check.
const searchRoots = [blocker];
if (blocker.parentElement) searchRoots.push(blocker.parentElement);

// 1. Explicit close controls by universal conventions.
const closeSel = "[aria-label*='close' i], [aria-label*='dismiss' i], " +
    "[aria-label*='skip' i], [class*='close'], [class*='dismiss'], " +
    "[class*='skip'], [data-dismiss]";
for (const root of searchRoots) {
    for (const c of root.querySelectorAll(closeSel)) {
        if (!visible(c) || c === blocker) continue;
        try { c.click(); blocker.removeAttribute('data-ucip-blocker'); return 'close-control'; }
        catch (e) {}
    }
}

// 2. A tiny button/anchor whose entire text is a close glyph or word.
const GLYPHS = new Set(['×', '✕', '✖', 'x', 'X', 'close', 'CLOSE', 'Close',
                        'skip', 'Skip', 'SKIP', 'got it', 'Got it', 'Got It', 'OK', 'Ok']);
for (const root of searchRoots) {
    for (const b of root.querySelectorAll("button, a, [role='button'], span, div")) {
        if (!visible(b) || b === blocker) continue;
        const t = (b.innerText || '').trim();
        if (t && t.length <= 8 && GLYPHS.has(t)) {
            try { b.click(); blocker.removeAttribute('data-ucip-blocker'); return 'close-text'; }
            catch (e) {}
        }
    }
}

// 2b. Icon-only close button: a plain SVG "×" with no aria-label, no
// close-ish class, and no text content matches neither strategy above —
// increasingly common in modern UIs. Purely structural fallback instead
// of guessing a label: a small (~icon-sized), roughly square, text-free
// element containing only an svg/img, closest to the panel's top-right
// corner — the near-universal position for a close control regardless of
// how (or whether) it's labeled.
for (const root of searchRoots) {
    const rect = root.getBoundingClientRect();
    const candidates = [];
    for (const el of root.querySelectorAll("button, a, [role='button'], span, div")) {
        if (!visible(el) || el === blocker) continue;
        if ((el.innerText || '').trim().length > 0) continue;
        if (!el.querySelector('svg, img')) continue;
        const r = el.getBoundingClientRect();
        if (r.width < 10 || r.width > 56 || r.height < 10 || r.height > 56) continue;
        if (Math.abs(r.width - r.height) > r.width * 0.6) continue;
        candidates.push({ el, dist: Math.abs(rect.right - r.right) + Math.abs(r.top - rect.top) });
    }
    candidates.sort((a, b) => a.dist - b.dist);
    if (candidates.length) {
        try {
            candidates[0].el.click();
            blocker.removeAttribute('data-ucip-blocker');
            return 'close-icon';
        } catch (e) {}
    }
}

// 3. Media-element convention: an autoplay intro/splash <video> is very
// often hidden by its OWN 'ended' handler, not a manual close control.
// Dispatching 'ended' is a standard HTMLMediaElement event — a universal
// web-platform mechanism, never a site-specific selector — so a page
// listening for it dismisses itself; a harmless no-op otherwise.
const video = (blocker.tagName === 'VIDEO') ? blocker : blocker.querySelector('video');
if (video) {
    try { video.dispatchEvent(new Event('ended')); } catch (e) {}
    try { video.pause(); } catch (e) {}
    if (!document.body.contains(blocker) || !visible(blocker)) {
        return 'video-ended-event';
    }
}

blocker.removeAttribute('data-ucip-blocker');
return null;
}
"""


def detect_blocker(driver) -> Optional[dict]:
    """One JS round-trip: the blocking overlay at the viewport center, or
    None when the page is clear. Never raises."""
    try:
        raw = driver.evaluate(_DETECT_JS)
        return raw if isinstance(raw, dict) else None
    except Exception:
        return None


def press_escape(driver) -> None:
    """Send an Escape keypress — a universal close convention independent
    of any size/visibility heuristic, unlike detect_blocker()'s 60%-of-
    viewport threshold. Useful on its own for a smaller panel (e.g. a
    walkthrough/tour tooltip) that clear_blockers() never recognizes as a
    blocker at all, so its internal Escape fallback never engages."""
    try:
        driver.keyboard.press("Escape")
    except Exception:
        pass


# ── Small-panel dismissal (size-independent) ────────────────────────────────
# detect_blocker()'s 60%-of-viewport floor exists to avoid false positives
# on small, always-present page chrome — correct for the "something is
# blocking the whole page" case, but it means a probe click that opens a
# compact panel (a help/info menu toggled via a class flip, a small
# popover — not necessarily fixed-positioned or full-screen) is never
# recognized as a blocker at all, at any point in the pipeline. Rather
# than loosen detect_blocker()'s general threshold (which would reopen it
# to false positives on unrelated chrome elsewhere on the page), this pair
# scopes strictly to whatever became newly visible since the caller's own
# baseline mark — safe to call right after a caller's own click, since
# "newly visible because of my click a moment ago" is a much narrower,
# safer signal than "anything currently on the page that looks closeable."
# `offsetParent !== null` alone only proves an element participates in
# layout (i.e. isn't `display:none` / detached) — it says nothing about
# whether a human could actually see it. A panel that's permanently
# mounted but faded in via `opacity`/`visibility` (a common CSS-transition
# pattern for help/guide overlays and their close controls) keeps a
# non-null offsetParent throughout, so the naive check marks its close
# button "pre-existing" at baseline — BEFORE the fade-in — and it can
# then never be recognised as "newly visible" once the panel actually
# opens. All three functions below share this stricter definition so the
# baseline mark and the later diff agree on what "visible" means.
_VISIBLE_FN = r"""
function visible(el) {
    // offsetParent === null is ambiguous: it's the correct signal for a
    // genuinely non-rendered element (display:none, detached, or an
    // ancestor collapsed) BUT, per the CSS spec, EVERY position:fixed
    // element also reports a null offsetParent regardless of whether it's
    // actually on screen — confirmed live (2026-08): a real, visible,
    // fixed-position element (and, one layer up, anything nested under one
    // — the site's own persistent bottom toolbar is position:fixed) was
    // permanently misread as invisible, causing mark_visible_baseline() to
    // never mark it and _count_new_visible()/dismiss_new_panel() to either
    // falsely flag it as newly-dirty forever or, symmetrically, never
    // notice a genuine fixed-position leftover element at all. Only the
    // fixed case gets a second look here, via its rendered box size (the
    // same "is this actually in the layout" signal offsetParent otherwise
    // proxies for) — every other offsetParent-null element (the
    // overwhelming majority: display:none/detached content) is still
    // treated as invisible exactly as before.
    let style;
    if (el.offsetParent === null) {
        try { style = getComputedStyle(el); } catch (e) { return false; }
        if (style.position !== 'fixed') return false;
        const r = el.getBoundingClientRect();
        if (r.width === 0 && r.height === 0) return false;
    } else {
        try { style = getComputedStyle(el); } catch (e) { return true; }
    }
    if (style.visibility === 'hidden') return false;
    if (parseFloat(style.opacity || '1') < 0.05) return false;
    return true;
}
"""

# Remaining SVG visibility issue (Medium, 2026-08): _COUNT_NEW_VISIBLE_JS's
# own visibleFloatingAncestor() (below) already sidesteps the confirmed
# Chromium quirk — an <svg>/<path> leaf can keep reading offsetParent!==null
# even after its whole floating-panel ancestor collapses to display:none —
# for THAT function's own, deliberately narrower purpose (only floating-
# panel-nested elements ever count there at all, so unconditionally
# returning false with no floating ancestor is correct for it). But the
# SAME leaf-level visible() is also called directly, unguarded, by the
# "is this newly visible since baseline" detection in _MARK_VISIBLE_JS,
# _DISMISS_NEW_PANEL_JS, and _FIND_FLOATING_PANEL_JS — a false positive
# there (baseline-marking a still-closed panel's SVG leaf as "pre-existing"
# because of the same quirk) silently defeats every later check against
# that baseline, including _COUNT_NEW_VISIBLE_JS's own already-fixed one,
# since the data-ucip-preexisting exclusion short-circuits before
# visibleFloatingAncestor ever runs.
#
# reliablyVisible() closes that gap for those three call sites specifically
# WITHOUT visibleFloatingAncestor()'s narrowing side effect: when el has a
# fixed/absolute ancestor, defer to that ancestor's own visible() reading
# (sidesteps the quirk, exactly like visibleFloatingAncestor); when it has
# none at all, fall back to the leaf's own visible() reading unchanged —
# so ordinary, non-floating page content (the vast majority of any page)
# is completely unaffected. _COUNT_NEW_VISIBLE_JS and _STEP_TOUR_JS are
# deliberately NOT touched — their existing behavior is already correct
# for what each of them specifically needs.
_RELIABLY_VISIBLE_FN = r"""
function reliablyVisible(el) {
    let node = el.parentElement;
    while (node && node !== document.body) {
        let style;
        try { style = getComputedStyle(node); } catch (e) { break; }
        if (style.position === 'fixed' || style.position === 'absolute') {
            return visible(node);
        }
        node = node.parentElement;
    }
    return visible(el);
}
"""

_MARK_VISIBLE_JS = r"""
() => {
/* __UCIP_MARK_VISIBLE__ */
""" + _VISIBLE_FN + _RELIABLY_VISIBLE_FN + r"""
document.querySelectorAll('body *').forEach(el => {
    if (reliablyVisible(el)) el.setAttribute('data-ucip-preexisting', '1');
});
return true;
}
"""

_COUNT_NEW_VISIBLE_JS = r"""
() => {
/* __UCIP_COUNT_NEW_VISIBLE__ */
// Read-only — never mutates markers, so it's safe to poll repeatedly.
""" + _VISIBLE_FN + r"""
// Live DOM inspection (2026-08-01) on a real site found two things:
// 1) "has a fixed/absolute ancestor" alone is NOT enough — this site's
//    persistent bottom interaction panel (colors/environment/toggles all
//    live inside it) is itself position:absolute, so a color swatch's
//    "selected" checkmark inside it still walks up into a floating
//    ancestor even when the panel is legitimately closed again.
// 2) "was the ancestor already marked pre-existing at baseline" does not
//    reliably fix that either: the panel only becomes genuinely visible
//    the first time the module itself expands it (an intended, expected
//    part of using the control), so its wrapper is never pre-existing on
//    the very first use either — indistinguishable from a real new
//    overlay by that signal alone.
// The reliable signal: is the nearest floating ancestor CURRENTLY
// visible right now, at the moment of this check (reusing the same
// visible() used for everything else here)? Once a module's own cleanup
// (e.g. ColorPage.collapse_panel()) closes its panel again, that
// ancestor goes back to not-visible — even though a leaf <svg>/<path>
// checkmark inside it can keep reading offsetParent!==null regardless
// (a real, confirmed Chromium quirk: SVG elements do not reliably
// inherit the display:none-through-an-ancestor invisibility an ordinary
// HTML descendant would). Checking visible() on the ANCESTOR (a plain
// DIV, not subject to that quirk) instead of trusting the leaf's own
// reading sidesteps it entirely. A genuinely stuck panel's own wrapper,
// by definition, is still visible when this runs.
function visibleFloatingAncestor(el) {
    let node = el;
    while (node && node !== document.body) {
        let style;
        try { style = getComputedStyle(node); } catch (e) { return false; }
        if (style.position === 'fixed' || style.position === 'absolute') {
            return visible(node);
        }
        node = node.parentElement;
    }
    return false;
}
return Array.from(document.querySelectorAll('body *'))
    .filter(el => visible(el) && !el.hasAttribute('data-ucip-preexisting')
                  && visibleFloatingAncestor(el))
    .length;
}
"""

_DISMISS_NEW_PANEL_JS = r"""
() => {
/* __UCIP_DISMISS_NEW_PANEL__ */
// Deliberately leaves data-ucip-preexisting markers in place rather than
// clearing them — a caller polling this in a loop (confirm_ui_clean())
// needs each call to diff against the SAME original baseline; the next
// mark_visible_baseline() call overwrites them fresh regardless, so
// leaving stale markers here is harmless.
""" + _VISIBLE_FN + _RELIABLY_VISIBLE_FN + r"""
// reliablyVisible() (not visible()) for this "newly visible since
// baseline" detection only (Medium, 2026-08) — every other visible()
// call further down decides whether a specific, already-found candidate
// close control is currently clickable, a different question this fix
// deliberately leaves untouched.
const fresh = Array.from(document.querySelectorAll('body *'))
    .filter(el => reliablyVisible(el) && !el.hasAttribute('data-ucip-preexisting'));
if (!fresh.length) return null;

// Largest newly-visible element is the most likely panel root — inner
// children that also became visible (text, icons) would just be noise.
// It is only the REPORTING root, though: every search strategy below
// scans across ALL of `fresh`, not just descendants of `panel`. A real
// close control is very often NOT a descendant of the detected panel —
// e.g. an icon-only trigger (a button wrapping a bare <svg> with no
// distinguishing class, matching a "help"/"guide" affordance) can itself
// be the largest newly-visible element, in which case its clickable
// wrapper is the PARENT, and any sibling close/skip control is not a
// descendant either. `_DISMISS_JS` above already applies this same
// parent-aware lesson to the full-viewport-blocker case for the same
// reason ("a bare media element can't contain a sibling close button as
// a descendant"); this mirrors it for the small-panel case.
fresh.sort((a, b) => {
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    return (rb.width * rb.height) - (ra.width * ra.height);
});
const panel = fresh[0];
const searchRoots = fresh.slice();
if (panel.parentElement) searchRoots.push(panel.parentElement);

const closeSel = "[aria-label*='close' i], [aria-label*='dismiss' i], " +
    "[aria-label*='skip' i], [class*='close'], [class*='dismiss'], " +
    "[class*='skip'], [data-dismiss]";
for (const root of searchRoots) {
    if (root !== panel && root.matches && root.matches(closeSel)) {
        try { root.click(); return 'close-control'; } catch (e) {}
    }
    for (const c of root.querySelectorAll(closeSel)) {
        if (!visible(c) || c === panel) continue;
        try { c.click(); return 'close-control'; } catch (e) {}
    }
}

const GLYPHS = new Set(['×', '✕', '✖', 'x', 'X', 'close', 'CLOSE', 'Close',
                        'skip', 'Skip', 'SKIP', 'got it', 'Got it', 'Got It', 'OK', 'Ok']);
for (const root of searchRoots) {
    for (const b of root.querySelectorAll("button, a, [role='button'], span, div")) {
        if (!visible(b) || b === panel) continue;
        const t = (b.innerText || '').trim();
        if (t && t.length <= 8 && GLYPHS.has(t)) {
            try { b.click(); return 'close-text'; } catch (e) {}
        }
    }
}

// Icon-only close button: a plain SVG "×" with no aria-label, no
// close-ish class, and no text content — matches neither strategy above.
// Purely structural fallback: a small, roughly square, text-free element
// containing only an svg/img, closest to the panel's top-right corner —
// the near-universal position for a close control regardless of labeling.
// Scanned across every search root for the same sibling/parent reason
// as above.
{
    const rect = panel.getBoundingClientRect();
    const candidates = [];
    for (const root of searchRoots) {
        for (const el of root.querySelectorAll("button, a, [role='button'], span, div")) {
            if (!visible(el) || el === panel) continue;
            if ((el.innerText || '').trim().length > 0) continue;
            if (!el.querySelector('svg, img')) continue;
            const r = el.getBoundingClientRect();
            if (r.width < 10 || r.width > 56 || r.height < 10 || r.height > 56) continue;
            if (Math.abs(r.width - r.height) > r.width * 0.6) continue;
            candidates.push({ el, dist: Math.abs(rect.right - r.right) + Math.abs(r.top - rect.top) });
        }
    }
    candidates.sort((a, b) => a.dist - b.dist);
    if (candidates.length) {
        try { candidates[0].el.click(); return 'close-icon'; } catch (e) {}
    }
}

// Last resort: the trigger control itself sits directly above `panel`
// (e.g. the help button IS the parent of its own bare-svg icon) — a
// plain re-click of it toggles most such controls closed even without a
// dedicated close affordance.
if (panel.parentElement && panel.parentElement.tagName === 'BUTTON') {
    try { panel.parentElement.click(); return 'close-parent-trigger'; } catch (e) {}
}

// Last resort: a panel left open by an EARLIER click (e.g. a multi-step
// guided tour still open when a LATER, unrelated module's own baseline
// was captured) has nothing left in `fresh` at all once its own content
// stops changing — every strategy above is blind to it, since they all
// scope to "newly visible since baseline". Walk each newly-visible
// element's ancestor chain for the nearest fixed/absolute-positioned
// container (the same structural signal `isBlocking()` above uses for
// full-viewport blockers) and search that container's ENTIRE subtree —
// not just what's newly visible — for a close control. Scoped strictly
// to a positioned floating container so this can never touch ordinary
// in-flow content (e.g. a color swatch's own "selected" checkmark, which
// sits in normal layout with no fixed/absolute ancestor at all).
for (const seed of fresh) {
    let anc = seed.parentElement;
    while (anc && anc !== document.body) {
        let ancStyle;
        try { ancStyle = getComputedStyle(anc); } catch (e) { break; }
        if (ancStyle.position === 'fixed' || ancStyle.position === 'absolute') {
            for (const c of anc.querySelectorAll(closeSel)) {
                if (!visible(c)) continue;
                try { c.click(); return 'close-control-floating-ancestor'; } catch (e) {}
            }
            break;
        }
        anc = anc.parentElement;
    }
}

// Nothing dismissed it. Report every still-stuck element (not just the
// reporting root `panel`) with enough identity to diagnose from the log
// alone — a bare "<svg class=''>" repeated forever gives no way to tell
// a real stuck panel from, say, a permanently-mounted decorative icon
// that just happens to look "newly visible" on every poll. `parent`
// captures the immediate DOM context (an icon's wrapping <button> is
// often more identifying than the icon itself); `html` is the element's
// own opening tag + up to 80 chars of its markup, not full outerHTML, to
// keep the log line bounded.
function describe(el) {
    const p = el.parentElement;
    const html = (el.outerHTML || '').slice(0, 120);
    return {
        tag: el.tagName,
        id: el.id || '',
        class: (el.getAttribute('class') || '').slice(0, 120),
        parentTag: p ? p.tagName : '',
        parentClass: p ? (p.getAttribute('class') || '').slice(0, 120) : '',
        html: html,
    };
}
return { stuck: fresh.slice(0, 5).map(describe) };
}
"""


def mark_visible_baseline(driver) -> None:
    """Snapshot which elements are visible right now, for a later
    dismiss_new_panel() call to diff against. Call immediately before the
    action that might open a panel. Never raises."""
    try:
        driver.evaluate(_MARK_VISIBLE_JS)
    except Exception:
        pass


def dismiss_new_panel(driver, logger: Any = None) -> Optional[str]:
    """Close whatever became newly visible since the last
    mark_visible_baseline() call, using the same close-control conventions
    as clear_blockers() but without its viewport-size floor. Returns the
    dismissal method on success, None if nothing new was visible or the
    panel survived. Always logged (at least at debug level) — a prior
    version stayed silent on the "nothing new visible" case, which reads
    identically in the log whether the panel was already closed by an
    earlier step or this check simply missed it; that ambiguity is exactly
    what made a real "still open" report impossible to diagnose from logs
    alone."""
    try:
        result = driver.evaluate(_DISMISS_NEW_PANEL_JS)
    except Exception as exc:
        if logger:
            logger.warning(f"dismiss_new_panel check failed: {exc}", module="OVERLAY")
        return None
    if isinstance(result, dict):
        if logger:
            stuck = result.get("stuck") or []
            if stuck:
                # Full identity per stuck element — id/class/parent/html —
                # so a recurring false-positive (e.g. a permanently-mounted
                # decorative element that only *looks* newly visible) is
                # distinguishable from a real leftover panel directly from
                # the log, instead of every occurrence reading as the same
                # opaque "<svg class=''>".
                parts = [
                    f"<{el.get('tag', '?').lower()}"
                    f"{' id=' + repr(el['id']) if el.get('id') else ''}"
                    f" class='{el.get('class', '')}'"
                    f" parent=<{el.get('parentTag', '?').lower()} "
                    f"class='{el.get('parentClass', '')}'>"
                    f" html={el.get('html', '')!r}>"
                    for el in stuck
                ]
                desc = "; ".join(parts)
            else:
                desc = "<unknown>"
            logger.warning(
                f"New panel opened by a probe click could not be closed "
                f"({desc})",
                module="OVERLAY",
            )
        return None
    if result:
        if logger:
            logger.info(f"New panel closed via {result}", module="OVERLAY")
        return result
    if logger:
        logger.debug("dismiss_new_panel: nothing newly visible found", module="OVERLAY")
    return None


# ── Multi-step panel (guided tour / wizard) stepping ────────────────────────
# A probe click that opens a panel isn't always a single static popover — a
# "Help: How to Use Configurator" style trigger can open a multi-step guided
# tour (a floating panel with Next/Previous navigation, one highlighted
# target + one caption per step). Treating that as an ordinary one-shot
# action/panel control (mark_visible_baseline -> click -> dismiss) discovers
# nothing about the individual steps; these two primitives let a caller that
# already knows a probe click opened *something* find out whether it's
# steppable and, if so, walk it — purely structurally (icon size/position
# and generic next/prev vocabulary as one signal among several), never
# assuming step titles, step count, or site-specific class names.
_FIND_FLOATING_PANEL_JS = r"""
() => {
/* __UCIP_FIND_FLOATING_PANEL__ */
""" + _VISIBLE_FN + _RELIABLY_VISIBLE_FN + r"""
// reliablyVisible() (not visible()) for this "newly visible since
// baseline" detection (Medium, 2026-08) -- see _RELIABLY_VISIBLE_FN's own
// module-level comment.
const fresh = Array.from(document.querySelectorAll('body *'))
    .filter(el => reliablyVisible(el) && !el.hasAttribute('data-ucip-preexisting'));
for (const seed of fresh) {
    let anc = seed.parentElement;
    while (anc && anc !== document.body) {
        let st;
        try { st = getComputedStyle(anc); } catch (e) { break; }
        if (st.position === 'fixed' || st.position === 'absolute') {
            document.querySelectorAll('[data-ucip-tour-panel]')
                .forEach(e => e.removeAttribute('data-ucip-tour-panel'));
            anc.setAttribute('data-ucip-tour-panel', '1');
            return true;
        }
        anc = anc.parentElement;
    }
}
return false;
}
"""

_STEP_TOUR_JS = r"""
() => {
/* __UCIP_STEP_TOUR__ */
""" + _VISIBLE_FN + r"""
const panel = document.querySelector('[data-ucip-tour-panel]');
if (!panel) return null;
const textBefore = (panel.innerText || '').trim().slice(0, 200);

const closeSel = "[aria-label*='close' i], [aria-label*='dismiss' i], " +
    "[aria-label*='skip' i], [class*='close'], [class*='dismiss'], " +
    "[class*='skip'], [data-dismiss]";
const nextSel = "[aria-label*='next' i], [class*='next']";

function isIconish(el) {
    if (!visible(el)) return false;
    if ((el.innerText || '').trim().length > 8) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 8 || r.width > 64 || r.height < 8 || r.height > 64) return false;
    return true;
}

let next = null;
for (const c of panel.querySelectorAll(nextSel)) {
    if (isIconish(c) && !c.matches(closeSel)) { next = c; break; }
}
if (!next) {
    // Structural fallback when no next/prev vocabulary is present at all:
    // among small icon-only elements in the panel that aren't the close
    // control, the one closest to the panel's trailing (right) edge is
    // the conventional forward-navigation position for an arrow stepper.
    const rect = panel.getBoundingClientRect();
    const candidates = [];
    for (const el of panel.querySelectorAll("button, a, [role='button'], span, div")) {
        if (!isIconish(el) || el.matches(closeSel)) continue;
        if (!el.matches('svg, img') && !el.querySelector('svg, img')) continue;
        const r = el.getBoundingClientRect();
        candidates.push({ el, distFromRight: Math.abs(rect.right - r.right) });
    }
    candidates.sort((a, b) => a.distFromRight - b.distFromRight);
    if (candidates.length) next = candidates[0].el;
}
if (!next) return { text: textBefore, advanced: false };
try { next.click(); } catch (e) { return { text: textBefore, advanced: false }; }
return { text: textBefore, advanced: true };
}
"""


def find_floating_panel(driver) -> bool:
    """True if something newly visible since the last mark_visible_baseline()
    call sits inside a fixed/absolute-positioned ancestor — the structural
    signature of a floating panel (tour, wizard, popover) as opposed to an
    in-flow decoration (e.g. a color swatch's own "selected" checkmark,
    which has no such ancestor). Tags that ancestor for step_tour_panel().
    Never raises."""
    try:
        return bool(driver.evaluate(_FIND_FLOATING_PANEL_JS))
    except Exception:
        return False


def step_tour_panel(driver) -> Optional[dict]:
    """Read the tagged floating panel's current text, then click its
    next-step control if one is found. Returns {"text": str, "advanced":
    bool}, or None if find_floating_panel() was never called (or the panel
    has since disappeared). Never raises."""
    try:
        result = driver.evaluate(_STEP_TOUR_JS)
        return result if isinstance(result, dict) else None
    except Exception:
        return None


def _count_new_visible(driver) -> int:
    try:
        return int(driver.evaluate(_COUNT_NEW_VISIBLE_JS) or 0)
    except Exception:
        return 0


def confirm_ui_clean(
    driver, logger: Any = None, timeout: float = 4.0, poll: float = 0.25,
    should_stop: Optional[Callable[[], bool]] = None,
) -> bool:
    """Poll — never a fixed wait — until nothing PANEL-LIKE (a fixed/
    absolute-positioned container that is ITSELF still visible, itself or
    via an ancestor) is newly visible since the last
    mark_visible_baseline() call and no full-viewport blocker is up,
    retrying dismiss_new_panel()/clear_blockers() on every failed check.
    Ordinary in-flow content a successful module leaves behind (a
    selected-color checkmark, a toggled-state icon, an active card
    indicator) renders inside this site's own persistent floating panel —
    once the module's own cleanup closes that panel again, it's no
    longer counted as dirty even though a leaf icon inside it can still
    misreport itself as visible — see _COUNT_NEW_VISIBLE_JS.

    This is the generic "did my own click leave the UI dirty" gate: any
    caller that clicked something as a probe (not knowing in advance
    whether it opens a panel) marks a baseline first, does its probe, then
    calls this once to get a definitive, verified answer — clean or not —
    before reporting its own result and letting the next step run. Checks
    the real DOM state every `poll` seconds instead of guessing a fixed
    duration, so it returns as soon as the UI is actually clean (often
    well under `timeout`) and never claims "clean" just because a fixed
    sleep elapsed. Returns True once confirmed clean, False if `timeout`
    is reached with something still open — logged either way, never
    silent, so a caller downstream always has a definitive answer instead
    of having to guess from an ambiguous log.
    """
    deadline = time.monotonic() + timeout
    dirty_seen = False
    while time.monotonic() < deadline:
        if should_stop and should_stop():
            break
        new_count = _count_new_visible(driver)
        blocker = detect_blocker(driver)
        if new_count == 0 and blocker is None:
            if dirty_seen and logger:
                logger.info("UI confirmed clean", module="OVERLAY")
            return True
        dirty_seen = True
        if new_count:
            dismiss_new_panel(driver, logger)
        if blocker is not None:
            clear_blockers(driver, logger, max_attempts=1)
        time.sleep(poll)

    press_escape(driver)
    still_new = _count_new_visible(driver)
    still_blocked = detect_blocker(driver) is not None
    clean = still_new == 0 and not still_blocked
    if logger:
        if clean:
            logger.info("UI confirmed clean (after retries + Escape)", module="OVERLAY")
        else:
            logger.warning(
                f"UI not confirmed clean after {timeout}s "
                f"(newly-visible elements={still_new}, blocker={still_blocked}) "
                "— the next module may start behind a leftover panel",
                module="OVERLAY",
            )
    return clean


def clear_blockers(driver, logger: Any = None, max_attempts: int = 2) -> bool:
    """Detect and dismiss a blocking overlay if one is up. Returns True
    when the page is clear (or was already clear); False when a blocker
    survived dismissal — callers proceed anyway (their own waits/gates
    handle the rest), but the log says exactly what is in the way."""
    for _ in range(max_attempts):
        blocker = detect_blocker(driver)
        if blocker is None:
            return True
        desc = f"<{blocker.get('tag', '?').lower()} class='{blocker.get('class', '')}'>"
        dismissed_by = None
        try:
            dismissed_by = driver.evaluate(_DISMISS_JS)
        except Exception:
            dismissed_by = None
        if not dismissed_by or dismissed_by == "gone":
            press_escape(driver)
            dismissed_by = dismissed_by or "escape-key"
        if logger:
            logger.info(
                f"Blocking overlay detected ({desc}) — dismissal attempted "
                f"via {dismissed_by}",
                module="OVERLAY",
            )
    still_there = detect_blocker(driver)
    if still_there is not None and logger:
        logger.warning(
            f"Blocking overlay could not be dismissed "
            f"(<{still_there.get('tag', '?').lower()} "
            f"class='{still_there.get('class', '')}'>) — interactions may "
            "be intercepted behind it",
            module="OVERLAY",
        )
    return still_there is None


_PRELOADER_DETECT_JS = r"""
() => {
/* __UCIP_PRELOADER_DETECT__ */
// The same universal muted+looping full-viewport <video> convention
// isBlocking() excludes above — a decorative/loading clip, never a
// dismissible modal. Detected independently here (not tagged/mutated)
// since this is a pure readiness poll, not a dismissal attempt.
const vw = window.innerWidth, vh = window.innerHeight;
for (const v of document.querySelectorAll('video')) {
    if (!v.muted || !v.loop) continue;
    let style;
    try { style = getComputedStyle(v); } catch (e) { continue; }
    if (style.display === 'none' || style.visibility === 'hidden') continue;
    if (parseFloat(style.opacity || '1') < 0.05) continue;
    const r = v.getBoundingClientRect();
    if (r.width < vw * 0.5 || r.height < vh * 0.5) continue;
    return true;
}
return false;
}
"""


def wait_for_preloader_clear(
    driver, timeout: float = 60.0, poll_interval: float = 1.0, logger: Any = None,
    should_stop: Optional[Callable[[], bool]] = None,
) -> bool:
    """Wait for a muted+looping full-viewport preloader video (the
    universal decorative-loading-clip convention — see module docstring)
    to be removed or hidden. This is never something to click through:
    real interstitials are essentially never both muted AND looping, so
    there is no close control to find — waiting is the correct readiness
    gate, not dismissal.

    Returns True once clear (or if none was ever present); False if
    still present at timeout. Callers proceed either way — the platform
    never aborts on a slow/unfamiliar site — but a timeout is logged so
    a genuinely stuck preloader is visible in the report. Never raises:
    an unreadable page counts as 'clear' (nothing more to wait for)."""
    deadline = time.time() + timeout
    seen = False
    while time.time() < deadline:
        if should_stop and should_stop():
            break
        try:
            present = driver.evaluate(_PRELOADER_DETECT_JS)
        except Exception:
            return True
        if not present:
            if seen and logger:
                logger.info("Preloader video cleared", module="OVERLAY")
            return True
        seen = True
        time.sleep(poll_interval)
    if seen and logger:
        logger.warning(
            f"Preloader video still present after {timeout}s — proceeding anyway",
            module="OVERLAY",
        )
    return not seen
