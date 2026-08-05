"""Integration tests — plugins/validators/colors.py's additive FOVE hook
(Step 5 of the Functional Outcome roadmap).

Mirrors tests/unit/test_toggles_fove_integration.py's structure and the
four requirements it locks: non-intrusive by default, off unless
explicitly enabled, real data flow end to end when enabled, and fault
tolerance. The one real structural difference from toggles.py: colors has
no separate synthetic probe click — every color selection the existing
loop performs is already a real, distinct action, so FOVE here only adds
one labeled state capture per already-happening selection.

Uses the same duck-typed _FakePage convention as
test_colors_state_guard.py, so ColorPage's own click/wait/fuzzy-matching
internals are never re-driven here.
"""
from __future__ import annotations

import plugins  # noqa: F401 — registers all shipped plugins

from discovery.blueprint import Component
from plugins.validators.colors import ColorsPlugin

from tests.conftest import FakeDriver, FakeLogger

from tests.unit.test_colors_state_guard import _FakePage


class _World:
    """Same router convention as test_toggles_fove_integration.py's
    _World/_TracerWorld — channels genuinely differ per snapshot, so a
    real color-to-color state change reads as consistent, not colliding."""

    def __init__(self):
        self.n = 0

    def router(self, script, *args):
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
            return None   # no runtime API inventory in these tests
        return None


class _BlindWorld:
    """Every snapshot is byte-identical — simulates every color selection
    genuinely doing nothing observable, the exact class of defect this
    mechanism exists to catch."""

    def router(self, script, *args):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": "https://example.com/conf", "text": 1, "aria": 1,
                    "canvas": "sig", "dom_shape": "shape", "resources": 10,
                    "mutations": 100}
        if "__UCIP_API_SNAPSHOT__" in script:
            return None
        return None


def _component():
    return Component(kind="colors", source="pattern")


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
    page = _FakePage(colors=["Red", "Blue"], active_attr="Red", display_text="Red")
    world = _World()
    driver = FakeDriver(script_router=world.router)
    result = ColorsPlugin()._validate_with_state_guard(driver, FakeLogger(), page, "V1", None)
    assert result == {"Red": True, "Blue": True}


def test_run_composition_unaffected_when_reconciliation_disabled(monkeypatch):
    """Proves the exact composition run() performs — _validate_with_
    state_guard(fove_out=...) then fold_reconciliation(...) — without
    fighting ColorPage's real _EXPAND_ARROW-style attribute contract that
    run() itself sets up first and this duck-typed _FakePage never
    defined (it was built only for the direct-call tests in
    test_colors_state_guard.py). Even a defect-shaped world must not fold
    in anything while reconciliation stays off."""
    _enable_fove(monkeypatch)
    page = _FakePage(colors=["Red", "Blue"], active_attr="Red", display_text="Red")
    world = _BlindWorld()
    driver = FakeDriver(script_router=world.router)

    plugin = ColorsPlugin()
    fove_out = {}
    results = plugin._validate_with_state_guard(driver, FakeLogger(), page, "V1", None, fove_out)
    result = plugin.fold_reconciliation(results, fove_out.get("status"), _component(), "V1", FakeLogger())
    assert result == {"Red": True, "Blue": True}


def test_run_never_raises_even_when_fove_crashes(monkeypatch):
    _enable_fove_with_reconciliation(monkeypatch)
    page = _FakePage(colors=["Red", "Blue"], active_attr="Red", display_text="Red")

    def _boom(script, *args):
        raise RuntimeError("simulated JS failure")

    driver = FakeDriver(script_router=_boom)
    plugin = ColorsPlugin()
    fove_out = {}
    # must complete without raising
    results = plugin._validate_with_state_guard(driver, FakeLogger(), page, "V1", None, fove_out)
    plugin.fold_reconciliation(results, fove_out.get("status"), _component(), "V1", FakeLogger())


# ── Off by default: zero extra work unless fove_out is supplied ─────────────
def test_direct_call_without_fove_out_does_no_capture_work():
    """The exact guarantee the 6 pre-existing test_colors_state_guard.py
    tests depend on: calling the method the way they always have (no
    fove_out argument) must never construct a StateCapture, regardless of
    functional_outcome.enabled's real config value."""
    page = _FakePage(colors=["Red"], active_attr="Red", display_text="Red")
    world = _World()
    driver = FakeDriver(script_router=world.router)
    ColorsPlugin()._validate_with_state_guard(driver, FakeLogger(), page, "V1", None)
    assert world.n == 0   # no VerificationEngine snapshot ever taken


