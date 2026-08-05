"""
MCAP v2
CLI launcher — bypasses the GUI for headless / CI execution.

Usage:
  python launcher.py                                   # use the last-used config URL
  python launcher.py --url https://.../configurator/x  # discover + validate this URL
  python launcher.py --browsers 2                       # parallel browser count
  python launcher.py --headless                         # headless Chrome
  python launcher.py --debug                            # verbose logging

No --variants/--modules flags: the discovery engine finds the variant list
and the supported capabilities itself. To disable a specific capability
kind for a CI run without touching code, use config.json's "modules" map.
"""
import argparse
import sys
import os
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))

from config.version import __version__
from config.settings import Settings
from runner.test_runner import TestRunner
from runner.parallel_runner import ParallelRunner
from reports.html_reporter import HTMLReporter
from reports.json_reporter import JSONReporter
from reports.sections import ReportSections
from utils.logger import AutoLogger


def _compute_report_sections(results, blueprint, plan, cfg, log_warning) -> ReportSections:
    """Phase 6 (Final Reporting Integration): the CLI path's own copy of
    the same "compute every analysis section exactly once" sequence
    gui/app.py's _compute_report_sections() implements for the GUI path —
    duplicated deliberately, not shared (docs/FINAL_REPORTING_INTEGRATION_
    PROPOSAL.md §3/§11: inline per entry point, no new shared
    orchestration module). Previously this CLI path computed FOVE
    independently AND relied on JSONReporter's own internal AIAssessor/
    RCAAssessor calls for those two sections; JSONReporter computes
    nothing internally anymore, so this path must compute all five itself
    or ai_assessment/root_cause_analysis would silently vanish from
    CLI-generated reports."""
    from reports.self_evaluation import evaluate as self_evaluate
    from reports.unknown_components import build_section as build_unknown_components

    try:
        self_evaluation = self_evaluate(results, blueprint, plan)
    except Exception as exc:
        log_warning(f"Self-Evaluation failed: {exc}")
        self_evaluation = {}

    try:
        from engines.functional_outcome import report as fove_report
        functional_outcome = fove_report.build_section(results, blueprint=blueprint, plan=plan)
    except Exception as exc:
        log_warning(f"Functional Outcome report generation failed: {exc}")
        functional_outcome = {"version": "0.1", "engines_active": [], "generated_at": datetime.now().isoformat()}

    try:
        unknown_components = build_unknown_components(blueprint)
    except Exception as exc:
        log_warning(f"Unknown component reporting failed: {exc}")
        unknown_components = []

    ai_assessment = None
    if cfg.ai_assisted_validation_enabled:
        try:
            from engines.ai_assisted.assessor import AIAssessor
            ai_assessment = AIAssessor().assess({
                "variants": [r.to_dict() for r in results],
                "functional_outcome": functional_outcome,
            }).to_dict()
        except Exception as exc:
            log_warning(f"AI Assisted assessment failed: {exc}")

    root_cause_analysis = None
    if cfg.root_cause_analysis_enabled:
        try:
            from engines.rca.assessor import RCAAssessor
            root_cause_analysis = RCAAssessor().assess({
                "variants": [r.to_dict() for r in results],
                "functional_outcome": functional_outcome,
                "ai_assessment": ai_assessment or {},
            }).to_dict()
        except Exception as exc:
            log_warning(f"Root Cause Analysis assessment failed: {exc}")

    baseline_comparison = None
    if cfg.baseline_comparison_enabled:
        try:
            from engines.baseline_comparison.assessor import BaselineComparisonAssessor
            report = BaselineComparisonAssessor().assess(
                blueprint, mode=cfg.baseline_comparison_mode, settings=cfg,
            )
            baseline_comparison = report.to_dict() if report is not None else None
        except Exception as exc:
            log_warning(f"Baseline Comparison failed: {exc}")

    return ReportSections(
        self_evaluation=self_evaluation,
        functional_outcome=functional_outcome,
        unknown_components=unknown_components,
        ai_assessment=ai_assessment,
        root_cause_analysis=root_cause_analysis,
        baseline_comparison=baseline_comparison,
    )


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="UCIP — Universal Configurator Intelligence Platform CLI (MCAP engine v2.0)")
    p.add_argument("--version", action="version", version=f"UCIP {__version__}")
    p.add_argument("--url", default="", help="Configurator URL (default: last-used config.json url)")
    p.add_argument("--browsers", type=int, default=1, help="Number of parallel browsers (1/2/4)")
    p.add_argument("--headless", action="store_true", help="Run Chrome in headless mode")
    p.add_argument("--debug",    action="store_true", help="Enable verbose debug logging")
    p.add_argument("--no-report",action="store_true", help="Skip report generation")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    cfg  = Settings()

    # Apply CLI overrides
    if args.headless:
        cfg.set("headless", True)
    if args.debug:
        cfg.set("debug_mode", True)
    cfg.set("parallel_browsers", args.browsers)

    url = args.url or cfg.url
    if not url:
        print("No URL given and no last-used URL in config.json. Pass --url.")
        return 2

    logger  = AutoLogger()
    run_start = datetime.now()

    logger.info(f"CLI run started — url={url} browsers={args.browsers}")

    # Choose runner
    if args.browsers > 1:
        runner = ParallelRunner(logger, browser_count=args.browsers)
    else:
        runner = TestRunner(logger)

    results = runner.run(url)
    run_end = datetime.now()

    # Summary — SKIP means "didn't apply" (e.g. compare with <2 variants),
    # never "Failed", and once-per-run synthetic steps (VARIANT_COMPARE) are
    # reported in their own bucket instead of inflating the variant totals.
    from reports.summary import summarize
    summary  = summarize(results)
    duration = (run_end - run_start).total_seconds()
    print(f"\n{'='*60}")
    print("  UCIP — RUN COMPLETE  (MCAP engine v2.0)")
    print(f"  URL      : {url}")
    print(f"  Variants : {summary.total_variants}")
    print(f"  Passed   : {summary.passed}")
    print(f"  Skipped  : {summary.skipped}")
    print(f"  Failed   : {summary.failed}")
    for step in summary.once_per_run:
        print(f"  Step     : {step['name']} = {step['status']}")
    print(f"  Duration : {duration:.1f}s")
    print(f"{'='*60}\n")

    # Developer Mode (config.json: "developer_mode": true) — dump every
    # discovery/planning artifact; Production Mode keeps output minimal.
    if cfg.developer_mode:
        from reports.developer_mode import render_text
        print(render_text(getattr(runner, "last_blueprint", None),
                          getattr(runner, "last_plan", None)))

    # Reports — Phase 6 (Final Reporting Integration): every analysis
    # section is computed exactly once here and threaded to both
    # reporters plus the sibling FOVE file; neither reporter computes
    # anything internally anymore.
    if not args.no_report and results:
        blueprint = getattr(runner, "last_blueprint", None)
        plan = getattr(runner, "last_plan", None)

        sections = _compute_report_sections(results, blueprint, plan, cfg, logger.warning)

        if cfg.report_html:
            html_r = HTMLReporter()
            html_path = html_r.generate(results, run_start, run_end, sections=sections, blueprint=blueprint, plan=plan)
            print(f"HTML Report : {html_path}")

        if cfg.report_json:
            json_r = JSONReporter()
            json_path = json_r.generate(results, run_start, run_end, sections=sections, blueprint=blueprint, plan=plan)
            print(f"JSON Report : {json_path}\n")

        from engines.functional_outcome import report as fove_report
        fove_path = fove_report.write_report(sections.functional_outcome, cfg.reports_dir, run_start)
        if fove_path:
            print(f"Functional Outcome Report : {fove_path}\n")

    # Exit code counts every FAIL, including a failing once-per-run step —
    # only the *display* buckets separate synthetic rows from variants.
    return 0 if summary.failed_total == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
