"""
diagnostics/capture/console_capture.py — browser console + JS error
capture. Same push-based driver._ucip_console_log buffer already read by
pages/base_page.py's get_js_errors() and utils/screenshot.py's
console_logs() — reused here, not reimplemented differently.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict


def capture(driver: Any, out_dir: Path, event: Any) -> Dict[str, Any]:
    entries = getattr(driver, "_ucip_console_log", None) or []
    errors = [e for e in entries if e.get("level") in ("SEVERE", "ERROR")]
    return {
        "total_entries": len(entries),
        "error_count": len(errors),
        "entries": entries[-200:],   # recent window is enough for forensics
        "errors": errors[-100:],
    }
