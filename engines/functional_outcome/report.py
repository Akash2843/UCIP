"""
engines/functional_outcome/report.py — additive report section for
Functional Defect Detection findings, built the same way
reports/self_evaluation.py builds its section: derived from data the
caller already has in hand, self-contained, never fails.

Now wired into reports/json_reporter.py's _build_payload (payload[
"functional_outcome"] = build_section(...)) and reports/html_reporter.py's
own equivalent section — folded into the primary JSON/HTML report on every
run, not just an optional sibling file. write_report() remains available
for callers (launcher.py, gui/app.py) that also want it written to its own
standalone functional_outcome_<timestamp>.json for backward compatibility;
either way, build_section()'s own try/except means a failure here can
never affect ExecutionEngine's/JSONReporter's/HTMLReporter's own output.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from engines.functional_outcome import regression

ENGINE_VERSION = "0.1"


def build_section(
    results: Sequence[Any],
    blueprint: Any = None,
    plan: Any = None,
    run_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Everything Functional Defect Detection currently has to say about
    one run. Additive-only shape: new keys only, nothing here is ever
    read by existing report code, so there is nothing to break by
    changing this dict's shape between versions."""
    try:
        return {
            "version": ENGINE_VERSION,
            "engines_active": ["regression_intelligence"],
            "generated_at": datetime.now().isoformat(),
            "regression_intelligence": regression.evaluate(
                results, blueprint=blueprint, plan=plan, run_id=run_id,
            ),
        }
    except Exception as exc:
        return {
            "version": ENGINE_VERSION,
            "engines_active": [],
            "generated_at": datetime.now().isoformat(),
            "error": f"functional_outcome report generation raised: {exc}",
        }


def write_report(payload: Dict[str, Any], out_dir: Path, run_start: datetime) -> Optional[Path]:
    """Optional standalone writer for callers that want this on disk as
    its own file rather than folded into another report. Never raises —
    returns None on any I/O failure, exactly like a skipped capture."""
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        filename = out_dir / f"functional_outcome_{run_start.strftime('%Y%m%d_%H%M%S')}.json"
        filename.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        return filename
    except Exception:
        return None
