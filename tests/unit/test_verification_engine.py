"""Unit tests — discovery/verification.py Multi-Channel Verification Engine
(Phase 1). Every scenario runs against a simulated 'page world' whose
channels evolve under test control, so all verdict paths are deterministic.
"""
import pytest

import discovery.verification as verification_module
from discovery.one3d_inventory import One3DInventory
from discovery.verification import (
    CONFIRMED,
    INCONCLUSIVE,
    REJECTED,
    CHANNEL_WEIGHTS,
    VerificationEngine,
    _CANVAS_SENTINEL,
    _slow_getters_for,
)
from discovery.webgl.snapshot import RendererInfo, WebGLDetectionResult

from tests.conftest import FakePlaywrightPage


@pytest.fixture(autouse=True)
def _clear_slow_getters_registry():
    """_SLOW_GETTERS is module-level, keyed by id(driver), and persists for
    the whole test session — since Python can reuse a garbage-collected
    object's id, a stale entry from an earlier test could otherwise leak
    into a later one that happens to get the same id. Same defensive reset
    pattern as test_browser_manager_flight_recorder.py's autouse fixture."""
    verification_module._SLOW_GETTERS.clear()
    yield
    verification_module._SLOW_GETTERS.clear()


class World:
    """Simulated page state; the router serves engine snapshots from it."""

    def __init__(self, api=None, api_durations=None, canvas_ms=0.0):
        self.url = "https://example.com/conf"
        self.text = 111
        self.aria = 5
        self.canvas = "48211:0"
        self.canvas_ms = canvas_ms                  # simulated canvas read-back cost
        self.dom_shape = "1500#42"
        self.resources = 100
        self.mutations = 1000
        self.api = dict(api or {})                 # getter name -> serialized value
        self.api_durations = dict(api_durations or {})  # getter name -> simulated ms
        self.on_snapshot = None                    # idle-noise hook, runs per snapshot
        self.canvas_reads = 0                       # counts snapshots that actually read canvas

    def router(self, script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            if self.on_snapshot:
                self.on_snapshot(self)
            # Mirrors discovery/verification.py's real _SNAPSHOT_JS: `arg` is
            # the `includeCanvas` flag VerificationEngine.snapshot() now
            # always passes — a real canvas read (and its cost) only
            # happens when it's true, exactly like the production script.
            include_canvas = arg if arg is not None else True
            if include_canvas:
                self.canvas_reads += 1
            return {"url": self.url, "text": self.text, "aria": self.aria,
                    "canvas": self.canvas if include_canvas else None,
                    "canvas_ms": self.canvas_ms if include_canvas else 0.0,
                    "dom_shape": self.dom_shape,
                    "resources": self.resources, "mutations": self.mutations}
        if "__UCIP_API_SNAPSHOT__" in script:
            api_global, getters = arg
            values = {g: self.api.get(g) for g in getters}
            durations = {g: self.api_durations.get(g, 0.0) for g in getters}
            return {"values": values, "durations": durations}
        return None


def _engine(world, inventory=None, driver=None, **kw):
    kw.setdefault("max_wait", 0.3)
    kw.setdefault("poll_interval", 0.02)
    kw.setdefault("idle_window", 0.02)
    kw.setdefault("slow_getter_threshold_ms", 100.0)
    driver = driver or FakePlaywrightPage(script_router=world.router)
    return VerificationEngine(driver, api_inventory=inventory, **kw)


# ── Positive verification ────────────────────────────────────────────────────
def test_confirmed_by_multiple_channels():
    world = World()

    def action():
        world.text = 999
        world.aria = 6
        world.mutations += 500
        return True

    result = _engine(world).verify(action)
    assert result.verdict == CONFIRMED
    assert result.confirmed
    used = result.channels_used()
    assert "text" in used and "aria" in used and "mutations" in used
    assert result.confidence == 1.0        # 0.7 + 0.6 + 0.6 capped
    assert "independent evidence" in result.reason
    assert result.duration_s < 0.3         # early exit, not full max_wait


def test_confirmed_by_single_strong_channel_missing_api():
    """Missing-API fallback: no inventory → api_state unavailable; a
    visible-text change alone (weight 0.7 ≥ 0.6) still confirms."""
    world = World()

    def action():
        world.text = 222
        return True

    result = _engine(world).verify(action)
    assert result.verdict == CONFIRMED
    assert result.channels_used() == ["text"]
    assert "api_state" in result.channels_unavailable
    assert result.confidence == pytest.approx(0.7)


def test_change_arriving_late_is_caught_by_adaptive_poll():
    """A slow 3D swap: the change lands only on a later poll — the engine
    keeps polling instead of judging on the first read."""
    world = World()
    countdown = {"polls": 3}

    def delayed_noise(w):
        countdown["polls"] -= 1
        if countdown["polls"] <= 0:
            w.text = 777

    def action():
        world.on_snapshot = delayed_noise
        return True

    result = _engine(world).verify(action)
    assert result.verdict == CONFIRMED
    assert "text" in result.channels_used()


# ── False-negative prevention (the MG scenario) ──────────────────────────────
def test_mg_false_negative_prevented_blind_canvas():
    """THE Phase 1 acceptance case: a WebGL canvas whose signature never
    changes (no preserveDrawingBuffer) must not veto a real variant swap
    that runtime-API state and a network burst both prove happened."""
    world = World(api={"getCurrentVariant": '"V1"'})
    inv = One3DInventory(methods={"getCurrentVariant", "changeVariant"})

    def action():
        # canvas stays EXACTLY the same — the old single-channel signature
        # saw "no change" here and produced DEFAULT_VARIANT.
        world.api["getCurrentVariant"] = '"V2"'
        world.resources += 40            # model/texture fetch burst
        return True

    result = _engine(world, inventory=inv).verify(action)
    assert result.verdict == CONFIRMED
    used = result.channels_used()
    assert "api_state" in used and "resources" in used
    assert "canvas" not in used          # blind channel contributed nothing
    canvas_evidence = [e for e in result.evidence if e.channel == "canvas"]
    assert canvas_evidence and canvas_evidence[0].changed is False
    assert result.confidence == 1.0


# ── False-positive prevention ────────────────────────────────────────────────
def test_idle_animation_noise_cannot_confirm():
    """A continuously-rendering canvas changes at idle → calibration marks
    it noisy → an action that changes nothing else is REJECTED, no matter
    how much the canvas keeps flickering."""
    world = World()
    frame = {"n": 0}

    def render_loop(w):
        frame["n"] += 1
        w.canvas = f"48211:{frame['n']}"

    world.on_snapshot = render_loop
    result = _engine(world).verify(lambda: True)
    assert result.verdict == REJECTED
    assert "canvas" in result.channels_noisy
    assert result.confidence == 0.0
    assert "no change on any quiet channel" in result.failure_reason


def test_idle_mutation_trickle_does_not_confirm_but_burst_does():
    """Numeric channels calibrate an idle rate: a background trickle stays
    below threshold; a genuine post-action burst crosses it."""
    world = World()
    world.on_snapshot = lambda w: setattr(w, "mutations", w.mutations + 2)

    quiet = _engine(world).verify(lambda: True)
    mut = [e for e in quiet.evidence if e.channel == "mutations"]
    assert mut and mut[0].changed is False    # trickle filtered

    world2 = World()
    world2.on_snapshot = lambda w: setattr(w, "mutations", w.mutations + 2)

    def burst():
        world2.mutations += 800
        world2.text = 555                     # partner evidence
        return True

    result = _engine(world2).verify(burst)
    assert result.verdict == CONFIRMED
    assert "mutations" in result.channels_used()


def test_weak_single_channel_cannot_confirm_alone():
    """Canvas (0.5) below CONFIRM threshold (0.6): a canvas-only change is
    INCONCLUSIVE — a quiet-at-calibration animation that starts later must
    never single-handedly 'verify' a selection."""
    world = World()

    def action():
        world.canvas = "99999:1"
        return True

    result = _engine(world).verify(action)
    assert result.verdict == INCONCLUSIVE
    assert "weak evidence" in result.failure_reason
    assert result.confidence == pytest.approx(0.5)


# ── Inconclusive honesty ─────────────────────────────────────────────────────
def test_no_observation_power_is_inconclusive_not_rejected():
    """Unknown-configurator worst case: every channel unreadable — the
    engine must say INCONCLUSIVE, never fabricate a rejection."""
    world = World()
    for ch in ("url", "text", "aria", "canvas", "dom_shape",
               "resources", "mutations"):
        setattr(world, ch, None)

    result = _engine(world).verify(lambda: True)
    assert result.verdict == INCONCLUSIVE
    assert "insufficient observation power" in result.failure_reason
    assert result.confidence == 0.0


# ── Action outcomes ──────────────────────────────────────────────────────────
def test_action_reporting_failure_is_rejected():
    result = _engine(World()).verify(lambda: False)
    assert result.verdict == REJECTED
    assert result.failure_reason == "action reported failure"


def test_action_raising_is_rejected_never_propagates():
    def boom():
        raise RuntimeError("click intercepted")

    result = _engine(World()).verify(boom)
    assert result.verdict == REJECTED
    assert "action raised" in result.failure_reason


# ── Runtime API getter gating ────────────────────────────────────────────────
def test_getter_selection_is_read_only_and_inventory_gated():
    inv = One3DInventory(methods={
        "getVariantList", "getCurrentVariant", "getColorData",   # getters
        "toggleDoors", "loadModel", "setColor", "changeVariant",  # actions
        "isDoorOpen",          # excluded: name contains an action verb (open)
        "captureScreenshot",   # excluded: not getter-named
    })
    assert VerificationEngine._select_getters(inv) == [
        "getColorData", "getCurrentVariant", "getVariantList"]
    assert VerificationEngine._select_getters(None) == []


# ── Getter-health redesign (Playwright-native, no dedicated scan phase) ──────
# verify_getter_health() and inventory.verified_getters no longer exist —
# health is learned lazily from real snapshot() durations, and the
# exclusion set lives in discovery.verification._SLOW_GETTERS, keyed by
# driver identity, shared across every VerificationEngine on that driver.
def test_normal_snapshot_returns_values_and_records_no_slow_getters():
    """The common case (every getter fast): api_state is populated exactly
    as before, and nothing gets excluded."""
    world = World(api={"getVariantList": '"V1"'})
    inv = One3DInventory(methods={"getVariantList"})
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, inventory=inv, driver=driver)

    result = engine.verify(lambda: True)
    assert "api_state" not in result.channels_unavailable
    assert _slow_getters_for(driver) == set()


