"""Integration tests — plugins/validators/toggles.py's additive FOVE hook.

Proves the four requirements from the wiring task directly:
  1. Non-intrusive: the plugin's own DOM-validation return value is
     byte-for-byte identical whether FOVE is disabled, enabled and
     succeeds, or enabled and internally fails.
  2. Off by default: no capture/oracle/persistence code runs at all
     unless functional_outcome.enabled is explicitly set.
  3. Data flow: when enabled, StateCapture -> oracles -> confidence
     scoring -> baseline_store actually happens end to end.
  4. Fault tolerance: a FOVE crash never propagates out of run().

DoorsPage.validate() itself (ToggleMixin's real click/wait/tooltip
timing) is deliberately NOT re-driven here — that's already covered by
existing tests elsewhere and would only add slow, unrelated timing to
this suite. It's monkeypatched to a fast, controlled return value so
these tests isolate exactly the new integration seam in run().
"""
from __future__ import annotations

import pytest

from discovery.blueprint import Component, RuntimeApiInfo, WebsiteBlueprint
from discovery.one3d_inventory import One3DInventory
from pages.doors_page import DoorsPage
from plugins.validators.toggles import TogglePlugin

from tests.conftest import FakeLogger, FakePlaywrightPage, FakePlaywrightElement

_DOOR_CSS = "button.door-toggle"


class _World:
    """Minimal VerificationEngine-compatible page world whose channels
    genuinely differ between successive snapshots (simulating the probe
    click having a real, observable effect) — mirrors tests/unit/
    test_verification_engine.py's / test_state_capture.py's router
    convention."""

    def __init__(self, api=None):
        self.n = 0
        self.api = dict(api or {})

    def router(self, script, arg=None):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            self.n += 1
            return {
                "url": "https://example.com/conf",
                "text": 100 + self.n,          # differs every call
                "aria": 1,
                "canvas": f"sig-{self.n}",       # differs every call
                "dom_shape": f"shape-{self.n}",  # differs every call
                "resources": 10,
                "mutations": 100 * self.n,
            }
        if "__UCIP_API_SNAPSHOT__" in script:
            return dict(self.api) or None
        return None


class _TracerWorld(_World):
    """_World plus the function-tracer protocol (install/clear/harvest/
    uninstall markers), so tests can assert the transition-evidence
    wiring. Kept separate from _World so every pre-existing test still
    exercises the degraded no-tracer path (router returns None for the
    tracer scripts -> function_tracer degrades to empty evidence)."""

    def __init__(self, api=None, traced_calls=None):
        super().__init__(api)
        self.traced_calls = list(traced_calls or [])
        self.tracer_installed = False
        self.install_count = 0
        self.uninstall_count = 0

    def router(self, script, arg=None):
        if "__UCIP_TRACER_INSTALL__" in script:
            self.install_count += 1
            self.tracer_installed = True
            return 7
        if "__UCIP_TRACER_CLEAR__" in script:
            return True
        if "__UCIP_TRACER_HARVEST__" in script:
            return list(self.traced_calls) if self.tracer_installed else []
        if "__UCIP_TRACER_UNINSTALL__" in script:
            self.uninstall_count += 1
            self.tracer_installed = False
            return True
        return super().router(script, arg)


def _driver(world):
    return FakePlaywrightPage(
        script_router=world.router,
        elements={_DOOR_CSS: [FakePlaywrightElement()]},
    )


def _component():
    return Component(kind="doors", source="pattern",
                     selectors={"selectors": [_DOOR_CSS]})


def _blueprint(with_inventory=False):
    inv = One3DInventory(methods={"toggleDoors", "isDoorOpen"}) if with_inventory else None
    return WebsiteBlueprint(
        url="https://example.com/conf",
        one3d=RuntimeApiInfo(present=with_inventory, inventory=inv),
    )


@pytest.fixture(autouse=True)
def _fast_door_validate(monkeypatch):
    """DoorsPage.validate() -> a fast, fixed result, invoking on_active()
    exactly where the real ToggleMixin.validate_toggle() does (once ON is
    confirmed) -- isolates run()'s own wiring from ToggleMixin's real
    click/wait timing while still exercising the on_active contract every
    dedicated toggle page now passes through."""
    def _fake_validate(self, variant="", on_active=None):
        if on_active is not None:
            on_active()
        return {"on": True, "off": True}
    monkeypatch.setattr(DoorsPage, "validate", _fake_validate)
    yield


