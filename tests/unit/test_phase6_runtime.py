"""Unit tests — Phase 6 runtime & hygiene: network-idle wait, scout
blueprint reuse (D4), Settings injection, logger naming, Developer Mode."""
import inspect

from discovery.blueprint import Component, RuntimeApiInfo, WebsiteBlueprint
from discovery.pipeline import PhaseRecord
from runner.execution_engine import ExecutionEngine
from utils.waits import SmartWait

from tests.conftest import FakeLogger, FakePlaywrightElement, FakePlaywrightPage


# ── SmartWait.for_network_idle ───────────────────────────────────────────────
def test_network_idle_true_when_resource_count_stops_growing():
    seq = [10, 14, 14, 14]

    def router(script, arg=None):
        return seq.pop(0) if len(seq) > 1 else seq[0]

    wait = SmartWait(FakePlaywrightPage(script_router=router), timeout=5)
    assert wait.for_network_idle(poll_interval=0.01, stable_checks=2) is True


def test_network_idle_false_when_growth_never_stops_or_unreadable():
    state = {"n": 0}

    def growing(script, arg=None):
        state["n"] += 5
        return state["n"]

    wait = SmartWait(FakePlaywrightPage(script_router=growing), timeout=5)
    assert wait.for_network_idle(timeout=0.1, poll_interval=0.01) is False

    def boom(script, arg=None):
        raise RuntimeError("no performance API")

    assert SmartWait(FakePlaywrightPage(script_router=boom), timeout=5).for_network_idle() is False
    assert SmartWait(FakePlaywrightPage(script_router=lambda s, arg=None: "x"),
                     timeout=5).for_network_idle() is False


def test_react_settle_survives_non_int_poll_values():
    seq = [{"weird": 1}, 30, 30, 30, 30]

    def router(script, arg=None):
        return seq.pop(0) if len(seq) > 1 else seq[0]

    wait = SmartWait(FakePlaywrightPage(script_router=router), timeout=5)
    assert wait.for_react_settle(poll_interval=0.01, stable_checks=3) == 30


# ── Scout blueprint reuse (audit D4) ─────────────────────────────────────────
def _scout_bp():
    return WebsiteBlueprint(
        url="https://site/conf", title="Scout Title",
        variants=["A", "B"],
        components=[
            Component(kind="dom_baseline", source="pattern", confidence=1.0),
            Component(kind="doors", source="pattern", confidence=0.9,
                      selectors={"matched": ".door-btn"}),
            Component(kind="feature_cluster", source="heuristic", confidence=0.5,
                      selectors={"css": "[data-mcap-feature-gallery]",
                                 "recipe": {"attr": "data-mcap-feature-gallery",
                                            "tag": "DIV", "class": "thumb"}}),
        ],
        one3d=RuntimeApiInfo(present=True, global_name="Api"),
        framework="FW-SENTINEL", region="REGION-SENTINEL",
        phase_records=[PhaseRecord(name="stabilize")],
    )


def _reuse_driver(recipe_count=3):
    def router(script, arg=None):
        if "__UCIP_RECIPE_RESOLVE__" in script:
            return recipe_count
        return None

    driver = FakePlaywrightPage(script_router=router)
    driver.elements = {".door-btn": [FakePlaywrightElement()]}   # pattern spot check ok
    return driver


def test_reuse_scout_blueprint_builds_session_blueprint(fake_logger):
    engine = ExecutionEngine(FakePlaywrightPage(), FakeLogger())
    engine._driver = _reuse_driver()
    engine._logger = fake_logger

    scout = _scout_bp()
    bp = engine._reuse_scout_blueprint(scout, lambda: ["A", "B"])

    assert bp is not None
    assert bp.variants == ["A", "B"]                       # re-discovered live
    assert [c.kind for c in bp.components] == [c.kind for c in scout.components]
    assert bp.components[0] is not scout.components[0]     # deep copy, not shared
    assert bp.framework == "FW-SENTINEL" and bp.region == "REGION-SENTINEL"
    assert bp.one3d is scout.one3d
    assert bp.phase_records[0].name == "scout_blueprint_reuse"
    assert "re-tagged from recipes" in bp.phase_records[0].summary
    assert any("Reusing scout blueprint" in m for m in fake_logger.messages("INFO"))


def test_reuse_rejected_when_recipes_fail_live_validation(fake_logger):
    engine = ExecutionEngine(FakePlaywrightPage(), FakeLogger())
    engine._driver = _reuse_driver(recipe_count=0)          # recipe resolves nothing
    engine._logger = fake_logger

    assert engine._reuse_scout_blueprint(_scout_bp(), lambda: []) is None
    assert any("did not re-validate" in m for m in fake_logger.messages("WARNING"))


