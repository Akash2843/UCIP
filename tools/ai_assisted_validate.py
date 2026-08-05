"""
tools/ai_assisted_validate.py — standalone entry point for AI Assisted
Validation (engines/ai_assisted/).

Reads an EXISTING report JSON (reports/report_*.json — already produced by
a real run; this tool never launches a browser, never re-runs anything)
and writes an AI assessment alongside it, to a new, separate directory:

    ai_assessments/<report_name>_ai_assessment.json

Deliberately outside reports/ and logs/ — like webgl_debug/ before it —
so it can never appear in the GUI's Reports page (globs reports_dir for
*.html) or History page (globs logs_dir for run_*.log) until a future,
separately-approved phase wires it in. This tool is not imported by any
production module and is not part of the pytest suite.

Usage:
    python tools/ai_assisted_validate.py                       # most recent report
    python tools/ai_assisted_validate.py --report reports/report_20260721_000341.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.settings import Settings                        # noqa: E402
from engines.ai_assisted.assessor import AIAssessor          # noqa: E402

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "ai_assessments"


def _latest_report(reports_dir: Path) -> Path:
    candidates = sorted(reports_dir.glob("report_*.json"))
    if not candidates:
        raise FileNotFoundError(f"No report_*.json files found under {reports_dir}")
    return candidates[-1]


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="AI Assisted Validation — reasons over an EXISTING report's "
                    "already-gathered evidence (DOM, Runtime API, WebGL Runtime, "
                    "FOVE). Never launches a browser, never re-runs a validation."
    )
    p.add_argument("--report", default=None,
                    help="Path to a report_*.json file. Defaults to the most "
                         "recent one under config.reports_dir.")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    cfg = Settings()
    report_path = Path(args.report) if args.report else _latest_report(cfg.reports_dir)

    print(f"[INFO] Reading {report_path}")
    report = json.loads(report_path.read_text(encoding="utf-8"))

    assessment = AIAssessor().assess(report)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / f"{report_path.stem}_ai_assessment.json"
    payload = {"source_report": str(report_path), **assessment.to_dict()}
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    print(f"[INFO] Detectors run: {assessment.detectors_run}")
    if assessment.detectors_failed:
        print(f"[WARN] Detectors failed (skipped, others unaffected): {assessment.detectors_failed}")
    print(f"[INFO] Severity counts: {assessment.severity_counts()}")
    for f in assessment.findings:
        print(f"  [{f.severity.upper()}] ({f.detector}) {f.summary}")
    print(f"[INFO] Wrote {out_path}")


if __name__ == "__main__":
    main()
