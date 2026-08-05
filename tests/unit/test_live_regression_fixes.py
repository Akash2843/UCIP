"""Unit tests — fixes for the 2026-07-04 live-validation regressions:
blocking-overlay handling, generic-toggle behavioral gating, accessories
entry-control gating, and JS-console noise filtering."""
import pytest

from discovery import overlay_guard, verification
from discovery.blueprint import Component
from plugins.validators.toggles import TogglePlugin
from runner import precondition_gate

from tests.conftest import FakeDriver, FakeElement, FakeLogger, FakePlaywrightPage, FakePlaywrightElement


# ── overlay_guard ────────────────────────────────────────────────────────────
class _OverlayWorld:
    def __init__(self, has_blocker=True, dismissible_by="close-control"):
        self.has_blocker = has_blocker
        self.dismissible_by = dismissible_by
        self.dismiss_attempts = 0

    def router(self, script, arg=None):
        if "__UCIP_OVERLAY_DETECT__" in script:
            if self.has_blocker:
                return {"tag": "DIV", "class": "floating-guide-wrapper", "id": ""}
            return None
        if "__UCIP_OVERLAY_DISMISS__" in script:
            self.dismiss_attempts += 1
            if self.dismissible_by:
                self.has_blocker = False
                return self.dismissible_by
            return None
        return None


def test_clear_blockers_dismisses_and_logs():
    world = _OverlayWorld()
    logger = FakeLogger()
    assert overlay_guard.clear_blockers(
        FakePlaywrightPage(script_router=world.router), logger) is True
    assert world.dismiss_attempts == 1
    assert any("floating-guide-wrapper" in m for m in logger.messages("INFO"))
    assert any("close-control" in m for m in logger.messages("INFO"))


def test_clear_blockers_clean_page_is_one_cheap_probe():
    world = _OverlayWorld(has_blocker=False)
    driver = FakePlaywrightPage(script_router=world.router)
    assert overlay_guard.clear_blockers(driver, FakeLogger()) is True
    assert len(driver.script_calls) == 1        # detect only, no dismissal


def test_clear_blockers_undismissable_reports_and_returns_false():
    world = _OverlayWorld(dismissible_by=None)   # nothing closes it
    logger = FakeLogger()
    assert overlay_guard.clear_blockers(
        FakePlaywrightPage(script_router=world.router), logger) is False
    assert any("could not be dismissed" in m for m in logger.messages("WARNING"))


def test_clear_blockers_never_raises():
    def boom(script, arg=None):
        raise RuntimeError("page died")
    assert overlay_guard.clear_blockers(FakePlaywrightPage(script_router=boom), FakeLogger()) is True


def test_overlay_detect_js_excludes_the_configurator_viewport():
    """The 3D canvas container must never be treated as a blocker."""
    assert "querySelector('canvas')" in overlay_guard._DETECT_JS


def test_dismiss_js_searches_the_parent_for_a_sibling_close_control():
    """THE video-splash regression: a bare <video> blocker can't contain a
    close/skip button as a descendant — it's a SIBLING in the shared
    wrapper. The dismissal script must search the parent too, not just
    the blocker's own subtree."""
    js = overlay_guard._DISMISS_JS
    assert "blocker.parentElement" in js
    assert "searchRoots" in js


def test_dismiss_js_has_a_video_ended_fallback():
    """A splash <video> is commonly hidden by its own 'ended' handler —
    dispatching that standard media event is a universal, non-selector
    fallback tier."""
    js = overlay_guard._DISMISS_JS
    assert "dispatchEvent(new Event('ended'))" in js
    assert ".pause()" in js


def test_muted_looping_video_is_never_flagged_as_a_blocker():
    """THE real regression: window.one3dPreloader is a muted, looping,
    autoplay full-viewport <video> — the universal decorative-preloader
    convention. It must never be treated as a dismissible modal (no
    close control exists to find; escape-key/click attempts are wasted
    and can interfere with a page that is still legitimately loading)."""
    js = overlay_guard._DETECT_JS
    assert "el.muted && el.loop" in js


