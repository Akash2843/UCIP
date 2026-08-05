"""
diagnostics/storage.py — snapshot directory layout, manifest writer, and
retention sweep for the Flight Recorder. Pure filesystem/JSON I/O; no
WebDriver access lives here (see diagnostics/capture/ for that).

Design: docs/FLIGHT_RECORDER_DESIGN.md section 8.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List


def _slug(text: str) -> str:
    text = (text or "unknown").strip()
    text = re.sub(r"[^A-Za-z0-9_-]+", "_", text)
    return text[:60] or "unknown"


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def snapshots_root() -> Path:
    p = _project_root() / "diagnostics" / "snapshots"
    p.mkdir(parents=True, exist_ok=True)
    return p


def run_dir(run_id: str) -> Path:
    p = snapshots_root() / _slug(run_id)
    p.mkdir(parents=True, exist_ok=True)
    return p


def new_snapshot_dir(run_id: str, variant: str, module: str, check_name: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S_%f")
    name = f"{stamp}__{_slug(variant)}__{_slug(module)}__{_slug(check_name)}"
    p = run_dir(run_id) / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def write_json(path: Path, data: Any) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, default=str)


def append_index(run_id: str, entry: Dict[str, Any]) -> None:
    idx_path = run_dir(run_id) / "snapshots_index.json"
    rows: List[Dict[str, Any]] = []
    if idx_path.exists():
        try:
            rows = json.loads(idx_path.read_text(encoding="utf-8"))
        except Exception:
            rows = []
    rows.append(entry)
    write_json(idx_path, rows)


def sweep_old_snapshots(max_age_hours: float) -> int:
    """Delete snapshot run directories older than max_age_hours.
    Best-effort — a failure to remove one directory never stops the sweep
    or raises to the caller. Returns the count of run directories removed."""
    removed = 0
    cutoff = time.time() - max_age_hours * 3600
    root = snapshots_root()
    try:
        for child in root.iterdir():
            try:
                if child.is_dir() and child.stat().st_mtime < cutoff:
                    shutil.rmtree(child, ignore_errors=True)
                    removed += 1
            except Exception:
                continue
    except Exception:
        pass
    return removed
