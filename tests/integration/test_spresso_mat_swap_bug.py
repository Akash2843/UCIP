"""EXECUTABLE BUG REPORT — S-Presso carpet-mat swap is a silent no-op.

Finding (2026-07-15, production www.marutisuzuki.com/arena/configurator/
s-presso, variant VXI PLUS AGS): the carpet mats are a mutually-exclusive
accessory group, and once ANY mat is added, clicking Add on any OTHER mat
does nothing at all — zero engine calls (verified by wrapping all ~114
window.ONE3D methods with diagnostics/function_tracer.py), no removal of
the current mat, no UI state change, no console error. The 3D engine
itself is healthy: driven directly, addAccessory() resolves 'Accessory
Loaded' and the mat visibly renders. The defect is entirely in the site's
click-handler swap branch. Cross-group adds (e.g. Door Visor after a mat)
work fine, and any mat works when it is the FIRST add — the no-op is
strictly the within-group swap.

This test automates that exact repro:
  1. open Customise -> accessories panel,
  2. click the first mat  -> assert the tracer saw addAccessory(...),
  3. click a second mat   -> assert the tracer saw NOTHING (the bug).

Semantics: GREEN means the bug still reproduces — this is a bug report,
not a feature test. When the UI team fixes the swap, step 3's assertion
fails with 'BUG NO LONGER REPRODUCES'; at that point invert the final
assertion so this file becomes a permanent swap-works regression guard.

Run modes
---------
Standalone (for the UI team):
    python tests/integration/test_spresso_mat_swap_bug.py [optional-url]
    exit 0 = bug reproduced;  exit 2 = bug NOT reproduced (fixed?);
    exit 1 = environment problem (page/engine/panel never became ready).

Pytest (excluded from the default suite; opt in explicitly):
    set UCIP_LIVE=1 && python -m pytest tests/integration/test_spresso_mat_swap_bug.py -s
Override the target URL with UCIP_MAT_SWAP_URL (e.g. the stage/UAT
environment) — the flow is identical.
"""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest
from playwright.sync_api import Error as PlaywrightError

from diagnostics import console_harvester, function_tracer
from pages.accessories_page import AccessoriesPage
from pages.variant_page import VariantPage
from runner.browser_manager import BrowserManager
from utils.logger import AutoLogger

DEFAULT_URL = "https://www.marutisuzuki.com/arena/configurator/s-presso"
FIRST_MAT = "Standard Carpet Mat"
SECOND_MAT = "Deluxe Carpet Mat"
_MAT_RX = re.compile(r"mat|carpet", re.I)

_ENGINE_WAIT_S = 90
_SETTLE_S = 7.0

pytestmark = pytest.mark.skipif(
    os.environ.get("UCIP_LIVE") != "1",
    reason="live-browser bug reproducer — opt in with UCIP_LIVE=1 "
           "(or run standalone: python tests/integration/test_spresso_mat_swap_bug.py)",
)


class EnvironmentNotReady(RuntimeError):
    """The live site/engine/panel never reached the state the repro needs —
    an environment problem, distinct from both 'bug reproduced' and
    'bug fixed'."""


# ── Page helpers (selectors proven live in the 2026-07-15 investigation) ─────
def _wait_engine(driver) -> None:
    deadline = time.time() + _ENGINE_WAIT_S
    while time.time() < deadline:
        try:
            n = driver.evaluate(
                "() => (typeof window.ONE3D !== 'undefined') "
                "? Object.keys(window.ONE3D.AccList || {}).length : -1;")
            if isinstance(n, int) and n > 0:
                time.sleep(3)  # settle: AccList populates just before interactivity
                return
        except PlaywrightError as exc:
            raise EnvironmentNotReady(
                f"browser died while waiting for the engine: "
                f"{str(exc).splitlines()[0]}") from exc
        time.sleep(4)
    raise EnvironmentNotReady(
        f"window.ONE3D.AccList never populated within {_ENGINE_WAIT_S}s")


def _panel_headings(driver) -> list:
    return driver.evaluate(
        "() => [...document.querySelectorAll('.accessory-heading')].map("
        "h => (h.innerText || '').trim());") or []


def _pick_two_mats(driver) -> tuple:
    """The named mats when present; otherwise the first two mat-like items
    (site copy can change without invalidating the repro)."""
    headings = _panel_headings(driver)
    if not any(_MAT_RX.search(h) for h in headings):
        driver.evaluate(
            "() => { const b = document.querySelector('button.load-more-button');"
            "if (b) b.click(); }")
        time.sleep(3)
        headings = _panel_headings(driver)

    mats, seen = [], set()
    for h in headings:
        if _MAT_RX.search(h) and h not in seen:
            seen.add(h)
            mats.append(h)
    if len(mats) < 2:
        raise EnvironmentNotReady(
            f"need >=2 mat items to demonstrate the swap; panel had: {headings}")
    first = FIRST_MAT if FIRST_MAT in mats else mats[0]
    second = SECOND_MAT if (SECOND_MAT in mats and SECOND_MAT != first) else \
        next(m for m in mats if m != first)
    return first, second


