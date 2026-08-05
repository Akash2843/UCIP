"""Regression tests — Phase 1 toggle-family event-driven wait optimization
(2026-08), pages/_toggle_mixin.py.

Investigation (live-measured against the real production site) found the
ON/OFF class+tooltip state flips in single-digit-to-double-digit
milliseconds, while validate_toggle() unconditionally burned 3.3s of fixed
`time.sleep()` per click (0.8s scroll-settle + 2.5s animation-wait) before
its own already-correct SmartWait.for_custom() poll ever got to look. The
fix removes both fixed sleeps; the poll itself, its condition, and its
_STATE_CONFIRM_TIMEOUT ceiling (4s) are untouched, so a genuinely slow site
still gets the exact same patience — only the guaranteed dead time in
front of it is gone.

Deliberately NOT reusing tests/unit/test_toggle_mixin.py's autouse `_fast`
fixture (that fixture shrinks _STATE_CONFIRM_TIMEOUT and neutralises
BasePage's sleep specifically so ITS OWN fallback/timeout-path tests don't
wait out a real 4s deadline) — these tests need the REAL, unmodified
timeout and REAL, unpatched time.sleep to prove the fixed sleeps are
actually gone, not merely mocked out.
"""
from __future__ import annotations

import time as real_time_module

import pytest

from pages import _toggle_mixin as toggle_mixin_module
from pages.doors_page import DoorsPage
from pages.windows_page import WindowsPage
from pages.orvm_page import ORVMPage
from pages.lights_page import LightsPage
from pages.wheels_page import WheelsPage
from pages.hotspots_page import HotspotsPage

from tests.conftest import FakeLogger
from tests.unit.test_toggle_mixin import _ToggleWorld, _page

# Generous relative to the fake driver's actual (millisecond-scale) cost,
# but nowhere near the >= 6.6s a single validate_toggle() call would take
# if either of the two removed 3.3s-per-click fixed-sleep pairs were still
# present and un-mocked — a wide margin against CI jitter while still
# being a decisive, order-of-magnitude proof.
_MAX_EXPECTED_WALL_CLOCK_S = 1.0

_PAGE_CLASSES = [
    (DoorsPage, "button.interaction__doors-btn", "Close Door", "Open Door"),
    (WindowsPage, "button.interaction__windows-btn", "Close Window", "Open Window"),
    (ORVMPage, "button.interaction__orvms-btn", "Open Orvm", "Close Orvm"),
    (LightsPage, "button.interaction__lights-btn", "Turn Off Lights", "Turn On Lights"),
    (WheelsPage, "button.interaction__wheels-btn", "Align Wheel", "Turn Wheel"),
    (HotspotsPage, "button.interaction__hotspot-btn", "Hotspot ON/OFF", "Hotspot ON/OFF"),
]


# ── The safety ceiling itself must be untouched ──────────────────────────────
def test_state_confirm_timeout_ceiling_is_unchanged():
    """The poll's own patience budget for a genuinely slow site must stay
    exactly what it was — this optimization removes dead time in FRONT of
    the poll, never shortens the poll's own ceiling."""
    assert toggle_mixin_module._STATE_CONFIRM_TIMEOUT == 4


# ── Wall-clock proof (no time.sleep mocking at all) ──────────────────────────
@pytest.mark.parametrize("page_cls,css,on_tooltip,off_tooltip", _PAGE_CLASSES)
def test_validate_toggle_completes_without_real_sleep_wall_clock(
    page_cls, css, on_tooltip, off_tooltip,
):
    """Real wall-clock timing, real (unmodified) _STATE_CONFIRM_TIMEOUT,
    real (unpatched) time.sleep. Before this optimization, a single
    validate_toggle() call here would take at least 6.6s (2 clicks x
    (0.8s scroll-settle + 2.5s animation-wait)) regardless of how fast the
    fake driver itself responds — this proves that floor is gone."""
    world = _ToggleWorld(on_tooltip, off_tooltip, initial_active=False)
    page = page_cls(world.driver(css=css), FakeLogger())

    t0 = real_time_module.perf_counter()
    result = page.validate(variant="V1")
    elapsed = real_time_module.perf_counter() - t0

    assert result == {"on": True, "off": True}
    assert elapsed < _MAX_EXPECTED_WALL_CLOCK_S, (
        f"{page_cls.__name__}.validate() took {elapsed:.2f}s — "
        f"a fixed sleep appears to have regressed back in"
    )


# ── Zero real time.sleep() calls during a successful run ────────────────────
def test_validate_toggle_never_calls_time_sleep_on_success(monkeypatch):
    """Deterministic, machine-independent companion to the wall-clock test
    above: patches the REAL time.sleep (used process-wide, including by
    utils.waits.SmartWait.for_custom's own poll loop) to record every call,
    then asserts it is never invoked at all — the fake element's state
    change is synchronous, so for_custom's condition matches on its very
    first, un-slept check."""
    calls = []
    monkeypatch.setattr(real_time_module, "sleep", lambda s: calls.append(s))

    world = _ToggleWorld("Close Door", "Open Door", initial_active=False)
    page = _page(world.driver())

    result = page.validate_toggle("DOORS", ".toggle-btn", off_tooltip="Open Door", on_tooltip="Close Door")

    assert result == {"on": True, "off": True}
    assert calls == [], f"time.sleep() was called with: {calls}"


# ── The removed import must actually be gone (guards against a partial revert) ──
def test_toggle_mixin_module_no_longer_imports_time():
    assert not hasattr(toggle_mixin_module, "time"), (
        "pages/_toggle_mixin.py should have no remaining use for the time "
        "module now that both fixed sleeps are removed"
    )
