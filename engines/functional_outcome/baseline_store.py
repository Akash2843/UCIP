"""
engines/functional_outcome/baseline_store.py — the Learning Substrate:
an append-only, per-site outcome ledger the Regression Intelligence
Engine reads/writes today, and later steps' relationship-learning
(Business Behaviour Learning) and outcome-trust-learning (Self Learning
Engine — e.g. runtime-API getter reliability) will share as the same
storage mechanism under a different record schema.

Deliberately NOT discovery/blueprint_cache.py: that cache stores
discovered SELECTORS, keyed by DOM/framework signature, overwritten on
every HIT/re-discovery — a structure-shaped cache with a "does the page
still look the same" invalidation contract. This store records observed
OUTCOMES (what value/status a capability actually produced), keyed by
(site, capability, value), and is append-only — "never overwrite
previous evidence" per the design brief. Different data, different
shape, different directory; never reused or repurposed from that cache.

Never raises: every public function is safe to call unconditionally. A
storage failure degrades to "no history available", never an exception
into a caller that's mid-run.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse


@dataclass
class OutcomeRecord:
    """One observed outcome for one capability, from one run.

    `selected_value` is optional — today's detectors (Regression
    Intelligence, step 1) record at module/capability granularity
    (e.g. "colors" ran and PASSed/FAILed overall); per-value granularity
    (e.g. "colors:Red") becomes possible once a plugin opts into Layer B
    active capture (a later step) and can populate it.
    """

    site_url: str
    capability_kind: str
    status: str
    confidence: float = 0.0
    reason: str = ""
    selected_value: str = ""
    variant: str = ""
    run_id: str = ""
    timestamp: float = field(default_factory=time.time)
    # Console Evidence (diagnostics/console_harvester.py): severe browser-
    # console lines harvested at the moment a defect was confirmed —
    # "kind: message" strings. Optional and additive: records written
    # before this field existed read back as an empty list.
    console_evidence: List[str] = field(default_factory=list)
    # Engine calls (diagnostics/function_tracer.py): the runtime-API
    # methods the traced UI interaction actually invoked, as compact
    # "name(args)" strings — the TRANSITION evidence that distinguishes
    # "the click never called the engine" (UI transition bug) from "the
    # engine was called but the scene ignored it" (3D state bug). Same
    # optional/additive contract as console_evidence.
    engine_calls: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "site_url": self.site_url,
            "capability_kind": self.capability_kind,
            "status": self.status,
            "confidence": round(self.confidence, 3),
            "reason": self.reason,
            "selected_value": self.selected_value,
            "variant": self.variant,
            "run_id": self.run_id,
            "timestamp": self.timestamp,
            "console_evidence": list(self.console_evidence),
            "engine_calls": list(self.engine_calls),
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> Optional["OutcomeRecord"]:
        try:
            return cls(
                site_url=str(raw.get("site_url", "")),
                capability_kind=str(raw.get("capability_kind", "")),
                status=str(raw.get("status", "")),
                confidence=float(raw.get("confidence", 0.0) or 0.0),
                reason=str(raw.get("reason", "")),
                selected_value=str(raw.get("selected_value", "")),
                variant=str(raw.get("variant", "")),
                run_id=str(raw.get("run_id", "")),
                timestamp=float(raw.get("timestamp", 0.0) or 0.0),
                console_evidence=[str(x) for x in raw.get("console_evidence", [])
                                  if x is not None]
                if isinstance(raw.get("console_evidence"), (list, tuple)) else [],
                engine_calls=[str(x) for x in raw.get("engine_calls", [])
                              if x is not None]
                if isinstance(raw.get("engine_calls"), (list, tuple)) else [],
            )
        except (TypeError, ValueError):
            return None  # a corrupt/foreign line — skip it, never fail the whole read


def _default_store_dir() -> Path:
    p = Path(__file__).resolve().parent / "baseline"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _site_path(site_url: str, store_dir: Optional[Path] = None) -> Path:
    directory = store_dir if store_dir is not None else _default_store_dir()
    domain = urlparse(site_url).netloc or "unknown"
    url_hash = hashlib.sha256((site_url or "").encode("utf-8")).hexdigest()[:12]
    safe_domain = "".join(c if c.isalnum() or c in "-." else "_" for c in domain)
    return directory / f"{safe_domain}__{url_hash}.jsonl"


def record_outcome(record: OutcomeRecord, store_dir: Optional[Path] = None) -> bool:
    """Append one outcome to this site's ledger. Never raises — returns
    False (silently) on any I/O failure; the run this outcome came from
    is never blocked or altered by a storage problem."""
    try:
        path = _site_path(record.site_url, store_dir)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record.to_dict(), default=str) + "\n")
        return True
    except Exception:
        return False


def record_outcomes(records: List[OutcomeRecord], store_dir: Optional[Path] = None) -> int:
    """Best-effort batch append. Returns the count actually written —
    one bad record never stops the rest from being recorded."""
    written = 0
    for r in records or []:
        if record_outcome(r, store_dir):
            written += 1
    return written


def load_all_records(site_url: str, store_dir: Optional[Path] = None) -> List[OutcomeRecord]:
    """Every valid record in this site's ledger, unfiltered and unsorted
    — the same read+parse logic load_history() has always used on its
    own, extracted so a caller that needs to query the SAME site's
    ledger multiple times within one logical operation (e.g.
    regression.py's find_regressions(), once per outcome in a run) can
    read the file once and pass the result to load_history() via its
    `records` parameter, instead of re-reading and re-parsing the file
    on every call. Never raises — a missing or corrupt ledger file just
    means no records (empty list); one corrupt line never invalidates
    the rest of the ledger."""
    try:
        path = _site_path(site_url, store_dir)
        if not path.exists():
            return []
        records: List[OutcomeRecord] = []
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    raw = json.loads(line)
                except json.JSONDecodeError:
                    continue  # one corrupt line never invalidates the rest of the ledger
                rec = OutcomeRecord.from_dict(raw)
                if rec is None:
                    continue
                records.append(rec)
        return records
    except Exception:
        return []


def load_history(
    site_url: str,
    capability_kind: str,
    selected_value: str = "",
    limit: int = 5,
    exclude_run_id: str = "",
    store_dir: Optional[Path] = None,
    records: Optional[List[OutcomeRecord]] = None,
) -> List[OutcomeRecord]:
    """Most recent `limit` prior outcomes for this exact (site,
    capability, value) tuple, newest first. Never raises — a missing or
    corrupt ledger file just means "no history available" (empty list),
    which callers must treat as NOT_EVALUABLE, never a fabricated
    regression.

    `records`, when given, is used directly instead of reading the
    ledger from disk — lets a caller that already fetched this site's
    full record list via load_all_records() reuse it across multiple
    load_history() calls within one logical operation, without re-reading
    the file each time. Omitting it (every call site before this
    parameter existed) preserves today's exact behavior: reads the
    ledger fresh from disk on every call, byte-for-byte the same result
    either way — this parameter changes nothing about WHAT is returned,
    only how many times the file is read to compute it."""
    try:
        if records is None:
            records = load_all_records(site_url, store_dir)
        matches: List[OutcomeRecord] = []
        for rec in records:
            if rec.capability_kind != capability_kind:
                continue
            if selected_value and rec.selected_value != selected_value:
                continue
            if exclude_run_id and rec.run_id == exclude_run_id:
                continue
            matches.append(rec)
        matches.sort(key=lambda r: r.timestamp, reverse=True)
        return matches[:limit]
    except Exception:
        return []