def test_count_new_visible_js_only_counts_currently_visible_floating_panels():
    """THE regression, confirmed via live DOM inspection: a module's own
    successful, permanent state change (a selected-color checkmark)
    renders inside this site's persistent bottom interaction panel —
    itself position:absolute — so "has a floating ancestor" alone isn't
    enough to tell that apart from a genuinely stuck overlay. Live
    testing also found a real Chromium quirk: an <svg> leaf can keep
    reporting itself visible via offsetParent even after its whole panel
    ancestor collapses to display:none. The fix checks visible() on the
    floating ANCESTOR (a plain div, not subject to that quirk) instead of
    trusting the leaf's own reading."""
    js = overlay_guard._COUNT_NEW_VISIBLE_JS
    assert "visibleFloatingAncestor" in js
    assert "position === 'fixed'" in js and "position === 'absolute'" in js


def test_preloader_detect_js_targets_the_same_convention():
    js = overlay_guard._PRELOADER_DETECT_JS
    assert "v.muted" in js and "v.loop" in js


class _PreloaderWorld:
    """Simulates a muted+looping preloader video that clears after N polls."""

    def __init__(self, polls_until_clear=2):
        self.polls_until_clear = polls_until_clear
        self.calls = 0

    def router(self, script, arg=None):
        if "__UCIP_PRELOADER_DETECT__" in script:
            self.calls += 1
            return self.calls < self.polls_until_clear
        return None


def test_wait_for_preloader_clear_returns_true_once_gone(monkeypatch):
    monkeypatch.setattr(overlay_guard.time, "sleep", lambda s: None)
    world = _PreloaderWorld(polls_until_clear=3)
    logger = FakeLogger()
    assert overlay_guard.wait_for_preloader_clear(
        FakePlaywrightPage(script_router=world.router), timeout=10, poll_interval=0.01,
        logger=logger) is True
    assert any("cleared" in m for m in logger.messages("INFO"))


def test_wait_for_preloader_clear_true_when_never_present():
    driver = FakePlaywrightPage(script_router=lambda s, arg=None: False)
    assert overlay_guard.wait_for_preloader_clear(driver, timeout=1) is True


def test_wait_for_preloader_clear_times_out_and_logs(monkeypatch):
    monkeypatch.setattr(overlay_guard.time, "sleep", lambda s: None)
    logger = FakeLogger()
    driver = FakePlaywrightPage(script_router=lambda s, arg=None: True)   # always present
    assert overlay_guard.wait_for_preloader_clear(
        driver, timeout=0.05, poll_interval=0.01, logger=logger) is False
    assert any("still present" in m for m in logger.messages("WARNING"))


def test_wait_for_preloader_clear_never_raises():
    def boom(script, arg=None):
        raise RuntimeError("page gone")
    assert overlay_guard.wait_for_preloader_clear(
        FakePlaywrightPage(script_router=boom), timeout=1) is True


def test_clear_blockers_reports_a_video_tagged_blocker_end_to_end():
    """Reproduces the live regression end to end at the Python level: the
    detected blocker is reported as a bare <video>, and clear_blockers
    still logs a normal detect→dismiss→success flow through whichever
    tier the (mocked) dismissal script reports."""
    world = _OverlayWorld(dismissible_by="video-ended-event")

    def router(script, arg=None):
        if "__UCIP_OVERLAY_DETECT__" in script:
            return {"tag": "VIDEO", "class": "", "id": ""} if world.has_blocker else None
        return world.router(script, arg)

    logger = FakeLogger()
    assert overlay_guard.clear_blockers(FakePlaywrightPage(script_router=router), logger) is True
    assert any("<video" in m for m in logger.messages("INFO"))
    assert any("video-ended-event" in m for m in logger.messages("INFO"))


# ── toggle_generic behavioral gating ─────────────────────────────────────────
class _ButtonWorld:
    """A tooltip button that may or may not be a real two-state toggle."""

    def __init__(self, is_toggle=True, toggles_back=True):
        self.is_toggle = is_toggle
        self.toggles_back = toggles_back
        self.active = False
        self.clicks = 0
        self.css = "button[tooltip-target='Thing']"

    def element(self):
        cls = "btn tooltip-target" + (" active" if self.active else "")
        el = FakePlaywrightElement(attrs={"class": cls})

        def _click():
            self.clicks += 1
            if self.is_toggle:
                if not self.active:
                    self.active = True
                elif self.toggles_back:
                    self.active = False
        el.click = _click
        return el

    def router(self, script, arg=None):
        if "__UCIP_OVERLAY_DETECT__" in script:
            return None
        return None

    def driver(self):
        d = FakePlaywrightPage(script_router=self.router)
        d.query_selector_all = lambda sel: (
            [self.element()] if sel == self.css else [])
        return d