def _click_add(driver, item_name: str) -> None:
    driver.evaluate(r"""
    ([target]) => {
    const item = [...document.querySelectorAll('.accessory-item')].find(it => {
        const h = it.querySelector('.accessory-heading');
        return h && (h.innerText || '').trim() === target;
    });
    if (!item) throw new Error('accessory item not found: ' + target);
    item.scrollIntoView({block: 'center'});
    const btn = item.querySelector('button.accessory-action');
    if (!btn) throw new Error('no Add button on: ' + target);
    btn.click();
    }
    """, [item_name])


def _ui_shows_added(driver, item_name: str):
    return driver.evaluate(r"""
    ([target]) => {
    const item = [...document.querySelectorAll('.accessory-item')].find(it => {
        const h = it.querySelector('.accessory-heading');
        return h && (h.innerText || '').trim() === target;
    });
    if (!item) return null;
    return !!item.querySelector('button.count-action');
    }
    """, [item_name])


def _traced_click(driver, item_name: str) -> list:
    try:
        return function_tracer.trace(
            driver, lambda: _click_add(driver, item_name), settle_s=_SETTLE_S)
    finally:
        function_tracer.uninstall(driver)


# ── The reproducer ───────────────────────────────────────────────────────────
def run_repro(url: str) -> dict:
    """Drives the full repro. Returns the evidence dict on success (bug
    reproduced). Raises AssertionError when the site's behaviour deviates
    from the documented bug, EnvironmentNotReady on setup problems."""
    logger = AutoLogger("UCIP")
    mgr = BrowserManager(logger)
    driver, browser_id = mgr.create_driver("MatSwapRepro")
    # Selenium's set_script_timeout() had no Playwright equivalent (evaluate()
    # takes no timeout parameter) and was only ever a defensive guard-rail
    # here, not load-bearing for the repro itself — dropped, not replaced.
    try:
        print(f"\n[repro] navigating: {url}")
        driver.goto(url)
        _wait_engine(driver)

        vp = VariantPage(driver, logger)
        ap = AccessoriesPage(driver, logger)
        if not vp.click_customise():
            raise EnvironmentNotReady("Customise tab not found")
        time.sleep(2)
        if not ap.open_panel():
            raise EnvironmentNotReady("accessories panel did not open")
        time.sleep(2)

        first, second = _pick_two_mats(driver)
        print(f"[repro] mats under test: first={first!r}  second={second!r}")

        # ── Step 1: first mat MUST reach the engine ──────────────────────
        console_harvester.harvest(driver)
        first_calls = function_tracer.format_calls(_traced_click(driver, first))
        first_added = _ui_shows_added(driver, first)
        print(f"[repro] first click engine calls: {first_calls}")
        print(f"[repro] first item UI shows added: {first_added}")
        assert any(c.startswith("addAccessory(") for c in first_calls), (
            "PRECONDITION FAILED: the FIRST mat add never reached the engine "
            f"(calls: {first_calls}). That is a different/worse failure than "
            "the documented swap bug — investigate before using this repro."
        )

        # ── Step 2: the swap click — the documented silent no-op ────────
        second_calls = function_tracer.format_calls(_traced_click(driver, second))
        second_added = _ui_shows_added(driver, second)
        evidence = console_harvester.severe_evidence(driver, limit=5)
        print(f"[repro] SWAP click engine calls: {second_calls or 'NONE'}")
        print(f"[repro] second item UI shows added: {second_added}")
        print(f"[repro] console errors during swap: "
              f"{[e['message'][:80] for e in evidence] or 'none'}")

        assert second_calls == [], (
            "BUG NO LONGER REPRODUCES: the swap click DID reach the engine "
            f"({second_calls}). If the UI team shipped the fix, invert this "
            "assertion to turn the reproducer into a permanent regression "
            "guard for the mat-swap flow."
        )

        print("\n[repro] BUG REPRODUCED: second mat's Add click produced "
              "ZERO engine calls — the swap is a silent no-op.")
        return {
            "url": url,
            "first_mat": first, "first_calls": first_calls,
            "first_ui_added": first_added,
            "second_mat": second, "second_calls": second_calls,
            "second_ui_added": second_added,
            "console_during_swap": evidence,
        }
    finally:
        try:
            mgr.quit_driver(driver, label="MatSwapRepro", browser_id=browser_id)
        except Exception:
            pass


# ── Pytest entry point ───────────────────────────────────────────────────────
def test_mat_swap_second_click_is_silent_noop():
    url = os.environ.get("UCIP_MAT_SWAP_URL", DEFAULT_URL)
    try:
        run_repro(url)
    except EnvironmentNotReady as exc:
        pytest.skip(f"environment not ready, repro not attempted: {exc}")


# ── Standalone entry point (the dev-team runner) ─────────────────────────────
if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    target = sys.argv[1] if len(sys.argv) > 1 else \
        os.environ.get("UCIP_MAT_SWAP_URL", DEFAULT_URL)
    try:
        run_repro(target)
        print("\nEXIT 0 — bug reproduced (executable bug report is still valid).")
        sys.exit(0)
    except EnvironmentNotReady as exc:
        print(f"\nEXIT 1 — environment problem, repro not attempted: {exc}")
        sys.exit(1)
    except AssertionError as exc:
        print(f"\nEXIT 2 — {exc}")
        sys.exit(2)
