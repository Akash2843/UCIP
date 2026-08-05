"""
engines/baseline_comparison/assessor.py -- BaselineComparisonAssessor, the
single public facade for this package (mirrors engines/ai_assisted/
assessor.py::AIAssessor / engines/rca/assessor.py::RCAAssessor /
engines/historical_intelligence/assessor.py::HistoricalIntelligenceAssessor's
own "one class, one assess() method, never raises" shape).

Consumes the already-discovered discovery.blueprint.WebsiteBlueprint for
this run -- never re-runs or duplicates discovery. "create" mode snapshots
it as the new saved baseline for this configurator's identity; "compare"
mode loads the previously saved baseline (if any) and diffs it against
this run's blueprint via engines.baseline_comparison.comparator.
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional

from config.settings import Settings
from engines.baseline_comparison import comparator
from engines.baseline_comparison.findings import (
    MODE_COMPARE,
    MODE_CREATE,
    STATUS_BASELINE_CREATED,
    STATUS_ERROR,
    STATUS_NO_BASELINE,
    BaselineComparisonReport,
)
from engines.baseline_comparison.storage import load_baseline, load_snapshot, save_baseline
from engines.historical_intelligence.loader import normalize_url

if TYPE_CHECKING:
    from discovery.blueprint import WebsiteBlueprint


class BaselineComparisonAssessor:
    """Never raises: any failure (unreadable baseline file, unwritable
    baselines directory, ...) is caught and returned as a
    BaselineComparisonReport with status=STATUS_ERROR and the reason in
    structural_notes, the same "failure becomes data, not an exception
    that blanks out report generation" discipline HistoricalIntelligenceAssessor.
    assess() already applies to its own entire body."""

    def assess(
        self,
        blueprint: Optional["WebsiteBlueprint"],
        mode: Optional[str] = None,
        settings: Optional[Settings] = None,
        baselines_dir: Optional[Path] = None,
        against_run: Optional[int] = None,
    ) -> Optional[BaselineComparisonReport]:
        """`against_run` (mode="compare" only): a 1-indexed run number from
        engines.baseline_comparison.storage.list_snapshots() -- when given,
        loads that archived snapshot instead of the canonical baseline
        (load_baseline()/save_baseline()'s single `<slug>.json` file,
        untouched). Every existing caller omits it and gets today's exact
        behavior (compare against the canonical baseline)."""
        if blueprint is None:
            # Nothing was discovered this run (e.g. a discovery-only or
            # failed-before-discovery session) -- there is no honest
            # snapshot to create or compare, so this layer stays silent
            # rather than fabricating an empty one. Matches
            # ReportSections' own "None means legitimately absent" contract.
            return None

        cfg = settings or Settings()
        directory = baselines_dir if baselines_dir is not None else cfg.baselines_dir
        chosen_mode = (mode or cfg.baseline_comparison_mode or MODE_COMPARE).strip().lower()
        url = getattr(blueprint, "url", "") or ""
        identity = normalize_url(url)

        try:
            current_dict = blueprint.to_dict()

            if chosen_mode == MODE_CREATE:
                save_baseline(directory, url, current_dict)
                return BaselineComparisonReport(
                    identity_url=identity,
                    mode=MODE_CREATE,
                    status=STATUS_BASELINE_CREATED,
                    current_timestamp=str(current_dict.get("timestamp", "")),
                    structural_notes=["Baseline saved for this configurator."],
                )

            if against_run is not None:
                baseline_record = load_snapshot(directory, url, against_run)
                no_baseline_note = (
                    f"No saved snapshot #{against_run} found for this configurator."
                )
            else:
                baseline_record = load_baseline(directory, url)
                no_baseline_note = (
                    "No saved baseline found for this configurator -- "
                    "run with mode=\"create\" first."
                )
            if baseline_record is None:
                return BaselineComparisonReport(
                    identity_url=identity,
                    mode=MODE_COMPARE,
                    status=STATUS_NO_BASELINE,
                    current_timestamp=str(current_dict.get("timestamp", "")),
                    structural_notes=[no_baseline_note],
                )

            return comparator.compare(
                baseline_record.get("blueprint") or {},
                current_dict,
                identity_url=identity,
                baseline_timestamp=str(baseline_record.get("saved_at", "")),
                ignored_fields=cfg.baseline_comparison_ignored_fields,
                rename_detection_enabled=cfg.baseline_comparison_rename_detection_enabled,
                rename_min_confidence=cfg.baseline_comparison_rename_confidence_threshold,
            )
        except Exception as exc:
            return BaselineComparisonReport(
                identity_url=identity,
                mode=chosen_mode,
                status=STATUS_ERROR,
                structural_notes=[f"Baseline comparison failed: {exc}"],
            )