@pytest.fixture(autouse=True)
def _fast_toggle(monkeypatch):
    monkeypatch.setattr(TogglePlugin, "_FLIP_TIMEOUT_S", 0.2)
    monkeypatch.setattr(TogglePlugin, "_FLIP_POLL_S", 0.02)
    # The multi-channel fallback's calibrate() sleeps for
    # verification.idle_window (0.6s default) — never real time in a
    # unit test, matching this file's existing overlay_guard convention
    # (see test_wait_for_preloader_clear_returns_true_once_gone).
    monkeypatch.setattr(verification.time, "sleep", lambda s: None)
    yield


def _run_generic(world):
    comp = Component(kind="toggle_generic", source="heuristic",
                     label="toggle:Thing",
                     selectors={"css": world.css, "tooltip": "Thing"})
    return TogglePlugin().run(world.driver(), FakeLogger(), comp)


def test_real_toggle_passes_both_states():
    world = _ButtonWorld(is_toggle=True)
    checks = _run_generic(world)
    assert [c["status"] for c in checks] == ["PASS", "PASS"]
    assert world.clicks == 2
    assert world.active is False                 # restored


def test_action_button_skips_and_restores_never_fails():
    """THE overlay regression: a help/panel button (never gets 'active')
    must SKIP — and be clicked again to close whatever it opened."""
    world = _ButtonWorld(is_toggle=False)
    checks = _run_generic(world)
    assert len(checks) == 1
    assert checks[0]["status"] == "SKIP"
    assert "not a toggle" in checks[0]["reason"]
    assert world.clicks == 2                     # open + restore click


def test_stuck_toggle_fails_off_state():
    world = _ButtonWorld(is_toggle=True, toggles_back=False)
    checks = _run_generic(world)
    assert checks[0]["status"] == "PASS"
    assert checks[1]["status"] == "FAIL"
    assert "never back OFF" in checks[1]["reason"]


def test_absent_control_skips():
    world = _ButtonWorld()
    world.css = "button.gone"
    world_driver = world.driver()
    world_driver.query_selector_all = lambda sel: []
    comp = Component(kind="toggle_generic", source="heuristic",
                     selectors={"css": "button.gone"}, label="toggle:Gone")
    checks = TogglePlugin().run(world_driver, FakeLogger(), comp)
    assert checks[0]["status"] == "SKIP"


# ── multi-channel fallback (Universal Discovery Increment 2a / L4) ──────────
class _MultiChannelButtonWorld:
    """A toggle that represents its two states via page text, never the
    "active" class convention _wait_class_state relies on — the
    class-based check must always fail here, so only the multi-channel
    fallback (discovery.verification.VerificationEngine) can confirm it.

    `changes` controls whether clicking actually mutates anything a
    channel can observe — False reproduces a genuine non-toggle action
    button (the fallback must decline and preserve today's SKIP path).
    """

    def __init__(self, changes=True, restores=True):
        self.changes = changes
        self.restores = restores
        self.clicks = 0
        self.state = "off"
        self.css = "button[tooltip-target='Sunroof']"

    def element(self):
        # Deliberately never carries "active" in any state.
        el = FakePlaywrightElement(attrs={"class": "btn tooltip-target"})

        def _click():
            self.clicks += 1
            if self.changes and (self.clicks == 1 or self.restores):
                self.state = "on" if self.state == "off" else "off"
        el.click = _click
        return el

    def router(self, script, arg=None):
        if "__UCIP_OVERLAY_DETECT__" in script or "__UCIP_FIND_FLOATING_PANEL__" in script:
            return None
        if "__UCIP_SNAPSHOT__" in script:
            return {
                "url": "https://example.com/configurator", "text": self.state,
                "aria": "sel", "dom_shape": "1#1", "canvas": None,
                "resources": 10, "mutations": 0,
            }
        return None

    def driver(self):
        d = FakePlaywrightPage(script_router=self.router)
        d.query_selector_all = lambda sel: (
            [self.element()] if sel == self.css else [])
        return d