@pytest.fixture(autouse=True)
def _fast_fove_probe(monkeypatch):
    monkeypatch.setattr(TogglePlugin, "_FOVE_PROBE_SETTLE_S", 0.0)
    yield


@pytest.fixture()
def _isolated_baseline(tmp_path, monkeypatch):
    """Route baseline_store writes at a module level so _fove_observe's
    own internal `from engines.functional_outcome import baseline_store`
    import sees the patched default store dir, without ever touching the
    real engines/functional_outcome/baseline/ directory."""
    from engines.functional_outcome import baseline_store
    monkeypatch.setattr(baseline_store, "_default_store_dir", lambda: tmp_path)
    return tmp_path


def _enable_fove(monkeypatch):
    from config.settings import Settings
    monkeypatch.setattr(Settings, "get",
                        lambda self, key, default=None: True if key == "functional_outcome.enabled" else default)


def _enable_fove_with_reconciliation(monkeypatch):
    """Both flags on — the only combination under which a FOVE finding
    can fold into the reported result at all (Step 5)."""
    from config.settings import Settings

    def _get(self, key, default=None):
        if key == "functional_outcome.enabled":
            return True
        if key == "functional_outcome.reconciliation_enabled":
            return True
        return default

    monkeypatch.setattr(Settings, "get", _get)


def _disable_fove(monkeypatch):
    """Force the flag OFF for the disabled-path tests. These used to rely
    on the repo default (false) and silently inverted the moment a
    developer's local config.json enabled the feature — a unit test must
    assert the disabled behavior regardless of local config state."""
    from config.settings import Settings
    monkeypatch.setattr(Settings, "get",
                        lambda self, key, default=None: False if key == "functional_outcome.enabled" else default)


# ── Non-intrusive: return value is always identical ─────────────────────────
def test_return_value_unaffected_when_fove_disabled(monkeypatch, _isolated_baseline):
    _disable_fove(monkeypatch)
    world = _World()
    result = TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                                context={"blueprint": _blueprint()})
    assert result == {"on": True, "off": True}


def test_return_value_unaffected_when_fove_enabled_and_succeeds(monkeypatch, _isolated_baseline):
    _enable_fove(monkeypatch)
    world = _World(api={"isDoorOpen": "false"})
    result = TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                                context={"blueprint": _blueprint(with_inventory=True)})
    assert result == {"on": True, "off": True}


def test_return_value_unaffected_when_fove_before_raises(monkeypatch, _isolated_baseline):
    _enable_fove(monkeypatch)

    def _boom(*a, **kw):
        raise RuntimeError("simulated FOVE crash")

    monkeypatch.setattr(TogglePlugin, "_fove_before", _boom)
    world = _World()
    result = TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                                context={"blueprint": _blueprint()})
    assert result == {"on": True, "off": True}  # must not raise, must not change


def test_return_value_unaffected_when_fove_after_raises(monkeypatch, _isolated_baseline):
    _enable_fove(monkeypatch)

    def _boom(*a, **kw):
        raise RuntimeError("simulated FOVE crash")

    monkeypatch.setattr(TogglePlugin, "_fove_after", _boom)
    world = _World()
    result = TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                                context={"blueprint": _blueprint()})
    assert result == {"on": True, "off": True}  # must not raise, must not change


def test_run_never_raises_even_when_fove_crashes(monkeypatch, _isolated_baseline):
    _enable_fove(monkeypatch)
    monkeypatch.setattr(TogglePlugin, "_fove_before",
                        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    world = _World()
    # must complete without raising
    TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                       context={"blueprint": _blueprint()})


# ── Off by default: zero FOVE activity unless explicitly enabled ────────────
def test_fove_disabled_never_touches_baseline_store(monkeypatch, _isolated_baseline):
    from engines.functional_outcome import baseline_store
    _disable_fove(monkeypatch)
    calls = []
    monkeypatch.setattr(baseline_store, "record_outcome", lambda *a, **kw: calls.append(1))

    world = _World()
    TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                       context={"blueprint": _blueprint()})
    assert calls == []


