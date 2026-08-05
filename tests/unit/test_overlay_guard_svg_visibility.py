"""Unit tests -- discovery/overlay_guard.py's reliablyVisible() gap fix
(Phase 8 Medium: Remaining SVG visibility issue, 2026-08).

_COUNT_NEW_VISIBLE_JS already fixed a confirmed, live-discovered Chromium
quirk (an <svg>/<path> leaf can keep reading offsetParent!==null even
after its whole floating-panel ancestor collapses to display:none) via
visibleFloatingAncestor() -- but that fix was never propagated to the
other three call sites that use the same leaf-level visible() unguarded
for the identical "is this newly visible since baseline" question:
_MARK_VISIBLE_JS (baseline marking), _DISMISS_NEW_PANEL_JS and
_FIND_FLOATING_PANEL_JS ("fresh" element detection). A false positive at
baseline-marking time silently poisons every later check against that
baseline -- including _COUNT_NEW_VISIBLE_JS's own already-fixed one,
since the data-ucip-preexisting exclusion short-circuits before
visibleFloatingAncestor ever runs.

reliablyVisible() closes the gap for those three call sites specifically,
without visibleFloatingAncestor()'s narrowing side effect (which
unconditionally returns false for any element with no floating ancestor
at all -- correct for _COUNT_NEW_VISIBLE_JS's own narrower "count only
floating-panel-nested elements" purpose, wrong as a general replacement
for ordinary page-wide visibility marking/detection). This matches the
established convention for this module's own JS payloads (see
tests/unit/test_live_regression_fixes.py): source-level guards, since the
JS payload's actual DOM behavior is verified empirically against a real
browser, not a fake driver here.
"""
from __future__ import annotations

from discovery import overlay_guard


# -- the new shared primitive itself -----------------------------------------
def test_reliably_visible_fn_defers_to_floating_ancestor_when_one_exists():
    js = overlay_guard._RELIABLY_VISIBLE_FN
    assert "function reliablyVisible" in js
    assert "position === 'fixed'" in js and "position === 'absolute'" in js
    assert "return visible(node);" in js


def test_reliably_visible_fn_falls_back_to_the_leaf_itself_otherwise():
    """The half that _COUNT_NEW_VISIBLE_JS's own visibleFloatingAncestor()
    deliberately does NOT have -- ordinary, non-floating content must
    still get exactly today's leaf-level visible() reading, not an
    unconditional False."""
    js = overlay_guard._RELIABLY_VISIBLE_FN
    assert "return visible(el);" in js


# -- the three affected call sites now use it --------------------------------
def test_mark_visible_js_uses_reliably_visible():
    js = overlay_guard._MARK_VISIBLE_JS
    assert "reliablyVisible" in js
    assert "if (reliablyVisible(el)) el.setAttribute('data-ucip-preexisting'" in js


def test_dismiss_new_panel_js_uses_reliably_visible_for_fresh_detection():
    js = overlay_guard._DISMISS_NEW_PANEL_JS
    assert "reliablyVisible" in js
    assert "filter(el => reliablyVisible(el) && !el.hasAttribute('data-ucip-preexisting'))" in js


def test_find_floating_panel_js_uses_reliably_visible_for_fresh_detection():
    js = overlay_guard._FIND_FLOATING_PANEL_JS
    assert "reliablyVisible" in js
    assert "filter(el => reliablyVisible(el) && !el.hasAttribute('data-ucip-preexisting'))" in js


def test_dismiss_new_panel_js_other_visible_calls_are_unchanged():
    """Only the "fresh since baseline" filter changes -- every other
    visible() call in this payload decides whether a SPECIFIC,
    already-found close-control candidate is currently clickable, a
    different question this fix deliberately leaves untouched."""
    js = overlay_guard._DISMISS_NEW_PANEL_JS
    assert "if (!visible(c) || c === panel) continue;" in js
    assert "if (!visible(b) || b === panel) continue;" in js
    assert "if (!visible(el) || el === panel) continue;" in js
    assert "if (!visible(c)) continue;" in js


# -- scope discipline: the two payloads explicitly out of scope ------------
def test_count_new_visible_js_is_untouched():
    js = overlay_guard._COUNT_NEW_VISIBLE_JS
    assert "reliablyVisible" not in js
    assert "visibleFloatingAncestor" in js   # its own, deliberately narrower fix stays


def test_step_tour_js_is_untouched():
    js = overlay_guard._STEP_TOUR_JS
    assert "reliablyVisible" not in js