def _run_multi(world):
    comp = Component(kind="toggle_generic", source="heuristic",
                     label="toggle:Sunroof",
                     selectors={"css": world.css, "tooltip": "Sunroof"})
    return TogglePlugin().run(world.driver(), FakeLogger(), comp)


def test_multi_channel_fallback_confirms_toggle_without_active_class():
    """THE Increment 2a case: a real two-state control whose state lives
    in page text (aria-pressed-style sites, not an 'active' class token)
    must PASS both states via the multi-channel engine instead of being
    reported SKIP the way it would have before this fix."""
    world = _MultiChannelButtonWorld(changes=True, restores=True)
    checks = _run_multi(world)
    assert [c["status"] for c in checks] == ["PASS", "PASS"]
    assert "multi-channel verification" in checks[0]["reason"]
    assert world.clicks == 2
    assert world.state == "off"                  # restored


def test_multi_channel_fallback_fails_off_when_stuck():
    world = _MultiChannelButtonWorld(changes=True, restores=False)
    checks = _run_multi(world)
    assert checks[0]["status"] == "PASS"
    assert checks[1]["status"] == "FAIL"
    assert "never back OFF" in checks[1]["reason"]


def test_multi_channel_fallback_declines_and_preserves_existing_skip():
    """No class flip AND no independently-observable channel changes
    either (a genuine action/panel button) — the fallback must decline
    (return None internally) so the existing undo+SKIP path still runs
    exactly as it did before this fix existed."""
    world = _MultiChannelButtonWorld(changes=False)
    checks = _run_multi(world)
    assert len(checks) == 1
    assert checks[0]["status"] == "SKIP"
    assert "not a toggle" in checks[0]["reason"]
    assert world.clicks == 2                     # open + restore click


def test_multi_channel_fallback_never_raises_on_broken_engine(monkeypatch):
    """Anything going wrong inside the fallback itself (not just the
    snapshot script, which VerificationEngine already absorbs on its
    own) must never crash validation — _multi_channel_toggle_check's own
    try/except must degrade to None and let the existing SKIP path run,
    identical to every other never-raises guard in this module."""
    monkeypatch.setattr(
        verification.VerificationEngine, "calibrate",
        lambda self: (_ for _ in ()).throw(RuntimeError("boom")))
    world = _MultiChannelButtonWorld(changes=True)
    checks = _run_multi(world)
    assert checks[0]["status"] == "SKIP"
    assert world.clicks == 2                     # open + restore click still ran


# ── accessories entry-control gating ─────────────────────────────────────────
class _OkPlugin:
    requires = []

    def precheck(self, driver, component, context=None):
        from plugins.base import PreconditionResult
        return PreconditionResult(True)


def _settle_router(script, arg=None):
    if "getElementsByTagName" in script:
        return 50
    return None


def test_accessories_gated_on_entry_tab_not_hidden_panel_button():
    """THE accessories regression: the panel's expand button only exists
    after the Customise tab opens — the gate must check the declared
    entry control (the tab), not the panel internals."""
    from discovery import component_classifier, pattern_library as pl

    driver = FakePlaywrightPage(
        elements={f"xpath={pl.VARIANT_PATTERN['customise_xpath']}": [FakePlaywrightElement()]},
        script_router=_settle_router)
    # High Priority #4: _classify_accessories() now takes the batched
    # pattern-check result (see component_classifier._run_pattern_batch())
    # instead of the driver directly — {"accessories": 1} is the batch
    # shape for "the customise_xpath entry control was found once",
    # exactly what the removed elements={xpath: [...]} staging meant here.
    comp = component_classifier._classify_accessories({"accessories": 1})
    assert comp is not None
    assert comp.selectors["entry_xpath"] == pl.VARIANT_PATTERN["customise_xpath"]

    # Panel button absent (panel closed) but the tab present → gate passes.
    result = precondition_gate.check(driver, _OkPlugin(), comp, wait_timeout=1)
    assert result.ok, result.reason


def test_entry_keys_win_over_convention_keys():
    comp = Component(kind="x", source="pattern", selectors={
        "expand_btn": ".only-after-panel-opens",   # absent at rest
        "entry_css": ".always-there",
    })
    driver = FakePlaywrightPage(elements={".always-there": [FakePlaywrightElement()]},
                                script_router=_settle_router)
    assert precondition_gate.check(driver, _OkPlugin(), comp, wait_timeout=1).ok


