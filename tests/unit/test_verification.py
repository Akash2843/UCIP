"""Unit tests — behavioral_probe, precondition_gate, api_variant_picker
verification loop (Verification Engine)."""
import time

import pytest

from discovery.behavioral_probe import (
    StateSignature,
    capture_state_signature,
    signatures_differ,
    wait_for_change,
)
from discovery.blueprint import Component, One3DInfo
from discovery.one3d_inventory import One3DInventory
from plugins.base import PreconditionResult, ValidationPlugin
from runner import precondition_gate

from tests.conftest import FakeDriver, FakeElement, FakePlaywrightPage, FakePlaywrightElement


# ── behavioral_probe ─────────────────────────────────────────────────────────
def test_signatures_differ_on_each_channel():
    base = StateSignature(canvases=[100], title="T", price="₹ 1,00,000")
    assert not signatures_differ(base, StateSignature([100], "T", "₹ 1,00,000"))
    assert signatures_differ(base, StateSignature([999], "T", "₹ 1,00,000"))   # canvas
    assert signatures_differ(base, StateSignature([100], "T2", "₹ 1,00,000"))  # title
    assert signatures_differ(base, StateSignature([100], "T", "₹ 2,00,000"))   # price


def test_capture_never_raises_and_unreadable_compares_unchanged():
    def _boom(script, arg=None):
        raise RuntimeError("mid-navigation")
    sig = capture_state_signature(FakePlaywrightPage(script_router=_boom))
    assert sig == StateSignature()
    # Two unreadable signatures compare equal → a broken page never
    # *confirms* a variant (fail-safe direction).
    assert not signatures_differ(sig, StateSignature())


def test_wait_for_change_returns_early_on_change():
    state = {"n": 0}

    def _router(script, arg=None):
        state["n"] += 1
        return {"canvases": [state["n"]], "title": "T", "price": ""}

    before = StateSignature(canvases=[0], title="T", price="")
    t0 = time.monotonic()
    after = wait_for_change(FakePlaywrightPage(script_router=_router), before,
                            max_wait=5.0, interval=0.05)
    assert signatures_differ(before, after)
    assert time.monotonic() - t0 < 1.0  # returned early, not after max_wait


def test_wait_for_change_gives_up_at_deadline():
    def _router(script, arg=None):
        return {"canvases": [1], "title": "T", "price": ""}

    before = StateSignature(canvases=[1], title="T", price="")
    t0 = time.monotonic()
    after = wait_for_change(FakePlaywrightPage(script_router=_router), before,
                            max_wait=0.2, interval=0.05)
    assert not signatures_differ(before, after)
    assert time.monotonic() - t0 < 2.0


# ── precondition_gate ────────────────────────────────────────────────────────
class _OkPlugin(ValidationPlugin):
    kinds = ["_gate_test"]
    name = "_gate_ok"

    def run(self, driver, logger, component, variant="", context=None):
        return True


class _IncompatiblePlugin(_OkPlugin):
    name = "_gate_incompatible"

    def precheck(self, driver, component, context=None):
        return PreconditionResult(False, "declared incompatible")


class _ExplodingPrecheckPlugin(_OkPlugin):
    name = "_gate_exploding"

    def precheck(self, driver, component, context=None):
        raise RuntimeError("plugin bug")


def _settle_router(script, arg=None):
    # SmartWait.for_react_settle count probe — constant → settles quickly
    if "getElementsByTagName" in script:
        return 50
    return None


def test_gate_passes_when_component_live_and_plugin_agrees():
    comp = Component(kind="_gate_test", source="pattern",
                     selectors={"matched": ".btn"})
    driver = FakePlaywrightPage(elements={".btn": [FakePlaywrightElement()]},
                                script_router=_settle_router)
    result = precondition_gate.check(driver, _OkPlugin(), comp, wait_timeout=1)
    assert result.ok


def test_gate_skips_when_component_gone_from_live_dom():
    comp = Component(kind="_gate_test", source="pattern",
                     selectors={"matched": ".btn"})
    driver = FakePlaywrightPage(elements={}, script_router=_settle_router)
    result = precondition_gate.check(driver, _OkPlugin(), comp, wait_timeout=1)
    assert not result.ok
    assert "no longer present" in result.reason


def test_gate_skips_when_component_not_interactive():
    comp = Component(kind="_gate_test", source="pattern",
                     selectors={"css": ".btn"})
    driver = FakePlaywrightPage(elements={".btn": [FakePlaywrightElement(displayed=False)]},
                                script_router=_settle_router)
    result = precondition_gate.check(driver, _OkPlugin(), comp, wait_timeout=1)
    assert not result.ok
    assert "not interactive" in result.reason


