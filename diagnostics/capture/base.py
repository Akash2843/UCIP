"""
diagnostics/capture/base.py — shared execution wrapper for capturers.

Every capturer is a plain callable: (driver, out_dir, event) -> JSON-able
detail (or None). run_capturer() wraps the call so a broken/slow capturer
can only degrade its own manifest entry — never raise into the Flight
Recorder, never affect the check whose failure triggered it.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict


def run_capturer(name: str, fn: Callable[..., Any], *args, **kwargs) -> Dict[str, Any]:
    t0 = time.time()
    try:
        detail = fn(*args, **kwargs)
        return {
            "name": name,
            "ok": True,
            "duration_ms": round((time.time() - t0) * 1000, 1),
            "detail": detail,
        }
    except Exception as exc:
        return {
            "name": name,
            "ok": False,
            "duration_ms": round((time.time() - t0) * 1000, 1),
            "error": f"{type(exc).__name__}: {exc}",
        }
