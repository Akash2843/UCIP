"""Unit tests — Phase 3 inventory-driven runtime-API test generator and
the RuntimeApiPlugin (Runtime API Engine validation)."""
import pytest

from discovery.blueprint import Component, RuntimeApiInfo, WebsiteBlueprint
from discovery.one3d_inventory import One3DInventory
from discovery.runtime_api import test_generator
from plugins.validators.runtime_api import RuntimeApiPlugin, _page_env_values

from tests.conftest import FakePlaywrightPage


# ── build_plan (pure) ────────────────────────────────────────────────────────
def test_plan_pairs_toggles_with_state_getters():
    inv = One3DInventory(methods={
        "toggleLights", "isLightsOn",
        "toggleDoors", "isDoorOpen",
        "toggleWheel",                     # no partner getter
    })
    plan = test_generator.build_plan(inv)
    by_method = {t["method"]: t["state_getter"] for t in plan.toggles}
    assert by_method["toggleLights"] == "isLightsOn"
    assert by_method["toggleDoors"] == "isDoorOpen"
    assert by_method["toggleWheel"] is None


def test_plan_getters_are_read_only_named_only():
    inv = One3DInventory(methods={
        "getColorList", "getCurrentVariant", "getDevice",       # safe getters
        "toggleLights",                                          # toggle, not getter
        "captureScreenshot", "loadModel", "setColor",            # action-named
        "getUpdatedPrice",                                       # contains 'update'
    })
    plan = test_generator.build_plan(inv)
    assert plan.getters == ["getColorList", "getCurrentVariant", "getDevice"]


def test_plan_env_uses_discovered_sources_only():
    inv = One3DInventory(methods={"changeEnvironment", "getEnvironmentList"})
    plan = test_generator.build_plan(inv, env_values_from_page=["studio_a"])
    assert plan.env["method"] == "changeEnvironment"
    assert plan.env["values_getter"] == "getEnvironmentList"
    assert plan.env["values_from_page"] == ["studio_a"]

    no_env = test_generator.build_plan(One3DInventory(methods={"getColorList"}))
    assert no_env.env is None


def test_plan_excludes_getters_the_health_check_marked_unhealthy():
    """Production Freeze audit, Phase 3 live finding: a getter proved
    slow/hanging by discovery/verification.py::verify_getter_health()
    (inventory.verified_getters) must never be called here either — the
    exact gap that let a real ChromeDriver script-timeout surface as a
    module-level FAIL on all 3 e-vitara variants."""
    inv = One3DInventory(methods={"getColorList", "getModel", "getDevice"})
    inv.verified_getters = frozenset({"getColorList", "getDevice"})   # getModel excluded
    plan = test_generator.build_plan(inv)
    assert plan.getters == ["getColorList", "getDevice"]
    assert plan.excluded_getters == ["getModel"]


def test_plan_keeps_today_behavior_when_no_health_check_ran():
    """verified_getters absent entirely (every hand-built inventory before
    this attribute existed, and any real inventory before the one-time
    discovery-phase check completes) must change nothing."""
    inv = One3DInventory(methods={"getColorList", "getModel"})
    plan = test_generator.build_plan(inv)
    assert set(plan.getters) == {"getColorList", "getModel"}
    assert plan.excluded_getters == []


def test_execute_reports_excluded_getters_as_skip_not_silently_dropped(fake_logger):
    inv = One3DInventory(methods={"getColorList", "getModel"})
    inv.verified_getters = frozenset({"getColorList"})
    info = RuntimeApiInfo(present=True, global_name="Api", inventory=inv)
    world = _GenWorld({"getColorList", "getModel"})
    checks = {c["name"]: c for c in
              test_generator.execute(world.driver(), fake_logger, info)}
    assert checks["getColorList"]["status"] == "PASS"
    assert checks["getModel"]["status"] == "SKIP"
    assert "health check" in checks["getModel"]["reason"]
    # Never actually called — that's the whole point of excluding it.
    assert not any(m == "getModel" for m, _ in world.calls)


