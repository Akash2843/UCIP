"""
engines/historical_intelligence/loader.py -- tolerant report-file scanning
(Stage 0) and URL-based identity grouping (Stage 1).

Reuses engines.ai_assisted.evidence.extract_run_evidence() for per-check
status rather than re-parsing the report dict a second time -- the same
report shape, the same coercion rules RCA itself already relies on.

Never raises: a malformed or unreadable report_*.json file is excluded and
recorded with a reason in the returned skip list, never silently dropped
and never guessed into a shape that would fabricate history that isn't
there (this project's "prefer Unclassified over fabricated conclusions"
discipline, applied to file parsing).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Tuple
from urllib.parse import urlparse

from engines.ai_assisted.evidence import RunEvidence, extract_run_evidence


@dataclass(frozen=True)
class RunRecord:
    """One report_*.json file's contribution to history."""

    path: Path
    url: str
    normalized_url: str
    timestamp: datetime
    total_variants: int = 0
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    warned: int = 0
    issues: FrozenSet[str] = field(default_factory=frozenset)
    issue_categories: Dict[str, str] = field(default_factory=dict)


def normalize_url(url: Any) -> str:
    """scheme+host+path, lowercased, query/fragment/trailing-slash
    stripped -- the only identity key available today (see this package's
    __init__.py for why). Returns "" for anything unparseable, which never
    matches a real identity, so it never fabricates a grouping."""
    if not isinstance(url, str) or not url.strip():
        return ""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return ""
    if not parsed.scheme or not parsed.netloc:
        return ""
    path = parsed.path.rstrip("/")
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{path}"


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _extract_timestamp(path: Path, data: Dict[str, Any]) -> datetime:
    meta = data.get("meta")
    meta = meta if isinstance(meta, dict) else {}
    for key in ("run_start", "generated_at"):
        raw = meta.get(key)
        if isinstance(raw, str):
            try:
                return datetime.fromisoformat(raw)
            except ValueError:
                continue
    try:
        return datetime.fromtimestamp(path.stat().st_mtime)
    except OSError:
        return datetime.min


def _extract_issues(evidence: RunEvidence, data: Dict[str, Any]) -> Tuple[FrozenSet[str], Dict[str, str]]:
    """Signature = the same "variant=V module=M check=C" convention
    engines.rca.evidence.Effect.ref already established for check-kind
    effects -- reused here (independently derived, not imported) so a
    check's identity is comparable across runs whether or not RCA ran on
    either side. RCA findings whose effect_ref matches a signature enrich
    it with a category label; fove_regression/ai_finding-only RCA findings
    (index-keyed refs that aren't stable across runs) are deliberately not
    tracked as separate trackable issues -- there is no honest way to
    match them run-to-run without fabricating an identity they don't have."""
    signatures: set = set()
    for variant in evidence.real_variants():
        for kind, mod in variant.modules.items():
            if mod.checks:
                for check in mod.checks:
                    if not isinstance(check, dict):
                        continue
                    status = str(check.get("status") or "")
                    if status in ("PASS", "SKIP", ""):
                        continue
                    name = str(check.get("name") or "")
                    signatures.add(f"variant={variant.variant} module={kind} check={name}")
            elif mod.status not in ("PASS", "SKIP", ""):
                # Must match engines.rca.evidence.Effect.ref's exact format for
                # this same case (a module-level FAIL/WARN with no itemized
                # checks list): kind="check" there too, with check_name
                # defaulting to "" -- producing a literal trailing "check=",
                # not "module={kind}" alone. Adversarial review (2026-07-25)
                # caught this format mismatch: it silently broke RCA category
                # enrichment for every module-level-only effect (confirmed
                # against 22 real occurrences across reports/ on disk) since
                # `ref in signatures` could never match.
                signatures.add(f"variant={variant.variant} module={kind} check=")

    categories: Dict[str, str] = {}
    rca = data.get("root_cause_analysis")
    findings = rca.get("findings") if isinstance(rca, dict) else None
    if isinstance(findings, list):
        for finding in findings:
            if not isinstance(finding, dict):
                continue
            ref = finding.get("effect_ref")
            category = finding.get("category")
            if ref in signatures and isinstance(category, str):
                categories[ref] = category

    return frozenset(signatures), categories


def _build_record(path: Path, data: Dict[str, Any]) -> Optional[RunRecord]:
    evidence = extract_run_evidence(data)
    normalized = normalize_url(evidence.url)
    if not normalized:
        return None

    summary = data.get("summary")
    summary = summary if isinstance(summary, dict) else {}
    issues, issue_categories = _extract_issues(evidence, data)

    return RunRecord(
        path=path,
        url=evidence.url,
        normalized_url=normalized,
        timestamp=_extract_timestamp(path, data),
        total_variants=_int(summary.get("total_variants")),
        passed=_int(summary.get("passed")),
        failed=_int(summary.get("failed")),
        skipped=_int(summary.get("skipped")),
        warned=_int(summary.get("warned")),
        issues=issues,
        issue_categories=issue_categories,
    )


def load_reports(reports_dir: Path) -> Tuple[List[RunRecord], List[Dict[str, str]]]:
    """Scan every report_*.json in reports_dir. Returns (records, skipped)
    where skipped is [{"path": ..., "reason": ...}, ...] for every file
    that could not be turned into a RunRecord -- never silent."""
    records: List[RunRecord] = []
    skipped: List[Dict[str, str]] = []

    if not isinstance(reports_dir, Path) or not reports_dir.exists():
        return records, skipped

    for path in sorted(reports_dir.glob("report_*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            skipped.append({"path": str(path), "reason": f"invalid JSON: {exc}"})
            continue
        if not isinstance(data, dict):
            skipped.append({"path": str(path), "reason": "report root is not a JSON object"})
            continue

        record = _build_record(path, data)
        if record is None:
            skipped.append({"path": str(path), "reason": "missing or unparseable meta.url"})
            continue
        records.append(record)

    return records, skipped


def list_known_identities(reports_dir: Path) -> List[str]:
    """Every distinct normalized URL found in reports_dir -- feeds the
    GUI page's identity selector. Sorted for a stable display order."""
    records, _ = load_reports(reports_dir)
    return sorted({r.normalized_url for r in records})
