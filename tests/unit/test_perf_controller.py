"""Unit tests -- perf/controller.py's module-level _build_measured_functions()
and PerformanceController._run_session()/.start().

perf.controller is the GUI-facing bridge between a future Performance Monitor
page and the already-tested perf.engine.PerformanceEngine. Two things are
worth locking down here, both pure Python (no Playwright/browser needed):

  * _build_measured_functions() must always build exactly
    FUNCTIONS_PER_VARIANT (9) MeasuredFunction entries per variant, each
    action() wired to exactly the right existing page-object entry point
    (VariantPage.select_variant + confirm_selection, ColorPage.
    validate_all_colors, EnvironmentPage.validate_all_environments, and each
    toggle page's own .validate()) -- verified here with plain call-recording
    stub pages, never real page objects.

  * _run_session() drives perf.engine.PerformanceEngine one function at a
    time (never a single .run(all_functions) call) and is the ONLY place
    that ever invokes the caller-supplied `progress` callback -- with a
    correctly-computed TRUE overall percentage ((index+1)/len(functions)*100
    over the whole session), never the engine-internal (index+1)/total*100
    semantics, which would wrongly read 100.0 on every single call since each
    individual .run() call is only ever handed a 1-element list.
    PerformanceEngine itself must always be constructed with progress=None --
    that invariant is enforced here by a fake engine whose constructor
    asserts it, monkeypatched over perf.controller.PerformanceEngine via
    monkeypatch.setattr (not a raw module-attribute assignment) so the
    patch is torn down automatically at test end regardless of outcome.

Following this repo's established convention (see tests/unit/test_perf_
engine.py): one behaviour per test function, monkeypatch for swapping out
collaborators, no real browser/Playwright driver anywhere in this file.
"""
from __future__ import annotations

import pytest

import perf.controller as controller
from perf.controller import FUNCTIONS_PER_VARIANT, PerformanceController, _build_measured_functions
from perf.engine import MeasuredFunction
from perf.schema import PerfFunctionRecord, PerfSessionResult, SCHEMA_VERSION

from tests.conftest import FakeLogger


# ── Stub page objects (no Selenium/Playwright shape needed -- these methods
#    are called directly by MeasuredFunction.action(), never through a
#    driver) ───────────────────────────────────────────────────────────────
class _StubPage:
    """Records every call made on it. Stands in for VariantPage/ColorPage/
    EnvironmentPage/DoorsPage/etc -- _build_measured_functions() only ever
    calls a handful of named top-level methods on these, never anything
    driver-shaped."""

    def __init__(self):
        self.calls = []

    def select_variant(self, name):
        self.calls.append(("select_variant", name))

    def confirm_selection(self):
        self.calls.append(("confirm_selection",))

    def validate_all_colors(self, variant):
        self.calls.append(("validate_all_colors", variant))

    def validate_all_environments(self, variant):
        self.calls.append(("validate_all_environments", variant))

    def validate(self, variant):
        self.calls.append(("validate", variant))


def _stub_pages() -> dict:
    return {
        key: _StubPage()
        for key in (
            "variant", "color", "environment", "doors", "windows",
            "orvm", "lights", "wheels", "hotspots",
        )
    }


# ── _build_measured_functions ───────────────────────────────────────────────
def test_build_measured_functions_returns_exactly_functions_per_variant_entries():
    pages = _stub_pages()

    functions = _build_measured_functions(pages, "Sedan LX")

    assert FUNCTIONS_PER_VARIANT == 9
    assert len(functions) == FUNCTIONS_PER_VARIANT
    assert all(isinstance(fn, MeasuredFunction) for fn in functions)
    assert all(fn.variant == "Sedan LX" for fn in functions)


def test_variant_entry_calls_select_variant_then_confirm_selection_in_order():
    pages = _stub_pages()
    functions = _build_measured_functions(pages, "Sedan LX")
    variant_fn = functions[0]

    assert variant_fn.module == "VARIANT"
    assert variant_fn.function == "select_and_confirm"

    variant_fn.action()

    assert pages["variant"].calls == [
        ("select_variant", "Sedan LX"),
        ("confirm_selection",),
    ]
    # No other stub page was touched by the VARIANT entry.
    assert all(p.calls == [] for k, p in pages.items() if k != "variant")