def test_reuse_rejected_when_pattern_spot_check_fails(fake_logger):
    engine = ExecutionEngine(FakePlaywrightPage(), FakeLogger())
    driver = _reuse_driver()
    driver.elements = {}                                    # .door-btn gone
    engine._driver = driver
    engine._logger = fake_logger

    assert engine._reuse_scout_blueprint(_scout_bp(), lambda: []) is None


def test_reuse_survives_variant_discovery_failure(fake_logger):
    engine = ExecutionEngine(FakePlaywrightPage(), FakeLogger())
    engine._driver = _reuse_driver()
    engine._logger = fake_logger

    def boom():
        raise RuntimeError("panel never opened")

    bp = engine._reuse_scout_blueprint(_scout_bp(), boom)
    assert bp is not None and bp.variants == []
    assert any("Variant discovery failed" in m for m in fake_logger.messages("WARNING"))


def test_run_and_understand_accept_scout_blueprint():
    params = inspect.signature(ExecutionEngine.run).parameters
    assert "scout_blueprint" in params
    assert "scout_blueprint" in inspect.signature(ExecutionEngine.understand).parameters


# ── Settings injection (composition-root default) ────────────────────────────
class _StubSettings:
    url = "https://stub"
    reports_dir = None  # set per test


def test_engine_accepts_injected_settings():
    stub = _StubSettings()
    engine = ExecutionEngine(FakePlaywrightPage(), FakeLogger(), settings=stub)
    assert engine._cfg is stub

    default_engine = ExecutionEngine(FakePlaywrightPage(), FakeLogger())
    from config.settings import Settings
    assert isinstance(default_engine._cfg, Settings)


def test_reporters_accept_injected_settings(tmp_path):
    from reports.json_reporter import JSONReporter

    stub = _StubSettings()
    stub.reports_dir = tmp_path
    rep = JSONReporter(settings=stub)
    assert rep._cfg is stub
    assert rep._out_dir == tmp_path


def test_runners_expose_settings_parameter():
    from runner.parallel_runner import ParallelRunner
    from runner.test_runner import TestRunner

    assert "settings" in inspect.signature(TestRunner.__init__).parameters
    assert "settings" in inspect.signature(ParallelRunner.__init__).parameters


# ── Hygiene ──────────────────────────────────────────────────────────────────
def test_logger_default_name_is_ucip():
    from utils.logger import AutoLogger

    assert inspect.signature(AutoLogger.__init__).parameters["name"].default == "UCIP"
    assert inspect.signature(AutoLogger.__new__).parameters["name"].default == "UCIP"


def test_developer_mode_defaults_off():
    from config.settings import Settings

    assert Settings().developer_mode is False


# ── Developer Mode rendering ─────────────────────────────────────────────────
def test_developer_mode_renders_all_artifacts():
    import plugins  # noqa: F401
    from discovery.capability_engine import build_plan
    from reports.developer_mode import render_text

    bp = WebsiteBlueprint(
        url="https://site/conf", title="T",
        variants=["A"],
        components=[Component(kind="colors", source="pattern", confidence=0.9,
                              verification_method="pattern_dom_match", count=5),
                    Component(kind="mystery", source="heuristic", confidence=0.5)],
        one3d=RuntimeApiInfo(present=True, global_name="Api",
                             detection="heuristic_scan", score=6),
        variant_map={"A": {"source": "generic_confirmed",
                           "verification": {"verdict": "confirmed",
                                            "confidence": 0.9,
                                            "channels_used": ["text"]}}},
        phase_records=[PhaseRecord(name="stabilize", duration_s=1.2, summary="ok")],
    )
    text = render_text(bp, build_plan(bp))

    for expected in ("DEVELOPER MODE", "Lifecycle Phases", "stabilize",
                     "Runtime API", "window.Api", "Variant Map",
                     "verdict=confirmed", "Component Tree",
                     "Capability Matrix", "SUPPORTED", "UNSUPPORTED",
                     "Plugin Compatibility", "Recommendations"):
        assert expected in text, f"missing section marker: {expected}"


def test_developer_mode_render_degrades_gracefully():
    from reports.developer_mode import render_text

    assert "no blueprint or plan available" in render_text(None, None)
    bp = WebsiteBlueprint()   # empty blueprint, no plan
    assert "Variant Map" in render_text(bp, None)
