import os
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

from playwright.sync_api import Page


class ScreenshotCapture:
    """Thread-safe screenshot and DOM snapshot utility."""

    _lock = threading.Lock()

    def __init__(self, driver: Page, base_dir: Optional[Path] = None) -> None:
        self._driver = driver
        self._base_dir = base_dir or (Path(__file__).parent.parent / "reports" / "screenshots")
        self._base_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Screenshots
    # ------------------------------------------------------------------
    def capture(self, name: str, variant: str = "", module: str = "") -> Optional[Path]:
        """Save a PNG screenshot and return the file path."""
        filename = self._build_filename(name, variant, module, "png")
        try:
            with self._lock:
                self._driver.screenshot(path=str(filename))
            return filename
        except Exception:
            return None

    def capture_element(self, element, name: str) -> Optional[Path]:
        """Screenshot a specific element."""
        filename = self._build_filename(name, ext="element.png")
        try:
            with self._lock:
                element.screenshot(path=str(filename))
            return filename
        except Exception:
            return None

    # ------------------------------------------------------------------
    # DOM Snapshot
    # ------------------------------------------------------------------
    def dom_snapshot(self, name: str, variant: str = "", module: str = "") -> Optional[Path]:
        """Save the current page content as an HTML file."""
        filename = self._build_filename(name, variant, module, "html")
        try:
            source = self._driver.content()
            with self._lock:
                filename.write_text(source, encoding="utf-8")
            return filename
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Browser Console Logs
    # ------------------------------------------------------------------
    def console_logs(self, name: str, variant: str = "", module: str = "") -> list:
        """Return browser console log entries captured so far this session
        (driver._ucip_console_log — populated by BrowserManager.
        _attach_console_buffer via push-based page.on("console"/
        "pageerror", ...) events)."""
        try:
            return list(getattr(self._driver, "_ucip_console_log", None) or [])
        except Exception:
            return []

    def save_console_logs(self, name: str, variant: str = "", module: str = "") -> Optional[Path]:
        logs = self.console_logs(name, variant, module)
        if not logs:
            return None
        filename = self._build_filename(name, variant, module, "log")
        lines = [f"[{e.get('level')}] {e.get('message')}" for e in logs]
        with self._lock:
            filename.write_text("\n".join(lines), encoding="utf-8")
        return filename

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------
    def _build_filename(self, name: str, variant: str = "", module: str = "", ext: str = "png") -> Path:
        ts = datetime.now().strftime("%H%M%S")
        safe = re.sub(r"[^\w\-]", "_", f"{variant}_{module}_{name}_{ts}" if variant or module else f"{name}_{ts}")
        return self._base_dir / f"{safe}.{ext}"
