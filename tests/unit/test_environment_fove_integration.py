"""Integration tests — plugins/validators/environment.py's additive FOVE
hook (Step 5 of the Functional Outcome roadmap).

Mirrors test_toggles_fove_integration.py's structure. The one real
structural difference: EnvironmentPage exposes only ONE public entry
point (validate_all_environments()) — panel-open/select/verify are all
private, frozen internals, unlike ColorPage's public per-step methods
plugins/validators/colors.py re-orchestrates from outside. So FOVE here
captures exactly one before/after pair around the whole call (scored via
self_consistency.check_pair(), not check_capability()) rather than one
capture per environment — a deliberately coarser, but honest, signal.

EnvironmentPage.validate_all_environments() itself is monkeypatched to a
fast, fixed return (same convention test_toggles_fove_integration.py uses
for DoorsPage.validate()) so these tests isolate exactly the new
integration seam in run(), not EnvironmentPage's own click/wait timing.
"""
from __future__ import annotations

import pytest

from discovery.blueprint import Component
from pages.environment_page import EnvironmentPage
from plugins.validators.environment import EnvironmentPlugin

from tests.conftest import FakeLogger, FakePlaywrightPage


class _World:
    """Channels genuinely differ before vs. after — the ordinary,
    correctly-working case."""

    def __init__(self):
        self.n = 0

    def router(self, script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            self.n += 1
            return {
                "url": f"https://example.com/conf#{self.n}",
                "text": 100 + self.n, "aria": self.n,
                "canvas": f"sig-{self.n}", "dom_shape": f"shape-{self.n}",
                "resources": 10 + self.n * 10, "mutations": 100 * self.n,
            }
        if "__UCIP_API_SNAPSHOT__" in script:
            return None
        return None


class _BlindWorld:
    """Every snapshot is byte-identical — simulates the whole environment
    pass genuinely having no observable effect anywhere."""

    def router(self, script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": "https://example.com/conf", "text": 1, "aria": 1,
                    "canvas": "sig", "dom_shape": "shape", "resources": 10,
                    "mutations": 100}
        if "__UCIP_API_SNAPSHOT__" in script:
            return None
        return None


def _driver(world):
    return FakePlaywrightPage(script_router=world.router)


def _component():
    return Component(kind="environment", source="pattern")


@pytest.fixture(autouse=True)
def _fast_environment_validate(monkeypatch):
    monkeypatch.setattr(
        EnvironmentPage, "validate_all_environments",
        lambda self, variant="": {"day": True, "night": True, "studio": True},
    )
    yield


def _enable_fove(monkeypatch):
    from config.settings import Settings
    monkeypatch.setattr(
        Settings, "get",
        lambda self, key, default=None: True if key == "functional_outcome.enabled" else default,
    )


def _enable_fove_with_reconciliation(monkeypatch):
    from config.settings import Settings

    def _get(self, key, default=None):
        if key in ("functional_outcome.enabled", "functional_outcome.reconciliation_enabled"):
            return True
        return default

    monkeypatch.setattr(Settings, "get", _get)


def _disable_fove(monkeypatch):
    from config.settings import Settings
    monkeypatch.setattr(
        Settings, "get",
        lambda self, key, default=None: False if key == "functional_outcome.enabled" else default,
    )


# ── Non-intrusive: return value unaffected unless a real finding folds in ───
def test_return_value_unaffected_when_fove_disabled(monkeypatch):
    _disable_fove(monkeypatch)
    world = _World()
    result = EnvironmentPlugin().run(_driver(world), FakeLogger(), _component(), "V1", context={})
    assert result == {"day": True, "night": True, "studio": True}


def test_return_value_unaffected_when_fove_enabled_reconciliation_disabled(monkeypatch):
    _enable_fove(monkeypatch)   # observes, but reconciliation stays default off
    world = _BlindWorld()   # even a defect-shaped world must not fold in anything
    result = EnvironmentPlugin().run(_driver(world), FakeLogger(), _component(), "V1", context={})
    assert result == {"day": True, "night": True, "studio": True}


def test_return_value_unaffected_when_fove_raises(monkeypatch):
    _enable_fove_with_reconciliation(monkeypatch)
    monkeypatch.setattr(EnvironmentPlugin, "_fove_after",
                        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("simulated crash")))
    world = _World()
    result = EnvironmentPlugin().run(_driver(world), FakeLogger(), _component(), "V1", context={})
    assert result == {"day": True, "night": True, "studio": True}


