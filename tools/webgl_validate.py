"""
tools/webgl_validate.py — standalone validation tool for the WebGL
Validation Layer (discovery/component_classifier.py's evidence-gated
"webgl_runtime" injection + plugins/validators/webgl.py::WebGLRuntimePlugin).

Exists to let a human confirm, against a real site, that:
  1. component_classifier.classify() discovers a webgl_runtime Component
     when (and only when) a live WebGL context is actually present, with
     zero effect on any other discovered component.
  2. WebGLRuntimePlugin.precheck()/run() produce sane PASS/WARNING/FAIL/
     SKIP checks end-to-end, exactly as a real validation run would invoke
     them via plugins.registry.PluginRegistry.plugins_for("webgl_runtime").

Mirrors tools/webgl_inspect.py's zero-footprint conventions: not imported
by any production module, not part of the pytest suite, writes only to
webgl_debug/ (outside reports/ and logs/, so it can never appear in the
GUI's Reports or History pages), and uses its own print-based logger
rather than AutoLogger so it never creates a run_*.log file.

Usage:
    python tools/webgl_validate.py
    python tools/webgl_validate.py --url https://www.nexaexperience.com/configurator/e-vitara
    python tools/webgl_validate.py --headless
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
from discovery import component_classifier                 # noqa: E402
from discovery.blueprint import One3DInfo                   # noqa: E402
from plugins.validators.webgl import WebGLRuntimePlugin      # noqa: E402
from runner.browser_manager import BrowserManager           # noqa: E402
from utils.waits import SmartWait                           # noqa: E402

DEFAULT_URL = "https://www.nexaexperience.com/configurator/e-vitara"
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "webgl_debug"


class _PrintLogger:
    """Zero-filesystem-footprint AutoLogger stand-in — see
    tools/webgl_inspect.py's identical class for the rationale."""

    def set_context(self, **kw): pass
    def clear_context(self): pass
    def info(self, msg, **kw): print(f"[INFO] {msg}")
    def warning(self, msg, **kw): print(f"[WARN] {msg}")
    def error(self, msg, **kw): print(f"[ERROR] {msg}")
    def debug(self, msg, **kw): pass


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="WebGL Validation Layer standalone check — component "
                    "discovery + plugin PASS/WARNING/FAIL/SKIP checks against "
                    "a real site. Research/validation only; not a report."
    )
    p.add_argument("--url", default=DEFAULT_URL, help="Configurator URL to validate")
    p.add_argument("--headless", action="store_true", help="Run Chrome headless")
    p.add_argument("--wait", type=float, default=25.0,
                    help="Seconds to allow the page/3D scene to settle before capturing")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    cfg = Settings()
    prior_headless = cfg.headless
    if args.headless:
        cfg.set("headless", True)

    logger = _PrintLogger()
    bm = BrowserManager(logger)
    driver, browser_id = bm.create_driver(label="WebGLValidate")
    try:
        logger.info(f"Navigating to {args.url}")
        driver.goto(args.url)
        SmartWait(driver, timeout=int(args.wait)).for_full_stable_state()
        time.sleep(min(args.wait, 15.0))

        logger.info("Running component_classifier.classify() ...")
        components = component_classifier.classify(driver, One3DInfo())
        webgl_components = [c for c in components if c.kind == "webgl_runtime"]
        logger.info(f"Total discovered components: {len(components)}")
        logger.info(f"webgl_runtime components: {len(webgl_components)}")

        payload = {
            "url": args.url,
            "component_kinds_discovered": sorted({c.kind for c in components}),
            "webgl_runtime_components": [c.to_dict() for c in webgl_components],
        }

        if webgl_components:
            component = webgl_components[0]
            plugin = WebGLRuntimePlugin()
            pre = plugin.precheck(driver, component)
            logger.info(f"precheck() -> ok={pre.ok} reason={pre.reason!r}")
            payload["precheck"] = {"ok": pre.ok, "reason": pre.reason}

            if pre.ok:
                checks = plugin.run(driver, logger, component)
                logger.info("Checks:")
                for c in checks:
                    logger.info(f"  {c.get('name')}: {c.get('status')} "
                                f"{c.get('actual', c.get('reason', ''))}")
                payload["checks"] = checks
        else:
            logger.warning("No webgl_runtime component discovered on this page — "
                            "either no live WebGL context is present, or it "
                            "wasn't reachable via discovery/webgl/detector.py's probe.")
            payload["precheck"] = None
            payload["checks"] = []

        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        out_path = OUTPUT_DIR / "webgl_validation_layer.json"
        out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        logger.info(f"Wrote {out_path}")
    finally:
        bm.quit_driver(driver, label="WebGLValidate", browser_id=browser_id)
        cfg.set("headless", prior_headless)


if __name__ == "__main__":
    main()
