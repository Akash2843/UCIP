"""Unit/integration tests — plugins/validators/views.py.

No pre-existing test file covers ViewPage or ViewsPlugin at all, so this
covers two things at once:
  1. Behavior preservation — ViewsPlugin._validate_with_capture()
     re-implements ViewPage.validate_all_views()'s loop from the outside
     (colors.py's own established discipline) using only ViewPage's
     public find()/switch_to_view() methods; these tests prove that
     re-implementation reproduces validate_all_views()'s documented
     behavior exactly: the early SKIP-all path for orbit-drag-only sites,
     and PASS/FAIL per view otherwise.
  2. FOVE integration (Step 5) — mirrors test_colors_fove_integration.py's
     structure and the same four requirements: non-intrusive, off by
     default, real data flow when enabled, fault tolerance.

Uses a duck-typed _FakeViewPage (same convention as test_colors_state_
guard.py's _FakePage) rather than a real ViewPage, since ViewPage.
switch_to_view() calls pause_animation() -> time.sleep(real config
animation_wait) — a real ViewPage would make this suite slow and
dependent on local config state.
"""
from __future__ import annotations

import plugins  # noqa: F401 — registers all shipped plugins

from discovery.blueprint import Component
from plugins.validators.views import ViewsPlugin

from tests.conftest import FakeDriver, FakeLogger


class _FakeViewPage:
    """Duck-typed stand-in for ViewPage — only the public surface
    ViewsPlugin._validate_with_capture actually calls (find,
    switch_to_view, _VIEW_CONFIGS)."""

    def __init__(self, view_names, present=None):
        self._VIEW_CONFIGS = [{"name": n, "css": f"css-{n}"} for n in view_names]
        self._present = set(present if present is not None else view_names)
        self.switched = []

    def find(self, css):
        name = css[len("css-"):]
        return object() if name in self._present else None

    def switch_to_view(self, view_name, css_selector, variant=""):
        if view_name not in self._present:
            return None
        self.switched.append(view_name)
        return True


def _component():
    return Component(kind="views", source="pattern")


def _plugin():
    return ViewsPlugin()


# ── Behavior preservation: matches ViewPage.validate_all_views() exactly ────
def test_skips_all_when_no_discrete_view_controls_present():
    """The exact early-exit ViewPage.validate_all_views() itself performs
    for orbit-drag-only configurators (docstring: 'no dedicated Front/
    Rear/Left/Right/Top buttons... probe once and report a single clear
    SKIP')."""
    page = _FakeViewPage(["Front", "Rear", "Left", "Right", "Top"], present=[])
    logger = FakeLogger()
    driver = FakeDriver()

    result = _plugin()._validate_with_capture(driver, logger, page, "V1", None)

    assert result == {"Front": "SKIP", "Rear": "SKIP", "Left": "SKIP", "Right": "SKIP", "Top": "SKIP"}
    assert page.switched == []   # never attempted a single click
    assert any("orbit-drag only" in m for m in logger.messages("SKIP"))


def test_all_views_present_and_switchable_all_pass():
    page = _FakeViewPage(["Front", "Rear"])
    logger = FakeLogger()
    driver = FakeDriver()

    result = _plugin()._validate_with_capture(driver, logger, page, "V1", None)

    assert result == {"Front": "PASS", "Rear": "PASS"}
    assert page.switched == ["Front", "Rear"]


def test_one_view_missing_reports_fail_for_that_view_only():
    page = _FakeViewPage(["Front", "Rear", "Top"], present=["Front", "Top"])
    logger = FakeLogger()
    driver = FakeDriver()

    result = _plugin()._validate_with_capture(driver, logger, page, "V1", None)

    assert result == {"Front": "PASS", "Rear": "FAIL", "Top": "PASS"}
    assert page.switched == ["Front", "Top"]   # Rear was never actually clicked
    assert any("Button not found" in m for m in logger.messages("FAIL"))


def test_fove_out_none_default_produces_identical_results_to_no_fove_out():
    """fove_out defaults to None — must produce byte-identical results to
    a caller that doesn't know the parameter exists."""
    page = _FakeViewPage(["Front", "Rear"])
    logger = FakeLogger()
    driver = FakeDriver()

    without = _plugin()._validate_with_capture(driver, logger, page, "V1", None)
    page2 = _FakeViewPage(["Front", "Rear"])
    with_none = _plugin()._validate_with_capture(driver, logger, page2, "V1", None, None)
    assert without == with_none == {"Front": "PASS", "Rear": "PASS"}