def test_fove_disabled_never_calls_verification_engine(monkeypatch, _isolated_baseline):
    _disable_fove(monkeypatch)
    world = _World()
    driver = _driver(world)
    TogglePlugin().run(driver, FakeLogger(), _component(), "GT+",
                       context={"blueprint": _blueprint()})
    # n only increments on a real __UCIP_SNAPSHOT__ call
    assert world.n == 0


# ── Data flow: capture -> oracles -> confidence -> baseline_store ───────────
def test_fove_enabled_persists_scored_outcomes(monkeypatch, _isolated_baseline):
    from engines.functional_outcome import baseline_store
    _enable_fove(monkeypatch)

    world = _World(api={"isDoorOpen": "false"})
    TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                       context={"blueprint": _blueprint(with_inventory=True)})

    history = baseline_store.load_history(
        "https://example.com/conf", "fove:doors", limit=50, store_dir=_isolated_baseline,
    )
    assert len(history) >= 1
    for rec in history:
        assert rec.variant == "GT+"
        assert rec.status in ("defect_confirmed", "functionally_consistent", "not_evaluable")


def test_fove_probe_captures_two_distinct_states(monkeypatch, _isolated_baseline):
    _enable_fove(monkeypatch)
    world = _World()
    TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                       context={"blueprint": _blueprint()})
    # exactly 2 real snapshot() calls: "closed" (before page.validate())
    # then "open" (via on_active, mid page.validate()) — no third capture
    # for the OFF transition, which validate_toggle() already drives itself
    assert world.n == 2


def test_fove_without_runtime_api_inventory_still_runs_self_consistency(monkeypatch, _isolated_baseline):
    from engines.functional_outcome import baseline_store
    _enable_fove(monkeypatch)
    world = _World()  # no api values at all
    TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                       context={"blueprint": _blueprint(with_inventory=False)})
    history = baseline_store.load_history(
        "https://example.com/conf", "fove:doors", limit=50, store_dir=_isolated_baseline,
    )
    assert len(history) >= 1  # self_consistency alone still produces findings


def test_fove_skips_cleanly_when_toggle_control_not_live(monkeypatch, _isolated_baseline):
    from engines.functional_outcome import baseline_store
    _enable_fove(monkeypatch)
    calls = []
    monkeypatch.setattr(baseline_store, "record_outcome", lambda *a, **kw: calls.append(1))

    world = _World()
    driver = FakePlaywrightPage(script_router=world.router, elements={})  # button not present
    TogglePlugin().run(driver, FakeLogger(), _component(), "GT+",
                       context={"blueprint": _blueprint()})
    assert calls == []
    assert world.n == 0  # never even attempted a capture


# ── Diagnostic logging: every early-return path names itself ────────────────
# The exact visibility gap found on the first live run: capture_failed
# silently degraded to zero fove: records with nothing in the logs to
# explain why. Each branch below must now log a specific, distinct reason.
def test_logs_reason_when_no_live_control(monkeypatch, _isolated_baseline):
    _enable_fove(monkeypatch)
    logger = FakeLogger()
    world = _World()
    driver = FakePlaywrightPage(script_router=world.router, elements={})  # button not present
    TogglePlugin().run(driver, logger, _component(), "GT+",
                       context={"blueprint": _blueprint()})
    infos = logger.messages("INFO")
    assert any("no live toggle control resolved" in m for m in infos)


def test_logs_reason_when_no_runtime_api_inventory(monkeypatch, _isolated_baseline):
    _enable_fove(monkeypatch)
    logger = FakeLogger()
    world = _World()
    TogglePlugin().run(_driver(world), logger, _component(), "GT+",
                       context={"blueprint": _blueprint(with_inventory=False)})
    infos = logger.messages("INFO")
    assert any("no runtime API inventory discovered" in m for m in infos)


def test_no_inventory_message_absent_when_inventory_present(monkeypatch, _isolated_baseline):
    _enable_fove(monkeypatch)
    logger = FakeLogger()
    world = _World(api={"isDoorOpen": "false"})
    TogglePlugin().run(_driver(world), logger, _component(), "GT+",
                       context={"blueprint": _blueprint(with_inventory=True)})
    infos = logger.messages("INFO")
    assert not any("no runtime API inventory discovered" in m for m in infos)