# ── Interactive-control census (discovery completeness) ─────────────────────
def test_census_clusters_become_labeled_components():
    """THE 'cannot find all of the things on this page' fix: every
    clickable cluster outside the chrome is discovered, labeled from its
    own evidence, and reported — even with no recognizable class names."""
    from discovery import component_classifier
    from discovery.blueprint import RuntimeApiInfo

    raw = {
        "radio_groups": {}, "toggle_buttons": [],
        "interactive_clusters": [
            {"tag": "DIV", "class": "viz-icon-btn",
             "count": 9, "labels": ["Rotate", "Interior view", "Colour"]},
            {"tag": "BUTTON", "class": "", "count": 3, "labels": ["SUMMARY"]},
        ],
    }

    def router(script, arg=None):
        if "const VOCAB" in script:
            return []
        if "radio_groups" in script:
            return raw
        return None

    comps = component_classifier.classify(FakePlaywrightPage(script_router=router),
                                          RuntimeApiInfo())
    clusters = [c for c in comps if c.kind == "interactive_cluster"]
    assert len(clusters) == 2
    by_label = {c.label: c for c in clusters}
    icon = by_label["controls:Rotate"]
    assert icon.count == 9
    assert icon.selectors["css"] == 'div[class="viz-icon-btn"]'
    assert icon.evidence == ["Rotate", "Interior view", "Colour"]
    assert icon.semantic_kind == "interior"     # vocabulary hit from labels
    assert icon.confidence == 0.4
    assert by_label["controls:SUMMARY"].selectors["css"] == "button"


def test_census_kind_has_a_plugin_and_plan_slot():
    import plugins  # noqa: F401
    from discovery import pattern_library as pl
    from plugins.registry import PluginRegistry

    assert PluginRegistry.plugins_for("interactive_cluster")
    assert "interactive_cluster" in pl.KIND_ORDER


def test_census_scan_passthrough_never_raises():
    from discovery import dom_scanner

    assert "interactive_clusters" in dom_scanner._SCAN_JS
    assert "tooltip-target" in dom_scanner._SCAN_JS   # toggle census exclusion
    assert dom_scanner.scan(lambda s: None) == {}


# ── JS console-noise filtering ───────────────────────────────────────────────
def _dom_validator(entries, url="https://www.example.com/configurator/x"):
    from diagnostics import console_harvester
    from validators.dom_validator import DOMValidator

    driver = FakePlaywrightPage(url=url)
    driver._ucip_console_log = entries
    # no_js_errors() now reads through console_harvester's shared, module-
    # global buffer (keyed by id(driver) — this fake has no session_id).
    # CPython can reuse a garbage-collected object's id, so an earlier
    # test's leftover cursor state could otherwise leak onto this driver.
    console_harvester.reset(driver)
    return DOMValidator(driver, FakeLogger())


def test_third_party_and_resource_errors_ignored():
    entries = [
        {"level": "SEVERE", "message":
         "https://match.adsrvr.org/track/cmf/generic?ttd 0:0 Uncaught TypeError: x"},
        {"level": "SEVERE", "message":
         "https://www.example.com/icons/chatbot.gif - Failed to load resource: "
         "the server responded with a status of 404"},
        {"level": "SEVERE", "message":
         "about:blank - Loading the image 'https://tracker/pixel' was blocked"},
    ]
    check = _dom_validator(entries).no_js_errors()
    assert check.to_dict()["status"] == "PASS"


def test_same_origin_script_errors_still_fail():
    entries = [{"level": "SEVERE", "message":
                "https://www.example.com/configurator/x 1623:0 "
                "Uncaught ReferenceError: initCar is not defined"}]
    check = _dom_validator(entries).no_js_errors()
    assert check.to_dict()["status"] == "FAIL"


def test_unattributed_errors_still_count():
    entries = [{"level": "SEVERE", "message": "Uncaught Error: boom"}]
    assert _dom_validator(entries).no_js_errors().to_dict()["status"] == "FAIL"


