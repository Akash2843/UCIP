"""
diagnostics/failure_artifacts.py — on-failure DOM snapshot + console dump.

Extracted from runner/execution_engine.py::_save_failure_artifacts()
(High Priority #3, 2026-08): this is a self-contained diagnostics I/O
concern (needs only driver/settings/logger — no execution-engine state),
and diagnostics/ already holds this kind of forensic-capture code (see
console_harvester.py, which this module reuses for the console dump).
ExecutionEngine._save_failure_artifacts() now just delegates to save()
below, unchanged in behavior.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import TYPE_CHECKING

from diagnostics import console_harvester

if TYPE_CHECKING:
    from playwright.sync_api import Page

    from config.settings import Settings
    from utils.logger import AutoLogger


def save(driver: "Page", cfg: "Settings", logger: "AutoLogger",
         variant: str, module: str, exc: Exception) -> None:
    """Best-effort DOM snapshot + browser console dump for one failed
    module, gated by cfg.dom_snapshot_on_failure / cfg.
    browser_console_dump_on_failure. Never raises — a diagnostics
    capture failure must never mask or replace the original exception
    it was trying to document."""
    safe  = re.sub(r"[^\w]", "_", f"{variant}_{module}")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    logs_dir = cfg.logs_dir

    if cfg.dom_snapshot_on_failure:
        try:
            html = driver.content()
            path = logs_dir / f"dom_{safe}_{stamp}.html"
            path.write_text(html, encoding="utf-8")
            logger.info(f"DOM snapshot → {path.name}")
        except Exception as snap_exc:
            logger.warning(f"DOM snapshot failed: {snap_exc}")

    if cfg.browser_console_dump_on_failure:
        try:
            raw   = console_harvester.read_new(driver, "failure_dump")
            lines = [f"[{e['level']}] {e['message']}" for e in raw]
            path  = logs_dir / f"console_{safe}_{stamp}.txt"
            path.write_text("\n".join(lines), encoding="utf-8")
            logger.info(f"Console log → {path.name}")
        except Exception as con_exc:
            logger.warning(f"Console dump failed: {con_exc}")