def test_run_never_raises_even_when_fove_before_crashes(monkeypatch):
    """The real bug this test caught during implementation: an early
    version called _fove_before() outside run()'s try/except, so a crash
    there (e.g. a broken Settings() lookup, not just a StateCapture
    failure _fove_before already guards internally) would have propagated
    out of run() entirely — a real violation of the "FOVE crash never
    propagates" discipline every other plugin's hook already honors.
    Fixed at the call site in run(), not by loosening this test."""
    _enable_fove_with_reconciliation(monkeypatch)
    monkeypatch.setattr(EnvironmentPlugin, "_fove_before",
                        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    world = _World()
    result = EnvironmentPlugin().run(_driver(world), FakeLogger(), _component(), "V1", context={})
    assert result == {"day": True, "night": True, "studio": True}


# ── Off by default: zero FOVE activity unless explicitly enabled ────────────
def test_fove_disabled_never_calls_verification_engine(monkeypatch):
    _disable_fove(monkeypatch)
    world = _World()
    EnvironmentPlugin().run(_driver(world), FakeLogger(), _component(), "V1", context={})
    assert world.n == 0


def test_fove_before_disabled_returns_none_none(monkeypatch):
    _disable_fove(monkeypatch)
    world = _World()
    capture, before = EnvironmentPlugin()._fove_before(_driver(world), None, FakeLogger())
    assert (capture, before) == (None, None)


# ── Data flow: capture -> self_consistency -> confidence.score -> reconcile ─
def test_blind_environment_pass_reconciles_to_fail(monkeypatch):
    _enable_fove(monkeypatch)
    world = _BlindWorld()
    logger = FakeLogger()
    capture, before = EnvironmentPlugin()._fove_before(_driver(world), None, logger)
    status = EnvironmentPlugin()._fove_after(capture, before, logger, "V1")
    assert status == "FAIL"


def test_distinguishable_environment_pass_produces_no_adverse_status(monkeypatch):
    _enable_fove(monkeypatch)
    world = _World()
    logger = FakeLogger()
    capture, before = EnvironmentPlugin()._fove_before(_driver(world), None, logger)
    status = EnvironmentPlugin()._fove_after(capture, before, logger, "V1")
    assert status in (None, "PASS")


def test_fove_after_with_no_before_state_returns_none():
    assert EnvironmentPlugin()._fove_after(None, None, FakeLogger(), "V1") is None


def test_blind_world_folds_in_a_fail_when_reconciliation_enabled(monkeypatch):
    _enable_fove_with_reconciliation(monkeypatch)
    world = _BlindWorld()
    result = EnvironmentPlugin().run(_driver(world), FakeLogger(), _component(), "V1", context={})
    assert isinstance(result, list)
    assert {"name": "day", "status": "PASS"} in result
    assert {"name": "night", "status": "PASS"} in result
    assert {"name": "studio", "status": "PASS"} in result
    extra = [c for c in result if c["name"] == "environment FUNCTIONAL OUTCOME"]
    assert len(extra) == 1
    assert extra[0]["status"] == "FAIL"


def test_captures_labeled_before_and_after_environment_test(monkeypatch):
    _enable_fove(monkeypatch)
    world = _World()
    logger = FakeLogger()
    capture, before = EnvironmentPlugin()._fove_before(_driver(world), None, logger)
    assert before.label == "before_environment_test"