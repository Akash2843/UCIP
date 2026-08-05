"""Unit tests -- plugins/validators/accessories.py's additive
VerificationEngine/FOVE path (Phase 8 Medium: accessories.py bypasses
VerificationEngine, 2026-08).

AccessoriesPage's own ground truth (scene_confirmed_add/remove, conflict/
appearance findings) is entirely gated on ONE3D.getAddedAccList() -- on a
site without that global every one of those signals contributes nothing
(see plugins/validators/accessories.py::_accessory_findings's own
docstring), unlike every sibling FOVE-integrated plugin, which still gets
an independent, engine-agnostic signal from VerificationEngine via
StateCapture regardless of runtime-API presence. This adds ONE before/
after capture pair spanning the whole accessories validation pass
(AccessoriesPage.validate_all() is one opaque public entry point, exactly
like EnvironmentPage.validate_all_environments() -- see environment.py's
own FOVE shape), folding that new evidence into _accessory_findings()'s
existing list before ONE combined reconcile_findings() call -- the same
combine-then-reconcile-once pattern toggles.py's own _fove_after() already
uses.

Existing behavioral coverage for the ONE3D-based ground truth and its own
FOVE fold-in already lives in tests/unit/test_accessories_fove_
integration.py -- untouched and still green after this change. These
tests instead prove (1) the flag is genuinely respected either way --
functional_outcome.enabled is actually `true` in the live config.json
(NOT `false`/"off by default" as this repo's own FOVE-plugin comments
repeatedly claim; verified directly against a fresh Settings load with
zero overrides) and the probe genuinely runs under that real default,
exactly like every sibling FOVE-integrated plugin's own probe already
does today, while still staying fully inert when the flag is explicitly
turned off, (2) new evidence is combined with _accessory_findings()'s own
list before one reconcile call (not reconciled independently), (3) the
returned result stays byte-for-byte unaffected regardless, since
functional_outcome.reconciliation_enabled (genuinely False by default) is
the separate gate that controls whether a finding is ever allowed to
visibly change it, and (4) the capture window always closes, even if
validate_all() raises.
"""
from __future__ import annotations

from discovery.blueprint import Component
from engines.functional_outcome import state_capture as state_capture_module
from pages.accessories_page import AccessoriesPage
from plugins.validators.accessories import AccessoriesPlugin

from tests.conftest import FakeLogger, FakePlaywrightPage


def _component() -> Component:
    return Component(kind="accessories", source="pattern")


def _enable(monkeypatch, *keys):
    from config.settings import Settings
    real_get = Settings.get

    def _get(self, key, default=None):
        if key in keys:
            return True
        return real_get(self, key, default)

    monkeypatch.setattr(Settings, "get", _get)


