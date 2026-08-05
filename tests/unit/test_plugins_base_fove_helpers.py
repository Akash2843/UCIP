"""Unit tests -- plugins/base.py's shared FOVE capture helpers (Phase 8
Medium: FOVE plugin boilerplate duplication, 2026-08).

fove_single_capture_before/after and fove_capture_loop_open/close were
promoted here from plugins/validators/variants.py + environment.py and
colors.py + views.py respectively -- each pair had independently retyped
the identical logic verbatim (see plugins/base.py's own module comment
for the full trace: only capture labels, capability names, and per-item
noun phrases differed between each pair). Existing behavioral coverage
for each of the four plugins already lives in tests/unit/test_{variants,
environment,colors,views}_fove_integration.py via each plugin's public
run() -- untouched and still green after this refactor. These tests
instead prove (1) each plugin's own _fove_before/_fove_after methods (or,
for colors/views, its capture-loop call sites) genuinely delegate to the
shared base-class helpers rather than re-inlining the duplicated logic,
and (2) the four shared helpers are independently correct in isolation,
including that the parameterized log wording reproduces each plugin's
original text byte-for-byte.
"""
from __future__ import annotations

import inspect

from plugins.base import ValidationPlugin
from plugins.validators.colors import ColorsPlugin
from plugins.validators.environment import EnvironmentPlugin
from plugins.validators.variants import VariantsPlugin
from plugins.validators.views import ViewsPlugin


class _FakeLogger:
    def __init__(self):
        self.warnings = []
        self.infos = []

    def warning(self, msg, **kw):
        self.warnings.append((msg, kw))

    def info(self, msg, **kw):
        self.infos.append((msg, kw))


class _ConcretePlugin(ValidationPlugin):
    """Minimal concrete subclass -- ValidationPlugin.run() is abstract,
    so exercising the shared FOVE helpers in isolation needs a trivial
    subclass to instantiate at all."""
    kinds = ["_test_only"]
    name = "_test_only"

    def run(self, driver, logger, component, variant="", context=None):
        raise NotImplementedError


class _FakeCapture:
    def __init__(self):
        self.calls = []

    def capture(self, label):
        self.calls.append(label)
        return f"state:{label}"


# ── delegation proof ─────────────────────────────────────────────────────────
def test_variants_fove_before_after_delegate_to_shared_helpers():
    src_before = inspect.getsource(VariantsPlugin._fove_before)
    src_after = inspect.getsource(VariantsPlugin._fove_after)
    assert "self.fove_single_capture_before(" in src_before
    assert "self.fove_single_capture_after(" in src_after
    # The duplicated inline logic must no longer be re-typed here.
    assert "StateCapture(driver" not in src_before
    assert "self_consistency.check_pair" not in src_after


def test_environment_fove_before_after_delegate_to_shared_helpers():
    src_before = inspect.getsource(EnvironmentPlugin._fove_before)
    src_after = inspect.getsource(EnvironmentPlugin._fove_after)
    assert "self.fove_single_capture_before(" in src_before
    assert "self.fove_single_capture_after(" in src_after
    assert "StateCapture(driver" not in src_before
    assert "self_consistency.check_pair" not in src_after


def test_colors_run_delegates_capture_loop_open_and_close():
    src = inspect.getsource(ColorsPlugin._validate_with_state_guard)
    assert "self.fove_capture_loop_open(" in src
    assert "self.fove_capture_loop_close(" in src
    assert "StateCapture(driver" not in src
    assert "self_consistency.check_capability" not in src


def test_views_run_delegates_capture_loop_open_and_close():
    src = inspect.getsource(ViewsPlugin._validate_with_capture)
    assert "self.fove_capture_loop_open(" in src
    assert "self.fove_capture_loop_close(" in src
    assert "StateCapture(driver" not in src
    assert "self_consistency.check_capability" not in src


# ── fove_single_capture_before/after: standalone correctness ────────────────
def test_fove_single_capture_before_disabled_by_default_returns_none_none():
    plugin = _ConcretePlugin()
    result = plugin.fove_single_capture_before(
        driver=None, blueprint=None, logger=_FakeLogger(), label="x_test")
    assert result == (None, None)


def test_fove_single_capture_after_no_capture_returns_none():
    plugin = _ConcretePlugin()
    result = plugin.fove_single_capture_after(
        None, None, _FakeLogger(), "GT+", "x_test", "widgets", "for this thing")
    assert result is None


def test_fove_single_capture_after_no_evidence_reproduces_variants_wording(monkeypatch):
    """The no_evidence_detail parameter must reproduce variants.py's
    exact original log text, not an approximation."""
    plugin = _ConcretePlugin()
    logger = _FakeLogger()
    monkeypatch.setattr(
        "engines.functional_outcome.oracles.self_consistency.check_pair",
        lambda before, after: [])

    result = plugin.fove_single_capture_after(
        _FakeCapture(), "before_state", logger, "GT+", "variant_select",
        "variants", "for this selection")

    assert result is None
    msg, kw = logger.infos[0]
    assert msg == ("FOVE probe for variants: oracles found no corroborating "
                   "evidence for this selection")
    assert kw == {"variant": "GT+", "module": "FOVE"}


def test_fove_single_capture_after_no_evidence_reproduces_environment_wording(monkeypatch):
    plugin = _ConcretePlugin()
    logger = _FakeLogger()
    monkeypatch.setattr(
        "engines.functional_outcome.oracles.self_consistency.check_pair",
        lambda before, after: [])

    result = plugin.fove_single_capture_after(
        _FakeCapture(), "before_state", logger, "GT+", "environment_test",
        "environment", "across the environment-testing pass")

    assert result is None
    msg, kw = logger.infos[0]
    assert msg == ("FOVE probe for environment: oracles found no corroborating "
                   "evidence across the environment-testing pass")
    assert kw == {"variant": "GT+", "module": "FOVE"}