def test_execute_toggle_that_throws_without_a_real_argument_skips_not_fails(fake_logger):
    """Production Freeze audit, Phase 3 live finding (toggleAnimationList):
    a toggle-shaped method with low arity that still requires a real,
    non-synthesizable argument (a batch/list operation internally
    accessing arg.length) throws inside the page when called with no
    argument — _CALL_JS's own try/catch catches it and returns the error
    string, so VerificationEngine.verify()'s action_ok becomes False with
    failure_reason=="action reported failure" (never "action raised" --
    that's a Python/WebDriver-level exception, a different, more serious
    case left as FAIL). This must SKIP, never FAIL, since the JS exception
    itself proves the generic single-optional-argument call is
    structurally incompatible -- distinct from a real, working toggle that
    ran fine but simply produced no observable evidence (still a genuine
    FAIL, see test_lone_getter_flip_fails_when_corroboration_required)."""
    def router(script, arg=None):
        if "__UCIP_API_ARITY__" in script:
            return 1   # low arity -- must not be caught by the arity gate
        if "__UCIP_API_CALL0__" in script:
            return {"ok": True, "value": '"stub"'}
        if "__UCIP_API_CALL__" in script:
            return "TypeError: Cannot read properties of null (reading 'length')"
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": "https://x", "text": 1, "aria": 0,
                    "canvas": "c:1", "dom_shape": "1#1",
                    "resources": 10, "mutations": 100}
        return None

    inv = One3DInventory(methods={"toggleAnimationList"})
    info = RuntimeApiInfo(present=True, global_name="Api", inventory=inv)
    checks = {c["name"]: c for c in
              test_generator.execute(FakePlaywrightPage(script_router=router), fake_logger, info)}
    assert checks["toggleAnimationList"]["status"] == "SKIP"
    assert "real argument" in checks["toggleAnimationList"]["reason"]


def test_generator_source_is_vendor_and_vocabulary_free():
    """The generator may never contain a vendor global, a fixed method
    checklist, or an assumed argument vocabulary (audit L5)."""
    import inspect
    src = inspect.getsource(test_generator)
    for forbidden in ("'day'", "'night'", "'studio'", "toggleDoors",
                      "getDevice", "nexa", "msil", "ONE3D."):
        assert forbidden not in src, f"assumed token {forbidden!r} in generator"


# ── execute (over a simulated API world) ─────────────────────────────────────
class _GenWorld:
    def __init__(self, methods, env_values_json=None, arities=None):
        self.inventory = One3DInventory(methods=set(methods))
        self.lights_on = False
        self.env = "env_a"
        self.text = 1
        self.mutations = 100
        self.resources = 10
        self.env_values_json = env_values_json
        # method -> declared Function.length, for the arity-gate tests.
        # Absent (default) means every existing test's router never
        # answers __UCIP_API_ARITY__ meaningfully, degrading to None
        # (unknown) exactly as production code does when the probe
        # itself fails — the gate never fires, so this is fully
        # backward-compatible with every test that predates it.
        self.arities = dict(arities or {})
        self.calls = []                     # (method, arg)

    def _apply(self, method, arg):
        self.calls.append((method, arg))
        low = method.lower()
        if low.startswith("toggle"):
            self.lights_on = not self.lights_on
            self.mutations += 400           # observable burst
            return None
        if "env" in low:
            self.env = arg
            self.text += 1
            return None
        return None                          # inert success

    def _getter0(self, method):
        low = method.lower()
        if low.startswith("islights"):
            return {"ok": True, "value": str(self.lights_on).lower()}
        if "environmentlist" in low:
            if self.env_values_json is None:
                return {"error": "no data"}
            return {"ok": True, "value": self.env_values_json}
        if low.startswith("getbroken"):
            return {"error": "TypeError: cannot read data"}
        if low.startswith("getneedsargs"):
            return {"skip": "requires arguments"}
        return {"ok": True, "value": '"stub"'}

    def router(self, script, arg=None):
        if "__UCIP_API_ARITY__" in script:
            return self.arities.get(arg[1])
        if "__UCIP_API_CALL0__" in script:
            return self._getter0(arg[1])
        if "__UCIP_API_CALL__" in script:
            return self._apply(arg[1], arg[2])
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": "https://x", "text": self.text, "aria": 0,
                    "canvas": "c:1", "dom_shape": "1#1",
                    "resources": self.resources, "mutations": self.mutations}
        if "__UCIP_API_SNAPSHOT__" in script:
            return {"isLightsOn": str(self.lights_on).lower()}
        return None

    def info(self, global_name="Visualizer3D"):
        return RuntimeApiInfo(present=True, alias=global_name,
                              global_name=global_name, inventory=self.inventory)

    def driver(self):
        return FakePlaywrightPage(script_router=self.router)