def test_fove_out_supplied_but_disabled_does_no_capture_work(monkeypatch):
    _disable_fove(monkeypatch)
    page = _FakePage(colors=["Red"], active_attr="Red", display_text="Red")
    world = _World()
    driver = FakeDriver(script_router=world.router)
    fove_out = {}
    ColorsPlugin()._validate_with_state_guard(driver, FakeLogger(), page, "V1", None, fove_out)
    assert world.n == 0
    assert fove_out == {}


# ── Data flow: capture -> self_consistency -> reconcile -> fove_out ─────────
def test_blind_colors_reconcile_to_fail_and_populate_fove_out(monkeypatch):
    _enable_fove(monkeypatch)
    page = _FakePage(colors=["Red", "Blue", "Green"], active_attr="Red", display_text="Red")
    world = _BlindWorld()
    driver = FakeDriver(script_router=world.router)
    fove_out = {}
    result = ColorsPlugin()._validate_with_state_guard(driver, FakeLogger(), page, "V1", None, fove_out)
    assert result == {"Red": True, "Blue": True, "Green": True}   # DOM validation untouched
    assert fove_out["status"] == "FAIL"


def test_distinguishable_colors_produce_no_adverse_status(monkeypatch):
    _enable_fove(monkeypatch)
    page = _FakePage(colors=["Red", "Blue"], active_attr="Red", display_text="Red")
    world = _World()
    driver = FakeDriver(script_router=world.router)
    fove_out = {}
    ColorsPlugin()._validate_with_state_guard(driver, FakeLogger(), page, "V1", None, fove_out)
    assert fove_out.get("status") in (None, "PASS")


def test_single_color_produces_no_findings_not_enough_captures(monkeypatch):
    """self_consistency needs >= 2 distinctly-labeled captures — a site
    with exactly one discovered color must not fabricate a finding from
    nothing to compare against."""
    _enable_fove(monkeypatch)
    page = _FakePage(colors=["OnlyColor"], active_attr="OnlyColor", display_text="OnlyColor")
    world = _World()
    driver = FakeDriver(script_router=world.router)
    fove_out = {}
    ColorsPlugin()._validate_with_state_guard(driver, FakeLogger(), page, "V1", None, fove_out)
    assert fove_out == {}


def test_captures_labeled_by_color_name_not_a_synthetic_placeholder(monkeypatch):
    """Unlike toggles.py's synthetic 'closed'/'open' labels, each capture
    here is labeled by the actual color name — a meaningful, human-
    readable label all the way through to any downstream report."""
    from engines.functional_outcome.oracles import self_consistency
    _enable_fove(monkeypatch)
    seen_labels = []
    orig = self_consistency.check_capability

    def _spy(captures):
        seen_labels.extend(c.label for c in captures)
        return orig(captures)

    from unittest.mock import patch
    page = _FakePage(colors=["Red", "Blue"], active_attr="Red", display_text="Red")
    world = _World()
    driver = FakeDriver(script_router=world.router)
    with patch("engines.functional_outcome.oracles.self_consistency.check_capability", _spy):
        ColorsPlugin()._validate_with_state_guard(driver, FakeLogger(), page, "V1", None, {})
    assert seen_labels == ["Red", "Blue"]


# ── Fault tolerance ───────────────────────────────────────────────────────
def test_capture_failure_for_one_color_does_not_abort_the_loop(monkeypatch):
    _enable_fove(monkeypatch)
    page = _FakePage(colors=["Red", "Blue"], active_attr="Red", display_text="Red")

    class _FlakyWorld(_World):
        def router(self, script, *args):
            if "__UCIP_SNAPSHOT__" in script and self.n == 0:
                raise RuntimeError("simulated one-time snapshot failure")
            return super().router(script, *args)

    world = _FlakyWorld()
    driver = FakeDriver(script_router=world.router)
    fove_out = {}
    result = ColorsPlugin()._validate_with_state_guard(driver, FakeLogger(), page, "V1", None, fove_out)
    assert result == {"Red": True, "Blue": True}   # DOM validation unaffected either way


def test_reconciliation_fold_in_never_raises(monkeypatch):
    """Even if reconcile_findings itself somehow misbehaves, the outer
    try/except in _validate_with_state_guard must swallow it."""
    _enable_fove(monkeypatch)
    page = _FakePage(colors=["Red", "Blue"], active_attr="Red", display_text="Red")
    world = _BlindWorld()
    driver = FakeDriver(script_router=world.router)

    def _boom(self, findings):
        raise RuntimeError("simulated reconciliation crash")

    monkeypatch.setattr(ColorsPlugin, "reconcile_findings", _boom)
    fove_out = {}
    result = ColorsPlugin()._validate_with_state_guard(driver, FakeLogger(), page, "V1", None, fove_out)
    assert result == {"Red": True, "Blue": True}
    assert fove_out == {}   # never written on failure
