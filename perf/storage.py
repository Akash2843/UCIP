"""
perf/storage.py — write-only historical storage for PerfSessionResult
(UCIP Performance Monitor V1 foundation).

Follows config.settings.Settings' existing directory-property convention
(reports_dir/logs_dir/cache_dir/baselines_dir: self.project_root / name,
mkdir(parents=True, exist_ok=True)). Deliberately write-only: no
comparison, no history UI, no read-back/analysis API — those are Version
2/3 concerns, out of scope here.
"""
from __future__ import annotations

import json
from pathlib import Path

from config.settings import Settings
from perf.schema import PerfSessionResult


def perf_sessions_dir() -> Path:
    cfg = Settings()
    p = cfg.project_root / "perf_sessions"
    p.mkdir(parents=True, exist_ok=True)
    return p


def write_session(result: PerfSessionResult) -> Path:
    """Write one PerfSessionResult to disk as JSON, named by its
    session_id. Returns the written path. Write-only — never reads an
    existing file back."""
    out_dir = perf_sessions_dir()
    path = out_dir / f"perf_{result.session_id}.json"
    path.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
    return path
