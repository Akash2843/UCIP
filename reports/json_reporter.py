import json
import platform
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from discovery.blueprint import WebsiteBlueprint
from discovery.capability_engine import ExecutionPlan
from reports.sections import ReportSections
from reports.summary import summarize
from runner.execution_engine import VariantResult
from config.settings import Settings


class JSONReporter:
    """Generates a structured JSON report from VariantResult objects, plus
    the discovery Blueprint/Capability/ExecutionPlan when supplied.

    Presentation only (Phase 6, Final Reporting Integration): this class
    computes nothing beyond assembling the payload dict. Every analysis
    section (self-evaluation, functional outcome, AI-Assisted, RCA, unknown
    components) is computed exactly once by the caller and passed in via
    `sections` -- there is no internal fallback computation and no import
    of AIAssessor/RCAAssessor/engines.functional_outcome/reports.
    self_evaluation/reports.unknown_components here anymore. A caller that
    forgets `sections` gets a TypeError, not a silent recomputation --
    see docs/FINAL_REPORTING_INTEGRATION_PROPOSAL.md §12 for why the
    previously-considered "optional parameter, fall back internally"
    design was rejected.
    """

    _lock = threading.Lock()

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._cfg = settings or Settings()
        self._out_dir = self._cfg.reports_dir
        self._out_dir.mkdir(parents=True, exist_ok=True)

    def generate(
        self,
        results: List[VariantResult],
        run_start: datetime,
        run_end: datetime,
        *,
        sections: ReportSections,
        blueprint: Optional[WebsiteBlueprint] = None,
        plan: Optional[ExecutionPlan] = None,
    ) -> Path:
        payload = self._build_payload(results, run_start, run_end, blueprint, plan, sections)
        filename = self._out_dir / f"report_{run_start.strftime('%Y%m%d_%H%M%S')}.json"
        with self._lock:
            filename.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        return filename

    # ------------------------------------------------------------------
    def _build_payload(
        self,
        results: List[VariantResult],
        start: datetime,
        end: datetime,
        blueprint: Optional[WebsiteBlueprint],
        plan: Optional[ExecutionPlan],
        sections: ReportSections,
    ) -> Dict[str, Any]:
        summary = summarize(results)

        payload: Dict[str, Any] = {
            "meta": {
                "url": (blueprint.url if blueprint else self._cfg.url),
                "run_start": start.isoformat(),
                "run_end": end.isoformat(),
                "duration_s": round((end - start).total_seconds(), 2),
                "generated_at": datetime.now().isoformat(),
            },
            "environment": (
                {
                    "platform": platform.system(),
                    "platform_version": platform.version(),
                    "python": platform.python_version(),
                    "browser": self._cfg.browser,
                    "parallel_browsers": self._cfg.parallel_browsers,
                    "debug_mode": self._cfg.debug_mode,
                }
                if self._cfg.include_system_info
                # Explicitly marked, never silently omitted (config cleanup,
                # 2026): this key was previously always populated regardless
                # of include_system_info's value — the toggle had no effect.
                else {"include_system_info": False}
            ),
            "summary": summary.to_dict(),
            "variants": [r.to_dict() for r in results],
        }

        if blueprint is not None:
            payload["website_blueprint"] = blueprint.to_dict()
        if plan is not None:
            payload["capability_plan"] = plan.to_dict()
            payload["newly_detected_components"] = [c.to_dict() for c in plan.new_components]

        # Phase 6 (Final Reporting Integration): every section below is
        # rendered exactly as computed by the caller — this class computes
        # none of them. self_evaluation/functional_outcome/unknown_components
        # are always present (their own computation degrades gracefully to
        # an inert shape, never omitted); ai_assessment/root_cause_analysis
        # are omitted entirely (key absent, not null) when the caller's
        # `sections` carries None for them (i.e. their config flag was off
        # when the caller computed the bundle).
        payload["self_evaluation"] = sections.self_evaluation
        payload["functional_outcome"] = sections.functional_outcome
        if sections.ai_assessment is not None:
            payload["ai_assessment"] = sections.ai_assessment
        if sections.root_cause_analysis is not None:
            payload["root_cause_analysis"] = sections.root_cause_analysis
        if sections.baseline_comparison is not None:
            payload["baseline_comparison"] = sections.baseline_comparison
        payload["unknown_components"] = sections.unknown_components

        return payload