@pytest.fixture(autouse=True)
def _fast(fast_verification):
    yield


def test_execute_toggle_verified_and_restored(fake_logger):
    world = _GenWorld({"toggleLights", "isLightsOn"})
    checks = test_generator.execute(world.driver(), fake_logger, world.info())

    toggle_checks = [c for c in checks if c["name"] == "toggleLights"]
    assert toggle_checks and toggle_checks[0]["status"] == "PASS"
    assert "state_getter" in toggle_checks[0]["reason"]
    # verified once + restored once, back to original state
    assert [m for m, _ in world.calls].count("toggleLights") == 2
    assert world.lights_on is False


def test_execute_high_arity_toggle_skips_instead_of_false_failing(fake_logger):
    """Production Freeze audit, Phase 3 live finding: a toggle-shaped
    method declaring more than one parameter (a low-level, parameterized
    3D primitive — a part id, position/rotation floats, a callback — not
    a simple two-state toggle) must SKIP rather than being called with the
    wrong arity and reported as a false 'no observable effect' FAIL."""
    world = _GenWorld({"toggleAnimation"}, arities={"toggleAnimation": 9})
    checks = {c["name"]: c for c in
              test_generator.execute(world.driver(), fake_logger, world.info())}
    assert checks["toggleAnimation"]["status"] == "SKIP"
    assert "9 parameter" in checks["toggleAnimation"]["reason"]
    # Never actually called with the wrong arity.
    assert not any(m == "toggleAnimation" for m, _ in world.calls)


def test_execute_single_arg_toggle_still_runs_normally(fake_logger):
    """A genuine simple toggle (arity 0 or 1) must be completely unaffected
    by the new gate — this is the common, everyday case."""
    world = _GenWorld({"toggleLights", "isLightsOn"}, arities={"toggleLights": 1})
    checks = {c["name"]: c for c in
              test_generator.execute(world.driver(), fake_logger, world.info())}
    assert checks["toggleLights"]["status"] == "PASS"


def test_execute_state_plus_callback_toggle_still_runs_normally(fake_logger):
    """Regression lock: a real production site (Phase 3 freeze
    verification, live) showed several genuinely working toggles declaring
    exactly 2 parameters (state + an optional completion callback — a
    near-universal JS convention), not 0 or 1. An overly strict threshold
    here previously turned 6 correctly-passing checks into false SKIPs —
    this must never regress."""
    world = _GenWorld({"toggleLights", "isLightsOn"}, arities={"toggleLights": 2})
    checks = {c["name"]: c for c in
              test_generator.execute(world.driver(), fake_logger, world.info())}
    assert checks["toggleLights"]["status"] == "PASS"


def test_execute_getters_pass_fail_skip(fake_logger):
    world = _GenWorld({"getColorList", "getBrokenThing", "getNeedsArgsThing"})
    checks = {c["name"]: c for c in
              test_generator.execute(world.driver(), fake_logger, world.info())}
    assert checks["getColorList"]["status"] == "PASS"
    assert checks["getBrokenThing"]["status"] == "FAIL"
    assert checks["getNeedsArgsThing"]["status"] == "SKIP"
    assert "requires arguments" in checks["getNeedsArgsThing"]["reason"]