def test_slow_getter_is_detected_and_excluded_from_next_snapshot():
    """A getter whose measured duration exceeds the configured threshold
    is recorded — and, once THIS verify() cycle completes, is excluded
    from every later snapshot on the same driver."""
    world = World(
        api={"getFast": '"ok"', "getSlow": '"ok"'},
        api_durations={"getSlow": 9000.0},   # far over the 100ms test threshold
    )
    inv = One3DInventory(methods={"getFast", "getSlow"})
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, inventory=inv, driver=driver)

    engine.verify(lambda: True)
    assert _slow_getters_for(driver) == {"getSlow"}

    # Next cycle: getSlow must not even be requested any more.
    seen_getters = []
    original_router = world.router

    def spying_router(script, arg=None):
        if "__UCIP_API_SNAPSHOT__" in script:
            seen_getters.append(list(arg[1]))
        return original_router(script, arg)

    driver.script_router = spying_router
    engine.verify(lambda: True)
    assert all("getSlow" not in getters for getters in seen_getters)
    assert all("getFast" in getters for getters in seen_getters)


def test_exclusion_shared_across_verification_cycles_same_engine():
    """Requirement 5: the same slow getter is never paid for twice during
    one session — verified here across two separate verify() calls on the
    SAME engine instance."""
    world = World(
        api={"getSlow": '"ok"'},
        api_durations={"getSlow": 9000.0},
    )
    inv = One3DInventory(methods={"getSlow"})
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, inventory=inv, driver=driver)

    engine.verify(lambda: True)
    assert "getSlow" in _slow_getters_for(driver)

    # Second cycle starts with an EMPTY active-getter set (getSlow already
    # excluded, and it was the only candidate) — api_state is therefore
    # unavailable, not attempted again.
    result2 = engine.verify(lambda: True)
    assert "api_state" in result2.channels_unavailable


