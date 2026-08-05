"""
tools/webgl_inspect.py — Phase 2 standalone validation tool for the WebGL
Runtime Inspection Layer (discovery/webgl/).

This script exists ONLY to let a human confirm, against a real site, that
passive WebGL observation collects sensible data with zero effect on the
production framework. It is:

  * NOT imported by any production module (runner/, plugins/, discovery/
    pipeline, gui/) — completely standalone.
  * NOT part of the pytest suite.
  * Written to webgl_debug/webgl_runtime.json — deliberately outside
    reports/ and logs/ so it can never appear in the GUI's Reports page
    (globs reports_dir for *.html) or History page (globs logs_dir for
    run_*.log). This tool uses its own print-based logger, not AutoLogger,
    specifically so it never creates a run_*.log file either.

Usage:
    python tools/webgl_inspect.py
    python tools/webgl_inspect.py --url https://www.nexaexperience.com/configurator/e-vitara
    python tools/webgl_inspect.py --headless
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.settings import Settings                       # noqa: E402
from runner.browser_manager import BrowserManager           # noqa: E402
from utils.waits import SmartWait                           # noqa: E402
from discovery.webgl.inspector import WebGLInspector         # noqa: E402

DEFAULT_URL = "https://www.nexaexperience.com/configurator/e-vitara"
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "webgl_debug"


class _PrintLogger:
    """Minimal AutoLogger-shaped stand-in with zero filesystem footprint —
    deliberately not utils.logger.AutoLogger, which always writes a
    RotatingFileHandler log file under logs_dir (picked up by the GUI's
    History page). This tool must leave no trace there."""

    def set_context(self, **kw): pass
    def clear_context(self): pass
    def info(self, msg, **kw): print(f"[INFO] {msg}")
    def warning(self, msg, **kw): print(f"[WARN] {msg}")
    def error(self, msg, **kw): print(f"[ERROR] {msg}")
    def debug(self, msg, **kw): pass


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Phase 2 standalone debug tool — passive WebGL runtime "
                    "inspection dump. Research/validation only; not a report."
    )
    p.add_argument("--url", default=DEFAULT_URL, help="Configurator URL to inspect")
    p.add_argument("--headless", action="store_true", help="Run Chrome headless")
    p.add_argument("--wait", type=float, default=25.0,
                    help="Seconds to allow the page/3D scene to settle before capturing")
    p.add_argument("--include-renderer-debug-info", action="store_true",
                    help="Also attempt GPU vendor/renderer identification strings. "
                         "Off by default — Phase 2.5 proved this specific read can take "
                         "30+ real seconds, non-preemptibly, under headless+SwiftShader "
                         "on a complex scene. See docs/WEBGL_TIMEOUT_ANALYSIS.md.")
    p.add_argument("--install-instrumentation", action="store_true",
                    help="Additionally install Runtime Instrumentation (WebGL prototype "
                         "counters + context-lost listeners + frame counter — see "
                         "discovery/webgl/instrumentation.py) and report a before/after "
                         "FPS comparison plus an idle-baseline-calibrated counter delta. "
                         "Opt-in; capture() itself never installs this.")
    p.add_argument("--instrumentation-window", type=float, default=15.0,
                    help="Idle-baseline sample window in seconds when "
                         "--install-instrumentation is set. Default 15s (longer than the "
                         "library default of 0.5s) because requestAnimationFrame has been "
                         "observed to fire only every ~10-14s on this specific site under "
                         "headless Chrome — a short window would show a misleading zero "
                         "delta even though instrumentation is working correctly. See "
                         "docs/WEBGL_RUNTIME_DESIGN.md's Runtime Instrumentation addendum.")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    cfg = Settings()
    # In-memory-only override, restored in `finally` — never persisted to
    # config.json (mirrors tests/conftest.py's fast_verification fixture
    # discipline), so this tool can never leave a stray on-disk config
    # change behind for the real framework to pick up on its next run.
    prior_headless = cfg.headless
    if args.headless:
        cfg.set("headless", True)

    logger = _PrintLogger()
    bm = BrowserManager(logger)
    driver, browser_id = bm.create_driver(label="WebGLInspect")
    try:
        logger.info(f"Navigating to {args.url}")
        driver.goto(args.url)

        SmartWait(driver, timeout=int(args.wait)).for_full_stable_state()
        # Extra settle time for late-streaming WebGL scenes — headless/
        # software-rendered pages stream noticeably slower (see
        # discovery/one3d_prober.py's own documented rationale for a
        # similarly generous, one-time budget on real 3D configurators).
        time.sleep(min(args.wait, 15.0))

        inspector = WebGLInspector(driver, logger)
        if not inspector.is_available():
            logger.warning("No WebGL canvas detected on this page.")

        if args.include_renderer_debug_info:
            logger.warning("--include-renderer-debug-info set: the renderer vendor/"
                            "renderer-string read may take 30+ real seconds on this scene.")
        t0 = time.time()
        snapshot = inspector.capture(include_renderer_debug_info=args.include_renderer_debug_info)
        capture_seconds = time.time() - t0

        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        out_path = OUTPUT_DIR / "webgl_runtime.json"
        payload = {
            "url": args.url,
            "captured_at": snapshot.captured_at.isoformat(),
            "capture_seconds": round(capture_seconds, 3),
            "webgl": snapshot.to_dict(),
        }
        out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        logger.info(f"Wrote {out_path} (capture took {capture_seconds:.2f}s)")
        logger.info("Detection: " + json.dumps(payload["webgl"]["detection"]))
        logger.info("Renderer:  " + json.dumps(payload["webgl"]["renderer"]))
        logger.info("Scene:     " + json.dumps(payload["webgl"]["scene"]))
        logger.info("Camera:    " + json.dumps(payload["webgl"]["camera"]))
        logger.info("Meshes:    " + json.dumps(payload["webgl"]["meshes"]))
        logger.info("Materials: " + json.dumps(payload["webgl"]["materials"]))
        logger.info("Textures:  " + json.dumps(payload["webgl"]["textures"]))
        logger.info("Animations:" + json.dumps(payload["webgl"]["animations"]))
        logger.info("Runtime:   " + json.dumps(payload["webgl"]["runtime"]))

        if args.install_instrumentation:
            logger.info("--- Runtime Instrumentation ---")
            fps_before = inspector.runtime_statistics(sample_fps=True).fps_estimate
            logger.info(f"FPS sample BEFORE installing instrumentation: {fps_before}")

            installed = inspector.install_instrumentation()
            logger.info(f"install_instrumentation() -> {installed}")

            fps_after = inspector.runtime_statistics(sample_fps=True).fps_estimate
            logger.info(f"FPS sample AFTER installing instrumentation:  {fps_after}")

            before_snap = inspector.instrumentation_snapshot()
            logger.info("Instrumentation snapshot (immediately after install): "
                        + json.dumps(before_snap.to_dict()))

            w = args.instrumentation_window
            baseline = inspector.calibrate_instrumentation_baseline(sample_window_s=w)
            logger.info(f"Idle baseline ({w:.0f}s sample): " + json.dumps(baseline.to_dict()))

            after_snap = inspector.instrumentation_snapshot()
            logger.info(f"Instrumentation snapshot (after {w:.0f}s idle): "
                        + json.dumps(after_snap.to_dict()))

            from discovery.webgl import instrumentation as _instr
            delta = _instr.diff(before_snap, after_snap, baseline=baseline)
            logger.info("Delta over the idle window (raw + baseline-adjusted): "
                        + json.dumps(delta.to_dict()))

            instrumentation_payload = {
                "fps_before": fps_before, "fps_after": fps_after,
                "install_result": installed,
                "snapshot_after_install": before_snap.to_dict(),
                "idle_baseline": baseline.to_dict(),
                "snapshot_after_idle_window": after_snap.to_dict(),
                "idle_window_delta": delta.to_dict(),
            }
            instr_path = OUTPUT_DIR / "webgl_instrumentation.json"
            instr_path.write_text(json.dumps(instrumentation_payload, indent=2), encoding="utf-8")
            logger.info(f"Wrote {instr_path}")
    finally:
        bm.quit_driver(driver, label="WebGLInspect", browser_id=browser_id)
        cfg.set("headless", prior_headless)


if __name__ == "__main__":
    main()