# ── High Priority #1 (revisited): plain getter loop respects the real,
# active _slow_getters_for() registry ────────────────────────────────────────
def test_execute_skips_plain_getter_already_known_slow(fake_logger):
    """_slow_getters_for() is the real, active, session-wide registry
    VerificationEngine itself already populates (replacing the old, dead
    verify_getter_health()/inventory.verified_getters mechanism — NOT
    revived by this fix). A getter it already proved pathologically slow
    -- this session, by any VerificationEngine usage at all, not just this
    loop -- must be skipped by the plain getter-checks loop instead of
    paying that cost again with zero protection."""
    from discovery.verification import _slow_getters_for

    call0_calls = []

    def router(script, arg=None):
        if "__UCIP_API_CALL0__" in script:
            call0_calls.append(arg[1])
            return {"ok": True, "value": '"stub"'}
        return None

    driver = FakePlaywrightPage(script_router=router)
    _slow_getters_for(driver).add("getModel")

    inv = One3DInventory(methods={"getModel", "getColorList"})
    info = RuntimeApiInfo(present=True, global_name="Api", inventory=inv)
    checks = {c["name"]: c for c in
              test_generator.execute(driver, fake_logger, info)}

    assert checks["getModel"]["status"] == "SKIP"
    assert "slow-getter registry" in checks["getModel"]["reason"]
    # Never actually called -- that's the whole point of excluding it.
    assert "getModel" not in call0_calls
    # A getter NOT in the registry is completely unaffected.
    assert checks["getColorList"]["status"] == "PASS"
    assert "getColorList" in call0_calls


def test_execute_plain_getter_loop_unaffected_when_registry_empty(fake_logger):
    """Sanity/no-regression check: with nothing in the registry (today's
    default, every existing test before this fix), every getter is called
    exactly as before."""
    world = _GenWorld({"getColorList", "getBrokenThing", "getNeedsArgsThing"})
    checks = {c["name"]: c for c in
              test_generator.execute(world.driver(), fake_logger, world.info())}
    assert checks["getColorList"]["status"] == "PASS"
    assert checks["getBrokenThing"]["status"] == "FAIL"
    assert checks["getNeedsArgsThing"]["status"] == "SKIP"


def test_execute_slow_getter_skip_is_scoped_to_the_plain_getter_loop_only(fake_logger):
    """isLightsOn naturally qualifies as BOTH a standalone getter
    (plan.getters) AND toggleLights's own partner getter -- proving the
    new guard applies ONLY to the plain getter-checks loop's own
    iteration, never to the toggle loop's own partner-getter reads (which
    stay exactly as test_fast_path_skipped_when_partner_getter_already_
    known_slow already locks in: falls through to the unmodified
    engine.verify() fallback, reading the partner getter before/after --
    2 calls, unaffected by this fix)."""
    from discovery.verification import _slow_getters_for

    call0_counts = {"isLightsOn": 0}

    def router(script, arg=None):
        if "__UCIP_API_CALL0__" in script:
            if arg[1] == "isLightsOn":
                call0_counts["isLightsOn"] += 1
            return {"ok": True, "value": "false"}
        if "__UCIP_API_CALL__" in script:
            return None
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": "https://x", "text": 1, "aria": 0,
                    "canvas": "c:1", "dom_shape": "1#1",
                    "resources": 10, "mutations": 100}
        if "__UCIP_API_SNAPSHOT__" in script:
            return {}
        return None

    driver = FakePlaywrightPage(script_router=router)
    _slow_getters_for(driver).add("isLightsOn")

    inv = One3DInventory(methods={"toggleLights", "isLightsOn"})
    info = RuntimeApiInfo(present=True, global_name="Api", inventory=inv)
    checks = {c["name"]: c for c in
              test_generator.execute(driver, fake_logger, info)}

    # Plain getter-checks loop: skipped (the fix).
    assert checks["isLightsOn"]["status"] == "SKIP"
    # Toggle loop's own partner-getter reads: unchanged, still 2 (before +
    # after) -- the plain-loop skip contributes zero extra calls on top.
    assert call0_counts["isLightsOn"] == 2


def test_execute_env_with_api_discovered_values(fake_logger):
    world = _GenWorld({"changeEnvironment", "getEnvironmentList"},
                      env_values_json='["env_a","env_b"]')
    checks = test_generator.execute(world.driver(), fake_logger, world.info())
    env_checks = [c for c in checks if c["name"].startswith("changeEnvironment(")]
    assert {c["name"] for c in env_checks} == {
        "changeEnvironment(env_a)", "changeEnvironment(env_b)"}
    assert all(c["status"] == "PASS" for c in env_checks)
    assert all("api:getEnvironmentList" in c["reason"] for c in env_checks)
    # restored to the first discovered value afterwards
    assert world.calls[-1] == ("changeEnvironment", "env_a")


