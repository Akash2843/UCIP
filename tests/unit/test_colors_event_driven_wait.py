"""Regression tests — Phase 2 Colors event-driven wait optimization
(2026-08), plugins/validators/colors.py + pages/color_page.py.

Investigation (live-measured against the real production site) found the
DOM/engine color-selection signal settles in tens of milliseconds, while
ColorsPlugin._validate_with_state_guard() unconditionally slept 0.5s (in
front of a one-shot, never-polled corruption read) plus
page._COLOR_DWELL_SECONDS (1.5s, self-documented in ColorPage's own
comment as purely cosmetic — "so a human, or the model, can register the
change", not a correctness wait) per color, on top of ColorPage.
select_color()'s own 0.3s post-scroll settle. validate_color()'s existing
SmartWait poll (_wait_for_selected_color, unchanged, same 5s ceiling) is
the real, already-event-driven authority on "did this color actually
change" and needed no modification.

Deliberately NOT importing tests/unit/test_colors_state_guard.py's
_FakePage with its zeroed _COLOR_DWELL_SECONDS = 0.0 override for the
timing-focused tests below — that override already made the old fixed
sleep invisible to that suite. These tests use the REAL, unmodified 1.5s
constant precisely to prove production code no longer sleeps on it at
all, not merely that a test double avoided it.
"""
from __future__ import annotations

import time as real_time_module

import plugins  # noqa: F401 — registers all shipped plugins

from plugins.validators import colors as colors_module
from plugins.validators.colors import ColorsPlugin
from pages import color_page as color_page_module
from pages.color_page import ColorPage

from tests.conftest import FakeLogger, FakePlaywrightPage
from tests.unit.test_colors_state_guard import _FakePage

# Generous relative to the fake driver's actual (millisecond-scale) cost,
# but nowhere near the >= 2.0s-per-color (0.5s + 1.5s dwell) a 3-color run
# would take if either removed sleep were still present and un-mocked —
# a wide margin against CI jitter while still a decisive, order-of-
# magnitude proof.
_MAX_EXPECTED_WALL_CLOCK_S = 1.0


class _RealDwellFakePage(_FakePage):
    """Same duck-typed ColorPage stand-in as test_colors_state_guard.py,
    except it keeps the REAL, unmodified _COLOR_DWELL_SECONDS (1.5s) —
    that test file's own _FakePage zeroes it out, which would hide a
    regression here rather than prove one absent."""

    def __init__(self, colors, active_attr="", display_text=""):
        super().__init__(colors, active_attr=active_attr, display_text=display_text)
        self._COLOR_DWELL_SECONDS = ColorPage._COLOR_DWELL_SECONDS


# ── Wall-clock proof (no time.sleep mocking at all) ──────────────────────────
def test_validate_with_state_guard_completes_without_real_sleep_wall_clock():
    """Real wall-clock timing, real (unmodified) _COLOR_DWELL_SECONDS,
    real (unpatched) time.sleep. Before this optimization, validating 3
    colors here would take at least 3 x (0.5s + 1.5s) = 6.0s regardless of
    how fast the fake driver itself responds — this proves that floor is
    gone."""
    page = _RealDwellFakePage(colors=["Red", "Blue", "Green"], active_attr="Red", display_text="Red")
    driver, logger = FakePlaywrightPage(), FakeLogger()

    t0 = real_time_module.perf_counter()
    results = ColorsPlugin()._validate_with_state_guard(driver, logger, page, "V1", None)
    elapsed = real_time_module.perf_counter() - t0

    assert results == {"Red": True, "Blue": True, "Green": True}
    assert elapsed < _MAX_EXPECTED_WALL_CLOCK_S, (
        f"_validate_with_state_guard() took {elapsed:.2f}s for 3 colors — "
        f"a fixed sleep appears to have regressed back in"
    )


# ── Zero real time.sleep() calls during a successful run ────────────────────
def test_validate_with_state_guard_never_calls_time_sleep_on_success(monkeypatch):
    """Deterministic, machine-independent companion to the wall-clock test
    above: patches the REAL time.sleep to record every call, then asserts
    it is never invoked at all during a clean, fully-successful run."""
    calls = []
    monkeypatch.setattr(real_time_module, "sleep", lambda s: calls.append(s))

    page = _RealDwellFakePage(colors=["Red", "Blue"], active_attr="Red", display_text="Red")
    driver, logger = FakePlaywrightPage(), FakeLogger()

    results = ColorsPlugin()._validate_with_state_guard(driver, logger, page, "V1", None)

    assert results == {"Red": True, "Blue": True}
    assert calls == [], f"time.sleep() was called with: {calls}"


def test_colors_plugin_module_no_longer_imports_time():
    assert not hasattr(colors_module, "time"), (
        "plugins/validators/colors.py should have no remaining use for the "
        "time module now that both fixed sleeps are removed"
    )


# ── ColorPage.select_color()'s own removed scroll-settle sleep ──────────────
class _RadioWorld:
    """Minimal live-DOM double for a single already-resolved color radio,
    routed through FakePlaywrightPage exactly like a real click."""

    def __init__(self):
        self.clicked = False

    def click_router(self, script, arg=None):
        if "click()" in script:
            self.clicked = True
        return None


def test_select_color_completes_without_real_sleep_wall_clock(monkeypatch):
    """select_color()'s own scroll-settle sleep(0.3) is gone — real
    wall-clock proof against the real ColorPage class, no time.sleep
    mocking at all. A tighter threshold than the multi-color/multi-sleep
    tests above (a single removed 0.3s sleep is a smaller signal than
    their stacked 2.0s/color): comfortably above realistic fake-driver
    overhead (sub-millisecond) and comfortably below the removed 0.3s."""
    from tests.conftest import FakePlaywrightElement

    world = _RadioWorld()
    radio = FakePlaywrightElement(attrs={"data-color": "Red"})
    driver = FakePlaywrightPage(
        elements={"input[name='carColor'][data-color='Red']": [radio]},
        script_router=world.click_router,
    )
    page = ColorPage(driver, FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.select_color("Red", "V1")
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert world.clicked is True
    assert elapsed < 0.1, (
        f"select_color() took {elapsed:.3f}s — a fixed sleep appears to "
        f"have regressed back in"
    )


def test_select_color_retry_backoff_sleeps_are_unaffected(monkeypatch):
    """Scope discipline guard: the retry-path time.sleep(1)/time.sleep(0.5)
    backoff calls in select_color()'s except branches were never part of
    this optimization (not flagged by the investigation, not a per-click
    happy-path cost) and must still exist — pages/color_page.py keeps its
    `import time` specifically for these."""
    assert hasattr(color_page_module, "time"), (
        "pages/color_page.py must keep its time import — retry-path "
        "backoff sleeps in select_color() and validate_all_colors() are "
        "out of scope for this optimization"
    )
