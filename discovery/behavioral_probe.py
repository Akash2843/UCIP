"""
discovery/behavioral_probe.py — cheap behavioral confirmation that a
candidate variant/trim picker actually changes vehicle state.

Used only by the generic (non-Nexa) variant-discovery fallback
(discovery/variant_discovery.py) — the trusted Nexa pattern
(pages/variant_page.py) never reaches this. A cluster that merely LOOKS
like a picker (repeated cards/tabs with distinct text) isn't enough per
the "a variant must satisfy multiple conditions" rule: a real variant/trim
option changes the rendered vehicle, its price/spec, or the page title
when selected. This confirms that with the minimum possible signal (one
JS round-trip per click) instead of assuming every click worked.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import List

from playwright.sync_api import Page

_SIGNATURE_JS = r"""
() => ({
    canvases: Array.from(document.querySelectorAll('canvas')).map(c => {
        try { return c.toDataURL('image/jpeg', 0.2).length; }
        catch (e) { return -1; }
    }),
    title: document.title,
    price: (() => {
        const m = (document.body.innerText || '').match(/[₹$€]\s?[\d,]+(\.\d+)?/);
        return m ? m[0] : '';
    })(),
})
"""


@dataclass
class StateSignature:
    canvases: List[int] = field(default_factory=list)
    title: str = ""
    price: str = ""


def capture_state_signature(driver: Page) -> StateSignature:
    """One JS round-trip capturing a cheap, before/after comparable
    fingerprint of vehicle-rendering state. Never raises — a signature that
    can't be read just compares as unchanged (never confirms a variant)."""
    try:
        raw = driver.evaluate(_SIGNATURE_JS) or {}
    except Exception:
        raw = {}
    return StateSignature(
        canvases=raw.get("canvases") or [],
        title=raw.get("title") or "",
        price=raw.get("price") or "",
    )


def signatures_differ(before: StateSignature, after: StateSignature) -> bool:
    return (
        before.canvases != after.canvases
        or before.title != after.title
        or before.price != after.price
    )


def wait_for_change(
    driver: Page, before: StateSignature, max_wait: float = 6.0, interval: float = 0.5
) -> StateSignature:
    """Poll for a state-signature change, returning as soon as one is
    observed instead of always waiting the full window — but tolerating up
    to `max_wait` seconds before giving up, since some candidate actions
    (e.g. a full 3D model/variant swap) legitimately take longer to render
    than a quick toggle animation does. Always returns the last-captured
    signature, changed or not."""
    deadline = time.monotonic() + max_wait
    after = capture_state_signature(driver)
    while not signatures_differ(before, after) and time.monotonic() < deadline:
        time.sleep(interval)
        after = capture_state_signature(driver)
    return after
