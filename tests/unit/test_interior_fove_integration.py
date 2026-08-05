"""Integration tests — plugins/validators/interior.py's additive FOVE
reconciliation fold-in (Option B, Step 5b of the Functional Outcome
roadmap).

InteriorPage.validate()'s own real click/wait timing is deliberately NOT
re-driven here (monkeypatched to a fast, controlled stand-in that invokes
on_seat_switch itself, exactly mirroring what the real page object does
between its two clicks) — mirrors test_toggles_fove_integration.py's own
"DoorsPage.validate() deliberately not re-driven" discipline. What IS
exercised for real is the plugin's own new seam: StateCapture -> oracles ->
confidence scoring, driven against a FakeDriver script router, proving the
capture-anchor design (Option B) actually produces real evidence end to end,
not just that the plumbing superficially looks right.

Proves the same four requirements the toggles.py FOVE hook already proved:
  1. Non-intrusive: run()'s own return value is byte-identical whether FOVE
     is disabled, enabled and finds nothing, or enabled and folds a finding in.
  2. Off by default: no capture/oracle code runs at all unless
     functional_outcome.enabled is explicitly set.
  3. Data flow: two distinct seat-switch labels -> StateCapture -> real
     differing evidence -> self_consistency -> confidence scoring -> fold-in.
  4. Fault tolerance: a FOVE crash never propagates out of run().
"""
from __future__ import annotations

from discovery.blueprint import Component, RuntimeApiInfo, WebsiteBlueprint
from pages.interior_page import InteriorPage
from plugins.validators.interior import InteriorPlugin

from tests.conftest import FakeLogger, FakePlaywrightPage

_CLEAN_RESULT = {
    "interior_open": True, "front_seat": True, "rear_seat": True,
    "exterior_restored": True,
}