def test_execute_env_with_page_discovered_values(fake_logger):
    world = _GenWorld({"changeEnvironment"})
    checks = test_generator.execute(world.driver(), fake_logger, world.info(),
                                    env_values_from_page=["env_x"])
    env_checks = [c for c in checks if c["name"].startswith("changeEnvironment(")]
    assert env_checks and env_checks[0]["reason"] == "source=page_component"


def test_execute_env_without_discoverable_values_skips_never_assumes(fake_logger):
    world = _GenWorld({"changeEnvironment"})
    checks = test_generator.execute(world.driver(), fake_logger, world.info())
    env = [c for c in checks if c["name"] == "changeEnvironment"]
    assert env and env[0]["status"] == "SKIP"
    assert "never assumed" in env[0]["reason"]
    assert not any(m == "changeEnvironment" for m, _ in world.calls)


def test_execute_without_inventory_skips(fake_logger):
    info = RuntimeApiInfo(present=True, global_name="Api", inventory=None)
    checks = test_generator.execute(FakePlaywrightPage(), fake_logger, info)
    assert checks == [{"name": "runtime_api", "status": "SKIP",
                       "reason": "no API inventory available"}]


def test_execute_calls_address_the_detected_global(fake_logger):
    world = _GenWorld({"getColorList"})
    captured = {}
    orig_router = world.router

    def spy(script, arg=None):
        if "__UCIP_API_CALL0__" in script:
            captured.setdefault("global", arg[0])
        return orig_router(script, arg)

    test_generator.execute(FakePlaywrightPage(script_router=spy), fake_logger,
                           world.info(global_name="AnythingAtAll"))
    assert captured["global"] == "AnythingAtAll"


# ── RuntimeApiPlugin ─────────────────────────────────────────────────────────
def _bp_with_api(info, env_component=False):
    components = [Component(kind="runtime_api", source="runtime", count=1)]
    if env_component:
        components.append(Component(
            kind="environment", source="pattern", count=1,
            selectors={"environments": ["env_p", "env_q"]}))
    return WebsiteBlueprint(components=components, one3d=info)


def test_plugin_precheck_gates_on_discovered_api():
    plugin = RuntimeApiPlugin()
    ok_info = RuntimeApiInfo(present=True, global_name="Api",
                             inventory=One3DInventory(methods={"getX"}))
    assert plugin.precheck(None, None, {"blueprint": _bp_with_api(ok_info)}).ok

    absent = RuntimeApiInfo()
    assert not plugin.precheck(None, None, {"blueprint": _bp_with_api(absent)}).ok

    no_inv = RuntimeApiInfo(present=True, global_name="Api", inventory=None)
    result = plugin.precheck(None, None, {"blueprint": _bp_with_api(no_inv)})
    assert not result.ok and "inventory" in result.reason

    assert not plugin.precheck(None, None, {}).ok


def test_plugin_feeds_page_environment_values(monkeypatch, fake_logger):
    info = RuntimeApiInfo(present=True, global_name="Api",
                          inventory=One3DInventory(methods={"getX"}))
    bp = _bp_with_api(info, env_component=True)
    seen = {}

    def fake_execute(driver, logger, got_info, env_values_from_page=None):
        seen["info"] = got_info
        seen["env"] = env_values_from_page
        return [{"name": "x", "status": "PASS"}]

    monkeypatch.setattr(
        "plugins.validators.runtime_api.test_generator.execute", fake_execute)
    out = RuntimeApiPlugin().run(None, fake_logger, None, context={"blueprint": bp})
    assert out == [{"name": "x", "status": "PASS"}]
    assert seen["info"] is info
    assert seen["env"] == ["env_p", "env_q"]


def test_page_env_values_extraction():
    info = RuntimeApiInfo()
    assert _page_env_values(_bp_with_api(info, env_component=True)) == ["env_p", "env_q"]
    assert _page_env_values(_bp_with_api(info, env_component=False)) == []
    assert _page_env_values(None) == []


