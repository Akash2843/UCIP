"""
discovery/pipeline.py — the explicit discovery lifecycle (Phase 4).

The "Understand First" flow used to be one linear function; now it is a
declared sequence of named phases, each producing a timed PhaseRecord that
rides on the blueprint (and therefore into reports and the Self-Evaluation
artifact). This makes the lifecycle:

  * observable — every run shows exactly which phase ran, how long it
    took, and what it concluded;
  * resilient — a failing phase is recorded and logged, and the pipeline
    continues with degraded artifacts (the platform's never-abort policy),
    instead of one probe error killing the whole understanding step;
  * testable — phases are plain callables over a shared context.

The pipeline is deliberately generic: it knows nothing about what the
phases do. Phase functions live with their domain code (analyzer for
discovery; the execution engine appends its own planning record).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

_STOP_SUMMARY = "stop requested by user — remaining discovery phases skipped"

# Optional, off-by-default observability (docs/FLIGHT_RECORDER_DESIGN.md).
# No-op that costs one dict lookup when disabled.
from diagnostics.hooks import on_discovery_anomaly


@dataclass
class PhaseRecord:
    name: str
    status: str = "ok"          # "ok" | "failed"
    duration_s: float = 0.0
    summary: str = ""
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "duration_s": round(self.duration_s, 3),
            "summary": self.summary,
            "error": self.error,
        }


@dataclass
class PipelineContext:
    """Shared state the phase functions read and write. `data` holds the
    accumulating artifacts (framework info, components, variants, …).

    `discovery_only` (Universal Discovery Increment 2b): True (the
    default) means this pass must never interact with the page beyond
    what discovery already did before this flag existed — semantic
    discovery's optional generic-capability confirmation click
    (discovery.generic_capability_confirmation) is gated on this being
    False, structurally, not just on its own config flag. Set False only
    by runner.execution_engine.ExecutionEngine.run()'s own discovery
    pass, never by a caller wanting discovery-only behavior."""
    driver: Any
    logger: Any
    timeout: int = 30
    discover_variants: Optional[Callable[[], List[str]]] = None
    use_cache: Optional[bool] = None
    discovery_only: bool = True
    data: Dict[str, Any] = field(default_factory=dict)
    # Stop-button fix (2026-08): optional, caller-supplied — the engine's
    # own stop_event check (runner.execution_engine.ExecutionEngine.
    # _should_stop). Discovery ("Understand First") used to be one opaque
    # black box from the engine's point of view: _should_stop() is only
    # re-polled at the NEXT module boundary, which for the very first
    # module of a run is only reached AFTER the entire discovery pipeline
    # (fingerprint, segment, runtime-API probe, semantic discovery, variant
    # discovery, enrichment, persistence) finishes — so a Stop click while
    # discovery is still running (a plausible, even likely, time to want
    # to cancel, e.g. a slow-loading site) had no effect until discovery
    # completed on its own. None (the default) preserves every existing
    # caller's exact behavior — this is purely opt-in.
    should_stop: Optional[Callable[[], bool]] = None


class DiscoveryPipeline:
    """Runs named phases in declared order, timing each and never letting
    one phase's exception abort the rest."""

    def __init__(self, phases: Sequence[Tuple[str, Callable[[PipelineContext], Optional[str]]]]) -> None:
        self._phases = list(phases)

    def run(self, ctx: PipelineContext) -> List[PhaseRecord]:
        records: List[PhaseRecord] = []
        for name, fn in self._phases:
            # Stop-button fix (2026-08): checked BETWEEN phases, never
            # inside one — same coarse-but-real granularity every other
            # stop check-site in this codebase already uses (module/
            # variant boundaries). A skipped phase is recorded explicitly,
            # never silently dropped, matching this pipeline's own
            # never-abort-silently discipline for a failed phase above.
            if ctx.should_stop and ctx.should_stop():
                records.append(PhaseRecord(name=name, status="skipped", summary=_STOP_SUMMARY))
                continue
            t0 = time.perf_counter()
            record = PhaseRecord(name=name)
            try:
                record.summary = fn(ctx) or ""
            except Exception as exc:
                record.status = "failed"
                record.error = str(exc)[:300]
                ctx.logger.warning(
                    f"Discovery phase '{name}' failed: {exc} — continuing "
                    "with degraded artifacts",
                    module="DISCOVERY",
                )
                on_discovery_anomaly(name, reason=f"phase raised: {exc}",
                                      driver=getattr(ctx, "driver", None))
            record.duration_s = time.perf_counter() - t0
            records.append(record)
        return records