# ── FOVE off by default: zero extra work unless fove_out is supplied ────────
def test_direct_call_without_fove_out_does_no_capture_work():
    page = _FakeViewPage(["Front", "Rear"])
    driver = FakeDriver()
    _plugin()._validate_with_capture(driver, FakeLogger(), page, "V1", None)
    assert driver.script_calls == []   # no VerificationEngine snapshot ever taken


def test_fove_out_supplied_but_disabled_does_no_capture_work(monkeypatch):
    from config.settings import Settings
    monkeypatch.setattr(Settings, "get",
                        lambda self, key, default=None: False if key == "functional_outcome.enabled" else default)
    page = _FakeViewPage(["Front", "Rear"])
    driver = FakeDriver()
    fove_out = {}
    _plugin()._validate_with_capture(driver, FakeLogger(), page, "V1", None, fove_out)
    assert driver.script_calls == []
    assert fove_out == {}


def test_fove_skipped_entirely_when_no_views_present(monkeypatch):
    """The SKIP-all early return happens before the FOVE block — a site
    with no discrete view controls must not pay any FOVE setup cost."""
    from config.settings import Settings
    monkeypatch.setattr(Settings, "get",
                        lambda self, key, default=None: True if key == "functional_outcome.enabled" else default)
    page = _FakeViewPage(["Front", "Rear"], present=[])
    driver = FakeDriver()
    fove_out = {}
    _plugin()._validate_with_capture(driver, FakeLogger(), page, "V1", None, fove_out)
    assert driver.script_calls == []
    assert fove_out == {}


# ── Data flow: capture -> self_consistency -> reconcile -> fove_out ─────────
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


class _World:
    def __init__(self):
        self.n = 0

    def router(self, script, *args):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            self.n += 1
            return {
                "url": f"https://example.com/conf#{self.n}",
                "text": 100 + self.n, "aria": self.n,
                "canvas": f"sig-{self.n}", "dom_shape": f"shape-{self.n}",
                "resources": 10 + self.n * 10, "mutations": 100 * self.n,
            }
        if "__UCIP_API_SNAPSHOT__" in script:
            return None
        return None


class _BlindWorld:
    def router(self, script, *args):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": "https://example.com/conf", "text": 1, "aria": 1,
                    "canvas": "sig", "dom_shape": "shape", "resources": 10,
                    "mutations": 100}
        if "__UCIP_API_SNAPSHOT__" in script:
            return None
        return None


def test_blind_views_reconcile_to_fail_and_populate_fove_out(monkeypatch):
    _enable_fove(monkeypatch)
    page = _FakeViewPage(["Front", "Rear", "Top"])
    world = _BlindWorld()
    driver = FakeDriver(script_router=world.router)
    fove_out = {}

    result = _plugin()._validate_with_capture(driver, FakeLogger(), page, "V1", None, fove_out)

    assert result == {"Front": "PASS", "Rear": "PASS", "Top": "PASS"}   # DOM validation untouched
    assert fove_out["status"] == "FAIL"


def test_distinguishable_views_produce_no_adverse_status(monkeypatch):
    _enable_fove(monkeypatch)
    page = _FakeViewPage(["Front", "Rear"])
    world = _World()
    driver = FakeDriver(script_router=world.router)
    fove_out = {}

    _plugin()._validate_with_capture(driver, FakeLogger(), page, "V1", None, fove_out)
    assert fove_out.get("status") in (None, "PASS")


def test_single_view_produces_no_findings_not_enough_captures(monkeypatch):
    _enable_fove(monkeypatch)
    page = _FakeViewPage(["OnlyView"])
    world = _World()
    driver = FakeDriver(script_router=world.router)
    fove_out = {}

    _plugin()._validate_with_capture(driver, FakeLogger(), page, "V1", None, fove_out)
    assert fove_out == {}


