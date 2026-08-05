"""
engines/historical_intelligence/assessor.py -- HistoricalIntelligenceAssessor,
the single public facade for this package (mirrors engines/rca/assessor.py's
RCAAssessor / engines/ai_assisted/assessor.py's AIAssessor "one class, one
assess() method" shape). Never invoked automatically during report
generation -- called only on demand (the GUI's Historical Intelligence page,
or a future standalone tool), never raises.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from config.settings import Settings
from engines.historical_intelligence import trends
from engines.historical_intelligence.findings import HistoricalIntelligenceReport
from engines.historical_intelligence.loader import load_reports, normalize_url


class HistoricalIntelligenceAssessor:
    def assess(
        self,
        url: str,
        settings: Optional[Settings] = None,
        reports_dir: Optional[Path] = None,
    ) -> HistoricalIntelligenceReport:
        target = normalize_url(url)
        try:
            cfg = settings or Settings()
            directory = reports_dir if reports_dir is not None else cfg.reports_dir

            all_records, skipped = load_reports(directory)
            matched = sorted(
                (r for r in all_records if r.normalized_url == target),
                key=lambda r: r.timestamp,
            )

            if len(matched) < 2:
                return HistoricalIntelligenceReport(
                    identity_url=target,
                    runs_analyzed=len(matched),
                    insufficient_history=True,
                    skipped_files=skipped,
                    stability_trend=trends.stability_trend(matched),
                    # frequency_table is honest even with a single run (every
                    # signature simply shows occurrences=1/1) -- unlike new/
                    # recurring/resolved/comparison, it needs no "prior" to
                    # compare against, so it isn't gated behind insufficient_history.
                    frequency_table=trends.frequency_table(matched),
                )

            new_issues, recurring_issues, resolved_issues = trends.new_recurring_resolved(matched)
            return HistoricalIntelligenceReport(
                identity_url=target,
                runs_analyzed=len(matched),
                insufficient_history=False,
                skipped_files=skipped,
                stability_trend=trends.stability_trend(matched),
                new_issues=new_issues,
                recurring_issues=recurring_issues,
                resolved_issues=resolved_issues,
                frequency_table=trends.frequency_table(matched),
                comparison=trends.comparison(matched),
            )
        except Exception:
            return HistoricalIntelligenceReport(identity_url=target, runs_analyzed=0, insufficient_history=True)