def test_exclusion_shared_across_verification_engine_instances():
    """Requirement 5, cross-instance: a SECOND VerificationEngine
    constructed against the same driver (mirrors 'one per plugin's FOVE
    hook' in the real pipeline) must see the exclusion the FIRST instance
    discovered, without re-measuring it itself."""
    world = World(
        api={"getSlow": '"ok"'},
        api_durations={"getSlow": 9000.0},
    )
    inv = One3DInventory(methods={"getSlow"})
    driver = FakePlaywrightPage(script_router=world.router)

    engine_a = _engine(world, inventory=inv, driver=driver)
    engine_a.verify(lambda: True)
    assert "getSlow" in _slow_getters_for(driver)

    engine_b = _engine(world, inventory=inv, driver=driver)
    result_b = engine_b.verify(lambda: True)
    assert "api_state" in result_b.channels_unavailable


def test_slow_getter_excluded_from_rest_of_same_cycle_once_discovered():
    """Fixed 2026-07-30 (was 'Requirement 6', asserting the opposite): a
    getter measured as slow on THIS cycle's very first snapshot must be
    excluded from every LATER snapshot in the SAME cycle too — calibrate()'s
    re-taken s1, its s2, and verify()'s own after-snapshot — not just
    starting with the next verify() cycle. Before this fix, a getter that
    takes ~50s per call (root-caused live, see this module's docstring) was
    still called 2-3 more times within the very cycle that caught it,
    turning one slow call into a multi-minute stall. api_state still never
    needs an intersection-based key comparison in assess(): the getter is
    dropped from _active_getters before s2 is taken (not between s1 and
    s2), so every snapshot from s1's retake onward agrees on an identical,
    already-reduced getter set — getFast (never slow) keeps appearing in
    every one of them."""
    world = World(
        api={"getFast": '"ok"', "getSlow": '"V1"'},
        api_durations={"getSlow": 9000.0},
    )
    inv = One3DInventory(methods={"getFast", "getSlow"})
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, inventory=inv, driver=driver)

    seen_getters = []
    original_router = world.router

    def spying_router(script, arg=None):
        if "__UCIP_API_SNAPSHOT__" in script:
            seen_getters.append(list(arg[1]))
        return original_router(script, arg)

    driver.script_router = spying_router

    def action():
        world.api["getSlow"] = '"V2"'
        return True

    engine.verify(action)
    # getSlow is measured exactly once — the snapshot that discovers it's
    # slow — then dropped from every later snapshot in this SAME cycle.
    assert len(seen_getters) >= 3
    assert "getSlow" in seen_getters[0]
    assert all("getSlow" not in getters for getters in seen_getters[1:])
    assert all("getFast" in getters for getters in seen_getters)
    # The shared, session-wide registry still records it, same as before.
    assert "getSlow" in _slow_getters_for(driver)


def test_getter_that_only_throws_is_not_excluded():
    """Throwing is already handled per-getter inside the snapshot script
    (cheap, self-limiting) — only genuine slowness triggers the shared
    exclusion. A getter absent from World.api (i.e. never resolves to a
    usable value) must not appear in the exclusion set on that basis
    alone."""
    world = World(api={}, api_durations={})   # getMissing never "exists"
    inv = One3DInventory(methods={"getMissing"})
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, inventory=inv, driver=driver)

    engine.verify(lambda: True)
    assert _slow_getters_for(driver) == set()


