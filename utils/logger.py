"""
MCAP v2
utils/logger.py — Centralised, thread-safe, rotating logger.

Log format (v2.0 spec):
  [Timestamp] | [Thread/Browser] | [Variant] | [Module] | [Status] | [Message]

Example:
  [2026-06-29 22:47:42] | [Browser-2] | [Zeta MT] | [colors] | [INFO    ] | Color → Grandeur Grey

Usage:
    from utils.logger import AutoLogger

    log = AutoLogger()

    # Set per-thread context once at the start of a variant run:
    log.set_context(variant="Zeta MT", module="colors", browser_id=1)

    log.info("Clicking color swatch")
    log.pass_("Color text updated in DOM")
    log.fail("Color panel did not open", reason="TimeoutException")
    log.timing("colors", elapsed=1.23)

    log.clear_context()

GUI bridge (called from ExecutionEngine):
    log.set_gui_callback(lambda level, msg: console_panel.append(msg, level))

Diagnostic bridge (optional, off by default — see diagnostics/flight_recorder.py):
    Self-wires automatically when config.json's "flight_recorder.enabled" is
    true. No caller needs to do anything; fail() fires it, everything else
    is a no-op when disabled.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable, Optional


# ── Custom log level: PASS ────────────────────────────────────────────────────
_PASS_LEVEL = 25                              # between INFO(20) and WARNING(30)
logging.addLevelName(_PASS_LEVEL, "PASS")

# ── Custom log level: check-result WARNING ─────────────────────────────────────
# Distinct from the standard WARNING(30) plain .warning()/skip() already use —
# positioned between WARNING(30) and ERROR(40), mirroring _PASS_LEVEL's exact
# precedent above, so a WARNING-severity check result (Finding 5/6, Functional
# Outcome real-world validation campaign) is numerically distinguishable from
# an ordinary SKIP rather than silently sharing its threshold.
_WARN_RESULT_LEVEL = 35                       # between WARNING(30) and ERROR(40)
logging.addLevelName(_WARN_RESULT_LEVEL, "CHECK_WARNING")


# ── V2.0 log formatter ────────────────────────────────────────────────────────
class _V2Formatter(logging.Formatter):
    """
    Produces the v2.0 pipe-delimited format:
      [Timestamp] | [Thread/Browser] | [Variant] | [Module] | [Status] | [Message]
    """

    _DATEFMT = "%Y-%m-%d %H:%M:%S"

    def format(self, record: logging.LogRecord) -> str:
        ts       = self.formatTime(record, self._DATEFMT)
        browser  = getattr(record, "browser_id", 0)
        thread   = record.threadName
        variant  = getattr(record, "variant", "")
        module   = getattr(record, "module_name", "")

        browser_str  = f"Browser-{browser}" if browser else thread
        variant_str  = f"[{variant}]"   if variant else "[-]"
        module_str   = f"[{module}]"    if module  else "[-]"
        level_str    = f"[{record.levelname:<8}]"

        msg = record.getMessage()
        if record.exc_info:
            msg += "\n" + self.formatException(record.exc_info)

        return (
            f"[{ts}] | [{browser_str}] | "
            f"{variant_str} | {module_str} | "
            f"{level_str} | {msg}"
        )


# ── Internal filter that injects thread-local context fields ──────────────────
class _ContextFilter(logging.Filter):
    """Reads from thread-local storage and stamps each LogRecord before emit."""

    _local = threading.local()

    @classmethod
    def set(cls, variant: str, module: str, browser_id: int) -> None:
        cls._local.variant    = variant
        cls._local.module     = module
        cls._local.browser_id = browser_id

    @classmethod
    def clear(cls) -> None:
        cls._local.variant    = ""
        cls._local.module     = ""
        cls._local.browser_id = 0

    def filter(self, record: logging.LogRecord) -> bool:
        record.variant    = getattr(self._local, "variant",    "")
        record.module_name = getattr(self._local, "module",     "")
        record.browser_id = getattr(self._local, "browser_id", 0)
        return True


# ── AutoLogger ────────────────────────────────────────────────────────────────
class AutoLogger:
    """
    Singleton-per-name, thread-safe logger.

    All threads that share the same logger name share the same file and
    GUI callback.  Thread identity is injected automatically via
    _ContextFilter — no need to pass variant/module on every call.
    """

    _instances: dict          = {}
    _class_lock               = threading.Lock()

    def __new__(cls, name: str = "UCIP") -> "AutoLogger":
        with cls._class_lock:
            if name not in cls._instances:
                inst = super().__new__(cls)
                inst._initialized = False
                cls._instances[name] = inst
        return cls._instances[name]

    def __init__(self, name: str = "UCIP") -> None:
        if self._initialized:
            return
        self._initialized     = True
        self._name            = name
        self._gui_callback: Optional[Callable[[str, str], None]] = None
        self._diagnostic_hook: Optional[Callable[..., None]] = None
        self._context_filter  = _ContextFilter()
        self._setup_logger()
        self._wire_flight_recorder()

    # ── Setup ─────────────────────────────────────────────────────────────
    def _setup_logger(self) -> None:
        from config.settings import Settings
        cfg = Settings()

        logs_dir = cfg.logs_dir
        logs_dir.mkdir(parents=True, exist_ok=True)

        stamp    = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_file = logs_dir / f"run_{stamp}.log"

        self._log_file  = log_file
        self._logger    = logging.getLogger(self._name)
        self._logger.setLevel(getattr(logging, cfg.log_level, logging.INFO))
        self._logger.handlers.clear()
        self._logger.propagate = False

        fmt = _V2Formatter()

        # ── Rotating file handler
        if cfg.log_to_file:
            fh = RotatingFileHandler(
                log_file,
                maxBytes=cfg.log_max_bytes,
                backupCount=cfg.log_backup_count,
                encoding="utf-8",
            )
            fh.setFormatter(fmt)
            fh.addFilter(self._context_filter)
            self._logger.addHandler(fh)

        # ── Console handler
        if cfg.log_to_console:
            ch = logging.StreamHandler()
            ch.setFormatter(fmt)
            ch.addFilter(self._context_filter)
            self._logger.addHandler(ch)

        # ── Performance / verbose handler (debug mode only)
        if cfg.debug_mode and cfg.performance_logging_enabled:
            perf_file = logs_dir / f"perf_{stamp}.log"
            ph = RotatingFileHandler(
                perf_file,
                maxBytes=cfg.log_max_bytes,
                backupCount=2,
                encoding="utf-8",
            )
            ph.setLevel(logging.DEBUG)
            ph.setFormatter(fmt)
            ph.addFilter(self._context_filter)
            self._logger.addHandler(ph)

    # ── Thread-local context ──────────────────────────────────────────────
    def set_context(
        self,
        variant: str = "",
        module: str = "",
        browser_id: int = 0,
    ) -> None:
        """Call once per thread at the start of a variant/module run."""
        _ContextFilter.set(variant, module, browser_id)

    def clear_context(self) -> None:
        _ContextFilter.clear()

    # ── GUI bridge ────────────────────────────────────────────────────────
    def set_gui_callback(self, callback: Callable[[str, str], None]) -> None:
        """callback(level: str, message: str) — fired on every log record."""
        self._gui_callback = callback

    def _emit_gui(
        self, level: str, message: str,
        variant: Optional[str] = None,
        module: Optional[str] = None,
        browser_id: Optional[int] = None,
    ) -> None:
        if not self._gui_callback:
            return
        try:
            self._gui_callback(level, self._gui_tag(variant, browser_id) + message)
        except Exception:
            pass

    @staticmethod
    def _gui_tag(variant: Optional[str], browser_id: Optional[int]) -> str:
        """Resolve the effective browser/variant (falling back to this
        thread's persistent context when a call site didn't pass one
        explicitly) and format it as a GUI line prefix.

        The GUI callback only ever receives the bare message otherwise —
        unlike the file/console handlers, which stamp every line via
        _V2Formatter — so two variants running in parallel browsers are
        indistinguishable in the live console (they only differ once
        written to the timestamped log file).
        """
        b = browser_id if browser_id is not None else getattr(_ContextFilter._local, "browser_id", 0)
        v = variant if variant is not None else getattr(_ContextFilter._local, "variant", "")
        parts = []
        if b:
            parts.append(f"Browser-{b}")
        if v:
            parts.append(v)
        return f"[{']['.join(parts)}] " if parts else ""

    # ── Diagnostic bridge (Flight Recorder — optional, off by default) ────
    # Same shape as the GUI bridge above: a single optional callback, fired
    # from fail() only, no-op when nothing is registered. See
    # diagnostics/flight_recorder.py and docs/FLIGHT_RECORDER_DESIGN.md.
    def set_diagnostic_hook(
        self,
        callback: Callable[[str, str, str, str, str, int], None],
    ) -> None:
        """callback(status, check, reason, variant, module, browser_id)."""
        self._diagnostic_hook = callback

    def _emit_diagnostic(
        self, status: str, check: str, reason: str,
        variant: Optional[str], module: Optional[str], browser_id: Optional[int],
    ) -> None:
        if self._diagnostic_hook:
            try:
                self._diagnostic_hook(status, check, reason, variant or "", module or "", browser_id or 0)
            except Exception:
                pass

    def _wire_flight_recorder(self) -> None:
        """Self-wires the optional Flight Recorder hook when enabled in
        config.json's "flight_recorder.enabled". No import, and no cost
        beyond one dict lookup, when it's disabled (the default)."""
        try:
            from config.settings import Settings
            if not bool(Settings().get("flight_recorder.enabled", False)):
                return
            from diagnostics.flight_recorder import get_recorder
            self.set_diagnostic_hook(get_recorder().on_log_event)
        except Exception:
            pass

    # ── Core log methods ──────────────────────────────────────────────────
    def _log(
        self,
        level: int,
        msg: str,
        variant: Optional[str] = None,
        module: Optional[str] = None,
        browser_id: Optional[int] = None,
    ) -> None:
        """Emit a log record, temporarily overriding thread-local context if kwargs given."""
        if variant is not None or module is not None or browser_id is not None:
            old_v = getattr(_ContextFilter._local, "variant",    "")
            old_m = getattr(_ContextFilter._local, "module",     "")
            old_b = getattr(_ContextFilter._local, "browser_id", 0)
            _ContextFilter.set(
                variant    if variant    is not None else old_v,
                module     if module     is not None else old_m,
                browser_id if browser_id is not None else old_b,
            )
            self._logger.log(level, msg)
            _ContextFilter.set(old_v, old_m, old_b)
        else:
            self._logger.log(level, msg)

    def debug(self, msg: str, *, variant: Optional[str] = None, module: Optional[str] = None, browser_id: Optional[int] = None) -> None:
        self._log(logging.DEBUG, msg, variant, module, browser_id)
        self._emit_gui("DEBUG", msg, variant, module, browser_id)

    def info(self, msg: str, *, variant: Optional[str] = None, module: Optional[str] = None, browser_id: Optional[int] = None) -> None:
        self._log(logging.INFO, msg, variant, module, browser_id)
        self._emit_gui("INFO", msg, variant, module, browser_id)

    def warning(self, msg: str, *, variant: Optional[str] = None, module: Optional[str] = None, browser_id: Optional[int] = None) -> None:
        self._log(logging.WARNING, msg, variant, module, browser_id)
        self._emit_gui("WARNING", msg, variant, module, browser_id)

    def error(self, msg: str, *, variant: Optional[str] = None, module: Optional[str] = None, browser_id: Optional[int] = None) -> None:
        self._log(logging.ERROR, msg, variant, module, browser_id)
        self._emit_gui("ERROR", msg, variant, module, browser_id)

    def critical(self, msg: str, *, variant: Optional[str] = None, module: Optional[str] = None, browser_id: Optional[int] = None) -> None:
        self._log(logging.CRITICAL, msg, variant, module, browser_id)
        self._emit_gui("CRITICAL", msg, variant, module, browser_id)

    def exception(self, msg: str) -> None:
        """Log an ERROR with the current exception traceback attached."""
        self._logger.exception(msg)
        self._emit_gui("ERROR", msg)

    # ── Semantic helpers ──────────────────────────────────────────────────
    def pass_(self, check: str, *, variant: Optional[str] = None, module: Optional[str] = None, browser_id: Optional[int] = None) -> None:
        """Log a successful assertion at PASS level."""
        msg = f"PASS  ✔  {check}"
        self._log(_PASS_LEVEL, msg, variant, module, browser_id)
        self._emit_gui("PASS", msg, variant, module, browser_id)

    def fail(self, check: str, reason: str = "", *, variant: Optional[str] = None, module: Optional[str] = None, browser_id: Optional[int] = None) -> None:
        """Log a failed assertion as ERROR."""
        msg = f"FAIL  ✘  {check}" + (f" — {reason}" if reason else "")
        self._log(logging.ERROR, msg, variant, module, browser_id)
        self._emit_gui("FAIL", msg, variant, module, browser_id)
        self._emit_diagnostic("FAIL", check, reason, variant, module, browser_id)

    def warn_(self, check: str, reason: str = "", *, variant: Optional[str] = None, module: Optional[str] = None, browser_id: Optional[int] = None) -> None:
        """Log a check that resolved to WARNING severity — distinct from
        both a hard FAIL and an ordinary SKIP (Finding 5/6, Functional
        Outcome real-world validation campaign). Does not call
        _emit_diagnostic — a WARNING is not a FAIL and must not trigger
        Flight Recorder's on_fail capture the way routing it through
        fail() would."""
        msg = f"WARNING  ⚠  {check}" + (f" — {reason}" if reason else "")
        self._log(_WARN_RESULT_LEVEL, msg, variant, module, browser_id)
        self._emit_gui("WARNING", msg, variant, module, browser_id)

    def skip(self, check: str, reason: str = "", *, variant: Optional[str] = None, module: Optional[str] = None, browser_id: Optional[int] = None) -> None:
        """Log a skipped check as WARNING."""
        msg = f"SKIP  ⊘  {check}" + (f" — {reason}" if reason else "")
        self._log(logging.WARNING, msg, variant, module, browser_id)
        self._emit_gui("SKIP", msg, variant, module, browser_id)

    def timing(self, label: str, elapsed: float, *, variant: Optional[str] = None, module: Optional[str] = None, browser_id: Optional[int] = None) -> None:
        """Log execution time for a named action."""
        msg = f"TIMING   {label} → {elapsed:.3f}s"
        self._log(logging.INFO, msg, variant, module, browser_id)
        self._emit_gui("INFO", msg, variant, module, browser_id)

    def section(self, title: str) -> None:
        """Emit a visual separator for improved log readability."""
        bar = "─" * 60
        msg = f"\n{bar}\n  {title}\n{bar}"
        self._logger.info(msg)
        self._emit_gui("INFO", msg)

    # ── Compatibility shims (v1.0 callers used keyword args) ──────────────
    def log_pass(self, check: str, **_: object) -> None:
        self.pass_(check)

    def log_fail(self, check: str, reason: str = "", **_: object) -> None:
        self.fail(check, reason)

    # ── Introspection ─────────────────────────────────────────────────────
    @property
    def log_file(self) -> Path:
        return self._log_file
