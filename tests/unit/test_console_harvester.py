"""Unit tests — diagnostics/console_harvester.py.

Covers the three things that make this module correct rather than just a
bare read of the driver's console buffer: classification (what counts as
forensic evidence vs noise), the shared buffer with independent named
cursors (an evidence pull mid-module must never steal entries from the
module report), and never-raises discipline."""
from __future__ import annotations

import pytest

from diagnostics import console_harvester
from diagnostics.console_harvester import (
    ASSET_LOAD_FAILURE,
    JS_ERROR,
    WEBGL_ERROR,
    classify,
    read_new,
    severe_evidence,
)


@pytest.fixture(autouse=True)
def _clean_buffers():
    console_harvester.reset()
    yield
    console_harvester.reset()


class _LogDriver:
    """_ucip_console_log stand-in: the same growing, push-populated list
    BrowserManager._attach_console_buffer attaches to a real Playwright page
    via page.on("console"/"pageerror", ...) — entries accumulate, they are
    never drained by reading them."""

    def __init__(self, entries=None):
        self._ucip_console_log = list(entries or [])

    def feed(self, *entries):
        self._ucip_console_log.extend(entries)


def _sev(msg):
    return {"level": "SEVERE", "message": msg}


# ── classify ─────────────────────────────────────────────────────────────────
def test_glb_404_is_asset_load_failure():
    entry = _sev("https://cdn.example.com/models/car_body.glb - Failed to load "
                 "resource: the server responded with a status of 404 (Not Found)")
    assert classify(entry) == ASSET_LOAD_FAILURE


def test_texture_ktx2_net_error_is_asset_load_failure():
    entry = _sev("https://cdn.example.com/tex/paint_red.ktx2 - Failed to load "
                 "resource: net::ERR_CONNECTION_RESET")
    assert classify(entry) == ASSET_LOAD_FAILURE


def test_non_3d_resource_failure_is_noise():
    entry = _sev("https://tracker.example.com/pixel.gif - Failed to load "
                 "resource: the server responded with a status of 404")
    assert classify(entry) is None


def test_webgl_context_lost_is_webgl_error_even_as_warning():
    entry = {"level": "WARNING",
             "message": "WebGL: CONTEXT_LOST_WEBGL: loseContext: context lost"}
    assert classify(entry) == WEBGL_ERROR


def test_three_renderer_error_is_webgl_error():
    entry = _sev("THREE.WebGLRenderer: Error creating WebGL context.")
    assert classify(entry) == WEBGL_ERROR


def test_uncaught_typeerror_is_js_error():
    entry = _sev("https://www.nexaexperience.com/commons/utility/360ViewUtils.js "
                 "66:18 Uncaught TypeError: Cannot read properties of undefined")
    assert classify(entry) == JS_ERROR


def test_cdn_hosted_engine_error_is_kept_despite_third_party_origin():
    """dom_validator drops third-party origins for pass/fail purposes; the
    harvester must NOT — engine bundles are routinely CDN-hosted."""
    entry = _sev("https://cdn.one3d-assets.example/bundle/engine.min.js "
                 "10:2 Uncaught TypeError: x is not a function")
    assert classify(entry) == JS_ERROR


def test_vendor_analytics_script_error_is_noise():
    entry = _sev("https://www.example.com/metrics/gtm.js 1:1 Uncaught SyntaxError")
    assert classify(entry) is None


def test_info_level_chatter_is_noise():
    assert classify({"level": "INFO", "message": "engine booted in 3.2s"}) is None


def test_classify_never_raises_on_garbage():
    assert classify({}) is None
    assert classify({"level": None, "message": None}) is None


# ── buffered cursors ─────────────────────────────────────────────────────────
def test_evidence_pull_does_not_steal_from_module_report_cursor():
    """The whole reason the buffer exists: a mid-module severe_evidence()
    call reads the whole buffer without touching any named cursor, so the
    module report cursor must still see those entries afterwards."""
    driver = _LogDriver([_sev("Uncaught TypeError: mesh is undefined")])

    evidence = severe_evidence(driver)          # doesn't touch any named cursor
    assert len(evidence) == 1

    report = read_new(driver, "module_report")  # must still see the entry
    assert len(report) == 1
    assert "Uncaught TypeError" in report[0]["message"]


def test_named_cursor_only_returns_new_entries_on_next_read():
    driver = _LogDriver([_sev("first")])
    assert len(read_new(driver, "module_report")) == 1
    assert read_new(driver, "module_report") == []          # nothing new

    driver.feed(_sev("second"))
    out = read_new(driver, "module_report")
    assert [e["message"] for e in out] == ["second"]


def test_independent_cursors_each_see_everything():
    driver = _LogDriver([_sev("shared entry")])
    assert len(read_new(driver, "module_report")) == 1
    assert len(read_new(driver, "failure_dump")) == 1       # independent view


def test_buffers_are_isolated_per_driver():
    d1 = _LogDriver([_sev("d1 error")])
    d2 = _LogDriver([_sev("d2 error")])
    assert [e["message"] for e in read_new(d1, "r")] == ["d1 error"]
    assert [e["message"] for e in read_new(d2, "r")] == ["d2 error"]


# ── severe_evidence shaping ──────────────────────────────────────────────────
def test_severe_evidence_filters_noise_and_caps_message_length():
    driver = _LogDriver([
        {"level": "INFO", "message": "boot chatter"},
        _sev("https://t.example/pixel.gif - Failed to load resource: 404"),
        _sev("Uncaught TypeError: " + "x" * 1000),
    ])
    evidence = severe_evidence(driver)
    assert len(evidence) == 1
    assert evidence[0]["kind"] == JS_ERROR
    assert len(evidence[0]["message"]) <= 300


def test_severe_evidence_returns_most_recent_up_to_limit():
    driver = _LogDriver([_sev(f"Uncaught Error: e{i}") for i in range(10)])
    evidence = severe_evidence(driver, limit=3)
    assert [e["message"] for e in evidence] == \
        ["Uncaught Error: e7", "Uncaught Error: e8", "Uncaught Error: e9"]


def test_never_raises_when_console_log_buffer_is_absent():
    class _NoBuffer:
        """A driver that was never wired up with a console buffer at all."""

    driver = _NoBuffer()
    assert severe_evidence(driver) == []
    assert read_new(driver, "module_report") == []


def test_never_raises_when_console_log_buffer_access_raises():
    class _Broken:
        @property
        def _ucip_console_log(self):
            raise RuntimeError("console buffer not available")

    driver = _Broken()
    assert severe_evidence(driver) == []
    assert read_new(driver, "module_report") == []
