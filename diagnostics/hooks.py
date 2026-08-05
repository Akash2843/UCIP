"""
diagnostics/hooks.py — thin, self-protecting entry points into the Flight
Recorder for every trigger besides FAIL (which fires through
utils/logger.py's set_diagnostic_hook, unchanged).

Every function here is safe to call unconditionally from anywhere, with
no import guard or try/except needed at the call site:
  * it never raises, regardless of bad/missing arguments or a broken
    Flight Recorder internals;
  * it costs one dict lookup (flight_recorder.enabled) and returns
    instantly when the feature is off (the default) — the heavier
    diagnostics.flight_recorder / diagnostics.capture imports only happen
    lazily, inside here, the first time a hook actually needs to fire;
  * it never changes, delays, or re-derives the value the caller is about
    to return — call it for the side effect only, strictly after the
    real engine decision has already been made.

This module itself has zero non-stdlib imports, so adding
`from diagnostics.hooks import on_x` to an engine file costs nothing
beyond loading this one small file, whether or not the feature is on.

Maps directly to docs/FLIGHT_RECORDER_DESIGN.md's extended trigger list
(2026-07-11): each function name matches one of the 9 requested event
types (UNKNOWN_COMPONENT has a function too, for forward compatibility,
but nothing calls it yet — see the design doc for why: no existing branch
in the classifier represents "could not classify at all" today, and
inventing one would be new engine behavior, not an observability hook).
"""
from __future__ import annotations

from typing import Any, Dict, Optional


def _fire(status: str, check_name: str, *, reason: str = "", variant: str = "",
          module: str = "", browser_id: int = 0, confidence: Optional[float] = None,
          selector: Optional[str] = None, extra_context: Optional[Dict[str, Any]] = None,
          driver: Optional[Any] = None) -> None:
    try:
        from diagnostics.flight_recorder import get_recorder, TriggerEvent
        recorder = get_recorder()
        if not recorder.enabled:
            return
        recorder.maybe_capture(TriggerEvent(
            status=status, check_name=check_name, reason=reason,
            variant=variant, module=module, browser_id=browser_id,
            confidence=confidence, selector=selector,
            extra_context=extra_context or {}, driver=driver,
        ))
    except Exception:
        pass


def on_low_confidence(check_name: str, confidence: float, *, reason: str = "",
                       variant: str = "", module: str = "", browser_id: int = 0,
                       driver: Optional[Any] = None,
                       extra_context: Optional[Dict[str, Any]] = None) -> None:
    """Mirrors discovery/verification.py's VerificationResult.confidence —
    the recorder itself decides whether this confidence counts as "low"
    against the configured threshold; this call just reports the number."""
    _fire("LOW_CONFIDENCE", check_name, reason=reason, variant=variant,
          module=module, browser_id=browser_id, confidence=confidence,
          driver=driver, extra_context=extra_context)


def on_inconclusive(check_name: str, *, reason: str = "", variant: str = "",
                     module: str = "", browser_id: int = 0,
                     confidence: Optional[float] = None, driver: Optional[Any] = None,
                     extra_context: Optional[Dict[str, Any]] = None) -> None:
    """Mirrors discovery/verification.py's INCONCLUSIVE verdict."""
    _fire("INCONCLUSIVE", check_name, reason=reason, variant=variant,
          module=module, browser_id=browser_id, confidence=confidence,
          driver=driver, extra_context=extra_context)


def on_unknown_component(check_name: str, *, reason: str = "", driver: Optional[Any] = None,
                          extra_context: Optional[Dict[str, Any]] = None) -> None:
    """No existing call site fires this yet — see module docstring."""
    _fire("UNKNOWN_COMPONENT", check_name, reason=reason, driver=driver, extra_context=extra_context)


def on_unsupported_component(check_name: str, *, reason: str = "", variant: str = "",
                              module: str = "", browser_id: int = 0, driver: Optional[Any] = None,
                              extra_context: Optional[Dict[str, Any]] = None) -> None:
    """Mirrors runner/precondition_gate.py's capability-requirement gate:
    a required capability wasn't discovered, or was discovered below the
    plugin's declared minimum confidence."""
    _fire("UNSUPPORTED_COMPONENT", check_name, reason=reason, variant=variant,
          module=module, browser_id=browser_id, driver=driver, extra_context=extra_context)


def on_discovery_anomaly(check_name: str, *, reason: str = "", driver: Optional[Any] = None,
                          extra_context: Optional[Dict[str, Any]] = None) -> None:
    """Mirrors discovery/pipeline.py's per-phase exception handling — a
    named discovery phase raised and the pipeline continued in degraded
    mode rather than aborting."""
    _fire("DISCOVERY_ANOMALY", check_name, reason=reason, driver=driver, extra_context=extra_context)


def on_plugin_exception(check_name: str, *, reason: str = "", variant: str = "",
                         module: str = "", browser_id: int = 0, driver: Optional[Any] = None,
                         extra_context: Optional[Dict[str, Any]] = None) -> None:
    """Mirrors runner/execution_engine.py's _run_module() exception
    handling around plugin.run()."""
    _fire("PLUGIN_EXCEPTION", check_name, reason=reason, variant=variant,
          module=module, browser_id=browser_id, driver=driver, extra_context=extra_context)


def on_runtime_api_mismatch(check_name: str, *, reason: str = "", variant: str = "",
                             module: str = "", browser_id: int = 0, driver: Optional[Any] = None,
                             extra_context: Optional[Dict[str, Any]] = None) -> None:
    """Mirrors validators/one3d_api_validator.py's DOORS/LIGHTS/SUNROOF
    checks, where the runtime API's own getter disagrees with the state
    the engine just declared."""
    _fire("RUNTIME_API_MISMATCH", check_name, reason=reason, variant=variant,
          module=module, browser_id=browser_id, driver=driver, extra_context=extra_context)


def on_adapter_fallback(check_name: str, *, reason: str = "", driver: Optional[Any] = None,
                         extra_context: Optional[Dict[str, Any]] = None) -> None:
    """Mirrors discovery/variant_discovery.py's adapter-tier-exhausted ->
    generic-DOM-heuristic-tier transition."""
    _fire("ADAPTER_FALLBACK", check_name, reason=reason, driver=driver, extra_context=extra_context)


def on_blueprint_mismatch(check_name: str, *, reason: str = "", driver: Optional[Any] = None,
                           extra_context: Optional[Dict[str, Any]] = None) -> None:
    """Mirrors discovery/analyzer.py's _phase_persist() Learning Mode
    variant-drift detection (cached blueprint vs. live)."""
    _fire("BLUEPRINT_MISMATCH", check_name, reason=reason, driver=driver, extra_context=extra_context)