def test_logs_reason_when_on_state_never_confirmed(monkeypatch, _isolated_baseline):
    """The on_active-based replacement for the old 'probe click failed'
    case: a real toggle whose ON check never confirms (validate_toggle()'s
    own FAIL path) never calls on_active() at all -- _fove_after() must
    still name this reason distinctly rather than silently produce
    nothing."""
    _enable_fove(monkeypatch)
    logger = FakeLogger()

    def _fake_validate_on_never_confirmed(self, variant="", on_active=None):
        return {"on": False, "off": False}   # on_active deliberately never called

    monkeypatch.setattr(DoorsPage, "validate", _fake_validate_on_never_confirmed)
    world = _World()
    TogglePlugin().run(_driver(world), logger, _component(), "GT+",
                       context={"blueprint": _blueprint()})
    infos = logger.messages("INFO")
    assert any("ON state was never confirmed" in m for m in infos)


def test_logs_warning_when_state_capture_degrades(monkeypatch, _isolated_baseline):
    from engines.functional_outcome.state_capture import CapturedState
    _enable_fove(monkeypatch)
    logger = FakeLogger()

    def _failing_capture(self, label):
        return CapturedState(label=label, capture_failed=True,
                             failure_reason="simulated script timeout")

    monkeypatch.setattr("engines.functional_outcome.state_capture.StateCapture.capture",
                        _failing_capture)
    world = _World()
    TogglePlugin().run(_driver(world), logger, _component(), "GT+",
                       context={"blueprint": _blueprint()})
    warnings = logger.messages("WARNING")
    assert any("StateCapture degraded/failed" in m and "simulated script timeout" in m
              for m in warnings)


def test_logs_reason_when_oracles_find_no_corroborating_evidence(monkeypatch, _isolated_baseline):
    _enable_fove(monkeypatch)
    logger = FakeLogger()

    class _AllNoneWorld(_World):
        def router(self, script, arg=None):
            if "__UCIP_SNAPSHOT__" in script:
                return None  # VerificationEngine degrades this to all-None channels
            return super().router(script, arg)

    world = _AllNoneWorld()
    TogglePlugin().run(_driver(world), logger, _component(), "GT+",
                       context={"blueprint": _blueprint(with_inventory=False)})
    infos = logger.messages("INFO")
    assert any("oracles found no corroborating evidence" in m and "0 channel(s)" in m
              for m in infos)


def test_success_log_includes_channel_count(monkeypatch, _isolated_baseline):
    _enable_fove(monkeypatch)
    logger = FakeLogger()
    world = _World()
    TogglePlugin().run(_driver(world), logger, _component(), "GT+",
                       context={"blueprint": _blueprint()})
    infos = logger.messages("INFO")
    assert any("FOVE observed" in m and "channel(s) comparable" in m for m in infos)


def test_disabled_logs_nothing_at_all(monkeypatch, _isolated_baseline):
    _disable_fove(monkeypatch)
    logger = FakeLogger()
    world = _World()
    TogglePlugin().run(_driver(world), logger, _component(), "GT+",
                       context={"blueprint": _blueprint()})
    assert not any("FOVE" in m for m in logger.messages("INFO"))
    assert not any("FOVE" in m for m in logger.messages("WARNING"))


# ── Transition evidence: the probe click is traced into the ledger ──────────
def test_fove_records_carry_traced_engine_calls(monkeypatch, _isolated_baseline):
    """Every fove: record from a probe carries the engine methods the
    click invoked — the transition evidence that distinguishes 'the UI
    never called the engine' from 'the engine was called but the scene
    ignored it'. Loaded via load_history, so the to_dict/from_dict
    ledger roundtrip is covered in the same assertion."""
    from engines.functional_outcome import baseline_store
    _enable_fove(monkeypatch)

    world = _TracerWorld(
        api={"isDoorOpen": "false"},
        traced_calls=[{"name": "toggleDoors", "args": ["true"], "t": 1.0, "ts": 1}],
    )
    TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                       context={"blueprint": _blueprint(with_inventory=True)})

    history = baseline_store.load_history(
        "https://example.com/conf", "fove:doors", limit=50, store_dir=_isolated_baseline,
    )
    assert len(history) >= 1
    for rec in history:
        assert rec.engine_calls == ["toggleDoors(true)"]