# ── Getter health via bare snapshot() (2026-08-02) ───────────────────────────
# engines/functional_outcome/state_capture.py's StateCapture.capture() calls
# snapshot() directly and never calls verify() at all — these tests mirror
# the verify()-based getter-health tests above, but exercise EXACTLY that
# call pattern, proving the exclusion now reaches it too (the confirmed root
# cause of the getModel/getScene stall: it used to only ever reach verify()).
def test_slow_getter_via_bare_snapshot_is_excluded_from_next_bare_snapshot():
    world = World(
        api={"getFast": '"ok"', "getSlow": '"ok"'},
        api_durations={"getSlow": 9000.0},   # far over the 100ms test threshold
    )
    inv = One3DInventory(methods={"getFast", "getSlow"})
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, inventory=inv, driver=driver)

    s1 = engine.snapshot()
    assert s1["api_state"] == {"getFast": '"ok"', "getSlow": '"ok"'}
    assert "getSlow" in _slow_getters_for(driver)

    seen_getters = []
    original_router = world.router

    def spying_router(script, arg=None):
        if "__UCIP_API_SNAPSHOT__" in script:
            seen_getters.append(list(arg[1]))
        return original_router(script, arg)

    driver.script_router = spying_router

    s2 = engine.snapshot()
    assert s2["api_state"] == {"getFast": '"ok"'}   # getSlow silently omitted
    assert all("getSlow" not in getters for getters in seen_getters)
    assert all("getFast" in getters for getters in seen_getters)


def test_slow_getter_via_bare_snapshot_shared_with_new_engine_instance():
    """Mirrors test_exclusion_shared_across_verification_engine_instances,
    but the FIRST instance discovers it via a bare snapshot() call (the
    StateCapture pattern) instead of verify() — proving a getter learned
    slow in one colors/variants/environment FOVE pass protects every
    later pass, module, and variant sharing the same driver."""
    world = World(
        api={"getSlow": '"ok"'},
        api_durations={"getSlow": 9000.0},
    )
    inv = One3DInventory(methods={"getSlow"})
    driver = FakePlaywrightPage(script_router=world.router)

    engine_a = _engine(world, inventory=inv, driver=driver)
    engine_a.snapshot()
    assert "getSlow" in _slow_getters_for(driver)

    # A brand-new engine instance (mirrors a fresh StateCapture for the next
    # module/variant) must start already knowing not to call it.
    engine_b = _engine(world, inventory=inv, driver=driver)
    snap_b = engine_b.snapshot()
    assert snap_b["api_state"] is None   # getSlow was the only candidate


def test_slow_getter_discovered_via_verify_reaches_a_bare_snapshot_caller():
    """Cross-path sharing: a getter proven slow through the verify()-based
    path (e.g. a generic-picker confirmation click during discovery) must
    also protect a LATER, bare snapshot()-only caller (a FOVE capture)
    sharing the same driver — not just callers of the same kind."""
    world = World(
        api={"getSlow": '"ok"'},
        api_durations={"getSlow": 9000.0},
    )
    inv = One3DInventory(methods={"getSlow"})
    driver = FakePlaywrightPage(script_router=world.router)

    verify_engine = _engine(world, inventory=inv, driver=driver)
    verify_engine.verify(lambda: True)
    assert "getSlow" in _slow_getters_for(driver)

    fove_engine = _engine(world, inventory=inv, driver=driver)
    snap = fove_engine.snapshot()
    assert snap["api_state"] is None


def test_bare_snapshot_getter_exclusion_logs_once_and_matches_verify_wording():
    """The log message moved from verify()'s finally block into snapshot()
    itself — confirm it still fires, with the same wording downstream
    tooling/log-scraping may already depend on."""
    world = World(
        api={"getSlow": '"ok"'},
        api_durations={"getSlow": 9000.0},
    )
    inv = One3DInventory(methods={"getSlow"})
    driver = FakePlaywrightPage(script_router=world.router)

    class _Logger:
        def __init__(self):
            self.infos = []

        def info(self, msg, **kw):
            self.infos.append(msg)

    logger = _Logger()
    engine = _engine(world, inventory=inv, driver=driver, logger=logger)
    engine.snapshot()

    matches = [m for m in logger.infos if "excluding slow runtime-API getter" in m]
    assert len(matches) == 1
    assert "getSlow" in matches[0]


def test_verify_based_getter_exclusion_logs_exactly_once_not_twice():
    """Regression guard: the exclusion log fires exactly once per verify()
    cycle — from _end_frozen_window(), called once by verify()'s own
    finally — not zero times (a discovery never reaching the merge) or
    twice (a duplicated log site)."""
    world = World(
        api={"getSlow": '"ok"'},
        api_durations={"getSlow": 9000.0},
    )
    inv = One3DInventory(methods={"getSlow"})
    driver = FakePlaywrightPage(script_router=world.router)

    class _Logger:
        def __init__(self):
            self.infos = []

        def info(self, msg, **kw):
            self.infos.append(msg)

    logger = _Logger()
    engine = _engine(world, inventory=inv, driver=driver, logger=logger)
    engine.verify(lambda: True)

    matches = [m for m in logger.infos if "excluding slow runtime-API getter" in m]
    assert len(matches) == 1


