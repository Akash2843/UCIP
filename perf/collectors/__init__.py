"""
perf/collectors — Collector Framework interfaces (UCIP Performance Monitor
V1).

Every Collector.collect() receives an already-populated SnapshotContext; a
Collector never touches driver.evaluate() itself. This structurally
enforces the platform rule: exactly ONE batched page.evaluate() call per
snapshot (perf.snapshot.read_browser_snapshot), no matter how many
Collectors are registered. Collectors are read-only — they extract and
normalize data already captured, never issue new DOM reads or side
effects.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class SnapshotContext:
    """Pre-fetched inputs handed to every Collector.collect() call for one
    function-execution measurement point. Nothing here triggers additional
    browser work — it is assembled once per snapshot by
    perf.engine.PerformanceEngine from data already read."""

    elapsed_ms: float
    browser_snapshot: Optional[Dict[str, Any]] = None
    network_events: List[Dict[str, Any]] = field(default_factory=list)


class Collector(ABC):
    """Base interface every concrete collector implements."""

    name: str = "collector"

    @abstractmethod
    def collect(self, context: SnapshotContext) -> Optional[Dict[str, Any]]:
        """Return this collector's slice of the snapshot, or None when the
        underlying signal was unavailable. Never raises — an unreadable
        signal is reported as None, never guessed (False Pass Prevention)."""
        raise NotImplementedError
