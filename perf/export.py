"""
perf/export.py — JSON export for PerfSessionResult (UCIP Performance
Monitor V1 foundation). Export only: no import, no diffing, no comparison.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Union

from perf.schema import PerfSessionResult


def to_json_string(result: PerfSessionResult) -> str:
    return json.dumps(result.to_dict(), indent=2)


def export_json(result: PerfSessionResult, path: Union[str, Path]) -> Path:
    """Write result as JSON to an arbitrary caller-chosen path (distinct
    from perf.storage.write_session's fixed perf_sessions_dir location)."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(to_json_string(result), encoding="utf-8")
    return out_path