# ── Frozen windows (2026-08-02) ───────────────────────────────────────────────
# A confirmed regression (found via a real-timing probe against this exact
# scenario) in an earlier version of this fix: propagating a newly-slow
# getter into _active_getters immediately, unconditionally, inside
# snapshot() broke verify()'s own before/after api_state comparison the
# moment a getter went slow mid-cycle — an inert action (no state change at
# all) was reported CONFIRMED, confidence 1.0, purely because api_state's
# dict shrank a key between the before-snapshot and a later poll snapshot.
# These tests lock in the fix: _begin_frozen_window()/_end_frozen_window()
# keep _active_getters frozen for the whole window, no matter how many
# snapshot() calls happen inside it or how many of them discover something
# newly slow.
def test_getter_discovered_mid_poll_does_not_desync_before_after_shape():
    """The exact regression scenario: a SECOND verify() cycle on the same
    engine (so calibrate() does not run — this is not calibrate()'s own
    first-cycle guard being exercised), a no-op action, and a getter that
    only becomes slow starting the second post-action poll snapshot. Before
    the fix: CONFIRMED, confidence 1.0, from a shape mismatch alone.
    After: REJECTED, confidence 0 — nothing actually changed."""
    world = World(
        api={"getFast": '"1"', "getSpike": '"1"'},
        api_durations={"getSpike": 0.0},
    )
    inv = One3DInventory(methods={"getFast", "getSpike"})
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, inventory=inv, driver=driver,
                     max_wait=1.0, poll_interval=0.02)

    engine.verify(lambda: True)   # first cycle — establishes self._noisy

    calls = {"n": 0}

    def bump(w):
        calls["n"] += 1
        if calls["n"] >= 2:      # fast for `before`, slow from then on
            w.api_durations["getSpike"] = 9000.0

    world.on_snapshot = bump

    result = engine.verify(lambda: True)   # second cycle — no calibrate()
    assert result.verdict == REJECTED
    assert result.confidence == 0.0
    assert "getSpike" in _slow_getters_for(driver)   # still learned, just deferred


def test_bare_snapshot_calls_still_get_immediate_exclusion_not_windowed():
    """The frozen-window rule is scoped to windows — a bare snapshot()
    caller with no window open (mirrors discovery/api_variant_picker.py's
    _current_variant_name(), a single uncompared read) still benefits from
    immediate propagation, unchanged from before frozen windows existed."""
    world = World(
        api={"getFast": '"1"', "getSlow": '"1"'},
        api_durations={"getSlow": 9000.0},
    )
    inv = One3DInventory(methods={"getFast", "getSlow"})
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, inventory=inv, driver=driver)

    engine.snapshot()
    assert "getSlow" in _slow_getters_for(driver)   # no window was ever opened


def test_frozen_window_keeps_shape_stable_across_many_bare_snapshots():
    """Exercises _begin_frozen_window()/_end_frozen_window() directly, the
    same way StateCapture and toggles.py's fallback use them — several
    bare snapshot() calls inside one window must all agree on api_state's
    key set, even when one of them discovers a new slow getter, and the
    discovery must only reach the shared registry once the window closes."""
    world = World(
        api={"getFast": '"1"', "getSpike": '"1"'},
        api_durations={"getSpike": 0.0},
    )
    inv = One3DInventory(methods={"getFast", "getSpike"})
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, inventory=inv, driver=driver)

    engine._begin_frozen_window()
    s1 = engine.snapshot()
    world.api_durations["getSpike"] = 9000.0
    s2 = engine.snapshot()   # discovers getSpike slow — must not shrink yet
    s3 = engine.snapshot()   # still must not shrink, same window

    assert set(s1["api_state"]) == set(s2["api_state"]) == set(s3["api_state"])
    assert _slow_getters_for(driver) == set()   # not merged yet — window open

    engine._end_frozen_window()
    assert "getSpike" in _slow_getters_for(driver)   # merged now that it's closed

    s4 = engine.snapshot()   # a NEW window (or none) — no longer requested
    assert "getSpike" not in (s4.get("api_state") or {})


def test_calibrate_with_reduction_disabled_keeps_earlier_snapshot_comparable():
    """toggles.py's _multi_channel_toggle_check scenario exactly: a caller
    captures its own baseline BEFORE calling calibrate() (calibrate()'s
    return value is not what gets compared here — the caller's own
    earlier snapshot is). allow_getter_reduction=False must stop
    calibrate() from shrinking _active_getters out from under that
    earlier snapshot, even when calibrate()'s own first snapshot
    discovers something newly slow."""
    world = World(
        api={"getFast": '"1"', "getSpike": '"1"'},
        api_durations={"getSpike": 0.0},
    )
    inv = One3DInventory(methods={"getFast", "getSpike"})
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, inventory=inv, driver=driver)

    engine._begin_frozen_window()
    before = engine.snapshot()   # caller's own earlier baseline

    world.api_durations["getSpike"] = 9000.0
    engine.calibrate(allow_getter_reduction=False)
    after = engine.snapshot()

    assert set(before["api_state"]) == set(after["api_state"])
    result = engine.assess(before, after)
    assert result.verdict == REJECTED and result.confidence == 0.0

    engine._end_frozen_window()
    assert "getSpike" in _slow_getters_for(driver)