def test_gate_indeterminate_selector_falls_through_to_plugin():
    comp = Component(kind="_gate_test", source="pattern", selectors={})
    driver = FakeDriver(script_router=_settle_router)
    assert precondition_gate.check(driver, _OkPlugin(), comp, wait_timeout=1).ok


def test_gate_respects_plugin_precheck_veto():
    comp = Component(kind="_gate_test", source="pattern", selectors={})
    driver = FakeDriver(script_router=_settle_router)
    result = precondition_gate.check(driver, _IncompatiblePlugin(), comp, wait_timeout=1)
    assert not result.ok
    assert result.reason == "declared incompatible"


def test_gate_never_raises_a_precheck_bug_becomes_a_skip():
    comp = Component(kind="_gate_test", source="pattern", selectors={})
    driver = FakeDriver(script_router=_settle_router)
    result = precondition_gate.check(driver, _ExplodingPrecheckPlugin(), comp, wait_timeout=1)
    assert not result.ok
    assert "precheck raised" in result.reason


def test_gate_xpath_selector_checked_when_no_css():
    comp = Component(kind="_gate_test", source="pattern",
                     selectors={"customise_xpath": "//x[text()='Customise']"})
    driver = FakePlaywrightPage(elements={"xpath=//x[text()='Customise']": [FakePlaywrightElement()]},
                                script_router=_settle_router)
    assert precondition_gate.check(driver, _OkPlugin(), comp, wait_timeout=1).ok


# ── api_variant_picker verification loop (Phase 1: multi-channel) ────────────
class _ApiWorld:
    """Simulated runtime-API configurator. Calling a working method changes
    the world through the given `effect`; the engine's snapshot scripts read
    the world. Default effect mimics the MG site: canvas signature BLIND
    (never changes), but getter state + a network burst reflect the swap."""

    def __init__(self, getters=None, effect=None,
                 succeed_methods=("changeVariant",)):
        self.text = 100
        self.canvas = "blank:0"          # WebGL without preserveDrawingBuffer
        self.resources = 500
        self.mutations = 100
        self.getters = dict(getters or {})
        self.succeed = set(succeed_methods)
        self.calls = []                  # (method, arg) invocation log
        self.effect = effect if effect is not None else self._mg_effect

    @staticmethod
    def _mg_effect(world, method, arg):
        world.getters["getCurrentVariant"] = f'"{arg}"'
        world.resources += 50

    def router(self, script, arg=None):
        if "__UCIP_API_CALL__" in script:
            method, call_arg, _global_name = arg
            self.calls.append((method, call_arg))
            if method in self.succeed:
                if self.effect:
                    self.effect(self, method, call_arg)
                return None              # success
            return "TypeError: not a function"
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": "https://x/conf", "text": self.text, "aria": 1,
                    "canvas": self.canvas, "dom_shape": "900#7",
                    "resources": self.resources, "mutations": self.mutations}
        if "__UCIP_API_SNAPSHOT__" in script:
            # Matches discovery/verification.py's real _API_SNAPSHOT_JS
            # response shape ({"values": ..., "durations": ...}), not the
            # pre-getter-health-redesign plain values dict.
            return {"values": dict(self.getters), "durations": {}}
        return None

    def driver(self):
        return FakePlaywrightPage(script_router=self.router)


@pytest.fixture(autouse=True)
def _fast_sleep(monkeypatch, fast_verification):
    monkeypatch.setattr("discovery.api_variant_picker.time.sleep", lambda s: None)
    yield


def test_api_picker_verifies_working_method(fake_logger):
    from discovery import api_variant_picker

    world = _ApiWorld(getters={"getCurrentVariant": '"V1"'})
    info = One3DInfo(present=True, variant_list=["V1", "V2", "V3"],
                     inventory=One3DInventory(
                         methods={"changeVariant", "getVariantList",
                                  "getCurrentVariant"}))
    picker, names = api_variant_picker.discover(world.driver(), fake_logger, info)
    assert picker is not None
    assert names == ["V1", "V2", "V3"]
    assert picker.select_and_confirm("V2") is True
    assert picker.discover_variants() == ["V1", "V2", "V3"]