def test_color_entry_calls_validate_all_colors_with_variant_kwarg():
    pages = _stub_pages()
    functions = _build_measured_functions(pages, "Sedan LX")
    color_fn = functions[1]

    assert color_fn.module == "COLOR"
    assert color_fn.function == "validate_all_colors"

    color_fn.action()

    assert pages["color"].calls == [("validate_all_colors", "Sedan LX")]
    assert all(p.calls == [] for k, p in pages.items() if k != "color")


def test_environment_entry_calls_validate_all_environments_with_variant_kwarg():
    pages = _stub_pages()
    functions = _build_measured_functions(pages, "Sedan LX")
    environment_fn = functions[2]

    assert environment_fn.module == "ENVIRONMENT"
    assert environment_fn.function == "validate_all_environments"

    environment_fn.action()

    assert pages["environment"].calls == [("validate_all_environments", "Sedan LX")]
    assert all(p.calls == [] for k, p in pages.items() if k != "environment")


@pytest.mark.parametrize(
    "index, page_key, module_name",
    [
        (3, "doors", "DOORS"),
        (4, "windows", "WINDOWS"),
        (5, "orvm", "ORVM"),
        (6, "lights", "LIGHTS"),
        (7, "wheels", "WHEELS"),
        (8, "hotspots", "HOTSPOTS"),
    ],
)
def test_toggle_page_entries_call_validate_with_variant_kwarg(index, page_key, module_name):
    pages = _stub_pages()
    functions = _build_measured_functions(pages, "Sedan LX")
    fn = functions[index]

    assert fn.module == module_name
    assert fn.function == "validate"

    fn.action()

    assert pages[page_key].calls == [("validate", "Sedan LX")]
    assert all(p.calls == [] for k, p in pages.items() if k != page_key)


# ── PerformanceController._run_session ──────────────────────────────────────
def _fake_engine_factory(device_by_module: dict, created: list):
    """Builds a fake perf.engine.PerformanceEngine replacement bound to this
    test's `device_by_module` and `created` (a list _run_session's single
    engine instance is appended to, so the test can inspect call counts
    afterwards). The constructor's `assert progress is None` IS the
    regression lock the fail-without-fix proof exercises directly."""

    class _FakeEngine:
        def __init__(self, driver, url, progress):
            assert progress is None, (
                "_run_session must construct PerformanceEngine with "
                "progress=None -- it alone computes and reports true overall "
                "progress; the engine's own per-call (index+1)/total*100 would "
                "wrongly read 100.0 every time since each call only ever gets "
                "a 1-element functions list"
            )
            self.driver = driver
            self.url = url
            self.run_calls: list = []
            created.append(self)

        def run(self, functions):
            assert len(functions) == 1, "_run_session must call engine.run() one function at a time"
            fn = functions[0]
            self.run_calls.append(fn)
            record = PerfFunctionRecord(
                schema_version=SCHEMA_VERSION,
                variant=fn.variant,
                module=fn.module,
                function=fn.function,
                started_at=1.0,
                duration_ms=5.0,
                device=device_by_module.get(fn.module),
            )
            return PerfSessionResult(
                schema_version=SCHEMA_VERSION,
                session_id="fake",
                url=self.url,
                started_at=1.0,
                ended_at=1.1,
                records=[record],
                device=device_by_module.get(fn.module),
            )

    return _FakeEngine


def _four_functions():
    return [
        MeasuredFunction("V1", "VARIANT", "select_and_confirm", lambda: None),
        MeasuredFunction("V1", "COLOR", "validate_all_colors", lambda: None),
        MeasuredFunction("V1", "ENVIRONMENT", "validate_all_environments", lambda: None),
        MeasuredFunction("V1", "DOORS", "validate", lambda: None),
    ]


def test_run_session_constructs_engine_once_with_progress_none_and_calls_run_per_function(monkeypatch):
    created: list = []
    monkeypatch.setattr(controller, "PerformanceEngine", _fake_engine_factory({}, created))
    pc = PerformanceController(logger=FakeLogger())

    result = pc._run_session(
        driver="fake-driver", url="https://example.com", functions=_four_functions(),
        progress=None, on_record=None,
    )

    # Exactly one engine instance was constructed (progress=None enforced by
    # the fake's constructor above) and .run() was called once per function,
    # never once with the whole list.
    assert len(created) == 1
    assert len(created[0].run_calls) == 4
    assert len(result.records) == 4


