"""
perf/schema.py — versioned data contract for UCIP Performance Monitor V1.

PerfFunctionRecord and PerfSessionResult are the permanent schema for this
subsystem. schema_version is explicit on both so a future V2/V3 reader can
tell which shape it is looking at; new fields must be added with defaults
(additive-only) rather than breaking an existing schema_version=1 payload.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = 1


@dataclass(frozen=True)
class PerfFunctionRecord:
    """One measured function/module execution inside a Performance session."""

    schema_version: int
    variant: str
    module: str
    function: str
    started_at: float          # time.time() epoch seconds
    duration_ms: float
    runtime_state: Dict[str, Any] = field(default_factory=dict)
    fps: Optional[Dict[str, Any]] = None
    memory: Optional[Dict[str, Any]] = None
    dom: Optional[Dict[str, Any]] = None
    runtime: Optional[Dict[str, Any]] = None
    renderer: Optional[Dict[str, Any]] = None
    network: Optional[Dict[str, Any]] = None
    device: Optional[Dict[str, Any]] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(data: Dict[str, Any]) -> "PerfFunctionRecord":
        return PerfFunctionRecord(**data)


@dataclass(frozen=True)
class PerfSessionResult:
    """The full outcome of one sequential Performance Monitor run."""

    schema_version: int
    session_id: str
    url: str
    started_at: float
    ended_at: float
    records: List[PerfFunctionRecord] = field(default_factory=list)
    device: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(data: Dict[str, Any]) -> "PerfSessionResult":
        records = [PerfFunctionRecord.from_dict(r) for r in data.get("records", [])]
        rest = {k: v for k, v in data.items() if k != "records"}
        return PerfSessionResult(records=records, **rest)
