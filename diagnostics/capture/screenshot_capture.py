"""
diagnostics/capture/screenshot_capture.py — reuses the existing
utils/screenshot.py ScreenshotCapture primitive, pointed at the snapshot
directory instead of reports/screenshots. Generic: works on any page.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from utils.screenshot import ScreenshotCapture


def capture(driver: Any, out_dir: Path, event: Any) -> Dict[str, Any]:
    sc = ScreenshotCapture(driver, base_dir=out_dir)
    path = sc.capture("snapshot", variant=event.variant, module=event.module)
    if path is None:
        raise RuntimeError("save_screenshot returned no file")
    return {"file": Path(path).name}