def test_run_session_reports_true_overall_percentage_not_the_engine_internal_one(monkeypatch):
    created: list = []
    monkeypatch.setattr(controller, "PerformanceEngine", _fake_engine_factory({}, created))
    pc = PerformanceController(logger=FakeLogger())

    progress_calls = []
    pc._run_session(
        driver="fake-driver", url="https://example.com", functions=_four_functions(),
        progress=lambda variant, module, pct: progress_calls.append(pct),
        on_record=None,
    )

    # True session-wide percentage: (index+1)/4*100, in order -- NOT 100.0
    # every time (which is what the engine's own per-call (index+1)/total*100
    # would wrongly produce, since every individual .run() call only ever
    # gets a 1-element functions list).
    assert progress_calls == [25.0, 50.0, 75.0, 100.0]


def test_run_session_calls_on_record_once_per_function_with_the_engines_record(monkeypatch):
    created: list = []
    monkeypatch.setattr(controller, "PerformanceEngine", _fake_engine_factory({}, created))
    pc = PerformanceController(logger=FakeLogger())

    on_record_calls = []
    functions = _four_functions()
    pc._run_session(
        driver="fake-driver", url="https://example.com", functions=functions,
        progress=None, on_record=lambda record: on_record_calls.append(record),
    )

    assert len(on_record_calls) == 4
    assert [r.module for r in on_record_calls] == ["VARIANT", "COLOR", "ENVIRONMENT", "DOORS"]
    assert [r.variant for r in on_record_calls] == ["V1"] * 4


def test_run_session_device_comes_from_first_function_whose_record_device_was_not_none(monkeypatch):
    created: list = []
    # VARIANT's record.device is None; COLOR's is the first non-None one;
    # ENVIRONMENT's is also non-None but must NOT win over COLOR's.
    device_by_module = {
        "VARIANT": None,
        "COLOR": {"gpu": "fake-gpu-1"},
        "ENVIRONMENT": {"gpu": "fake-gpu-2"},
        "DOORS": None,
    }
    monkeypatch.setattr(controller, "PerformanceEngine", _fake_engine_factory(device_by_module, created))
    pc = PerformanceController(logger=FakeLogger())

    result = pc._run_session(
        driver="fake-driver", url="https://example.com", functions=_four_functions(),
        progress=None, on_record=None,
    )

    assert result.device == {"gpu": "fake-gpu-1"}


def test_run_session_stop_from_progress_callback_breaks_loop_before_third_function(monkeypatch):
    created: list = []
    monkeypatch.setattr(controller, "PerformanceEngine", _fake_engine_factory({}, created))
    pc = PerformanceController(logger=FakeLogger())

    progress_calls = []

    def _progress(variant, module, pct):
        progress_calls.append(pct)
        if len(progress_calls) == 2:
            pc.stop()

    result = pc._run_session(
        driver="fake-driver", url="https://example.com", functions=_four_functions(),
        progress=_progress, on_record=None,
    )

    # Stop took effect between functions: only 2 progress notifications ever
    # fired, and the returned session has exactly 2 records -- not 4.
    assert len(progress_calls) == 2
    assert len(result.records) == 2
    # The engine itself was never asked to measure a 3rd/4th function.
    assert len(created) == 1
    assert len(created[0].run_calls) == 2
    assert [fn.module for fn in created[0].run_calls] == ["VARIANT", "COLOR"]


def test_run_session_with_zero_functions_returns_empty_result_and_never_touches_progress(monkeypatch):
    created: list = []
    monkeypatch.setattr(controller, "PerformanceEngine", _fake_engine_factory({}, created))
    pc = PerformanceController(logger=FakeLogger())

    progress_calls = []
    result = pc._run_session(
        driver="fake-driver", url="https://example.com", functions=[],
        progress=lambda variant, module, pct: progress_calls.append(pct),
        on_record=None,
    )

    assert result.records == []
    assert result.device is None
    assert progress_calls == []
    assert created[0].run_calls == []


# ── PerformanceController.start() ───────────────────────────────────────────
def test_start_is_a_noop_when_a_session_is_already_running(monkeypatch):
    pc = PerformanceController(logger=FakeLogger())
    pc._running = True  # force the "already running" state directly

    worker_calls = []
    monkeypatch.setattr(pc, "_worker", lambda *a, **k: worker_calls.append((a, k)))

    pc.start("https://example.com/configurator")

    assert worker_calls == []
    assert pc._thread is None  # start() returned before ever spawning a thread
    assert pc.is_running is True  # unchanged by the no-op call