def test_calibrate_default_reduction_still_protects_verifys_first_cycle():
    """The default (allow_getter_reduction=True, unchanged from before this
    parameter existed) must still give verify()'s own first-ever cycle the
    dac7a82 guarantee: a getter calibrate()'s own first snapshot proves
    slow is excluded from the rest of THIS cycle immediately, not called
    2-3 more times before the window closes."""
    world = World(
        api={"getFast": '"1"', "getSlow": '"1"'},
        api_durations={"getSlow": 9000.0},
    )
    inv = One3DInventory(methods={"getFast", "getSlow"})
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, inventory=inv, driver=driver)

    seen_getters = []
    original_router = world.router

    def spy(script, arg=None):
        if "__UCIP_API_SNAPSHOT__" in script:
            seen_getters.append(list(arg[1]))
        return original_router(script, arg)

    driver.script_router = spy

    engine.verify(lambda: True)
    assert "getSlow" in seen_getters[0]
    assert all("getSlow" not in getters for getters in seen_getters[1:])


# ── Canvas read-back health (2026-08-01) ─────────────────────────────────────
# Mirrors the getter-health tests above: the canvas channel's own JS payload
# now times itself (canvas_ms) exactly like each getter does, and a read
# proven pathologically slow is excluded via the SAME shared, per-driver
# registry (_CANVAS_SENTINEL instead of a getter name) — root-caused live on
# a real post-color-change FOVE capture (~307s for one read; see
# discovery/verification.py's _SNAPSHOT_JS canvas comment).
def test_fast_canvas_read_is_never_excluded_and_stays_in_evidence():
    """The common case: canvas read-back is fast — behavior (including
    canvas remaining usable evidence) is completely unchanged."""
    world = World(canvas_ms=5.0)
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, driver=driver)

    def action():
        world.canvas = "99999:1"
        world.text = 222
        return True

    result = engine.verify(action)
    assert result.verdict == CONFIRMED
    assert "canvas" in result.channels_used()
    assert _CANVAS_SENTINEL not in _slow_getters_for(driver)
    assert world.canvas_reads > 1        # canvas kept being read every snapshot


def test_slow_canvas_read_is_detected_and_excluded_from_later_snapshots():
    """A canvas read whose measured duration exceeds the configured
    threshold is recorded immediately (not deferred to a verify()-cycle
    boundary — see snapshot()'s own docstring) and excluded from every
    later snapshot on the same driver, same instance included."""
    world = World(canvas_ms=9000.0)   # far over the 100ms test threshold
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, driver=driver)

    def action():
        world.text = 222   # partner evidence so the verdict isn't starved
        return True

    result = engine.verify(action)
    assert result.verdict == CONFIRMED
    assert _CANVAS_SENTINEL in _slow_getters_for(driver)
    # Exactly one snapshot actually paid for a canvas read (the one that
    # measured it as slow) — every other snapshot in this same cycle
    # (calibration's two + verify()'s post-action read) skipped it.
    assert world.canvas_reads == 1
    assert "canvas" in result.channels_unavailable


def test_canvas_exclusion_shared_across_verification_engine_instances():
    """Cross-instance sharing (mirrors test_exclusion_shared_across_
    verification_engine_instances for getters): a SECOND VerificationEngine
    on the same driver must see the exclusion the FIRST instance found,
    without re-measuring (and re-paying for) it itself."""
    world = World(canvas_ms=9000.0)
    driver = FakePlaywrightPage(script_router=world.router)

    engine_a = _engine(world, driver=driver)
    engine_a.verify(lambda: True)
    assert _CANVAS_SENTINEL in _slow_getters_for(driver)
    reads_after_a = world.canvas_reads

    engine_b = _engine(world, driver=driver)
    result_b = engine_b.verify(lambda: True)
    assert "canvas" in result_b.channels_unavailable
    assert world.canvas_reads == reads_after_a   # engine_b never read canvas at all


def test_canvas_exclusion_applies_immediately_to_raw_snapshot_calls():
    """FOVE's engines/functional_outcome/state_capture.py drives
    snapshot() directly and never calls verify() — the exclusion must take
    effect on the very next snapshot() call regardless, not only inside a
    verify() cycle."""
    world = World(canvas_ms=9000.0)
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, driver=driver)

    s1 = engine.snapshot()
    assert s1["canvas"] == world.canvas   # first read still succeeds
    assert world.canvas_reads == 1

    s2 = engine.snapshot()
    assert s2["canvas"] is None           # excluded starting the very next call
    assert world.canvas_reads == 1        # no second expensive read was paid for
    assert _CANVAS_SENTINEL in _slow_getters_for(driver)


def test_slow_canvas_does_not_affect_slow_getter_exclusion_or_vice_versa():
    """The two exclusion kinds share one registry (disjoint namespaces) but
    must never cross-contaminate: a slow canvas read doesn't exclude a
    perfectly fine getter, and a slow getter doesn't exclude canvas."""
    world = World(
        api={"getFast": '"ok"'}, api_durations={"getFast": 1.0},
        canvas_ms=9000.0,
    )
    inv = One3DInventory(methods={"getFast"})
    driver = FakePlaywrightPage(script_router=world.router)
    engine = _engine(world, inventory=inv, driver=driver)

    result = engine.verify(lambda: True)
    assert _CANVAS_SENTINEL in _slow_getters_for(driver)
    assert "getFast" not in _slow_getters_for(driver)
    assert "api_state" not in result.channels_unavailable   # getFast still ran