def test_fove_excludes_multi_argument_traced_calls_from_crosscheck(monkeypatch, _isolated_baseline):
    """THE fix: toggleAnimation traced with many positional arguments (a
    low-level animation primitive, not a simple toggle) must be excluded
    from runtime_api_crosscheck scoping -- its noun-matched partner
    getModelAnimations is a static catalog, never a real-time state flag,
    and would otherwise always misattribute a confirmed defect whenever a
    real production probe legitimately calls it (Tier 2 real-world
    finding: doors/wheels). toggleDoors (one argument) stays in scope."""
    from engines.functional_outcome import baseline_store
    _enable_fove(monkeypatch)

    world = _TracerWorld(
        api={"isDoorOpen": "false", "getModelAnimations": '[{"id":"X"}]'},
        traced_calls=[
            {"name": "toggleDoors", "args": ["true"], "t": 1.0, "ts": 1},
            {"name": "toggleAnimation",
             "args": ["doorFrontRight", "0", "60", "0", "undefined", "undefined",
                      "undefined", "1", "undefined", "[function]"],
             "t": 1.1, "ts": 2},
        ],
    )
    inv = One3DInventory(methods={"toggleDoors", "isDoorOpen",
                                   "toggleAnimation", "getModelAnimations"})
    blueprint = WebsiteBlueprint(
        url="https://example.com/conf",
        one3d=RuntimeApiInfo(present=True, inventory=inv),
    )
    TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                       context={"blueprint": blueprint})

    history = baseline_store.load_history(
        "https://example.com/conf", "fove:doors", limit=50, store_dir=_isolated_baseline,
    )
    assert history, "expected at least one persisted finding"
    assert not any("getModelAnimations" in rec.reason for rec in history)


def test_fove_uninstalls_tracer_before_probe_returns(monkeypatch, _isolated_baseline):
    """The real validations that follow must run against the untouched
    engine surface — the spy never outlives the probe."""
    _enable_fove(monkeypatch)
    world = _TracerWorld(api={"isDoorOpen": "false"})
    TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                       context={"blueprint": _blueprint(with_inventory=True)})
    assert world.install_count >= 1
    assert world.uninstall_count >= 1
    assert world.tracer_installed is False


def test_fove_disabled_never_touches_the_tracer(monkeypatch, _isolated_baseline):
    _disable_fove(monkeypatch)
    world = _TracerWorld()
    TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                       context={"blueprint": _blueprint()})
    assert world.install_count == 0
    assert world.uninstall_count == 0


def test_no_tracer_support_degrades_to_empty_engine_calls(monkeypatch, _isolated_baseline):
    """A page/driver where the tracer can't install (plain _World: router
    returns None for tracer scripts) still writes records — with empty
    transition evidence, never a crash or a blocked probe."""
    from engines.functional_outcome import baseline_store
    _enable_fove(monkeypatch)

    world = _World(api={"isDoorOpen": "false"})
    TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                       context={"blueprint": _blueprint(with_inventory=True)})

    history = baseline_store.load_history(
        "https://example.com/conf", "fove:doors", limit=50, store_dir=_isolated_baseline,
    )
    assert len(history) >= 1
    for rec in history:
        assert rec.engine_calls == []


# ── No redundant clicks: the callback rides the real ON/OFF transition ──────
def test_fove_hook_drives_zero_clicks_of_its_own(monkeypatch, _isolated_baseline):
    """2026-08-02 redesign: the FOVE hook used to drive its own extra
    open+restore-close cycle via _js_click() after the real DOM validation
    finished. It now rides validate_toggle()'s own ON click (observed via
    on_active) and OFF click (already restoring rest) — TogglePlugin._js_click
    is only ever used by the toggle_generic fallback, never by the
    dedicated-page FOVE hook."""
    _enable_fove(monkeypatch)
    click_count = {"n": 0}
    orig = TogglePlugin._js_click  # class access on a staticmethod already yields the plain function

    def _counting_click(driver, css):
        click_count["n"] += 1
        return orig(driver, css)

    monkeypatch.setattr(TogglePlugin, "_js_click", staticmethod(_counting_click))
    world = _World()
    TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                       context={"blueprint": _blueprint()})
    assert click_count["n"] == 0