def test_same_origin_vendor_analytics_script_ignored():
    # Adobe's alloy.min.js proxied under the site's own domain (common to
    # dodge ad-blockers) must not fail the baseline just because it's
    # same-origin — it's still third-party vendor code.
    entries = [{"level": "SEVERE", "message":
                "https://www.example.com/commons/plugins/martech/src/alloy.min.js "
                "12:22678 Uncaught TypeError: x"}]
    check = _dom_validator(entries).no_js_errors()
    assert check.to_dict()["status"] == "PASS"


def test_same_origin_non_vendor_script_with_vendor_like_path_still_fails():
    # A configurator's own script errors must still count even when nested
    # under a path that mentions a vendor directory name.
    entries = [{"level": "SEVERE", "message":
                "https://www.example.com/blocks/3d-configurator/interaction.js "
                "19:52 Uncaught TypeError: x"}]
    check = _dom_validator(entries).no_js_errors()
    assert check.to_dict()["status"] == "FAIL"


def test_vendor_self_diagnostic_message_without_source_url_ignored():
    # Adobe Alloy logs its own self-diagnostic lines with a bracketed tag
    # and no leading source URL at all — the URL-shaped vendor check above
    # never sees these, so they need their own message-prefix match.
    entries = [{"level": "SEVERE", "message":
                "[alloy] The library must be configured first before any "
                "other Alloy commands can be called"}]
    check = _dom_validator(entries).no_js_errors()
    assert check.to_dict()["status"] == "PASS"


def test_unattributed_error_with_vendor_like_bracket_tag_still_fails():
    # Only known vendor tags are exempt — an unrecognized bracketed prefix
    # must not become a blanket loophole for real, unattributed errors.
    entries = [{"level": "SEVERE", "message":
                "[coolwidget] Uncaught Error: boom"}]
    check = _dom_validator(entries).no_js_errors()
    assert check.to_dict()["status"] == "FAIL"


# ── Console-error lifecycle across variant boundaries ────────────────────────
# Variants share one page (variant switching is in-page navigation, never a
# fresh page), so driver._ucip_console_log — and therefore no_js_errors()'s
# view of it — is session-wide by construction. Without a reset boundary, a
# real error from variant 1's later modules (colors, environment, ...) would
# still be sitting in the buffer when variant 2's dom_baseline (its first
# module) runs, failing variant 2's baseline for a defect that isn't its own.
# ExecutionEngine._reset_for_next seeds the "dom_baseline" cursor for exactly
# this reason — these tests exercise that seed directly against
# console_harvester + DOMValidator, without needing the full reset
# choreography (picker reset, vehicle-state reset) that surrounds it.
def test_dom_baseline_does_not_see_prior_variants_trailing_errors():
    from diagnostics import console_harvester
    from validators.dom_validator import DOMValidator

    driver = FakePlaywrightPage()
    driver._ucip_console_log = []
    console_harvester.reset(driver)

    # Variant 1's own dom_baseline check — clean.
    assert DOMValidator(driver, FakeLogger()).no_js_errors().to_dict()["status"] == "PASS"

    # A real error surfaces later in variant 1 (e.g. from its colors module),
    # well after variant 1's own dom_baseline already ran and passed.
    driver._ucip_console_log.append({"level": "SEVERE", "message": "Uncaught Error: boom"})

    # The variant boundary: ExecutionEngine._reset_for_next seeds the cursor.
    console_harvester.read_new(driver, "dom_baseline")

    # Variant 2's dom_baseline must not inherit variant 1's trailing error.
    assert DOMValidator(driver, FakeLogger()).no_js_errors().to_dict()["status"] == "PASS"


def test_dom_baseline_still_catches_errors_introduced_after_the_boundary():
    from diagnostics import console_harvester
    from validators.dom_validator import DOMValidator

    driver = FakePlaywrightPage()
    driver._ucip_console_log = []
    console_harvester.reset(driver)

    assert DOMValidator(driver, FakeLogger()).no_js_errors().to_dict()["status"] == "PASS"
    console_harvester.read_new(driver, "dom_baseline")   # variant boundary, seeded clean

    # A genuinely new error belonging to variant 2 itself must still fail it.
    driver._ucip_console_log.append({"level": "SEVERE", "message": "Uncaught Error: boom"})
    assert DOMValidator(driver, FakeLogger()).no_js_errors().to_dict()["status"] == "FAIL"