# ── Result contract ──────────────────────────────────────────────────────────
def test_result_to_dict_reports_all_required_fields():
    world = World()

    def action():
        world.text = 4
        return True

    d = _engine(world).verify(action).to_dict()
    for key in ("verdict", "confidence", "evidence", "channels_used",
                "channels_noisy", "channels_unavailable", "reason",
                "failure_reason", "duration_s"):
        assert key in d
    assert all({"channel", "weight", "changed", "detail"} <= set(e)
               for e in d["evidence"])


# ── target_values (Step 3) — additive, never changes the verdict ────────────
def test_matches_target_scalar_and_dict_subset():
    from discovery.verification import matches_target
    assert matches_target("Red", "Red") is True
    assert matches_target("Red", "Blue") is False
    # dict target against dict actual: SUBSET match, not full equality —
    # lets a caller target one specific api_state getter without
    # predicting every other getter's value.
    assert matches_target({"getColor": "Red", "getTrim": "Sport"},
                           {"getColor": "Red"}) is True
    assert matches_target({"getColor": "Blue"}, {"getColor": "Red"}) is False
    # malformed input degrades to False, never raises
    assert matches_target(object(), object()) is False


def test_target_values_omitted_matches_target_values_none_byte_identical():
    """Supplying target_values=None (the default at every existing call
    site) must produce the exact same VerificationResult as calling
    verify()/assess() with no target_values argument at all — the whole
    point of this being additive."""
    def make_and_run(**verify_kwargs):
        world = World()

        def action():
            world.text = 222
            return True

        return _engine(world).verify(action, **verify_kwargs)

    no_arg = make_and_run()
    explicit_none = make_and_run(target_values=None)
    assert no_arg.verdict == explicit_none.verdict == CONFIRMED
    assert no_arg.confidence == explicit_none.confidence
    assert all(e.matched_target is None for e in no_arg.evidence)
    assert all(e.matched_target is None for e in explicit_none.evidence)


def test_target_value_on_api_state_records_matched_true_and_false():
    inv = One3DInventory(methods={"getCurrentVariant"})

    world = World(api={"getCurrentVariant": '"V1"'})

    def action():
        world.api["getCurrentVariant"] = '"V2"'
        return True

    matched = _engine(world, inventory=inv).verify(
        action, target_values={"api_state": {"getCurrentVariant": '"V2"'}})
    api_ev = [e for e in matched.evidence if e.channel == "api_state"][0]
    assert api_ev.changed is True
    assert api_ev.matched_target is True
    # target_values never influences the verdict computation itself
    assert matched.verdict == CONFIRMED

    world2 = World(api={"getCurrentVariant": '"V1"'})

    def action2():
        world2.api["getCurrentVariant"] = '"V2"'
        return True

    mismatched = _engine(world2, inventory=inv).verify(
        action2, target_values={"api_state": {"getCurrentVariant": '"V3"'}})
    api_ev2 = [e for e in mismatched.evidence if e.channel == "api_state"][0]
    assert api_ev2.changed is True           # it DID change...
    assert api_ev2.matched_target is False    # ...just not to the target
    assert mismatched.verdict == CONFIRMED    # still CONFIRMED — changed=True stands


def test_no_target_supplied_leaves_matched_target_none():
    """The default, and every existing call site — matched_target must
    stay None so this field is invisible to every pre-Step-3 consumer."""
    world = World()

    def action():
        world.text = 4
        return True

    result = _engine(world).verify(action)
    assert all(e.matched_target is None for e in result.evidence)


def test_channel_weights_confirm_threshold_relationship():
    """Structural invariant: no single 'weak' channel (canvas, dom_shape,
    url) may reach the confirm threshold alone; every 'strong' channel
    (api_state, resources, text, mutations) can."""
    from discovery.verification import CONFIRM_WEIGHT
    for ch in ("canvas", "dom_shape", "url"):
        assert CHANNEL_WEIGHTS[ch] < CONFIRM_WEIGHT
    for ch in ("api_state", "resources", "text", "mutations"):
        assert CHANNEL_WEIGHTS[ch] >= CONFIRM_WEIGHT


# ── webgl_scene channel (FOVE Integration, 2026-07-21) ───────────────────────
# World's own router (this file's simulated 'page world', used by every test
# above) never recognizes discovery/webgl/'s JS payloads — it falls through
# to the router's final `return None`, exactly like any script it doesn't
# recognize. That is deliberately what proves the regression-safety net
# every existing test above already relies on implicitly: webgl_scene stays
# unavailable (contributes nothing) unless a test below explicitly fakes
# WebGL presence via monkeypatching the two module-level names
# discovery/verification.py calls (webgl_detector, webgl_renderer) — real
# browser behavior is exercised live by tools/webgl_validate.py, not here.
class _FakeWebGLDetectorModule:
    def __init__(self, present: bool):
        self._present = present

    def detect(self, js_exec):
        return WebGLDetectionResult(present=self._present)


