"""
discovery/webgl/bridge.py — the only place in this package that talks to
Playwright directly.

Phase 2 scope note: this is deliberately thin. There is no "install a
bootstrap script" step here (unlike the fuller design sketched in
docs/WEBGL_RUNTIME_DESIGN.md for a later phase) because Phase 2 has nothing
to install — no prototype wrapping, no persistent listener, no state left
on the page. Every function below is a single evaluate() round trip;
nothing survives past the call that made it.

`make_js_exec()` returns the same shape every other discovery/ module
already expects (`Callable[[str], Any]` — see discovery/framework_detector.py
::detect(), discovery/region_segmenter.py::segment()), so the read functions
in this package can be unit-tested with a plain lambda exactly like those
existing modules are. Every such caller's own script text is still written
in Selenium's execute_script convention (a bare top-level "return X;",
relying on execute_script's implicit function wrapping) — that wrapping is
applied here, once, transparently, so none of those callers' own script
text needed to change when their driver became Playwright-native.
"""
from __future__ import annotations

from typing import Any, Callable


def make_js_exec(driver: Any) -> Callable[[str], Any]:
    """Wrap a Playwright Page's evaluate() as a plain callable."""

    def _exec(script: str) -> Any:
        return driver.evaluate(f"() => {{ {script} }}")

    return _exec


def call_async(driver: Any, script: str, timeout_s: float = 1.0) -> Any:
    """Run a script that may itself be asynchronous (used only by
    runtime.py's FPS sample, which needs to wait for a couple of
    requestAnimationFrame callbacks — something a synchronous script cannot
    observe, since JS is single-threaded and rAF callbacks never fire while
    a synchronous script is still running). Playwright's evaluate()
    natively awaits a returned Promise, so an async script (or one ending
    in a Promise-returning IIFE) is handled the same way as any other —
    unlike Selenium, no separate "async script" execution mode or injected
    completion callback is needed. Nothing is left registered on the page
    once this call returns; the script's own resolution is the last thing
    it does.

    Never raises — returns None on any failure (JS error, no driver
    support), matching every other probe in discovery/. `timeout_s` no
    longer maps to a driver-level command timeout (Playwright's evaluate()
    has none) — a script that hangs forever will still hang; this is a
    pre-existing limitation of the "wait via evaluate()" approach itself,
    not something this conversion introduces or could fix by itself."""
    try:
        return driver.evaluate(f"() => {{ {script} }}")
    except Exception:
        return None