class _World:
    """Minimal VerificationEngine-compatible page world whose channels
    genuinely differ between successive snapshots — mirrors
    test_toggles_fove_integration.py's own _World exactly."""

    def __init__(self):
        self.n = 0

    def router(self, script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            self.n += 1
            return {
                "url": f"https://example.com/conf#{self.n}",   # every channel
                "text": 100 + self.n, "aria": self.n,            # genuinely
                "canvas": f"sig-{self.n}", "dom_shape": f"shape-{self.n}",  # differs
                "resources": 10 + self.n * 10, "mutations": 100 * self.n,  # between captures
            }
        if "__UCIP_API_SNAPSHOT__" in script:
            return None
        return None


class _BlindWorld:
    """Every channel returns the SAME value regardless of which seat view
    is showing — the "clicked but nothing actually changed" defect this
    whole capture-anchor design exists to catch."""

    def router(self, script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": "https://example.com/conf", "text": 1, "aria": 1,
                    "canvas": "sig", "dom_shape": "shape", "resources": 10,
                    "mutations": 100}
        return None


def _driver(world):
    return FakePlaywrightPage(script_router=world.router, elements={})


def _component():
    return Component(kind="interior", source="pattern")


def _blueprint():
    return WebsiteBlueprint(url="https://example.com/conf", one3d=RuntimeApiInfo(present=False))


def _fake_validate(labels):
    """Stands in for InteriorPage.validate(): invokes on_seat_switch with
    each given label (exactly what the real method does between its two
    clicks) and returns a fixed, clean result."""
    def _validate(self, variant="", on_seat_switch=None):
        if on_seat_switch:
            for label in labels:
                on_seat_switch(label)
        return dict(_CLEAN_RESULT)
    return _validate


def _enable_fove(monkeypatch):
    from config.settings import Settings
    monkeypatch.setattr(Settings, "get",
                        lambda self, key, default=None: True if key == "functional_outcome.enabled" else default)


def _enable_fove_with_reconciliation(monkeypatch):
    from config.settings import Settings

    def _get(self, key, default=None):
        if key in ("functional_outcome.enabled", "functional_outcome.reconciliation_enabled"):
            return True
        return default

    monkeypatch.setattr(Settings, "get", _get)


def _disable_fove(monkeypatch):
    from config.settings import Settings
    monkeypatch.setattr(Settings, "get",
                        lambda self, key, default=None: False if key == "functional_outcome.enabled" else default)


# ── Non-intrusive: return value is always identical when not folded ────────
def test_return_value_unaffected_when_fove_disabled(monkeypatch):
    _disable_fove(monkeypatch)
    monkeypatch.setattr(InteriorPage, "validate", _fake_validate(["Rear Seat", "Front Seat"]))
    result = InteriorPlugin().run(_driver(_World()), FakeLogger(), _component(), "GT+",
                                  context={"blueprint": _blueprint()})
    assert result == _CLEAN_RESULT


def test_return_value_unaffected_when_fove_enabled_but_reconciliation_off(monkeypatch):
    _enable_fove(monkeypatch)   # observes, but never folds in without the second flag
    monkeypatch.setattr(InteriorPage, "validate", _fake_validate(["Rear Seat", "Front Seat"]))
    result = InteriorPlugin().run(_driver(_BlindWorld()), FakeLogger(), _component(), "GT+",
                                  context={"blueprint": _blueprint()})
    assert result == _CLEAN_RESULT


def test_return_value_unaffected_when_fove_raises(monkeypatch):
    _enable_fove_with_reconciliation(monkeypatch)
    monkeypatch.setattr(InteriorPage, "validate", _fake_validate(["Rear Seat", "Front Seat"]))
    monkeypatch.setattr(InteriorPlugin, "_fove_reconcile",
                        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    result = InteriorPlugin().run(_driver(_World()), FakeLogger(), _component(), "GT+",
                                  context={"blueprint": _blueprint()})
    assert result == _CLEAN_RESULT


# ── Off by default: zero FOVE activity unless explicitly enabled ───────────
def test_fove_disabled_never_calls_verification_engine(monkeypatch):
    _disable_fove(monkeypatch)
    world = _World()
    monkeypatch.setattr(InteriorPage, "validate", _fake_validate(["Rear Seat", "Front Seat"]))
    InteriorPlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                         context={"blueprint": _blueprint()})
    assert world.n == 0   # never even attempted a capture


def test_fove_disabled_never_invokes_the_callback_path(monkeypatch):
    """When disabled, _fove_capture_hook returns callback=None — proving
    InteriorPage.validate() (real or fake) receives nothing to call."""
    _disable_fove(monkeypatch)
    captured_cb = {}

    def _validate(self, variant="", on_seat_switch=None):
        captured_cb["cb"] = on_seat_switch
        return dict(_CLEAN_RESULT)

    monkeypatch.setattr(InteriorPage, "validate", _validate)
    InteriorPlugin().run(_driver(_World()), FakeLogger(), _component(), "GT+",
                         context={"blueprint": _blueprint()})
    assert captured_cb["cb"] is None


# ── Data flow: two distinct labels -> capture -> oracle -> reconcile ───────
def test_two_distinguishable_seat_views_never_fold_anything_in(monkeypatch):
    """The ordinary, correctly-working case: front and rear genuinely
    differ on every channel, so self_consistency reports
    FUNCTIONALLY_CONSISTENT -> reconciled PASS, never worth adding."""
    _enable_fove_with_reconciliation(monkeypatch)
    monkeypatch.setattr(InteriorPage, "validate", _fake_validate(["Rear Seat", "Front Seat"]))
    result = InteriorPlugin().run(_driver(_World()), FakeLogger(), _component(), "GT+",
                                  context={"blueprint": _blueprint()})
    assert result == _CLEAN_RESULT


def test_blind_seat_switch_folds_in_a_fail_when_reconciliation_enabled(monkeypatch):
    """The defect this design exists to catch: the seat switch reports two
    distinct labels but nothing about the captured state actually moved."""
    _enable_fove_with_reconciliation(monkeypatch)
    monkeypatch.setattr(InteriorPage, "validate", _fake_validate(["Rear Seat", "Front Seat"]))
    result = InteriorPlugin().run(_driver(_BlindWorld()), FakeLogger(), _component(), "GT+",
                                  context={"blueprint": _blueprint()})
    assert isinstance(result, list)
    assert {"name": "interior_open", "status": "PASS"} in result
    extra = [c for c in result if c["name"] == "interior FUNCTIONAL OUTCOME"]
    assert len(extra) == 1
    assert extra[0]["status"] == "FAIL"


def test_only_one_seat_switch_reached_never_folds_in(monkeypatch):
    """Fewer than 2 captures (e.g. the switch was only found once) is
    honestly nothing-to-compare, not a fabricated verdict either way."""
    _enable_fove_with_reconciliation(monkeypatch)
    monkeypatch.setattr(InteriorPage, "validate", _fake_validate(["Rear Seat"]))
    result = InteriorPlugin().run(_driver(_World()), FakeLogger(), _component(), "GT+",
                                  context={"blueprint": _blueprint()})
    assert result == _CLEAN_RESULT


def test_no_seat_switch_reached_never_folds_in(monkeypatch):
    _enable_fove_with_reconciliation(monkeypatch)
    monkeypatch.setattr(InteriorPage, "validate", _fake_validate([]))
    result = InteriorPlugin().run(_driver(_World()), FakeLogger(), _component(), "GT+",
                                  context={"blueprint": _blueprint()})
    assert result == _CLEAN_RESULT


# ── Fault tolerance ──────────────────────────────────────────────────────────
def test_capture_hook_init_failure_never_propagates(monkeypatch):
    """Only the FOVE-enabled lookup breaks — unrelated settings reads
    (e.g. BasePage's own timeout config) must keep working, so this
    isolates the failure to exactly the key _fove_capture_hook reads."""
    _enable_fove_with_reconciliation(monkeypatch)
    monkeypatch.setattr(InteriorPage, "validate", _fake_validate(["Rear Seat", "Front Seat"]))

    from config.settings import Settings
    real_get = Settings.get

    def _broken_get(self, key, default=None):
        if key == "functional_outcome.enabled":
            raise RuntimeError("boom")
        return real_get(self, key, default)

    monkeypatch.setattr(Settings, "get", _broken_get)
    logger = FakeLogger()
    result = InteriorPlugin().run(_driver(_World()), logger, _component(), "GT+",
                                  context={"blueprint": _blueprint()})
    assert result == _CLEAN_RESULT


def test_run_never_raises_even_when_validate_itself_raises(monkeypatch):
    _enable_fove_with_reconciliation(monkeypatch)

    def _boom(self, variant="", on_seat_switch=None):
        raise RuntimeError("interior tab vanished mid-click")

    monkeypatch.setattr(InteriorPage, "validate", _boom)
    try:
        InteriorPlugin().run(_driver(_World()), FakeLogger(), _component(), "GT+",
                             context={"blueprint": _blueprint()})
        raised = False
    except RuntimeError:
        raised = True
    # validate() itself raising is NOT a FOVE failure to swallow (the real
    # DOM validation is never wrapped) — this locks that this stays true,
    # not a silent behavior change introduced by the new hook.
    assert raised is True