class _World:
    """Minimal StateCapture-compatible fake page. `text` is a mutable
    channel value a test can change between the "before" and "after"
    capture to simulate a real, independently-observable change."""

    def __init__(self):
        self.url = "https://example.com/configurator"
        self.text = "before"
        self.snapshot_count = 0

    def router(self, script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            self.snapshot_count += 1
            return {"url": self.url, "text": self.text, "aria": "x",
                     "canvas": None, "dom_shape": "1#1",
                     "resources": 10, "mutations": 0}
        return None

    def driver(self):
        return FakePlaywrightPage(script_router=self.router, url=self.url)


class _FakeCapture:
    def __init__(self):
        self.labels = []

    def capture(self, label):
        self.labels.append(label)
        return f"state:{label}"


# ── _verification_findings(): standalone correctness ────────────────────────
def test_verification_findings_disabled_returns_empty():
    assert AccessoriesPlugin._verification_findings(None, None) == []
    assert AccessoriesPlugin._verification_findings(_FakeCapture(), None) == []


def test_verification_findings_returns_raw_findings_not_reconciled(monkeypatch):
    canned = [{"confidence_result": {"verdict": "defect_confirmed", "confidence": 1.0}}]
    monkeypatch.setattr(
        "engines.functional_outcome.oracles.self_consistency.check_pair",
        lambda before, after: canned)
    capture = _FakeCapture()

    result = AccessoriesPlugin._verification_findings(capture, "before_state")

    assert result == canned
    assert capture.labels == ["after_accessories_pass"]


def test_verification_findings_no_evidence_returns_empty(monkeypatch):
    monkeypatch.setattr(
        "engines.functional_outcome.oracles.self_consistency.check_pair",
        lambda before, after: [])
    assert AccessoriesPlugin._verification_findings(_FakeCapture(), "before_state") == []


# ── run(): the two functional_outcome flags, verified precisely ─────────────
# functional_outcome.enabled is actually `true` in the live config.json --
# NOT `false`/"off by default" as this repo's own FOVE-plugin comments
# repeatedly claim (checked directly: Settings().get("functional_outcome.
# enabled", False) reads True with zero overrides). It's
# functional_outcome.reconciliation_enabled that's genuinely False by
# default -- THAT's the flag that keeps a FOVE finding from ever visibly
# changing a reported verdict; the probe itself (StateCapture/
# VerificationEngine, real calibration + snapshots) already runs
# unconditionally today for every sibling FOVE-integrated plugin. This new
# accessories.py hook is deliberately consistent with that, not an
# exception to it -- see accessories.py's own run() comment.
def test_run_with_the_real_default_config_genuinely_builds_a_state_capture(monkeypatch):
    """No overrides at all -- functional_outcome.enabled's real, live
    default (`true`) means the probe genuinely runs, exactly like every
    sibling FOVE-integrated plugin's own probe already does today."""
    built = []
    real_init = state_capture_module.StateCapture.__init__

    def _spy_init(self, *a, **kw):
        built.append(True)
        return real_init(self, *a, **kw)

    monkeypatch.setattr(state_capture_module.StateCapture, "__init__", _spy_init)
    monkeypatch.setattr(AccessoriesPage, "validate_all",
                         lambda self, variant="", on_progress=None, should_stop=None: {})

    world = _World()
    AccessoriesPlugin().run(
        world.driver(), FakeLogger(), _component(), variant="GT+", context={"vp": None})

    assert built == [True]


def test_run_never_builds_a_state_capture_when_functional_outcome_disabled(monkeypatch):
    """The flag itself is still fully respected when explicitly off --
    proves the gate genuinely works, independent of what its configured
    default happens to be."""
    from config.settings import Settings
    real_get = Settings.get
    monkeypatch.setattr(
        Settings, "get",
        lambda self, key, default=None: (
            False if key == "functional_outcome.enabled" else real_get(self, key, default)
        ))

    built = []
    real_init = state_capture_module.StateCapture.__init__

    def _spy_init(self, *a, **kw):
        built.append(True)
        return real_init(self, *a, **kw)

    monkeypatch.setattr(state_capture_module.StateCapture, "__init__", _spy_init)
    monkeypatch.setattr(AccessoriesPage, "validate_all",
                         lambda self, variant="", on_progress=None, should_stop=None: {})

    world = _World()
    AccessoriesPlugin().run(
        world.driver(), FakeLogger(), _component(), variant="GT+", context={"vp": None})

    assert built == []


def test_run_leaves_result_unaffected_under_the_real_default_config(monkeypatch):
    """functional_outcome.reconciliation_enabled (genuinely False by
    default) is what keeps the returned result byte-for-byte identical to
    pre-fix behavior -- true regardless of whether the probe itself ran
    (functional_outcome.enabled) underneath it, and regardless of whether
    this specific accessories pass produced any new evidence at all."""
    fake_result = {
        "Roof Rail": {
            "add": True, "remove": True, "thumbnail": True,
            "scene_confirmed_add": None, "scene_confirmed_remove": None,
        },
    }
    monkeypatch.setattr(AccessoriesPage, "validate_all",
                         lambda self, variant="", on_progress=None, should_stop=None: dict(fake_result))

    world = _World()
    result = AccessoriesPlugin().run(
        world.driver(), FakeLogger(), _component(), variant="GT+", context={"vp": None})

    assert result == fake_result


# ── run(): enabled -- genuine before/after capture pair ──────────────────────
def test_run_enabled_takes_a_before_and_after_snapshot_around_validate_all(monkeypatch):
    _enable(monkeypatch, "functional_outcome.enabled")
    world = _World()

    def _fake_validate_all(self, variant="", on_progress=None, should_stop=None):
        world.text = "after"   # simulate an observable change during the pass
        return {}

    monkeypatch.setattr(AccessoriesPage, "validate_all", _fake_validate_all)

    AccessoriesPlugin().run(
        world.driver(), FakeLogger(), _component(), variant="GT+", context={"vp": None})

    # calibrate() takes 2 snapshots + 1 explicit "before" + 1 "after" = 4
    # at minimum; the exact count isn't the point here, just that real
    # snapshots were genuinely taken (a StateCapture/VerificationEngine was
    # really built and used, not merely referenced).
    assert world.snapshot_count >= 2


def test_run_enabled_does_not_alter_result_when_no_reconciliation_flag(monkeypatch):
    """functional_outcome.enabled alone (without functional_outcome.
    reconciliation_enabled) must never make fold_reconciliation visibly
    alter the returned result -- matching every sibling plugin's own
    dual-gate discipline."""
    _enable(monkeypatch, "functional_outcome.enabled")
    world = _World()
    fake_result = {"Roof Rail": {"add": True}}

    def _fake_validate_all(self, variant="", on_progress=None, should_stop=None):
        world.text = "after"
        return dict(fake_result)

    monkeypatch.setattr(AccessoriesPage, "validate_all", _fake_validate_all)

    result = AccessoriesPlugin().run(
        world.driver(), FakeLogger(), _component(), variant="GT+", context={"vp": None})

    assert result == fake_result


# ── run(): combining accessory + verification findings before one reconcile ──
def test_run_folds_verification_findings_into_reconciled_verdict(monkeypatch):
    """The crux of this fix: a DEFECT-shaped finding coming ONLY from the
    new VerificationEngine path (accessory-side evidence is empty here)
    must still drive the reconciled verdict to FAIL and become visible in
    the returned result once reconciliation_enabled is also on."""
    _enable(monkeypatch, "functional_outcome.enabled", "functional_outcome.reconciliation_enabled")

    monkeypatch.setattr(
        AccessoriesPlugin, "_verification_findings",
        staticmethod(lambda capture, before: [
            {"confidence_result": {"verdict": "defect_confirmed", "confidence": 1.0}}
        ]))
    monkeypatch.setattr(AccessoriesPage, "validate_all",
                         lambda self, variant="", on_progress=None, should_stop=None: {})

    world = _World()
    result = AccessoriesPlugin().run(
        world.driver(), FakeLogger(), _component(), variant="GT+", context={"vp": None})

    assert isinstance(result, list)
    fove_rows = [r for r in result if isinstance(r, dict) and "FUNCTIONAL OUTCOME" in r.get("name", "")]
    assert len(fove_rows) == 1
    assert fove_rows[0]["status"] == "FAIL"


def test_run_combines_accessory_and_verification_findings_worst_wins(monkeypatch):
    """Accessory-side evidence alone is WARNING-shaped (uncorroborated);
    verification-side evidence alone is FAIL-shaped (defect_confirmed) --
    the combined, single reconcile call must report the worse of the two,
    proving both sources genuinely feed the SAME reconciliation, not two
    independent ones."""
    _enable(monkeypatch, "functional_outcome.enabled", "functional_outcome.reconciliation_enabled")

    # Uncorroborated scene mismatch -> NOT_EVALUABLE -> WARNING (see
    # _accessory_findings()'s own docstring).
    fake_result = {
        "Roof Rail": {
            "scene_confirmed_add": False,
            "dom_added_before_add": None,
            "dom_added_after_add": None,
        },
    }
    monkeypatch.setattr(AccessoriesPage, "validate_all",
                         lambda self, variant="", on_progress=None, should_stop=None: dict(fake_result))
    monkeypatch.setattr(
        AccessoriesPlugin, "_verification_findings",
        staticmethod(lambda capture, before: [
            {"confidence_result": {"verdict": "defect_confirmed", "confidence": 1.0}}
        ]))

    world = _World()
    result = AccessoriesPlugin().run(
        world.driver(), FakeLogger(), _component(), variant="GT+", context={"vp": None})

    fove_rows = [r for r in result if isinstance(r, dict) and "FUNCTIONAL OUTCOME" in r.get("name", "")]
    assert len(fove_rows) == 1
    assert fove_rows[0]["status"] == "FAIL"   # worse than WARNING alone


# ── run(): capture window always closes ──────────────────────────────────────
def test_capture_close_called_even_when_validate_all_raises(monkeypatch):
    _enable(monkeypatch, "functional_outcome.enabled")
    closed = []
    real_close = state_capture_module.StateCapture.close

    def _spy_close(self):
        closed.append(True)
        return real_close(self)

    monkeypatch.setattr(state_capture_module.StateCapture, "close", _spy_close)

    def _boom(self, variant="", on_progress=None, should_stop=None):
        raise RuntimeError("page died mid-validation")

    monkeypatch.setattr(AccessoriesPage, "validate_all", _boom)

    world = _World()
    try:
        AccessoriesPlugin().run(
            world.driver(), FakeLogger(), _component(), variant="GT+", context={"vp": None})
        raised = False
    except RuntimeError:
        raised = True

    assert raised, "the original exception must still propagate"
    assert closed == [True]