# ── Corroboration requirement (Step 3, flag-gated) ──────────────────────────
def _lone_getter_router():
    """A toggle whose paired getter flips with the call, but nothing else
    on the page ever moves. Uses "isDoorOpen" as the partner deliberately —
    the SAME name already locked by test_getter_selection_is_read_only_and_
    inventory_gated as excluded from VerificationEngine's api_state channel
    (it contains the action verb "open"), while build_plan()'s own
    _partner_getter has no such exclusion and happily selects it as
    toggleDoors' partner. That asymmetry is what isolates this test to the
    flipped-bypass path alone: api_state is unavailable here, so nothing
    besides the raw before/after getter comparison can produce a PASS."""
    state = {"open": False}

    def router(script, arg=None):
        if "__UCIP_API_CALL0__" in script:
            method = arg[1]
            if method.lower() == "isdooropen":
                return {"ok": True, "value": str(state["open"]).lower()}
            return {"ok": True, "value": '"stub"'}
        if "__UCIP_API_CALL__" in script:
            method = arg[1]
            if method.lower() == "toggledoors":
                state["open"] = not state["open"]
            return None
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            # Constant, on purpose — nothing here is ever allowed to move.
            return {"url": "https://x", "text": 1, "aria": 0,
                    "canvas": "c:1", "dom_shape": "1#1",
                    "resources": 10, "mutations": 100}
        if "__UCIP_API_SNAPSHOT__" in script:
            return {}   # isDoorOpen excluded (action-verb name) -> nothing here
        return None

    return router


def test_lone_getter_flip_still_passes_by_default_corroboration_off(fake_logger):
    """Corroboration disabled is config.json's shipped default — this
    locks that Step 3 changes nothing about today's behavior unless a
    site operator explicitly turns it on."""
    inv = One3DInventory(methods={"toggleDoors", "isDoorOpen"})
    info = RuntimeApiInfo(present=True, global_name="Api", inventory=inv)
    checks = {c["name"]: c for c in
              test_generator.execute(FakePlaywrightPage(script_router=_lone_getter_router()),
                                     fake_logger, info)}
    assert checks["toggleDoors"]["status"] == "PASS"
    assert "state_getter" in checks["toggleDoors"]["reason"]


def test_lone_getter_flip_fails_when_corroboration_required(fake_logger):
    """The behavior-affecting fix: with require_corroboration on, the SAME
    lone getter flip — with api_state unavailable and nothing else on the
    page moving — no longer passes. Closes the exact false-negative shape
    engines/functional_outcome/oracles/runtime_api_crosscheck.py already
    documented for ORVM/WHEEL-style getters."""
    from config.settings import Settings
    cfg = Settings()
    cfg.set("runtime_api.require_corroboration", True)
    try:
        inv = One3DInventory(methods={"toggleDoors", "isDoorOpen"})
        info = RuntimeApiInfo(present=True, global_name="Api", inventory=inv)
        checks = {c["name"]: c for c in
                  test_generator.execute(FakePlaywrightPage(script_router=_lone_getter_router()),
                                         fake_logger, info)}
        assert checks["toggleDoors"]["status"] == "FAIL"
        assert "no observable effect" in checks["toggleDoors"]["reason"]
    finally:
        cfg.set("runtime_api.require_corroboration", False)


# ── Design D: cheap partner-getter fast path (runtime_api cost investigation) ─
def test_fast_path_skips_the_full_multichannel_check_when_partner_confirms(fake_logger):
    """The whole point of the optimization: when the paired getter flips
    immediately, the full-inventory api_state snapshot (__UCIP_API_
    SNAPSHOT__) must be taken only ONCE (the unavoidable pre-click
    baseline) — never a second time for an "after" comparison, and never
    via calibrate()'s own extra idle-noise pair, since none of that is
    needed once the cheap check alone confirms."""
    world = _GenWorld({"toggleLights", "isLightsOn"})
    api_snapshot_calls = {"n": 0}
    orig_router = world.router

    def spy(script, arg=None):
        if "__UCIP_API_SNAPSHOT__" in script:
            api_snapshot_calls["n"] += 1
        return orig_router(script, arg)

    checks = {c["name"]: c for c in
              test_generator.execute(FakePlaywrightPage(script_router=spy),
                                     fake_logger, world.info())}
    assert checks["toggleLights"]["status"] == "PASS"
    assert api_snapshot_calls["n"] == 1