def test_fove_single_capture_after_captures_before_and_after_labels():
    """capture.capture() must be called with "after_{label}" -- proving
    the label parameter actually drives the capture stem, not just the
    log text."""
    plugin = _ConcretePlugin()
    capture = _FakeCapture()
    logger = _FakeLogger()

    plugin.fove_single_capture_after(
        capture, "before_state", logger, "GT+", "variant_select",
        "variants", "for this selection")

    assert capture.calls == ["after_variant_select"]


def test_fove_single_capture_after_reports_findings_via_reconcile_findings(monkeypatch):
    """Positive path: real evidence -> confidence.score() -> the base
    class's own reconcile_findings() decides the verdict, exactly as
    each plugin's original inline code did."""
    plugin = _ConcretePlugin()
    logger = _FakeLogger()
    monkeypatch.setattr(
        "engines.functional_outcome.oracles.self_consistency.check_pair",
        lambda before, after: [{"channel": "dom_shape"}])

    class _FakeConfidenceResult:
        def to_dict(self):
            return {"verdict": "functionally_consistent", "confidence": 0.9}

    monkeypatch.setattr(
        "engines.functional_outcome.confidence.score",
        lambda findings: _FakeConfidenceResult())

    result = plugin.fove_single_capture_after(
        _FakeCapture(), "before_state", logger, "GT+", "environment_test",
        "environment", "across the environment-testing pass")

    assert result == "PASS"   # FUNCTIONALLY_CONSISTENT -> PASS, per reconcile_findings
    msg, kw = logger.infos[0]
    assert msg.startswith("FOVE observed 1 finding for environment ")
    assert kw == {"variant": "GT+", "module": "FOVE"}


# ── fove_capture_loop_open/close: standalone correctness ─────────────────────
def test_fove_capture_loop_open_disabled_by_default_returns_none():
    plugin = _ConcretePlugin()
    result = plugin.fove_capture_loop_open(
        driver=None, blueprint=None, logger=_FakeLogger(), variant="GT+")
    assert result is None


def test_fove_capture_loop_close_no_capture_is_a_noop():
    plugin = _ConcretePlugin()
    fove_out = {}
    plugin.fove_capture_loop_close(
        None, [], _FakeLogger(), "GT+", "widgets", "widget selection", fove_out)
    assert fove_out == {}


def test_fove_capture_loop_close_fewer_than_two_captures_is_a_noop():
    plugin = _ConcretePlugin()
    fove_out = {}
    plugin.fove_capture_loop_close(
        object(), ["one_capture"], _FakeLogger(), "GT+", "widgets",
        "widget selection", fove_out)
    assert fove_out == {}


def test_fove_capture_loop_close_no_findings_reproduces_colors_wording(monkeypatch):
    plugin = _ConcretePlugin()
    logger = _FakeLogger()
    monkeypatch.setattr(
        "engines.functional_outcome.oracles.self_consistency.check_capability",
        lambda captures: [])
    fove_out = {}

    plugin.fove_capture_loop_close(
        object(), ["c1", "c2"], logger, "GT+", "colors", "color selection", fove_out)

    assert fove_out == {}
    msg, kw = logger.infos[0]
    assert msg == ("FOVE probe for colors: oracles found no corroborating "
                   "evidence across 2 color selection(s)")
    assert kw == {"variant": "GT+", "module": "FOVE"}


def test_fove_capture_loop_close_no_findings_reproduces_views_wording(monkeypatch):
    plugin = _ConcretePlugin()
    logger = _FakeLogger()
    monkeypatch.setattr(
        "engines.functional_outcome.oracles.self_consistency.check_capability",
        lambda captures: [])
    fove_out = {}

    plugin.fove_capture_loop_close(
        object(), ["c1", "c2"], logger, "GT+", "views", "view selection", fove_out)

    assert fove_out == {}
    msg, kw = logger.infos[0]
    assert msg == ("FOVE probe for views: oracles found no corroborating "
                   "evidence across 2 view selection(s)")
    assert kw == {"variant": "GT+", "module": "FOVE"}


def test_fove_capture_loop_close_writes_fove_out_status_on_findings(monkeypatch):
    plugin = _ConcretePlugin()
    logger = _FakeLogger()
    monkeypatch.setattr(
        "engines.functional_outcome.oracles.self_consistency.check_capability",
        lambda captures: [{"confidence_result": {"verdict": "defect_confirmed", "confidence": 1.0}}])
    fove_out = {}

    plugin.fove_capture_loop_close(
        object(), ["c1", "c2"], logger, "GT+", "colors", "color selection", fove_out)

    assert fove_out["status"] == "FAIL"
    msg, kw = logger.infos[0]
    assert msg == "FOVE observed 1 finding(s) across 2 color selection(s) — reconciled: FAIL"
    assert kw == {"variant": "GT+", "module": "FOVE"}


def test_fove_capture_loop_close_tolerates_fove_out_none():
    """Standalone-callability guard: a caller that never intends to read
    a status (fove_out=None, the default) must not raise."""
    plugin = _ConcretePlugin()
    plugin.fove_capture_loop_close(
        object(), ["c1", "c2"], _FakeLogger(), "GT+", "colors", "color selection")