def test_failed_view_switch_is_not_captured(monkeypatch):
    """A view whose button was never found (outcome=None) never attempted
    a real transition — it must not contribute a capture, only genuinely
    successful switches should."""
    _enable_fove(monkeypatch)
    page = _FakeViewPage(["Front", "Rear", "Top"], present=["Front", "Top"])
    world = _World()
    driver = FakeDriver(script_router=world.router)
    fove_out = {}

    result = _plugin()._validate_with_capture(driver, FakeLogger(), page, "V1", None, fove_out)
    assert result["Rear"] == "FAIL"
    # exactly 2 real snapshots taken (Front, Top) -- Rear contributed none
    assert world.n == 2


def test_captures_labeled_by_view_name():
    from engines.functional_outcome.oracles import self_consistency
    from unittest.mock import patch

    seen_labels = []
    orig = self_consistency.check_capability

    def _spy(captures):
        seen_labels.extend(c.label for c in captures)
        return orig(captures)

    page = _FakeViewPage(["Front", "Rear"])
    world = _World()
    driver = FakeDriver(script_router=world.router)

    class _Settings:
        def get(self, key, default=None):
            return True if key == "functional_outcome.enabled" else default

    with patch("config.settings.Settings", _Settings), \
         patch("engines.functional_outcome.oracles.self_consistency.check_capability", _spy):
        _plugin()._validate_with_capture(driver, FakeLogger(), page, "V1", None, {})
    assert seen_labels == ["Front", "Rear"]


def test_run_folds_in_a_fail_when_reconciliation_enabled(monkeypatch):
    import plugins.validators.views as views_module
    _enable_fove_with_reconciliation(monkeypatch)
    monkeypatch.setattr(views_module, "ViewPage",
                        lambda driver, logger: _FakeViewPage(["Front", "Rear"]))
    world = _BlindWorld()
    driver = FakeDriver(script_router=world.router)

    result = ViewsPlugin().run(driver, FakeLogger(), _component(), "V1", context={})

    assert isinstance(result, list)
    assert {"name": "Front", "status": "PASS"} in result
    assert {"name": "Rear", "status": "PASS"} in result
    extra = [c for c in result if c["name"] == "views FUNCTIONAL OUTCOME"]
    assert len(extra) == 1
    assert extra[0]["status"] == "FAIL"


def test_run_result_unaffected_when_reconciliation_disabled(monkeypatch):
    import plugins.validators.views as views_module
    _enable_fove(monkeypatch)   # observes, reconciliation stays default off
    monkeypatch.setattr(views_module, "ViewPage",
                        lambda driver, logger: _FakeViewPage(["Front", "Rear"]))
    world = _BlindWorld()
    driver = FakeDriver(script_router=world.router)

    result = ViewsPlugin().run(driver, FakeLogger(), _component(), "V1", context={})
    assert result == {"Front": "PASS", "Rear": "PASS"}


# ── Fault tolerance ───────────────────────────────────────────────────────
def test_capture_failure_for_one_view_does_not_abort_the_loop(monkeypatch):
    _enable_fove(monkeypatch)
    page = _FakeViewPage(["Front", "Rear"])

    class _FlakyWorld(_World):
        def router(self, script, *args):
            if "__UCIP_SNAPSHOT__" in script and self.n == 0:
                raise RuntimeError("simulated one-time snapshot failure")
            return super().router(script, *args)

    world = _FlakyWorld()
    driver = FakeDriver(script_router=world.router)
    fove_out = {}

    result = _plugin()._validate_with_capture(driver, FakeLogger(), page, "V1", None, fove_out)
    assert result == {"Front": "PASS", "Rear": "PASS"}   # DOM validation unaffected


def test_reconciliation_fold_in_never_raises(monkeypatch):
    _enable_fove(monkeypatch)
    page = _FakeViewPage(["Front", "Rear"])
    world = _BlindWorld()
    driver = FakeDriver(script_router=world.router)

    def _boom(self, findings):
        raise RuntimeError("simulated reconciliation crash")

    monkeypatch.setattr(ViewsPlugin, "reconcile_findings", _boom)
    fove_out = {}
    result = _plugin()._validate_with_capture(driver, FakeLogger(), page, "V1", None, fove_out)
    assert result == {"Front": "PASS", "Rear": "PASS"}
    assert fove_out == {}
