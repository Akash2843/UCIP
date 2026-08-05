"""Real-browser regression tests — discovery/overlay_guard.py's
position:fixed visibility fix (investigation, 2026-08-02).

Root cause: `visible()` (`_VISIBLE_FN`, shared by mark_visible_baseline(),
_count_new_visible(), dismiss_new_panel(), find_floating_panel(), and
step_tour_panel() — never by detect_blocker()/clear_blockers(), which have
their own independent, unaffected checks) used `el.offsetParent === null`
as its sole "not rendered" signal. Per the CSS spec, a position:fixed
element's offsetParent is ALWAYS null, regardless of whether it is
actually visible on screen — confirmed live against the production site:
a permanently-present, genuinely-visible nav element (fixed wrapper +
absolutely-positioned child, mirroring the site's own
".next-tab-btn > span" structure) was misread as invisible, so it could
never be marked pre-existing and therefore registered as "newly dirty"
forever — the confirmed cause of confirm_ui_clean()'s repeated ~4-4.7s
stalls after every module. The SAME defect also produces the opposite
failure (a live-confirmed false NEGATIVE): a genuine new fixed-position
panel/blocker is invisible to this same "freshness" machinery today.

This is the one deliberate exception to this suite's "no browser, no
network" convention (see pytest.ini's unit/integration marker
descriptions): the bug is a genuine browser CSS/DOM behavior quirk that no
FakePlaywrightPage script router can simulate without reimplementing a
browser's CSS engine. Every fixture here is a local, offline
page.set_content() snippet — never a live site — and every check
evaluates the ACTUAL production JS strings (overlay_guard._VISIBLE_FN and
friends), never a reimplementation of them, so these tests exercise
exactly what ships. Marked `browser` (registered in pytest.ini) so a CI
job without Playwright's browser binaries installed can exclude this file
with `-m "not browser"`; the fixture below skips gracefully if Chromium
isn't available rather than erroring the whole run.
"""
from __future__ import annotations

import time

import pytest

from discovery import overlay_guard
from tests.conftest import FakeLogger

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def browser():
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        pytest.skip(f"playwright not importable: {exc}")
    pw = sync_playwright().start()
    try:
        b = pw.chromium.launch(headless=True)
    except Exception as exc:
        pw.stop()
        pytest.skip(f"Chromium browser binary not available: {exc}")
        return
    yield b
    b.close()
    pw.stop()


@pytest.fixture
def page(browser):
    pg = browser.new_page()
    yield pg
    pg.close()


def _visible(pg, selector: str) -> bool:
    """Evaluate the REAL production visible() (overlay_guard._VISIBLE_FN)
    against one element — the same helper every affected call site shares,
    not a reimplementation of it."""
    js = "(sel) => {" + overlay_guard._VISIBLE_FN + "return visible(document.querySelector(sel));}"
    return pg.evaluate(js, selector)


# ── visible() itself ─────────────────────────────────────────────────────

def test_visible_true_for_fixed_position_rendered_element(page):
    page.set_content(
        "<div id='w' style='position:fixed;top:0;left:0;width:50px;"
        "height:50px;background:red;'>x</div>"
    )
    assert _visible(page, "#w") is True


def test_visible_true_for_absolute_position_rendered_element(page):
    page.set_content(
        "<div style='position:relative;width:200px;height:200px;'>"
        "<div id='w' style='position:absolute;top:0;left:0;width:50px;"
        "height:50px;background:red;'>x</div></div>"
    )
    assert _visible(page, "#w") is True


@pytest.mark.parametrize("style", [
    "position:fixed;top:0;left:0;width:50px;height:50px;display:none;",
    "position:fixed;top:0;left:0;width:50px;height:50px;visibility:hidden;",
    "position:fixed;top:0;left:0;width:50px;height:50px;opacity:0;",
    "position:fixed;top:0;left:0;width:0;height:0;",
], ids=["display-none", "visibility-hidden", "opacity-zero", "zero-size"])
def test_visible_false_for_hidden_fixed_element(page, style):
    page.set_content(f"<div id='w' style='{style}'>x</div>")
    assert _visible(page, "#w") is False


def test_visible_false_for_display_none_static_element_unchanged(page):
    """Sanity: the ordinary, non-fixed case must be completely untouched."""
    page.set_content("<div id='w' style='display:none;'>x</div>")
    assert _visible(page, "#w") is False


# ── mark_visible_baseline() ──────────────────────────────────────────────

def test_mark_visible_baseline_marks_fixed_wrapper_and_its_child(page):
    """Reproduces the confirmed production structure: a position:absolute
    leaf nested inside a position:fixed wrapper (the site's own
    '.next-tab-btn > span' shape). Without the fix, reliablyVisible()
    resolves to visible() on the FIXED wrapper, which incorrectly reports
    false — neither the wrapper nor its child is ever marked pre-existing."""
    page.set_content(
        "<div id='wrapper' style='position:fixed;top:0;left:0;width:100px;"
        "height:40px;'><span id='leaf' style='position:absolute;'>"
        "Go to Customise</span></div>"
    )
    overlay_guard.mark_visible_baseline(page)
    marked_wrapper = page.evaluate(
        "() => document.getElementById('wrapper').hasAttribute('data-ucip-preexisting')")
    marked_leaf = page.evaluate(
        "() => document.getElementById('leaf').hasAttribute('data-ucip-preexisting')")
    assert marked_wrapper is True
    assert marked_leaf is True


# ── _count_new_visible() ─────────────────────────────────────────────────

