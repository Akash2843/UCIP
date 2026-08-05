"""
engines/baseline_comparison/storage.py -- JSON persistence for saved
baselines, one file per normalized configurator identity.

Reuses engines.historical_intelligence.loader.normalize_url() for
identity rather than inventing a second notion of "which site is this" --
the same scheme/host/path key that package already established for
grouping report_*.json files by configurator.

Never raises: a missing, unreadable, or malformed baseline file is
treated as "no baseline saved" (returns None), never a crash and never a
fabricated empty baseline -- this project's "prefer Unclassified/absent
over fabricated conclusions" discipline, applied to file I/O, the same
way engines/historical_intelligence/loader.py's load_reports() already
applies it to report files.

Snapshot history (archive_snapshot()/list_snapshots()/load_snapshot(),
under baselines_dir/history/<slug>/) is a separate, additive namespace
from the single canonical `<slug>.json` file baseline_path()/
load_baseline()/save_baseline() manage above -- those three functions and
their on-disk format are completely unchanged, so the existing
Full-Validation-integrated "create"/"compare" workflow (config.json's
baseline_comparison.mode) keeps working byte-for-byte. History exists so
Discovery Compare's "compare against any previous snapshot" has something
to select from, independent of whether/when a canonical baseline was ever
explicitly created.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from engines.historical_intelligence.loader import normalize_url

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def identity_slug(url: Any) -> str:
    """Filesystem-safe slug derived from the normalized identity URL --
    the on-disk filename for that identity's baseline. Returns "" for
    anything that doesn't normalize to a real identity, which never
    matches a real file, so it never fabricates a baseline location."""
    normalized = normalize_url(url)
    if not normalized:
        return ""
    slug = _SLUG_RE.sub("_", normalized.lower()).strip("_")
    return slug[:200] or ""


def baseline_path(baselines_dir: Path, url: Any) -> Optional[Path]:
    slug = identity_slug(url)
    if not slug:
        return None
    return baselines_dir / f"{slug}.json"


def load_baseline(baselines_dir: Path, url: Any) -> Optional[Dict[str, Any]]:
    """Returns the saved {"identity_url", "source_url", "saved_at",
    "blueprint"} record for this identity, or None when nothing usable
    is on disk yet."""
    path = baseline_path(baselines_dir, url)
    if path is None or not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("blueprint"), dict):
        return None
    return data


def save_baseline(baselines_dir: Path, url: Any, blueprint_dict: Dict[str, Any]) -> Optional[Path]:
    """Overwrites any prior saved baseline for this identity with
    `blueprint_dict` (a WebsiteBlueprint.to_dict()-shaped payload).
    Returns the written path, or None when `url` has no usable identity."""
    path = baseline_path(baselines_dir, url)
    if path is None:
        return None
    baselines_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "identity_url": normalize_url(url),
        "source_url": url,
        "saved_at": datetime.now().isoformat(),
        "blueprint": blueprint_dict,
    }
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return path


def history_dir(baselines_dir: Path, url: Any) -> Optional[Path]:
    """Per-identity snapshot archive directory -- a separate namespace
    from baseline_path()'s single canonical `<slug>.json` file at the
    root, so archiving a run never collides with or overwrites the
    canonical baseline create()/compare() already read and write."""
    slug = identity_slug(url)
    if not slug:
        return None
    return baselines_dir / "history" / slug


def archive_snapshot(baselines_dir: Path, url: Any, blueprint_dict: Dict[str, Any]) -> Optional[Path]:
    """Writes ONE new immutable, microsecond-timestamped snapshot file --
    never overwrites a prior one, unlike save_baseline(). Filenames sort
    lexicographically in chronological order (fixed-width zero-padded
    timestamp), which is what list_snapshots() relies on for ordering."""
    directory = history_dir(baselines_dir, url)
    if directory is None:
        return None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        path = directory / f"run_{stamp}.json"
        payload = {
            "identity_url": normalize_url(url),
            "source_url": url,
            "saved_at": datetime.now().isoformat(),
            "blueprint": blueprint_dict,
        }
        path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    except Exception:
        return None
    return path


def list_snapshots(baselines_dir: Path, url: Any) -> List[Dict[str, Any]]:
    """Every archived snapshot for this identity, oldest first, as
    [{"run_number", "saved_at", "path"}, ...]. `run_number` is derived
    purely from sorted position (1-indexed) at read time -- never stored
    -- so it can't drift, the same "computed on demand" discipline
    BaselineComparisonReport.summary() already applies to its own output.
    Never raises: a missing directory or an unreadable/malformed file is
    simply excluded, same "prefer absent over fabricated" discipline
    load_baseline() already applies to the canonical baseline file."""
    directory = history_dir(baselines_dir, url)
    if directory is None or not directory.exists():
        return []
    try:
        paths = sorted(directory.glob("run_*.json"), key=lambda p: p.name)
    except Exception:
        return []

    snapshots: List[Dict[str, Any]] = []
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict) or not isinstance(data.get("blueprint"), dict):
            continue
        snapshots.append({"saved_at": data.get("saved_at", ""), "path": path})

    for run_number, snapshot in enumerate(snapshots, start=1):
        snapshot["run_number"] = run_number
    return snapshots


def load_snapshot(baselines_dir: Path, url: Any, run_number: int) -> Optional[Dict[str, Any]]:
    """Resolves `run_number` (1-indexed, per list_snapshots()'s own
    ordering) back to its archived record. Never raises: an out-of-range
    run_number or an unreadable file is treated as "no such snapshot"
    (returns None), never a crash or a fabricated result."""
    snapshots = list_snapshots(baselines_dir, url)
    if run_number < 1 or run_number > len(snapshots):
        return None
    try:
        data = json.loads(snapshots[run_number - 1]["path"].read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("blueprint"), dict):
        return None
    return data