# ── Reconciliation fold-in (Step 5) ──────────────────────────────────────────
class _BlindWorld(_World):
    """Every snapshot is byte-identical no matter how many times it's
    taken — simulates a control whose click genuinely has NO observable
    effect anywhere: exactly the class of defect this whole mechanism
    exists to catch (self_consistency sees "closed" and "open" as
    indistinguishable, which is a DEFECT_CONFIRMED collision, not a
    calibration artifact — constant channels are simply not noisy)."""

    def router(self, script, arg=None):
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": "https://example.com/conf", "text": 1, "aria": 1,
                    "canvas": "sig", "dom_shape": "shape", "resources": 10,
                    "mutations": 100}
        return super().router(script, arg)


def test_reconciliation_disabled_by_default_leaves_result_untouched():
    """config.json ships reconciliation_enabled=false — this locks the
    real, unmodified default, not a monkeypatched stand-in for it."""
    from config.settings import Settings
    assert Settings().functional_outcome_reconciliation_enabled is False


def test_blind_toggle_folds_in_a_fail_when_reconciliation_enabled(monkeypatch, _isolated_baseline):
    _enable_fove_with_reconciliation(monkeypatch)
    world = _BlindWorld()
    result = TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                                context={"blueprint": _blueprint()})
    assert isinstance(result, list)
    # the original DOM-based checks survive, untouched, alongside the addition
    assert {"name": "on", "status": "PASS"} in result
    assert {"name": "off", "status": "PASS"} in result
    extra = [c for c in result if c["name"] == "doors FUNCTIONAL OUTCOME"]
    assert len(extra) == 1
    assert extra[0]["status"] == "FAIL"
    assert "evidence mismatch" in extra[0]["reason"]


def test_blind_toggle_result_unaffected_when_reconciliation_disabled(monkeypatch, _isolated_baseline):
    """Same blind-toggle scenario, flag off — FOVE still observes and
    would still detect the defect internally, but the reported result
    must be byte-identical to today regardless."""
    _enable_fove(monkeypatch)   # enabled=True, reconciliation stays default False
    world = _BlindWorld()
    result = TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                                context={"blueprint": _blueprint()})
    assert result == {"on": True, "off": True}


class _FullyDistinguishingWorld(_World):
    """Unlike the base _World (which deliberately keeps aria/resources/url
    constant — fine for the older, verdict-agnostic tests above, but
    self_consistency correctly treats ANY constant channel among several
    as partial-collision defect evidence, which is real, pre-existing,
    already-tested oracle behavior, not something to work around), every
    comparable channel here genuinely moves between captures — the true
    ordinary, correctly-working case."""

    def router(self, script, arg=None):
        if "__UCIP_SNAPSHOT__" in script:
            self.n += 1
            return {
                "url": f"https://example.com/conf#{self.n}",
                "text": 100 + self.n, "aria": self.n,
                "canvas": f"sig-{self.n}", "dom_shape": f"shape-{self.n}",
                "resources": 10 + self.n * 10, "mutations": 100 * self.n,
            }
        return super().router(script, arg)


def test_distinguishable_toggle_never_folds_anything_in_even_when_reconciliation_enabled(
    monkeypatch, _isolated_baseline,
):
    """The ordinary, correctly-working case: states genuinely differ on
    every channel, so self_consistency reports FUNCTIONALLY_CONSISTENT ->
    reconciled PASS, which is never worth adding as a visible extra
    check."""
    _enable_fove_with_reconciliation(monkeypatch)
    world = _FullyDistinguishingWorld()
    result = TogglePlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                                context={"blueprint": _blueprint()})
    assert result == {"on": True, "off": True}


def test_fold_reconciliation_never_raises_and_returns_original_result_on_error(monkeypatch):
    """A broken Settings() lookup at fold-in time must degrade to the
    original result, never propagate — the fold-in is strictly additive
    infrastructure, not a new way for run() to fail."""
    plugin = TogglePlugin()

    class _BrokenSettings:
        def __getattr__(self, name):
            raise RuntimeError("settings broke")

    monkeypatch.setattr("config.settings.Settings", _BrokenSettings)
    original = {"on": True, "off": True}
    folded = plugin.fold_reconciliation(original, "FAIL", _component(), "GT+", FakeLogger())
    assert folded == original


def test_fold_reconciliation_ignores_pass_and_skip_and_none():
    plugin = TogglePlugin()
    original = {"on": True, "off": True}
    for status in ("PASS", "SKIP", None):
        assert plugin.fold_reconciliation(
            original, status, _component(), "GT+", FakeLogger()) == original
