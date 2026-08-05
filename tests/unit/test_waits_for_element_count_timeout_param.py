"""Regression tests — Multiple-Click/Execution-Flow investigation (2026-08),
utils/waits.py::SmartWait.for_element_count().

Investigation finding (report "Issue 3"): every other polling wait on
SmartWait (for_custom, for_visibility, for_clickable, ...) accepts a
per-call timeout override; for_element_count() didn't, so every caller
(color_page.py, variant_page.py, accessories_page.py) was unconditionally
stuck with the shared instance default (30s) — live-reproduced as a
genuine 30s stall when a caller's condition was never met (see
investigation report's live-measurement section).

Purely additive: timeout=None (the default) preserves the exact previous
behavior (falls back to self._timeout) for every existing caller, none of
which currently pass this argument.
"""
from __future__ import annotations

import time as real_time_module

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from utils.waits import SmartWait

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage


def test_for_element_count_succeeds_immediately_when_count_already_satisfied():
    driver = FakePlaywrightPage(elements={".card": [FakePlaywrightElement()] * 3})
    wait = SmartWait(driver, timeout=30)

    t0 = real_time_module.perf_counter()
    result = wait.for_element_count(".card", min_count=2)
    elapsed = real_time_module.perf_counter() - t0

    assert result is True
    assert elapsed < 0.3


def test_for_element_count_default_behavior_unchanged_without_timeout_arg():
    """Backward compatibility: calling with no timeout argument still uses
    the instance's own default (self._timeout) — the exact pre-existing
    signature and behavior every current caller relies on."""
    driver = FakePlaywrightPage(elements={})  # selector never matches
    wait = SmartWait(driver, timeout=1)  # instance default = 1s

    t0 = real_time_module.perf_counter()
    with pytest.raises(PlaywrightTimeoutError):
        wait.for_element_count(".card", min_count=1)
    elapsed = real_time_module.perf_counter() - t0

    assert 0.9 <= elapsed <= 1.5, (
        f"for_element_count() with no explicit timeout took {elapsed:.2f}s "
        f"— expected to use the instance default (1s), not some other value"
    )


def test_for_element_count_respects_an_explicit_per_call_timeout_override():
    """The new capability: a caller can now ask for a shorter (or longer)
    ceiling than the instance default, exactly like for_custom/for_visibility
    /for_clickable already allow."""
    driver = FakePlaywrightPage(elements={})  # selector never matches
    wait = SmartWait(driver, timeout=30)  # instance default = 30s

    t0 = real_time_module.perf_counter()
    with pytest.raises(PlaywrightTimeoutError):
        wait.for_element_count(".card", min_count=1, timeout=1)
    elapsed = real_time_module.perf_counter() - t0

    assert 0.9 <= elapsed <= 1.5, (
        f"for_element_count() with an explicit timeout=1 took {elapsed:.2f}s "
        f"— expected to honor the override rather than the 30s instance "
        f"default"
    )