def test_mg_false_negative_prevented(fake_logger):
    """PERMANENT REGRESSION — the MG Majestor scenario from the audit:
    window.ONE3D.changeVariant works, the canvas signature is blind
    (constant), and v2 rejected the method → DEFAULT_VARIANT. Phase 1
    multi-channel verification must confirm via runtime-API state + network
    evidence and return the real variant list."""
    from discovery import api_variant_picker

    # Page loads with a non-first variant active, as real sites often do —
    # selecting names[0] must therefore change the getter state.
    world = _ApiWorld(getters={"getCurrentVariant": '"Majestor Savvy"'})
    six = ["Majestor Base", "Majestor Sharp", "Majestor Savvy",
           "Majestor Sharp Pro", "Majestor Savvy Pro", "Majestor Blackstorm"]
    info = One3DInfo(present=True, variant_list=list(six),
                     inventory=One3DInventory(
                         methods={"changeVariant", "loadAnimationModel",
                                  "getCurrentVariant", "getVariantList"}))

    picker, names = api_variant_picker.discover(world.driver(), fake_logger, info)

    assert names == six, "all six real variants must be returned — never DEFAULT_VARIANT"
    assert picker is not None
    v = picker.verification
    assert v and v["verdict"] == "confirmed"
    assert "api_state" in v["channels_used"]
    assert v["confidence"] >= 0.6
    # The blind canvas contributed nothing but also vetoed nothing
    canvas = [e for e in v["evidence"] if e["channel"] == "canvas"]
    assert canvas and canvas[0]["changed"] is False


def test_api_picker_restores_original_variant_after_probing(fake_logger):
    """Discovery hygiene: verification probing selects other variants; the
    originally-active one (read from a verified getter) is re-selected
    afterwards so the run starts from the loaded state."""
    from discovery import api_variant_picker

    world = _ApiWorld(getters={"getCurrentVariant": '"V2"'})
    info = One3DInfo(present=True, variant_list=["V1", "V2", "V3"],
                     inventory=One3DInventory(
                         methods={"changeVariant", "getCurrentVariant"}))
    picker, names = api_variant_picker.discover(world.driver(), fake_logger, info)
    assert picker is not None
    assert world.calls[-1] == ("changeVariant", "V2"), (
        "last probing call must restore the originally-active variant"
    )


def test_api_picker_rejects_method_with_no_state_change(fake_logger):
    """A method that 'succeeds' but changes NOTHING on any channel is still
    rejected — multi-channel verification eliminates false negatives, not
    the requirement for evidence."""
    from discovery import api_variant_picker

    world = _ApiWorld(getters={"getCurrentVariant": '"V1"'}, effect=False)
    # effect=False → method calls succeed but the world never changes
    info = One3DInfo(present=True, variant_list=["V1", "V2"],
                     inventory=One3DInventory(
                         methods={"changeVariant", "getCurrentVariant"}))
    picker, names = api_variant_picker.discover(world.driver(), fake_logger, info)
    assert picker is None
    assert names == []


def test_api_picker_inconclusive_is_reported_not_fabricated(fake_logger):
    """When the page offers no usable evidence channels at all, the picker
    reports 'Verification Inconclusive' and returns nothing — placeholders
    are never invented."""
    from discovery import api_variant_picker

    def _blind_router(script, arg=None):
        if "__UCIP_API_CALL__" in script:
            return None                   # method succeeds
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {k: None for k in ("url", "text", "aria", "canvas",
                                      "dom_shape", "resources", "mutations")}
        if "__UCIP_API_SNAPSHOT__" in script:
            return None
        return None

    info = One3DInfo(present=True, variant_list=["V1", "V2"],
                     inventory=One3DInventory(methods={"changeVariant"}))
    picker, names = api_variant_picker.discover(
        FakePlaywrightPage(script_router=_blind_router), fake_logger, info)
    assert picker is None and names == []
    assert any("Verification Inconclusive" in m
               for m in fake_logger.messages("WARNING"))


def test_api_picker_no_candidates_no_calls(fake_logger):
    from discovery import api_variant_picker

    world = _ApiWorld()
    info = One3DInfo(present=True, variant_list=["V1"],
                     inventory=One3DInventory(methods={"getVariantList", "toggleDoors"}))
    driver = world.driver()
    picker, names = api_variant_picker.discover(driver, fake_logger, info)
    assert picker is None and names == []
    # No selection-method candidates → nothing may ever be invoked
    assert world.calls == []


def test_api_picker_requires_inventory(fake_logger):
    from discovery import api_variant_picker

    info = One3DInfo(present=True, variant_list=["V1"], inventory=None)
    picker, names = api_variant_picker.discover(
        _ApiWorld().driver(), fake_logger, info)
    assert picker is None and names == []


def test_api_picker_select_unknown_name_fails_cleanly(fake_logger):
    from discovery.api_variant_picker import ApiVariantPicker

    picker = ApiVariantPicker(_ApiWorld().driver(), fake_logger,
                              names=["V1"], method="changeVariant", by_index=True)
    assert picker.select_and_confirm("NOT_A_VARIANT") is False