def test_fast_path_falls_back_to_full_check_when_partner_never_flips(fake_logger):
    """The paired getter can be unreliable (the documented ORVM/WHEEL
    pattern) even when the toggle genuinely works. The fast path must
    fall back to the SAME full multi-channel comparison engine.verify()
    would have performed — confirming via another channel, not silently
    missing the change — and must click the toggle exactly once (the
    fallback reuses the same before-snapshot and action, it never
    re-drives the click)."""
    class _World:
        def __init__(self):
            self.mutations = 100
            self.calls: List[str] = []

        def router(self, script, arg=None):
            if "__UCIP_API_CALL0__" in script:
                return {"ok": True, "value": "false"}   # partner never flips
            if "__UCIP_API_CALL__" in script:
                self.calls.append(arg[1])
                self.mutations += 400   # a genuine, independent effect
                return None
            if "__UCIP_VERIF_INSTALL__" in script:
                return True
            if "__UCIP_SNAPSHOT__" in script:
                return {"url": "https://x", "text": 1, "aria": 0,
                        "canvas": "c:1", "dom_shape": "1#1",
                        "resources": 10, "mutations": self.mutations}
            if "__UCIP_API_SNAPSHOT__" in script:
                return {"isDoorOpen": "false"}   # excluded (action-verb name) anyway
            return None

    world = _World()
    inv = One3DInventory(methods={"toggleDoors", "isDoorOpen"})
    info = RuntimeApiInfo(present=True, global_name="Api", inventory=inv)
    checks = {c["name"]: c for c in
              test_generator.execute(FakePlaywrightPage(script_router=world.router),
                                     fake_logger, info)}
    assert checks["toggleDoors"]["status"] == "PASS"
    assert "mutations" in checks["toggleDoors"]["reason"]
    assert world.calls.count("toggleDoors") == 2   # action once + restore once


def test_fast_path_skipped_when_partner_getter_already_known_slow(fake_logger):
    """A partner getter this session already proved pathologically slow
    (discovery/verification.py's shared, session-wide registry) must not
    be re-tried via the cheap fast-path probe either — that would just
    move the exact cost being optimized away to a different call site.
    Falls through to today's unmodified engine.verify() path, which reads
    the partner exactly twice (before/after) — the fast path's own extra
    polling attempts must never fire on top of that.

    Uses isDoorOpen/toggleDoors (not isLightsOn/toggleLights) deliberately:
    isDoorOpen contains an action word ("open"), so build_plan() never
    ALSO lists it as a standalone getter check (_UNSAFE_RE) — isolating
    this count to the toggle loop's own before/after reads alone, with
    nothing else in execute() touching this getter."""
    from discovery.verification import _slow_getters_for

    partner_call0_count = {"n": 0}

    def router(script, arg=None):
        if "__UCIP_API_CALL0__" in script:
            if arg[1].lower() == "isdooropen":
                partner_call0_count["n"] += 1
            return {"ok": True, "value": "false"}
        if "__UCIP_API_CALL__" in script:
            return None
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": "https://x", "text": 1, "aria": 0,
                    "canvas": "c:1", "dom_shape": "1#1",
                    "resources": 10, "mutations": 100}
        if "__UCIP_API_SNAPSHOT__" in script:
            return {}
        return None

    driver = FakePlaywrightPage(script_router=router)
    _slow_getters_for(driver).add("isDoorOpen")

    inv = One3DInventory(methods={"toggleDoors", "isDoorOpen"})
    info = RuntimeApiInfo(present=True, global_name="Api", inventory=inv)
    test_generator.execute(driver, fake_logger, info)

    assert partner_call0_count["n"] == 2


def test_corroborated_by_other_channels_excludes_api_state():
    """api_state is deliberately excluded from corroboration — it may just
    be reflecting the very same getter already being checked, which would
    make the check circular rather than independent."""
    from discovery.verification import ChannelEvidence
    from discovery.runtime_api.test_generator import _corroborated_by_other_channels

    class _Result:
        def __init__(self, evidence):
            self.evidence = evidence

    only_api_state_moved = _Result([
        ChannelEvidence("api_state", 1.0, changed=True),
        ChannelEvidence("text", 0.7, changed=False),
    ])
    assert _corroborated_by_other_channels(only_api_state_moved) is False

    text_also_moved = _Result([
        ChannelEvidence("api_state", 1.0, changed=True),
        ChannelEvidence("text", 0.7, changed=True),
    ])
    assert _corroborated_by_other_channels(text_also_moved) is True