class _FakeWebGLRendererModule:
    """`fn` is called with no arguments on every read() — lets a test
    return a fixed value, a sequence (via itertools.count/a closure), or
    a per-call-incrementing value without needing to match verification.
    py's exact call signature (it only ever calls `webgl_renderer.read
    (js_exec)`, no kwargs)."""

    def __init__(self, fn):
        self._fn = fn

    def read(self, js_exec):
        return self._fn()


def _rendinfo(geometries=0, textures=0, stats_source="threejs_renderer_info"):
    return RendererInfo(available=True, geometries=geometries,
                        textures_used=textures, stats_source=stats_source)


def test_webgl_scene_unavailable_with_fake_driver_world_by_default():
    world = World()
    result = _engine(world).verify(lambda: True)
    assert "webgl_scene" in result.channels_unavailable


def test_webgl_scene_unavailable_when_no_webgl_context(monkeypatch):
    monkeypatch.setattr(verification_module, "webgl_detector",
                        _FakeWebGLDetectorModule(present=False))
    world = World()
    result = _engine(world).verify(lambda: True)
    assert "webgl_scene" in result.channels_unavailable


def test_webgl_scene_unavailable_when_renderer_stats_unreachable(monkeypatch):
    """WebGL context present (e.g. Babylon.js/raw WebGL/an unreachable
    Three.js renderer instance) but no engine renderer.info-shaped bonus
    stats found — degrades to unavailable, never a fabricated 0."""
    monkeypatch.setattr(verification_module, "webgl_detector",
                        _FakeWebGLDetectorModule(present=True))
    monkeypatch.setattr(verification_module, "webgl_renderer",
                        _FakeWebGLRendererModule(lambda: _rendinfo(stats_source="unavailable")))
    world = World()
    result = _engine(world).verify(lambda: True)
    assert "webgl_scene" in result.channels_unavailable


def test_webgl_scene_confirms_alone_on_real_resource_increase(monkeypatch):
    """A real content load (new geometry/texture registrations) is, on its
    own, strong enough evidence to confirm — same weight class as text."""
    monkeypatch.setattr(verification_module, "webgl_detector",
                        _FakeWebGLDetectorModule(present=True))
    calls = {"n": 0}

    def _next():
        calls["n"] += 1
        # calibrate() reads twice (flat, idle) -> before = 20; verify()'s
        # after-action read jumps to 45 -> delta 25, clears any plausible
        # idle-rate-derived threshold.
        return _rendinfo(geometries=10, textures=10) if calls["n"] <= 2 \
            else _rendinfo(geometries=20, textures=25)

    monkeypatch.setattr(verification_module, "webgl_renderer", _FakeWebGLRendererModule(_next))
    world = World()
    result = _engine(world).verify(lambda: True)
    assert result.verdict == CONFIRMED
    assert "webgl_scene" in result.channels_used()
    ev = [e for e in result.evidence if e.channel == "webgl_scene"][0]
    assert ev.weight == CHANNEL_WEIGHTS["webgl_scene"]


def test_webgl_scene_idle_trickle_does_not_confirm(monkeypatch):
    """Mirrors test_idle_mutation_trickle_does_not_confirm_but_burst_does:
    a tiny +1-per-call background trickle (ordinary render-loop/engine
    bookkeeping churn, not a real content load) must never manufacture a
    false confirm on its own."""
    monkeypatch.setattr(verification_module, "webgl_detector",
                        _FakeWebGLDetectorModule(present=True))
    calls = {"n": 0}

    def _next():
        calls["n"] += 1
        return _rendinfo(geometries=10, textures=10 + calls["n"])

    monkeypatch.setattr(verification_module, "webgl_renderer", _FakeWebGLRendererModule(_next))
    world = World()
    result = _engine(world).verify(lambda: True)
    ev = [e for e in result.evidence if e.channel == "webgl_scene"]
    assert ev and ev[0].changed is False


def test_webgl_presence_checked_only_once_per_engine_instance(monkeypatch):
    """Performance contract: a page with no WebGL pays the presence-check
    cost exactly once per VerificationEngine instance, not once per
    snapshot() call — mirrors _select_getters' one-time-per-instance
    decision for api_state."""
    calls = {"n": 0}

    class _CountingDetector:
        def detect(self, js_exec):
            calls["n"] += 1
            return WebGLDetectionResult(present=False)

    monkeypatch.setattr(verification_module, "webgl_detector", _CountingDetector())
    engine = _engine(World())
    engine.snapshot()
    engine.snapshot()
    engine.snapshot()
    assert calls["n"] == 1


def test_webgl_scene_never_raises_when_detector_or_renderer_raise(monkeypatch):
    class _RaisingDetector:
        def detect(self, js_exec):
            raise RuntimeError("boom")

    monkeypatch.setattr(verification_module, "webgl_detector", _RaisingDetector())
    world = World()
    result = _engine(world).verify(lambda: True)   # must not raise
    assert "webgl_scene" in result.channels_unavailable


def test_webgl_scene_registered_with_expected_weight_and_can_confirm_alone():
    from discovery.verification import NUMERIC_CHANNELS, CONFIRM_WEIGHT
    assert "webgl_scene" in NUMERIC_CHANNELS
    assert NUMERIC_CHANNELS["webgl_scene"] == CHANNEL_WEIGHTS["webgl_scene"]
    assert NUMERIC_CHANNELS["webgl_scene"] >= CONFIRM_WEIGHT
