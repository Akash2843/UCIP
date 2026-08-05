"""
MCAP v2
runner/browser_manager.py — Thread-safe Chromium browser session factory.

Creates one Playwright browser session per browser slot, assigns each a
monotonically incrementing browser_id, and exposes that id so the logger can
stamp every log line with [Browser-N].

Playwright manages its own browser binaries (installed via
`playwright install chromium`), so the driver-binary fallback chain the
Selenium version needed (webdriver-manager -> explicit Service() -> bare
Chrome) no longer applies — there is exactly one launch path.
"""
from __future__ import annotations

import threading
import uuid
from typing import Any, Dict, List, Optional, Tuple

from playwright.sync_api import sync_playwright

from config.settings import Settings
from utils.logger import AutoLogger


class BrowserManager:
    """
    Creates and tears down Playwright Chromium browser sessions.

    Thread-safety contract:
      • Driver creation is serialised (only one subprocess spawned at a time).
      • browser_id assignment is atomic.
      • Quit is fully independent — multiple threads can quit in parallel.
    """

    _spawn_lock   = threading.Lock()   # serialise Chromium subprocess creation
    _id_lock      = threading.Lock()   # protect the browser_id counter
    _id_counter   = 0                  # monotonically incremented per created driver

    def __init__(self, logger: AutoLogger, settings: Optional[Settings] = None) -> None:
        # Injected configuration (Medium — BrowserManager dependency
        # injection, 2026-08): matches the same `settings or Settings()`
        # pattern already used by ExecutionEngine/TestRunner/ParallelRunner/
        # DiscoveryRunner — the singleton is only the composition-root
        # default, so a caller (or a test) can pass its own settings-like
        # object instead. Every existing caller that omits `settings`
        # (tools/webgl_validate.py, tools/webgl_inspect.py, and every test
        # that constructs BrowserManager directly) is unaffected: it still
        # resolves to the exact same singleton as before this parameter
        # existed. TestRunner/ParallelRunner/DiscoveryRunner previously
        # each held their own correctly-injected `self._cfg` but discarded
        # it when constructing BrowserManager(logger) — this closes that
        # gap without changing what any of them actually pass today (in
        # every real run, their `self._cfg` already IS this same Settings()
        # singleton).
        self._cfg    = settings or Settings()
        self._logger = logger
        # browser_id -> (playwright, browser) so quit_driver can tear the
        # whole session down given only the browser_id it was created with.
        self._sessions: Dict[int, Tuple[Any, Any]] = {}

    # ── Public API ────────────────────────────────────────────────────────
    def create_driver(self, label: str = "Browser") -> tuple:
        """
        Spawn a new Chromium browser session.

        Returns
        -------
        (page, browser_id)  — browser_id is used for log context stamps.
        """
        browser_id = self._next_id()
        thread_label = f"{label}-{browser_id}"

        self._logger.set_context(browser_id=browser_id)
        self._logger.info(f"Creating driver [{thread_label}]")

        launch_args, context_opts = self._build_options()

        with self._spawn_lock:
            playwright, browser, page = self._spawn(launch_args, context_opts, thread_label)

        self._sessions[browser_id] = (playwright, browser)
        self._attach_console_buffer(page)

        session_id = uuid.uuid4().hex
        self._logger.info(f"Driver ready [{thread_label}]  session={session_id[:8]}")
        self._register_flight_recorder(page, browser_id)
        return page, browser_id

    def quit_driver(
        self,
        driver: Any,
        label: str = "Browser",
        browser_id: int = 0,
    ) -> None:
        tag = f"{label}-{browser_id}" if browser_id else label
        try:
            session = self._sessions.pop(browser_id, None)
            if session is not None:
                playwright, browser = session
                browser.close()
                playwright.stop()
            self._logger.info(f"Driver quit [{tag}]")
        except Exception as exc:
            self._logger.warning(f"Error quitting driver [{tag}]: {exc}")
        finally:
            self._unregister_flight_recorder(browser_id)
            # Free this session's shared console buffer (bounded anyway,
            # but a long GUI session can create many drivers).
            try:
                from diagnostics import console_harvester
                console_harvester.reset(driver)
            except Exception:
                pass

    # ── Flight Recorder registration (optional, off by default) ────────────
    # Additive only — no existing line above is changed. Lets the Flight
    # Recorder find which live driver a given browser_id refers to when a
    # diagnostic capture fires. Zero cost when flight_recorder.enabled is
    # false (the default): the config lookup short-circuits before any
    # import happens. See diagnostics/flight_recorder.py.
    def _register_flight_recorder(self, driver: Any, browser_id: int) -> None:
        try:
            if not bool(self._cfg.get("flight_recorder.enabled", False)):
                return
            from diagnostics.flight_recorder import get_recorder
            get_recorder().drivers.register(browser_id, driver)
        except Exception:
            pass

    def _unregister_flight_recorder(self, browser_id: int) -> None:
        try:
            if not bool(self._cfg.get("flight_recorder.enabled", False)):
                return
            from diagnostics.flight_recorder import get_recorder
            get_recorder().drivers.unregister(browser_id)
        except Exception:
            pass

    # ── Console buffer ──────────────────────────────────────────────────────
    # Selenium's driver.get_log("browser") was pull-based; Playwright has no
    # equivalent, only push-based "console"/"pageerror" events. This attaches
    # a buffer at page-creation time, in the same {"level", "message"} shape
    # BasePage.get_js_errors() already expects, so that method's signature
    # and behaviour don't change even though the collection mechanism is now
    # genuinely native to Playwright.
    @staticmethod
    def _attach_console_buffer(page: Any) -> None:
        buffer: List[dict] = []
        page._ucip_console_log = buffer

        def _on_console(msg: Any) -> None:
            level = {"error": "SEVERE", "warning": "WARNING"}.get(msg.type, "INFO")
            buffer.append({"level": level, "message": msg.text})

        def _on_pageerror(exc: Any) -> None:
            buffer.append({"level": "SEVERE", "message": str(exc)})

        page.on("console", _on_console)
        page.on("pageerror", _on_pageerror)

    # ── Browser spawn ───────────────────────────────────────────────────────
    def _spawn(self, launch_args: list, context_opts: dict, label: str):
        playwright = sync_playwright().start()
        try:
            browser = playwright.chromium.launch(headless=self._cfg.headless, args=launch_args)
            context = browser.new_context(**context_opts)
            page = context.new_page()
            return playwright, browser, page
        except Exception:
            playwright.stop()
            raise

    # ── Chromium launch args + context options builder ─────────────────────
    def _build_options(self):
        cfg  = self._cfg
        co   = cfg.chrome_options_dict
        args: List[str] = []

        # Headless — add software WebGL flags so 3D configurator renders correctly
        if cfg.headless:
            args += [
                "--use-gl=angle",
                "--use-angle=swiftshader",
                "--enable-webgl",
                "--ignore-gpu-blocklist",
                "--disable-software-rasterizer=false",
            ]

        # Stability flags — always on; prevent tab/GPU process crashes in automation
        args += [
            "--disable-dev-shm-usage",
            "--disable-gpu-sandbox",
            "--ignore-gpu-blocklist",
        ]

        # Window / GPU
        if co.get("disable_gpu", False):
            args.append("--disable-gpu")

        # Suppress noise
        log_level = co.get("log_level", 3)
        args.append(f"--log-level={log_level}")

        if co.get("disable_notifications", True):
            args.append("--disable-notifications")
            args.append("--disable-popup-blocking")

        if co.get("no_sandbox", False):
            args.append("--no-sandbox")

        if co.get("disable_dev_shm_usage", False):
            args.append("--disable-dev-shm-usage")

        # Disable extension loading unless explicitly enabled
        if not co.get("disable_extensions", False):
            args.append("--disable-extensions")

        # Verbose Chromium logging in debug mode
        if cfg.debug_mode and cfg.selenium_verbose:
            args.append("--enable-logging")
            args.append("--v=1")

        # Context options — permissions denied by default (geolocation,
        # notifications, camera, mic), matching the previous auto-deny
        # behaviour without needing per-permission capability flags.
        # accept_downloads mirrors the previous auto-allow-downloads intent.
        context_opts: Dict[str, Any] = {
            "permissions": [],
            "accept_downloads": True,
        }

        # Desktop viewport shape — headless runs get a fixed 1920x1080
        # window size so the 3D configurator renders at a consistent,
        # predictable resolution.
        if cfg.headless:
            context_opts["viewport"] = {"width": 1920, "height": 1080}
        elif cfg.window_size == "maximize":
            args.append("--start-maximized")
            context_opts["no_viewport"] = True
        else:
            try:
                w, h = str(cfg.window_size).split("x")
                context_opts["viewport"] = {"width": int(w), "height": int(h)}
            except (ValueError, AttributeError):
                args.append("--start-maximized")
                context_opts["no_viewport"] = True

        return args, context_opts

    # ── Browser-id counter ────────────────────────────────────────────────
    @classmethod
    def _next_id(cls) -> int:
        with cls._id_lock:
            cls._id_counter += 1
            return cls._id_counter

    @classmethod
    def reset_id_counter(cls) -> None:
        """Reset between test runs (called by TestRunner/ParallelRunner)."""
        with cls._id_lock:
            cls._id_counter = 0
