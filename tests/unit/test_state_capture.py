"""Unit tests — engines/functional_outcome/state_capture.py. Mirrors
tests/unit/test_verification_engine.py's FakeDriver + script-router
'simulated page world' convention so VerificationEngine behaves exactly
as it does in production against these tests."""
from __future__ import annotations

from discovery.one3d_inventory import One3DInventory
from discovery.verification import VerificationEngine

from engines.functional_outcome.state_capture import (
    CapturedState,
    StateCapture,
    available_channel_count,
    compare_all_channels,
    compare_channel,
    get_api_value,
    get_list_value,
)

from tests.conftest import FakeDriver, FakePlaywrightPage


class World:
    """Same shape as test_verification_engine.py's World — a page whose
    channel values are test-controlled."""

    def __init__(self, api=None):
        self.url = "https://example.com/conf"
        self.text = 111
        self.aria = 5
        self.canvas = "48211:0"
        self.dom_shape = "1500#42"
        self.resources = 100
        self.mutations = 1000
        self.api = dict(api or {})
        self.raise_on_snapshot = False

    def router(self, script, *args):
        if self.raise_on_snapshot and "__UCIP_SNAPSHOT__" in script:
            raise RuntimeError("simulated JS execution failure")
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": self.url, "text": self.text, "aria": self.aria,
                    "canvas": self.canvas, "dom_shape": self.dom_shape,
                    "resources": self.resources, "mutations": self.mutations}
        if "__UCIP_API_SNAPSHOT__" in script:
            return dict(self.api) or None
        return None


def _engine(world, inventory=None):
    return VerificationEngine(FakeDriver(script_router=world.router), api_inventory=inventory)


# ── StateCapture.capture() ───────────────────────────────────────────────────
def test_capture_returns_populated_state():
    world = World()
    sc = StateCapture(engine=_engine(world))
    state = sc.capture("Red")
    assert state.label == "Red"
    assert state.capture_failed is False
    assert state.snapshot["text"] == 111
    assert state.snapshot["url"] == world.url


def test_capture_includes_api_state_when_inventory_given():
    # "getActiveColor", not "getSelectedColor" — verification.py's own
    # _ACTION_NAME exclusion regex treats "select" as an action-smelling
    # substring (matches inside "Selected" too) and would silently drop
    # a getter named that way from the read-only-safe list; this is the
    # existing, frozen engine's own documented discipline, not something
    # this test should fight.
    world = World(api={"getActiveColor": '"Red"'})
    inv = One3DInventory(methods={"getActiveColor"})
    sc = StateCapture(engine=_engine(world, inventory=inv))
    state = sc.capture("Red")
    assert state.snapshot["api_state"] == {"getActiveColor": '"Red"'}


def test_capture_degrades_gracefully_on_js_failure_without_raising():
    # VerificationEngine.snapshot() already catches a JS execution
    # failure internally (except Exception: raw = None) and returns an
    # all-unavailable snapshot rather than raising — so capture_failed
    # stays False here; StateCapture correctly reports what
    # VerificationEngine itself already degraded to, not a fabricated
    # failure state of its own.
    world = World()
    world.raise_on_snapshot = True
    sc = StateCapture(engine=_engine(world))
    state = sc.capture("Red")  # must not raise
    assert state.capture_failed is False
    assert state.snapshot["text"] is None
    assert state.snapshot["canvas"] is None


class _RaisingEngine:
    """A genuinely broken engine — simulates a failure state_capture.py
    itself must guard against, distinct from VerificationEngine's own
    already-internal JS-failure handling covered above."""

    def _begin_frozen_window(self):
        pass

    def _end_frozen_window(self):
        pass

    def snapshot(self):
        raise RuntimeError("engine internals broke")


def test_capture_marks_failed_when_the_engine_itself_raises():
    sc = StateCapture(engine=_RaisingEngine())
    state = sc.capture("Red")
    assert state.capture_failed is True
    assert "raised" in state.failure_reason


class _NonDictEngine:
    def _begin_frozen_window(self):
        pass

    def _end_frozen_window(self):
        pass

    def snapshot(self):
        return "not a dict"


def test_capture_marks_failed_on_non_dict_snapshot_result():
    sc = StateCapture(engine=_NonDictEngine())
    state = sc.capture("Red")
    assert state.capture_failed is True
    assert "non-dict" in state.failure_reason


