"""Unit tests — diagnostics/failure_artifacts.py::save().

High Priority #3 (2026-08): on-failure DOM snapshot + console dump
extracted out of ExecutionEngine._save_failure_artifacts() — these tests
drive it directly with a fake driver/cfg/logger, no ExecutionEngine
involved at all, proving the extraction actually decouples this from the
orchestrator. Behavior coverage for the engine's own thin delegating
wrapper is unchanged and still covered by the wider execution_engine.py
test suite (nothing there mocks this path directly, so nothing needed
updating there).
"""
from __future__ import annotations

from diagnostics import failure_artifacts
from tests.conftest import FakeLogger


class _FakeCfg:
    def __init__(self, tmp_path, dom_snapshot=True, console_dump=True):
        self.dom_snapshot_on_failure = dom_snapshot
        self.browser_console_dump_on_failure = console_dump
        self.logs_dir = tmp_path


class _FakeDriver:
    def __init__(self, html="<html>boom</html>"):
        self._html = html

    def content(self):
        return self._html


def test_save_writes_dom_snapshot_when_enabled(tmp_path):
    driver = _FakeDriver("<html>broken page</html>")
    logger = FakeLogger()
    cfg = _FakeCfg(tmp_path, dom_snapshot=True, console_dump=False)

    failure_artifacts.save(driver, cfg, logger, "GT+", "colors", ValueError("x"))

    dom_files = list(tmp_path.glob("dom_GT__colors_*.html"))
    assert len(dom_files) == 1
    assert dom_files[0].read_text(encoding="utf-8") == "<html>broken page</html>"
    assert any("DOM snapshot" in m for m in logger.messages("INFO"))


def test_save_skips_dom_snapshot_when_disabled(tmp_path):
    driver = _FakeDriver()
    logger = FakeLogger()
    cfg = _FakeCfg(tmp_path, dom_snapshot=False, console_dump=False)

    failure_artifacts.save(driver, cfg, logger, "GT+", "colors", ValueError("x"))

    assert list(tmp_path.glob("dom_*.html")) == []


def test_save_never_raises_when_driver_content_fails(tmp_path):
    class _BrokenDriver:
        def content(self):
            raise RuntimeError("session dead")

    logger = FakeLogger()
    cfg = _FakeCfg(tmp_path, dom_snapshot=True, console_dump=False)

    failure_artifacts.save(_BrokenDriver(), cfg, logger, "GT+", "colors", ValueError("x"))

    assert any("DOM snapshot failed" in m for m in logger.messages("WARNING"))


def test_save_sanitizes_variant_and_module_into_the_filename(tmp_path):
    driver = _FakeDriver()
    logger = FakeLogger()
    cfg = _FakeCfg(tmp_path, dom_snapshot=True, console_dump=False)

    failure_artifacts.save(driver, cfg, logger, "GT+ Special", "3d/view", ValueError("x"))

    matches = list(tmp_path.glob("dom_GT__Special_3d_view_*.html"))
    assert len(matches) == 1
