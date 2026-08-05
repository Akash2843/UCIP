"""
tests/conftest.py — shared fixtures and fakes for the UCIP test suite.

Design rules:
  * No real browser, no network, no Tkinter — everything driver-shaped is
    faked, so the suite runs in seconds and in CI.
  * The real config/config.json is read (Settings is a singleton) but tests
    never call save(); any in-memory set() is restored by the fixture that
    made it.
  * FakeLogger implements AutoLogger's full call surface so production code
    never needs test-only branches.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Make the project root importable regardless of pytest invocation dir.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest


# ── Fakes ────────────────────────────────────────────────────────────────────
class FakeLogger:
    """Records every call; API-compatible with utils.logger.AutoLogger."""

    def __init__(self) -> None:
        self.records = []  # (level, message)

    def _rec(self, level, msg):
        self.records.append((level, str(msg)))

    def info(self, msg, **kw):     self._rec("INFO", msg)
    def warning(self, msg, **kw):  self._rec("WARNING", msg)
    def error(self, msg, **kw):    self._rec("ERROR", msg)
    def critical(self, msg, **kw): self._rec("CRITICAL", msg)
    def debug(self, msg, **kw):    self._rec("DEBUG", msg)
    def pass_(self, msg, **kw):    self._rec("PASS", msg)

    def fail(self, msg, reason="", **kw):
        self._rec("FAIL", f"{msg} {reason}".strip())

    def warn_(self, msg, reason="", **kw):
        # Recorded under its own level ("CHECK_WARNING"), mirroring
        # utils.logger.AutoLogger.warn_()'s distinct _WARN_RESULT_LEVEL —
        # keeps it distinguishable from plain .warning() calls via
        # .messages("CHECK_WARNING").
        self._rec("CHECK_WARNING", f"WARNING  ⚠  {msg} {reason}".strip())

    def skip(self, msg, reason="", **kw):
        self._rec("SKIP", f"{msg} {reason}".strip())

    def section(self, msg, **kw):  self._rec("SECTION", msg)
    def timing(self, msg, seconds=0.0, **kw): self._rec("TIMING", msg)
    def set_context(self, **kw):   pass
    def clear_context(self) -> None: pass

    def messages(self, level=None):
        return [m for lvl, m in self.records if level is None or lvl == level]


class FakeElement:
    def __init__(self, text="", attrs=None, displayed=True, enabled=True):
        self._text = text
        self.attrs = dict(attrs or {})
        self._displayed = displayed
        self._enabled = enabled
        self.clicks = 0

    def is_displayed(self):
        return self._displayed

    def is_enabled(self):
        return self._enabled

    def get_attribute(self, name):
        if name == "innerText":
            return self._text
        return self.attrs.get(name)

    def click(self):
        self.clicks += 1


class FakeDriver:
    """Selector-table + script-router WebDriver stand-in.

    `elements` maps a selector string (CSS or XPath alike) to a list of
    FakeElements. `script_router(script, *args)` decides what
    execute_script returns; raising inside the router simulates a JS error.
    """

    def __init__(self, elements=None, script_router=None,
                 url="https://example.com/configurator", title="Example Configurator"):
        self.elements = dict(elements or {})
        self.script_router = script_router or (lambda script, *args: None)
        self.current_url = url
        self.title = title
        self.script_calls = []

    def find_elements(self, by, sel):
        return list(self.elements.get(sel, []))

    def execute_script(self, script, *args):
        self.script_calls.append((script, args))
        return self.script_router(script, *args)

    def get_log(self, kind):
        return []

    def get(self, url):
        self.current_url = url

    def refresh(self):
        pass


class FakePlaywrightElement:
    """Minimal Playwright ElementHandle stand-in, for tests exercising
    Playwright-migrated code (utils/waits.py onward). Selenium's FakeElement
    stays above, unchanged, for the not-yet-migrated files that still need
    it — this is additive, not a replacement."""

    def __init__(self, text="", attrs=None, displayed=True, enabled=True):
        self._text = text
        self.attrs = dict(attrs or {})
        self._displayed = displayed
        self._enabled = enabled
        self.clicks = 0

    def is_visible(self):
        return self._displayed

    def is_enabled(self):
        return self._enabled

    def get_attribute(self, name):
        return self.attrs.get(name)

    def text_content(self):
        return self._text

    def click(self):
        self.clicks += 1


class FakeJSHandle:
    """Minimal Playwright JSHandle stand-in for evaluate_handle()-based call
    sites -- additive alongside FakePlaywrightElement/FakePlaywrightPage, for
    the handful of payloads (pages/compare_page.py's ElementHandle-return
    sites) that must return a reusable element/array-of-elements reference
    rather than a JSON-only value the way plain evaluate() does. Wraps
    whatever script_router returned so tests can chain .as_element() /
    .evaluate() / .evaluate_handle() the same shape real Playwright's
    JSHandle does."""

    def __init__(self, value):
        self._value = value

    def as_element(self):
        return self._value if isinstance(self._value, FakePlaywrightElement) else None

    def evaluate(self, script, arg=None):
        if isinstance(self._value, (list, tuple)):
            return len(self._value)
        return None

    def evaluate_handle(self, script, arg=None):
        if isinstance(self._value, (list, tuple)) and isinstance(arg, int) and 0 <= arg < len(self._value):
            return FakeJSHandle(self._value[arg])
        return FakeJSHandle(None)


class FakePlaywrightPage:
    """Selector-table + script-router Playwright Page stand-in.

    Mirrors FakeDriver's shape (`elements` maps a selector string to a list
    of FakePlaywrightElements; `script_router(script, arg)` decides what
    evaluate() returns) for tests exercising Playwright-migrated code.
    """

    def __init__(self, elements=None, script_router=None, load_state_router=None,
                 url="https://example.com/configurator", title="Example Configurator"):
        self.elements = dict(elements or {})
        self.script_router = script_router or (lambda script, arg=None: None)
        self.load_state_router = load_state_router
        self.url = url
        self._title = title
        self.script_calls = []
        self._ucip_console_log = []

    def query_selector_all(self, sel):
        return list(self.elements.get(sel, []))

    def query_selector(self, sel):
        els = self.elements.get(sel, [])
        return els[0] if els else None

    def wait_for_selector(self, sel, state="visible", timeout=None):
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        el = self.query_selector(sel)
        if el is None:
            raise PlaywrightTimeoutError(f"no element for {sel!r}")
        return el

    def evaluate(self, script, arg=None):
        self.script_calls.append((script, arg))
        return self.script_router(script, arg)

    def evaluate_handle(self, script, arg=None):
        self.script_calls.append((script, arg))
        return FakeJSHandle(self.script_router(script, arg))

    def wait_for_load_state(self, state="load", timeout=None):
        if self.load_state_router is not None:
            self.load_state_router()

    def goto(self, url):
        self.url = url

    def title(self):
        return self._title


# ── Fixtures ─────────────────────────────────────────────────────────────────
@pytest.fixture
def fake_logger():
    return FakeLogger()


@pytest.fixture
def fake_driver():
    return FakeDriver()


@pytest.fixture
def make_driver():
    def _make(**kwargs):
        return FakeDriver(**kwargs)
    return _make


@pytest.fixture
def fast_verification():
    """Shrink VerificationEngine timings via in-memory Settings so tests
    that construct engines internally (api_variant_picker.discover,
    variant_discovery) never wait real-world adaptive windows. Restored
    afterwards; never saved to disk."""
    from config.settings import Settings
    cfg = Settings()
    cfg.set("verification.max_wait", 0.3)
    cfg.set("verification.poll_interval", 0.02)
    cfg.set("verification.idle_window", 0.02)
    yield cfg
    cfg._config.pop("verification", None)


# ── Deferred migration failures (Selenium -> Playwright) ────────────────────
# Every entry here is a test that passed before Phase 1 (Chassis) and now
# fails ONLY because it exercises an inherited SmartWait/BasePage method
# (now Playwright-native) via the Selenium-shaped FakeDriver fixture, against
# a production file that has not migrated yet. Fixing any of these requires
# migrating the named production file, which belongs to a later phase, not
# Phase 1 — see CLAUDE.md's phase order (Chassis -> Launch -> Variant ->
# Discovery -> Feature Pages -> Validators -> Plugins -> Adapters/Execution
# Engine -> Cleanup).
#
# strict=True is deliberate: the moment a listed test starts passing again
# (because its production file was migrated), pytest reports XPASS(strict)
# as a failure — the suite cannot be green again until the corresponding
# entries are removed in that same commit. This is the "reviewed at the
# beginning of the phase" mechanism, enforced, not just documented.
# No entry may be added without the specific blocking file + phase named in
# its reason string.
_DEFERRED_MIGRATION_FAILURES = {
    # discovery/analyzer.py — RESOLVED: converted to Playwright in Phase 4,
    # completing the originally-approved 13-file Phase 4 scope.
    # test_analyze_full_pipeline_with_variant_callback now passes for real
    # (verified via XPASS(strict) before this entry was removed).
    # test_analyze_runtime_api_phase_excludes_hanging_getter,
    # test_analyze_runtime_api_phase_all_getters_healthy, and
    # test_analyze_runtime_api_phase_no_candidates_sets_empty_frozenset were
    # removed entirely (not just unblocked) — they tested
    # _verify_getter_inventory_health(), a discovery-time getter-health
    # pre-pass that called the already-removed verify_getter_health() and
    # has no equivalent in the approved architecture (health is now learned
    # lazily, in-band, during real verification cycles — see
    # discovery/verification.py). Deleting the dead function and its call
    # site was approved explicitly, not a silent scope decision.

    # discovery/variant_discovery.py — RESOLVED: converted to Playwright in
    # Phase 4. All 5 tests now pass for real (verified via XPASS(strict)
    # before these entries were removed, and via explicit VerificationEngine
    # tracing showing a genuinely evidenced CONFIRMED verdict). The
    # SniffContext/adapters/base.py gap documented in variant_discovery.py's
    # discover() itself remains a live, tracked, pre-existing Phase 8
    # dependency — not resolved by this conversion, not a regression it
    # introduces either.

    # discovery/component_classifier.py — RESOLVED: converted to Playwright
    # in Phase 4. test_webgl_runtime_component_only_when_context_present,
    # test_slider_confirmation_promotes_when_confirmed, and
    # test_slider_confirmation_falls_back_when_not_confirmed now pass for
    # real (their own blocking dependencies — webgl/bridge.py+detector.py,
    # slider_confirmation.py — were already converted; only this file's own
    # unconverted state was blocking them). Entries deliberately deleted,
    # not left behind.

    # discovery/api_variant_picker.py — RESOLVED: converted to Playwright in
    # Phase 4. All 3 tests now pass for real (verified via XPASS(strict)
    # before these entries were removed). Fixing this file also surfaced and
    # fixed a latent bug in _ApiWorld's own test fixture (test_verification.py):
    # its "__UCIP_API_SNAPSHOT__" router branch still returned the pre-
    # getter-health-redesign plain values dict instead of verification.py's
    # real {"values": ..., "durations": ...} wrapped shape — masked until
    # now because FakeDriver lacked .evaluate() entirely, so engine.snapshot()
    # never got far enough to hit the mismatch.

    # plugins/validators/colors.py — Phase 7 (Plugins).
    "tests/unit/test_colors_fove_integration.py::test_blind_colors_reconcile_to_fail_and_populate_fove_out":
        "plugins/validators/colors.py not yet migrated (Phase 7/Plugins)",

    # pages/view_page.py — Phase 5 (Feature Pages). plugins/validators/
    # views.py has no Selenium code of its own (never on the ratchet); it
    # only orchestrates ViewPage, so these failures resolve once view_page.py
    # converts.
    "tests/unit/test_views_fove_integration.py::test_blind_views_reconcile_to_fail_and_populate_fove_out":
        "pages/view_page.py not yet migrated (Phase 5/Feature Pages)",
    "tests/unit/test_views_fove_integration.py::test_failed_view_switch_is_not_captured":
        "pages/view_page.py not yet migrated (Phase 5/Feature Pages)",
    "tests/unit/test_views_fove_integration.py::test_run_folds_in_a_fail_when_reconciliation_enabled":
        "pages/view_page.py not yet migrated (Phase 5/Feature Pages)",

    # engines/functional_outcome/state_capture.py — NOT a Selenium-migration
    # blocker at all: this file has zero direct driver calls of its own and
    # needs no conversion. Its dedicated test (and plugins/validators/
    # variants.py's FOVE hook, which constructs StateCapture the same way)
    # still build a pre-Phase-4 FakeDriver and hand it to the now-
    # Playwright-native VerificationEngine, whose .evaluate()-based snapshot
    # the old fake cannot serve. This is a pure test-fixture update (swap
    # FakeDriver -> FakePlaywrightPage), not a production change, but
    # state_capture.py/variants.py were never in the approved Phase 4
    # 13-file list and fall outside the "implement discovery/verification.py
    # only" authorization — deferred pending scope approval rather than
    # fixed silently.
    "tests/unit/test_state_capture.py::test_capture_returns_populated_state":
        "test fixture only (FakeDriver vs FakePlaywrightPage) — engines/functional_outcome/"
        "state_capture.py needs no production change; outside current approved scope",
    "tests/unit/test_state_capture.py::test_capture_includes_api_state_when_inventory_given":
        "test fixture only (FakeDriver vs FakePlaywrightPage) — engines/functional_outcome/"
        "state_capture.py needs no production change; outside current approved scope",
    "tests/unit/test_state_capture.py::test_construct_via_driver_directly_without_injected_engine":
        "test fixture only (FakeDriver vs FakePlaywrightPage) — engines/functional_outcome/"
        "state_capture.py needs no production change; outside current approved scope",
    "tests/unit/test_variants_fove_integration.py::test_failed_selection_still_reports_fail_and_fove_never_runs":
        "test fixture only (FakeDriver vs FakePlaywrightPage) via state_capture.py's "
        "VerificationEngine dependency — plugins/validators/variants.py itself has no "
        "Selenium code; outside current approved scope",
    "tests/unit/test_variants_fove_integration.py::test_capture_order_is_before_then_select_then_after":
        "test fixture only (FakeDriver vs FakePlaywrightPage) via state_capture.py's "
        "VerificationEngine dependency — plugins/validators/variants.py itself has no "
        "Selenium code; outside current approved scope",
    "tests/unit/test_variants_fove_integration.py::test_blind_selection_folds_in_a_fail_when_reconciliation_enabled":
        "test fixture only (FakeDriver vs FakePlaywrightPage) via state_capture.py's "
        "VerificationEngine dependency — plugins/validators/variants.py itself has no "
        "Selenium code; outside current approved scope",
    "tests/unit/test_variants_fove_integration.py::test_legacy_select_and_confirm_surface_still_works":
        "test fixture only (FakeDriver vs FakePlaywrightPage) via state_capture.py's "
        "VerificationEngine dependency — plugins/validators/variants.py itself has no "
        "Selenium code; outside current approved scope",

    # discovery/url_variant_picker.py — RESOLVED: converted to Playwright in
    # Phase 4. All 4 tests now pass for real (verified via XPASS(strict)
    # before these entries were removed, and via explicit VerificationEngine
    # tracing showing a genuinely evidenced CONFIRMED verdict, not a masked
    # degradation).

    # discovery/overlay_guard.py — RESOLVED: converted to Playwright in Phase
    # 4. test_launch_readiness.py::test_configurator_wait_also_waits_out_a_
    # preloader_video now passes for real (verified via XPASS(strict) before
    # this entry was removed) — entry deliberately deleted, not left behind.

    # pages/environment_page.py — RESOLVED: converted to Playwright in Phase 5
    # (Feature Pages). test_stuck_overlay_is_force_cleared_on_timeout now
    # passes for real (verified via XPASS(strict) before this entry was
    # removed) — test_environment_page.py's fakes moved from FakeDriver/
    # FakeElement to the FakePlaywrightPage/FakePlaywrightElement pattern
    # alongside the production rewrite, so BasePage.js() reaches a real
    # .evaluate() and the force-clear call is recorded as it always should
    # have been. Entry deliberately deleted, not left behind.

    # pages/accessories_page.py — RESOLVED: converted to Playwright in Phase 5
    # (Feature Pages). All 33 tests across test_accessories_camera_alignment.py,
    # test_accessories_progress.py, test_accessories_remove_crosscheck.py, and
    # test_accessories_scene_settle.py now pass for real (verified via
    # XPASS(strict) before these entries were removed) — the fakes in those
    # four files were converted from the Selenium-shaped find_element(by, sel)
    # pattern to the FakePlaywrightElement/FakePlaywrightPage pattern
    # (query_selector/query_selector_all/is_visible/text_content) alongside
    # the production rewrite. test_accessories_fove_integration.py needed no
    # changes — it monkeypatches AccessoriesPage.validate_all directly and
    # never exercises the driver's element-lookup surface.
}


def pytest_collection_modifyitems(config, items):
    for item in items:
        reason = _DEFERRED_MIGRATION_FAILURES.get(item.nodeid)
        if reason:
            item.add_marker(pytest.mark.xfail(reason=reason, strict=True))


@pytest.fixture
def variant_results():
    """Canonical mixed result set: 2 PASS, 1 FAIL, 1 SKIP variants plus one
    synthetic once-per-run compare row — the exact shape that exposed
    defects D8 and D11."""
    from runner.execution_engine import VariantResult

    def _mk(name, status, synthetic=False):
        vr = VariantResult(name, browser_id=1, synthetic=synthetic)
        vr.add_module("dom_baseline", status, 0.5,
                      [{"name": "DOM ready state", "status": status}], [])
        vr.finish(status)
        return vr

    return [
        _mk("SIGMA", "PASS"),
        _mk("DELTA", "PASS"),
        _mk("ZETA", "FAIL"),
        _mk("ALPHA", "SKIP"),
        _mk("VARIANT_COMPARE", "SKIP", synthetic=True),
    ]