class _DurationWorld:
    """Playwright-shaped page world supporting per-getter simulated
    durations, mirroring tests/unit/test_verification_engine.py's own
    World — unlike this file's FakeDriver-based World above (pre-existing
    test-fixture debt tracked in tests/conftest.py's
    _DEFERRED_MIGRATION_FAILURES, outside this fix's scope), this drives
    VerificationEngine through a real FakePlaywrightPage so snapshot()
    actually reaches .evaluate() instead of silently degrading to None."""

    def __init__(self, api=None, api_durations=None):
        self.url = "https://example.com/conf"
        self.text = 111
        self.aria = 5
        self.canvas = None
        self.dom_shape = "1500#42"
        self.resources = 100
        self.mutations = 1000
        self.api = dict(api or {})
        self.api_durations = dict(api_durations or {})
        self.api_calls: list = []  # getters requested, one entry per API snapshot

    def router(self, script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            include_canvas = arg if arg is not None else True
            return {"url": self.url, "text": self.text, "aria": self.aria,
                    "canvas": self.canvas if include_canvas else None,
                    "canvas_ms": 0.0, "dom_shape": self.dom_shape,
                    "resources": self.resources, "mutations": self.mutations}
        if "__UCIP_API_SNAPSHOT__" in script:
            api_global, getters = arg
            self.api_calls.append(list(getters))
            values = {g: self.api.get(g) for g in getters}
            durations = {g: self.api_durations.get(g, 0.0) for g in getters}
            return {"values": values, "durations": durations}
        return None


def test_first_capture_retakes_after_discovering_a_slow_getter():
    """Startup-stall regression test: a getter proven slow on the very
    first capture() of a batch (the "before" half of a before/after pair
    -- variants.py/environment.py's own FOVE hook shape) is excluded and
    that capture re-taken immediately, so the "after" half never pays for
    it too. Root-caused live on a real configurator: a runtime-API getter
    took ~50s/call and, before this fix, was requested on BOTH halves of
    every such pair before the shared exclusion registry ever learned
    about it -- a ~100s stall right at the start of a run, for a cost
    that should only ever be paid once."""
    world = _DurationWorld(
        api={"getModel": '"x"', "getFast": '"ok"'},
        api_durations={"getModel": 9000.0},
    )
    inv = One3DInventory(methods={"getModel", "getFast"})
    engine = VerificationEngine(
        FakePlaywrightPage(script_router=world.router),
        api_inventory=inv, slow_getter_threshold_ms=100.0,
    )
    sc = StateCapture(engine=engine)

    before = sc.capture("before")
    after = sc.capture("after")
    sc.close()

    # getModel was requested on the first API snapshot (which is what
    # discovers it's slow) and never again -- not on the retake, and not
    # on the second capture.
    assert sum(1 for call in world.api_calls if "getModel" in call) == 1
    assert "getFast" in before.snapshot["api_state"]
    # Both captures agree on shape: getModel absent from both once
    # excluded, never present in one and missing from the other.
    assert "getModel" not in before.snapshot["api_state"]
    assert "getModel" not in after.snapshot["api_state"]


# ── Diagnostic logging on capture failure (the visibility-gap fix) ──────────
def test_capture_failure_is_logged_when_logger_supplied():
    from tests.conftest import FakeLogger
    logger = FakeLogger()
    sc = StateCapture(engine=_RaisingEngine(), logger=logger)
    sc.capture("Red")
    warnings = logger.messages("WARNING")
    assert any("StateCapture failed" in m and "Red" in m for m in warnings)
    assert any("engine internals broke" in m for m in warnings)


def test_capture_success_logs_nothing():
    from tests.conftest import FakeLogger
    logger = FakeLogger()
    world = World()
    sc = StateCapture(engine=_engine(world), logger=logger)
    sc.capture("Red")
    assert logger.messages("WARNING") == []


def test_capture_without_logger_never_raises_on_failure():
    sc = StateCapture(engine=_RaisingEngine(), logger=None)
    state = sc.capture("Red")  # must not raise just because no logger was given
    assert state.capture_failed is True


class _BrokenLogger:
    """A logger whose own warning() raises — logging must never become
    the reason a capture-failure path itself fails."""

    def warning(self, *a, **kw):
        raise RuntimeError("logger is broken too")


def test_capture_never_raises_even_if_the_logger_itself_is_broken():
    sc = StateCapture(engine=_RaisingEngine(), logger=_BrokenLogger())
    state = sc.capture("Red")  # must not raise
    assert state.capture_failed is True


def test_construct_via_driver_directly_without_injected_engine():
    world = World()
    sc = StateCapture(driver=FakeDriver(script_router=world.router))
    state = sc.capture("Red")
    assert state.capture_failed is False
    assert state.snapshot["text"] == 111


def test_captured_state_to_dict():
    state = CapturedState(label="Red", snapshot={"text": 1})
    d = state.to_dict()
    assert d["label"] == "Red"
    assert d["snapshot"] == {"text": 1}
    assert d["capture_failed"] is False


# ── compare_channel / compare_all_channels ───────────────────────────────────
def test_compare_channel_detects_difference():
    a = CapturedState(label="Red", snapshot={"text": 1})
    b = CapturedState(label="Blue", snapshot={"text": 2})
    assert compare_channel(a, b, "text") is True


def test_compare_channel_detects_identity():
    a = CapturedState(label="Red", snapshot={"text": 1})
    b = CapturedState(label="Blue", snapshot={"text": 1})
    assert compare_channel(a, b, "text") is False


def test_compare_channel_none_when_unavailable():
    a = CapturedState(label="Red", snapshot={"text": None})
    b = CapturedState(label="Blue", snapshot={"text": 1})
    assert compare_channel(a, b, "text") is None
    c = CapturedState(label="Green", snapshot={})
    assert compare_channel(a, c, "text") is None  # missing key entirely


def test_compare_channel_none_when_either_capture_failed():
    a = CapturedState(label="Red", snapshot={"text": 1}, capture_failed=True)
    b = CapturedState(label="Blue", snapshot={"text": 1})
    assert compare_channel(a, b, "text") is None


# ── Fix 3 (2026-07-18): numeric-channel noise floor, locking the
# confirmed root cause of Finding 3 — resources/mutations are cumulative
# counters (Experiment 4 proved raw equality treats any incidental delta
# as "changed", unlike VerificationEngine.assess()'s own noise-floor
# handling of the same two channels).
def test_compare_channel_numeric_ignores_delta_below_noise_floor():
    a = CapturedState(label="before", snapshot={"resources": 20, "mutations": 40})
    b = CapturedState(label="after", snapshot={"resources": 23, "mutations": 43})
    assert compare_channel(a, b, "resources") is False
    assert compare_channel(a, b, "mutations") is False


def test_compare_channel_numeric_detects_delta_above_noise_floor():
    a = CapturedState(label="before", snapshot={"resources": 20, "mutations": 40})
    b = CapturedState(label="after", snapshot={"resources": 30, "mutations": 50})
    assert compare_channel(a, b, "resources") is True
    assert compare_channel(a, b, "mutations") is True


def test_compare_channel_non_numeric_channel_unaffected_by_noise_floor():
    """text/aria/canvas/dom_shape/url are not cumulative counters — a
    tiny difference must still count as changed exactly as before."""
    a = CapturedState(label="before", snapshot={"text": 100})
    b = CapturedState(label="after", snapshot={"text": 101})
    assert compare_channel(a, b, "text") is True


def test_compare_channel_numeric_falls_back_to_equality_on_non_numeric_value():
    """Defensive: a malformed/non-numeric value under a numeric channel
    key must degrade to plain equality, never raise."""
    a = CapturedState(label="before", snapshot={"resources": "n/a"})
    b = CapturedState(label="after", snapshot={"resources": "n/a"})
    assert compare_channel(a, b, "resources") is False


def test_compare_all_channels_covers_every_known_channel():
    a = CapturedState(label="Red", snapshot={"text": 1, "canvas": "x"})
    b = CapturedState(label="Blue", snapshot={"text": 2, "canvas": "x"})
    diffs = compare_all_channels(a, b)
    assert diffs["text"] is True
    assert diffs["canvas"] is False
    assert diffs["aria"] is None  # not present in either snapshot
    assert "api_state" in diffs


# ── available_channel_count (the "degraded, not hard-failed" diagnostic) ────
def test_available_channel_count_counts_only_comparable_channels():
    a = CapturedState(label="Red", snapshot={"text": 1, "canvas": "x"})
    b = CapturedState(label="Blue", snapshot={"text": 2, "canvas": "x"})
    # only text/canvas are present on both sides -> exactly 2, regardless
    # of the total number of channels VerificationEngine could produce
    assert available_channel_count(a, b) == 2


def test_available_channel_count_zero_when_fully_degraded():
    a = CapturedState(label="Red", snapshot={k: None for k in
                       ("text", "canvas", "dom_shape", "aria", "url", "resources", "mutations")})
    b = CapturedState(label="Blue", snapshot=dict(a.snapshot))
    assert available_channel_count(a, b) == 0


def test_available_channel_count_zero_when_either_capture_failed():
    a = CapturedState(label="Red", snapshot={"text": 1}, capture_failed=True)
    b = CapturedState(label="Blue", snapshot={"text": 1})
    assert available_channel_count(a, b) == 0


def test_available_channel_count_never_raises_on_malformed_input():
    a = CapturedState(label="Red", snapshot=None)  # type: ignore[arg-type]
    b = CapturedState(label="Blue", snapshot={"text": 1})
    assert available_channel_count(a, b) == 0


# ── get_api_value ────────────────────────────────────────────────────────────
def test_get_api_value_extracts_specific_getter():
    state = CapturedState(label="x", snapshot={"api_state": {"isDoorOpen": "true"}})
    assert get_api_value(state, "isDoorOpen") == "true"


def test_get_api_value_none_when_getter_absent():
    state = CapturedState(label="x", snapshot={"api_state": {"isDoorOpen": "true"}})
    assert get_api_value(state, "isLightsOn") is None


def test_get_api_value_none_when_api_state_missing_or_malformed():
    assert get_api_value(CapturedState(label="x", snapshot={}), "isDoorOpen") is None
    assert get_api_value(CapturedState(label="x", snapshot={"api_state": None}), "isDoorOpen") is None
    assert get_api_value(CapturedState(label="x", snapshot={"api_state": "not-a-dict"}), "x") is None


# ── get_list_value (Step 4: generalizes accessory_conflict_crosscheck's
# getAddedAccList()-shaped input beyond accessories to any list-returning
# inventoried getter) ────────────────────────────────────────────────────────
def test_get_list_value_parses_json_stringified_list():
    # VerificationEngine's _API_SNAPSHOT_JS always JSON.stringifies a
    # getter's return value before it reaches Python — a list-valued
    # getter therefore arrives here as this exact shape: a JSON string,
    # not a native Python list.
    state = CapturedState(label="x", snapshot={
        "api_state": {"getAddedAccList": '["roof_rack","mud_flaps"]'}})
    assert get_list_value(state, "getAddedAccList") == ["roof_rack", "mud_flaps"]


def test_get_list_value_works_for_any_getter_name_not_just_accessories():
    """The whole point of this addition: it must not care what the getter
    is called — a hypothetical getActiveZones()-shaped collection API
    parses exactly the same way."""
    state = CapturedState(label="x", snapshot={
        "api_state": {"getActiveZones": '["front","rear"]'}})
    assert get_list_value(state, "getActiveZones") == ["front", "rear"]


def test_get_list_value_accepts_a_native_list_too():
    # Defensive: if a future/alternate capture path ever hands this a
    # value that's already a parsed list (not a JSON string), it must
    # still work rather than assume one specific upstream shape.
    state = CapturedState(label="x", snapshot={
        "api_state": {"getAddedAccList": ["roof_rack", 42]}})
    assert get_list_value(state, "getAddedAccList") == ["roof_rack", "42"]


def test_get_list_value_none_when_getter_absent():
    state = CapturedState(label="x", snapshot={"api_state": {"other": "[]"}})
    assert get_list_value(state, "getAddedAccList") is None


def test_get_list_value_none_when_value_is_not_list_shaped():
    # A scalar-valued getter (e.g. getCurrentColor -> "Red") must degrade
    # to None here, never be coerced into a fabricated single-item list.
    state = CapturedState(label="x", snapshot={
        "api_state": {"getCurrentColor": '"Red"'}})
    assert get_list_value(state, "getCurrentColor") is None


def test_get_list_value_none_on_truncated_or_malformed_json():
    # VerificationEngine caps every getter's JSON.stringify()'d value at
    # 500 chars — a long collection can arrive here as invalid,
    # mid-array-truncated JSON. Must degrade to None, never raise.
    state = CapturedState(label="x", snapshot={
        "api_state": {"getAddedAccList": '["roof_rack","mud_fla'}})
    assert get_list_value(state, "getAddedAccList") is None


def test_get_list_value_never_raises_on_malformed_state():
    assert get_list_value(CapturedState(label="x", snapshot={}), "x") is None
    assert get_list_value(CapturedState(label="x", snapshot={"api_state": None}), "x") is None