def test_count_new_visible_zero_for_persistent_fixed_wrapper(page):
    """The confirmed false positive: a permanently-present fixed-wrapper
    element must read as zero dirt after baseline marking, not stay stuck
    at 1 forever."""
    page.set_content(
        "<div id='wrapper' style='position:fixed;top:0;left:0;width:100px;"
        "height:40px;'><span id='leaf' style='position:absolute;'>"
        "Go to Customise</span></div>"
    )
    overlay_guard.mark_visible_baseline(page)
    assert overlay_guard._count_new_visible(page) == 0


def test_count_new_visible_still_detects_genuine_new_fixed_element(page):
    """Regression guard in the OTHER direction: a genuinely NEW
    position:fixed element appearing after baseline must still be
    detected as dirty — proves the fix closes a false-negative blind spot
    rather than opening a new false-positive one."""
    page.set_content("<div id='existing'>ok</div>")
    overlay_guard.mark_visible_baseline(page)
    page.evaluate(
        "() => { const d = document.createElement('div'); d.id = 'new-fixed'; "
        "d.style.position = 'fixed'; d.style.top='0'; d.style.left='0'; "
        "d.style.width='50px'; d.style.height='50px'; "
        "document.body.appendChild(d); }"
    )
    assert overlay_guard._count_new_visible(page) == 1


def test_count_new_visible_still_detects_genuine_new_absolute_element(page):
    """Same as above for position:absolute — must remain unaffected by
    the fix (already worked correctly before it)."""
    page.set_content("<div id='existing' style='position:relative;'>ok</div>")
    overlay_guard.mark_visible_baseline(page)
    page.evaluate(
        "() => { const d = document.createElement('div'); d.id = 'new-abs'; "
        "d.style.position = 'absolute'; d.style.top='0'; d.style.left='0'; "
        "d.style.width='50px'; d.style.height='50px'; "
        "document.querySelector('#existing').appendChild(d); }"
    )
    assert overlay_guard._count_new_visible(page) == 1


# ── confirm_ui_clean() ───────────────────────────────────────────────────

def test_confirm_ui_clean_settles_immediately_with_persistent_fixed_wrapper(page):
    """The exact production stall this investigation traced: without the
    fix this burns its full poll ceiling and returns False; with the fix
    it must return True almost immediately."""
    page.set_content(
        "<div id='wrapper' style='position:fixed;top:0;left:0;width:100px;"
        "height:40px;'><span id='leaf' style='position:absolute;'>"
        "Go to Customise</span></div>"
    )
    overlay_guard.mark_visible_baseline(page)
    t0 = time.perf_counter()
    clean = overlay_guard.confirm_ui_clean(page, FakeLogger(), timeout=2.0, poll=0.1)
    elapsed = time.perf_counter() - t0
    assert clean is True
    assert elapsed < 1.0, f"took {elapsed:.2f}s — should settle almost immediately, not stall"


# ── dismiss_new_panel() ──────────────────────────────────────────────────

def test_dismiss_new_panel_finds_and_closes_new_fixed_popover(page):
    """A genuinely new, position:fixed popover with its own close control
    must now be found and dismissed — pre-fix, reliablyVisible() never
    includes a fixed-positioned panel in `fresh` at all, so this call
    returns None unconditionally regardless of the close control."""
    page.set_content("<div id='existing'>ok</div>")
    overlay_guard.mark_visible_baseline(page)
    page.evaluate(
        "() => { document.body.insertAdjacentHTML('beforeend', "
        "'<div id=\"popover\" style=\"position:fixed;top:0;left:0;"
        "width:200px;height:100px;\">"
        "<button class=\"close\" onclick=\"document.getElementById(&quot;popover&quot;).remove()\">"
        "x</button>Hello</div>'); }"
    )
    result = overlay_guard.dismiss_new_panel(page, FakeLogger())
    assert result == "close-control"
    still_present = page.evaluate("() => document.getElementById('popover') !== null")
    assert still_present is False


# ── find_floating_panel() ────────────────────────────────────────────────

def test_find_floating_panel_detects_new_fixed_panel(page):
    """A newly-appeared position:fixed panel must be found and tagged —
    pre-fix, reliablyVisible() excludes it from `fresh` entirely, so this
    always returns False regardless of the panel's real presence.

    find_floating_panel() tags the ANCESTOR of a newly-visible seed
    element (it walks up from seed.parentElement), so the panel needs a
    real child node — matching every actual tour panel's shape (caption
    text lives inside the panel, never as the panel's own bare text)."""
    page.set_content("<div id='existing'>ok</div>")
    overlay_guard.mark_visible_baseline(page)
    page.evaluate(
        "() => { document.body.insertAdjacentHTML('beforeend', "
        "'<div id=\"tour\" style=\"position:fixed;top:0;left:0;"
        "width:200px;height:100px;\"><span>Step 1 of 3</span></div>'); }"
    )
    found = overlay_guard.find_floating_panel(page)
    assert found is True
    tagged = page.evaluate(
        "() => document.getElementById('tour').hasAttribute('data-ucip-tour-panel')")
    assert tagged is True


# ── step_tour_panel() ────────────────────────────────────────────────────

def test_step_tour_panel_finds_fixed_position_next_button(page):
    """A tour's own next-step control, itself position:fixed, must be
    findable via isIconish()'s visible() check — pre-fix it's always
    excluded as 'invisible', so stepping silently reports advanced=False
    even though a real, clickable next button is on screen."""
    page.set_content(
        "<div id='tour' data-ucip-tour-panel style='position:relative;"
        "width:300px;height:100px;'>Step 1 caption text"
        "<button class='next' style='position:fixed;top:10px;right:10px;"
        "width:24px;height:24px;'><svg></svg></button></div>"
    )
    result = overlay_guard.step_tour_panel(page)
    assert result is not None
    assert result["advanced"] is True
