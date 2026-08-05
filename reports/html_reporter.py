import platform
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, List, Optional

from discovery.blueprint import WebsiteBlueprint
from discovery.capability_engine import ExecutionPlan
from reports.sections import ReportSections
from reports.summary import summarize
from runner.execution_engine import VariantResult
from config.settings import Settings


class HTMLReporter:
    """Generates a self-contained dark-theme HTML report.

    Presentation only (Phase 6, Final Reporting Integration): this class
    computes nothing beyond assembling the markup. Every analysis section
    is computed exactly once by the caller and passed in via `sections` —
    see `reports/json_reporter.py`'s own docstring for the full rationale
    (identical here; both reporters share the same contract).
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
        html = self._build_html(results, run_start, run_end, blueprint, plan, sections)
        filename = self._out_dir / f"report_{run_start.strftime('%Y%m%d_%H%M%S')}.html"
        with self._lock:
            filename.write_text(html, encoding="utf-8")
        return filename

    # ------------------------------------------------------------------
    def _build_html(
        self,
        results: List[VariantResult],
        start: datetime,
        end: datetime,
        blueprint: Optional[WebsiteBlueprint],
        plan: Optional[ExecutionPlan],
        sections: ReportSections,
    ) -> str:
        summary = summarize(results)
        total, passed = summary.total_variants, summary.passed
        failed, skipped, warned = summary.failed, summary.skipped, summary.warned
        pass_rate = summary.pass_rate
        duration = round((end - start).total_seconds(), 2)

        self_eval_section = self._self_evaluation_section(sections.self_evaluation)
        fove_section = self._functional_outcome_section(sections.functional_outcome)
        ai_assessment_section = self._ai_assessment_section(sections.ai_assessment)
        rca_section = self._root_cause_analysis_section(sections.root_cause_analysis)
        baseline_comparison_section = self._baseline_comparison_section(sections.baseline_comparison)
        unknown_components_section = self._unknown_components_section(sections.unknown_components)
        variant_rows = "".join(
            self._variant_row(r) for r in results if not getattr(r, "synthetic", False)
        )
        once_rows = "".join(
            self._variant_row(r) for r in results if getattr(r, "synthetic", False)
        )
        once_section = (
            '<div class="section-title">Once-per-run Steps</div>\n'
            "  <table>\n"
            "    <thead><tr>\n"
            "      <th>Step</th><th>Status</th><th>Duration</th><th>Modules Run</th><th>Error</th>\n"
            "    </tr></thead>\n"
            f"    <tbody>{once_rows}</tbody>\n"
            "  </table>"
        ) if once_rows else ""
        module_detail = "".join(self._module_section(r) for r in results)
        discovery_section = self._discovery_section(blueprint, plan)
        url = blueprint.url if blueprint else self._cfg.url
        environment_section = self._environment_section(url)

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>UCIP Automation Report — {start.strftime('%Y-%m-%d %H:%M')}</title>
<style>
  :root {{
    --bg: #0f1117; --surface: #1a1d2e; --surface2: #252840;
    --pass: #22c55e; --fail: #ef4444; --skip: #f59e0b; --warn: #fb923c; --info: #60a5fa;
    --text: #e2e8f0; --muted: #94a3b8; --border: #2d3149;
    --font: 'Segoe UI', system-ui, sans-serif;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: var(--bg); color: var(--text); font-family: var(--font); font-size: 14px; }}
  header {{ background: linear-gradient(135deg,#1e3a5f,#1a1d2e); padding: 28px 40px; border-bottom: 1px solid var(--border); }}
  header h1 {{ font-size: 22px; font-weight: 700; color: #93c5fd; }}
  header p {{ color: var(--muted); margin-top: 4px; font-size: 12px; }}
  .container {{ max-width: 1400px; margin: 0 auto; padding: 32px 40px; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fit,minmax(160px,1fr)); gap: 16px; margin-bottom: 32px; }}
  .card {{ background: var(--surface); border-radius: 12px; padding: 20px; text-align: center; border: 1px solid var(--border); }}
  .card .val {{ font-size: 36px; font-weight: 800; }}
  .card .lbl {{ font-size: 11px; color: var(--muted); margin-top: 4px; letter-spacing: .8px; text-transform: uppercase; }}
  .pass-val {{ color: var(--pass); }} .fail-val {{ color: var(--fail); }} .skip-val {{ color: var(--skip); }}
  .warn-val {{ color: var(--warn); }} .info-val {{ color: var(--info); }} .rate-val {{ color: #c084fc; }}
  table {{ width: 100%; border-collapse: collapse; background: var(--surface); border-radius: 12px; overflow: hidden; margin-bottom: 32px; }}
  th {{ background: var(--surface2); padding: 12px 16px; text-align: left; font-size: 11px; letter-spacing: .6px; text-transform: uppercase; color: var(--muted); }}
  td {{ padding: 12px 16px; border-top: 1px solid var(--border); vertical-align: top; }}
  tr:hover td {{ background: rgba(255,255,255,.03); }}
  .badge {{ display: inline-block; padding: 3px 10px; border-radius: 20px; font-size: 11px; font-weight: 700; }}
  .badge-pass {{ background: rgba(34,197,94,.15); color: var(--pass); }}
  .badge-fail {{ background: rgba(239,68,68,.15); color: var(--fail); }}
  .badge-skip {{ background: rgba(245,158,11,.15); color: var(--skip); }}
  .badge-warning {{ background: rgba(251,146,60,.15); color: var(--warn); }}
  .section-title {{ font-size: 16px; font-weight: 700; color: #93c5fd; margin: 24px 0 12px; }}
  .mod-block {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 20px; margin-bottom: 20px; }}
  .mod-block h3 {{ font-size: 14px; color: #93c5fd; margin-bottom: 12px; }}
  .mod-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(220px,1fr)); gap: 8px; }}
  .check {{ display: flex; justify-content: space-between; align-items: center; padding: 6px 10px; background: var(--surface2); border-radius: 6px; font-size: 12px; }}
  .check .name {{ color: var(--text); }}
  .env-info {{ font-size: 11px; color: var(--muted); margin-top: 4px; }}
  footer {{ text-align: center; padding: 24px; color: var(--muted); font-size: 11px; border-top: 1px solid var(--border); }}
</style>
</head>
<body>
<header>
  <h1>UCIP — Universal Configurator Intelligence Platform <span style="font-size:13px;color:#94a3b8;font-weight:400">(MCAP execution engine)</span></h1>
  <p>URL: {url} &nbsp;|&nbsp;
     Run: {start.strftime('%Y-%m-%d %H:%M:%S')} &nbsp;|&nbsp; Duration: {duration}s</p>
</header>
<div class="container">

  <div class="cards">
    <div class="card"><div class="val info-val">{total}</div><div class="lbl">Total Variants</div></div>
    <div class="card"><div class="val pass-val">{passed}</div><div class="lbl">Passed</div></div>
    <div class="card"><div class="val fail-val">{failed}</div><div class="lbl">Failed</div></div>
    <div class="card"><div class="val skip-val">{skipped}</div><div class="lbl">Skipped</div></div>
    <div class="card"><div class="val warn-val">{warned}</div><div class="lbl">Warned</div></div>
    <div class="card"><div class="val rate-val">{pass_rate}</div><div class="lbl">Pass Rate</div></div>
    <div class="card"><div class="val info-val">{duration}s</div><div class="lbl">Total Duration</div></div>
  </div>

  {discovery_section}

  <div class="section-title">Variant Summary</div>
  <table>
    <thead><tr>
      <th>Variant</th><th>Status</th><th>Duration</th><th>Modules Run</th><th>Error</th>
    </tr></thead>
    <tbody>{variant_rows}</tbody>
  </table>

  {once_section}

  {self_eval_section}

  {fove_section}

  {ai_assessment_section}

  {rca_section}

  {baseline_comparison_section}

  {unknown_components_section}

  <div class="section-title">Detailed Module Results</div>
  {module_detail}

  {environment_section}

</div>
<footer>UCIP — Universal Configurator Intelligence Platform (MCAP engine) &nbsp;|&nbsp; Generated {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</footer>
</body>
</html>"""

    def _status_badge(self, status: str) -> str:
        # WARNING (Step 5, Functional Outcome roadmap) previously fell
        # through to "skip" styling here — a real bug, not a design
        # choice: a FOVE-confirmed-but-unconfirmed finding rendered
        # visually identical to an ordinary, unrelated SKIP, exactly the
        # kind of silent miss this whole reporting pass exists to close.
        cls = {"PASS": "pass", "FAIL": "fail", "WARNING": "warning"}.get(status, "skip")
        return f'<span class="badge badge-{cls}">{status}</span>'

    def _variant_row(self, r: VariantResult) -> str:
        error_cell = f'<span style="color:#ef4444;font-size:11px">{r.error[:60] if r.error else ""}</span>'
        mods = ", ".join(r.modules.keys()) or "—"
        return (
            f"<tr><td><b>{r.variant_name}</b></td>"
            f"<td>{self._status_badge(r.status)}</td>"
            f"<td>{r.duration_seconds:.1f}s</td>"
            f"<td style='font-size:11px;color:#94a3b8'>{mods}</td>"
            f"<td>{error_cell}</td></tr>"
        )

    def _module_section(self, r: VariantResult) -> str:
        if not r.modules:
            return ""
        status_badge = self._status_badge(r.status)
        checks_html = ""
        for mod_name, mod_data in r.modules.items():
            checks = self._flatten_checks(mod_name, mod_data)
            checks_html += f"<div><b style='font-size:12px;color:#c084fc'>{mod_name.upper()}</b><div class='mod-grid' style='margin-top:6px'>"
            for check_name, check_status in checks:
                checks_html += f"<div class='check'><span class='name'>{check_name}</span>{self._status_badge(str(check_status).upper())}</div>"
            checks_html += "</div></div><br>"

        return f"""
<div class="mod-block">
  <h3>{r.variant_name} &nbsp; {status_badge}</h3>
  {checks_html}
</div>"""

    def _environment_section(self, url: str) -> str:
        """System-info block, gated by include_system_info (config cleanup,
        2026): previously always rendered regardless of this setting's
        value, so the toggle had no effect. Explicitly marked when
        disabled rather than silently omitted."""
        if not self._cfg.include_system_info:
            return (
                '<div class="section-title">Environment</div>\n'
                '  <div class="mod-block">\n'
                "    <div class=\"env-info\">System info omitted "
                "(include_system_info is disabled).</div>\n"
                "  </div>"
            )
        return f"""<div class="section-title">Environment</div>
  <div class="mod-block">
    <div class="env-info">Platform: {platform.system()} {platform.version()}</div>
    <div class="env-info">Python: {platform.python_version()}</div>
    <div class="env-info">Browser: {self._cfg.browser}</div>
    <div class="env-info">URL: {url}</div>
    <div class="env-info">Parallel Browsers: {self._cfg.parallel_browsers}</div>
    <div class="env-info">Debug Mode: {self._cfg.debug_mode}</div>
  </div>"""

    def _self_evaluation_section(self, ev: dict) -> str:
        """Compact Self-Evaluation block (Phase 4): lifecycle timing,
        capability coverage, quality flags, recommendations."""
        lines = []
        ex = ev.get("execution", {})
        lines.append(
            f"<div class='env-info'>Modules: {ex.get('modules_passed', 0)} passed / "
            f"{ex.get('modules_failed', 0)} failed / {ex.get('modules_skipped', 0)} "
            f"skipped &nbsp;|&nbsp; inconclusive checks: {ex.get('inconclusive_checks', 0)}</div>")
        disc = ev.get("discovery")
        if disc:
            lines.append(
                f"<div class='env-info'>Discovery: {disc['components_discovered']} "
                f"component(s), avg confidence {disc['avg_confidence']}, "
                f"{len(disc['low_confidence_components'])} low-confidence</div>")
        cap = ev.get("capability")
        if cap:
            lines.append(
                f"<div class='env-info'>Capabilities: {cap['supported']}/"
                f"{cap['capabilities_total']} supported (coverage "
                f"{cap['plugin_coverage']})</div>")
        cov = ev.get("coverage")
        if cov:
            lines.append(
                f"<div class='env-info'>Discovery Coverage Analyzer &mdash; "
                f"Discovery {cov['discovery_coverage']*100:.0f}% &nbsp;|&nbsp; "
                f"Verification {cov['verification_coverage']*100:.0f}% &nbsp;|&nbsp; "
                f"Execution {cov['execution_coverage']*100:.0f}% &nbsp;|&nbsp; "
                f"Interaction {cov['interaction_coverage']*100:.0f}% &nbsp;|&nbsp; "
                f"Plugin {cov['plugin_coverage']*100:.0f}% &nbsp;|&nbsp; "
                f"Confidence Score {cov['confidence_score']}</div>")
            lines.append(
                f"<div class='env-info'>Coverage detail: "
                f"{cov['total_interactive_components']} interactive component(s) &nbsp;|&nbsp; "
                f"{cov['unknown_components']} unknown &nbsp;|&nbsp; "
                f"{cov['untested_components']} untested &nbsp;|&nbsp; "
                f"{cov['unsupported_components']} unsupported</div>")
        for phase in ev.get("phases", []):
            lines.append(
                f"<div class='env-info'>Phase {phase['name']}: {phase['status']} "
                f"({phase['duration_s']}s) {phase['summary']}</div>")
        for rec in ev.get("recommendations", []):
            lines.append(f"<div class='env-info'>&#9888; {rec}</div>")
        body = "\n    ".join(lines)
        return (
            '<div class="section-title">Self-Evaluation</div>\n'
            f'  <div class="mod-block">\n    {body}\n  </div>'
        )

    def _unknown_components_section(self, entries: list) -> str:
        """Detailed Unknown Interactive Component reporting (additive —
        see reports/unknown_components.py). Renders nothing when there's
        nothing unresolved, matching how _functional_outcome_section
        degrades to '' when inert."""
        if not entries:
            return ""
        rows = []
        for e in entries:
            dom = e.get("dom_location")
            dom_str = dom.get("css") if isinstance(dom, dict) and dom.get("source") == "css_selector" else (
                str(dom) if dom else "—")
            shot = e.get("screenshot_reference") or "not captured"
            evidence = ", ".join(e.get("evidence") or []) or "—"
            rows.append(
                "<div class='mod-block'>"
                f"<h3>{e.get('label') or e.get('kind')} "
                f"<span style='font-size:11px;color:#94a3b8'>(kind: {e.get('kind')}, "
                f"confidence: {e.get('confidence')})</span></h3>"
                f"<div class='env-info'>DOM location: {dom_str}</div>"
                f"<div class='env-info'>Screenshot: {shot}</div>"
                f"<div class='env-info'>Evidence: {evidence}</div>"
                f"<div class='env-info'>Reason unresolved: {e.get('reason_unresolved')}</div>"
                f"<div class='env-info'>&#9888; Recommendation: {e.get('recommendation')}</div>"
                "</div>"
            )
        return (
            '<div class="section-title">Unknown Interactive Components</div>\n'
            + "\n".join(rows)
        )

    def _functional_outcome_section(self, fove: dict) -> str:
        """Step 6 (Functional Outcome roadmap): renders engines.
        functional_outcome.report.build_section()'s output — previously
        only ever written to a separate sibling JSON file, invisible from
        this report. Empty/inert output (no engines active, e.g. no
        site_url available) renders nothing rather than an empty
        section, matching how _discovery_section() already degrades to ""
        when there's nothing to show.
        """
        ri = fove.get("regression_intelligence") or {}
        if not fove.get("engines_active") or not ri.get("evaluable"):
            return ""

        lines = [
            f"<div class='env-info'>Capabilities tracked: {ri.get('capabilities_tracked', 0)} "
            f"&nbsp;|&nbsp; outcomes recorded: {ri.get('outcomes_recorded', 0)} "
            f"&nbsp;|&nbsp; regressions found: {ri.get('regressions_found', 0)}</div>"
        ]
        regressions = ri.get("regressions") or []
        confirmed = [r for r in regressions
                    if (r.get("confidence_result") or {}).get("verdict") == "defect_confirmed"]
        for reg in confirmed:
            cr = reg.get("confidence_result") or {}
            lines.append(
                f"<div class='env-info'>&#9888; {reg.get('capability_kind', '?')} "
                f"[{reg.get('variant', '?')}]: {reg.get('prior_status', '?')} → "
                f"{reg.get('current_status', '?')} (confidence {cr.get('confidence', 0)})</div>"
            )
        body = "\n    ".join(lines)
        return (
            '<div class="section-title">Functional Outcome — Regression Intelligence</div>\n'
            f'  <div class="mod-block">\n    {body}\n  </div>'
        )

    def _ai_assessment_section(self, ai_assessment: Optional[dict]) -> str:
        """Phase 3 (AI-Assisted Validation) findings — Phase 6 closes the
        gap where this standalone HTML report had no section for it at
        all, unlike the JSON report and GUI Insights page. `None` (the
        layer disabled, or the caller's config flag off) renders nothing,
        same "degrade to no section" convention every optional section
        here already follows."""
        if not ai_assessment:
            return ""
        findings = ai_assessment.get("findings") or []
        failed = ai_assessment.get("detectors_failed") or []
        if not findings and not failed:
            return ""

        lines = []
        if failed:
            lines.append(f"<div class='env-info'>&#9888; Detectors failed: {', '.join(failed)}</div>")
        for f in findings:
            severity = f.get("severity", "info")
            label = f.get("variant") or f.get("module_kind") or f.get("detector", "?")
            lines.append(
                f"<div class='env-info'>[{severity.upper()}] {label}: {f.get('summary', '')}</div>"
            )
            reasoning = f.get("reasoning")
            if reasoning:
                lines.append(f"<div class='env-info' style='padding-left:16px;color:#64748b'>&#8618; {reasoning}</div>")
        body = "\n    ".join(lines)
        return (
            '<div class="section-title">AI Assisted Findings</div>\n'
            f'  <div class="mod-block">\n    {body}\n  </div>'
        )

    def _root_cause_analysis_section(self, rca: Optional[dict]) -> str:
        """Phase 4 (Root Cause Analysis) findings — same completeness gap
        and same fix as `_ai_assessment_section` above. `None` renders
        nothing."""
        if not rca:
            return ""
        findings = rca.get("findings") or []
        failed = rca.get("correlators_failed") or []
        unclassified = rca.get("unclassified_effects") or []
        if not findings and not failed and not unclassified:
            return ""

        lines = []
        if failed:
            lines.append(f"<div class='env-info'>&#9888; Correlators failed: {', '.join(failed)}</div>")
        if unclassified:
            lines.append(
                f"<div class='env-info'>Unclassified effects: {len(unclassified)} "
                "— no correlator matched (see the JSON report for the full list)</div>"
            )
        for f in findings:
            category = f.get("category", "unclassified")
            tier = f.get("confidence_tier", "plausible")
            lines.append(
                f"<div class='env-info'>&#9888; {f.get('effect_ref', '?')}: {category} ({tier})</div>"
            )
            for reason in f.get("reasoning") or []:
                lines.append(f"<div class='env-info' style='padding-left:16px;color:#64748b'>&#8618; {reason}</div>")
        body = "\n    ".join(lines)
        return (
            '<div class="section-title">Root Cause Analysis</div>\n'
            f'  <div class="mod-block">\n    {body}\n  </div>'
        )

    def _baseline_comparison_section(self, baseline_comparison: Optional[dict]) -> str:
        """engines.baseline_comparison.BaselineComparisonAssessor findings
        (optional post-processing engine, disabled by default). `None`
        (the layer disabled) renders nothing, same "degrade to no
        section" convention _ai_assessment_section/_root_cause_analysis_
        section already follow. Unlike those two, a non-None result
        always renders something -- even "no_baseline"/"baseline_created"
        are meaningful outcomes a user explicitly asked for and must see,
        not just a pool of findings that can legitimately be empty."""
        if not baseline_comparison:
            return ""

        status = baseline_comparison.get("status", "")
        lines = [f"<div class='env-info'>{baseline_comparison.get('summary', '')}</div>"]

        if status == "compared":
            counts = baseline_comparison.get("counts") or {}
            lines.append(
                f"<div class='env-info'><b>{counts.get('added', 0)} added</b> &middot; "
                f"<b>{counts.get('removed', 0)} removed</b> &middot; "
                f"<b>{counts.get('modified', 0)} modified</b> &middot; "
                f"<b>{counts.get('renamed', 0)} renamed</b></div>"
            )

            # Grouped by category (Enhancement 11): one heading per
            # discovered category, each with its own Added/Removed/
            # Modified/Renamed lines -- engines.baseline_comparison.
            # findings.BaselineComparisonReport.grouped_by_category()
            # computes this once in the engine layer; every renderer
            # (this report, the GUI Insights page, Discovery Compare's
            # own page) consumes the same shape.
            grouped = baseline_comparison.get("grouped_by_category") or {}
            for category in self._sort_categories(grouped):
                bucket = grouped[category]
                lines.append(f"<div class='env-info' style='margin-top:6px'><b>{category.replace('_', ' ').title()}</b></div>")

                if category == "runtime_api":
                    for note in bucket.get("changes") or []:
                        lines.append(f"<div class='env-info'>&#9888; {note}</div>")
                    continue

                for item in bucket.get("added") or []:
                    lines.append(f"<div class='env-info'>&#43; Added: {self._entry_name(item)}</div>")
                for item in bucket.get("removed") or []:
                    lines.append(f"<div class='env-info'>&#8722; Removed: {self._entry_name(item)}</div>")
                for item in bucket.get("modified") or []:
                    lines.extend(self._modified_lines(self._entry_name(item), item.get("changes") or []))
                for item in bucket.get("renamed") or []:
                    lines.extend(self._renamed_lines(
                        item.get("previous_label", "?"), item.get("current_label", "?"),
                        item.get("confidence", 0), item.get("matched_on", "?"),
                    ))

            for d in baseline_comparison.get("count_deltas") or []:
                lines.append(
                    f"<div class='env-info'>{d.get('kind', '?')} count changed: "
                    f"{d.get('baseline_count', 0)} -&gt; {d.get('current_count', 0)}</div>"
                )
            for k in baseline_comparison.get("kinds_added") or []:
                lines.append(f"<div class='env-info'>&#43; New component kind discovered: {k}</div>")
            for k in baseline_comparison.get("kinds_removed") or []:
                lines.append(f"<div class='env-info'>&#8722; Component kind no longer discovered: {k}</div>")
            for note in baseline_comparison.get("structural_notes") or []:
                lines.append(f"<div class='env-info'>&#9888; {note}</div>")

        body = "\n    ".join(lines)
        return (
            '<div class="section-title">Baseline Comparison</div>\n'
            f'  <div class="mod-block">\n    {body}\n  </div>'
        )

    @staticmethod
    def _sort_categories(grouped: dict) -> list:
        special = {"variants": 0, "runtime_api": 2}
        return sorted(grouped, key=lambda c: (special.get(c, 1), c))

    @staticmethod
    def _entry_name(item) -> str:
        """A single display name for any of the four row shapes
        grouped_by_category() can hand back: a plain variant string, a
        component dict (label), a *_modified dict (variant/label), or a
        *_renamed dict (previous/current label)."""
        if isinstance(item, str):
            return item
        if isinstance(item, dict):
            return (
                item.get("label") or item.get("variant")
                or item.get("previous_label") or item.get("current_label") or "?"
            )
        return "?"

    @staticmethod
    def _modified_lines(header: str, changes: list) -> list:
        """One entity-level "modified" entry (engines.baseline_comparison.
        comparator.diff_components_modified/diff_variants_modified): a
        header line naming the exact item, then one indented sub-line per
        changed field with its literal previous -&gt; current value --
        never collapsed into a bare "N changed" count."""
        out = [f"<div class='env-info'>&#8226; {header}</div>"]
        for ch in changes:
            prev = "(none)" if ch.get("previous") is None else ch.get("previous")
            curr = "(none)" if ch.get("current") is None else ch.get("current")
            out.append(
                f"<div class='env-info' style='padding-left:16px;color:#64748b'>"
                f"&#8618; {ch.get('field', '?')}: {prev} -&gt; {curr}</div>"
            )
        return out

    @staticmethod
    def _renamed_lines(previous_label: str, current_label: str, confidence, matched_on: str) -> list:
        """One entity-level "renamed" entry (engines.baseline_comparison.
        comparator.match_component_renames()/match_variant_renames())."""
        return [
            f"<div class='env-info'>&#8226; {previous_label} &rarr; {current_label}</div>",
            f"<div class='env-info' style='padding-left:16px;color:#64748b'>"
            f"&#8618; confidence: {confidence} (matched on {matched_on})</div>",
        ]

    def _flatten_checks(self, mod: str, data: Any) -> list:
        """Convert a module's stored checks list into (name, status) pairs."""
        out = []
        checks = data.get("checks") if isinstance(data, dict) else None
        if isinstance(checks, list):
            for c in checks:
                if isinstance(c, dict):
                    name = c.get("name") or c.get("kind") or mod
                    out.append((name, c.get("status", "SKIP")))
                else:
                    out.append((mod, str(c)))
        return out

    def _discovery_section(self, blueprint, plan) -> str:
        """Website Blueprint / Component Discovery / Capability Plan section."""
        if blueprint is None:
            return ""

        comp_rows = "".join(
            f"<div class='check'><span class='name'>{c.kind} "
            f"<span style='color:#94a3b8'>({c.source})</span></span>"
            f"<span style='color:#94a3b8'>{c.count}</span></div>"
            for c in blueprint.components
        )
        one3d = blueprint.one3d
        api_name = getattr(one3d, "global_name", "") or one3d.alias
        one3d_line = (
            f"Runtime API: detected (window.{api_name})"
            if one3d.present else "Runtime API: not detected — DOM discovery only"
        )
        inventory_line = ""
        if one3d.present and one3d.inventory:
            inv = one3d.inventory.to_dict()
            methods_preview = ", ".join(inv["methods"][:20])
            if len(inv["methods"]) > 20:
                methods_preview += "…"
            inventory_line = (
                f"<div class='env-info'>API Inventory: {inv['method_count']} method(s) — "
                f"{methods_preview}</div>"
            )

        framework_line = ""
        if blueprint.framework:
            fw = blueprint.framework.to_dict()
            framework_line = (
                f"<div class='env-info'>Architecture: "
                f"{', '.join(fw['frameworks'])} &nbsp;|&nbsp; "
                f"canvases: {fw['canvases']} (webgl: {fw['webgl_canvases']}) &nbsp;|&nbsp; "
                f"shadow DOM hosts: {fw['shadow_dom_hosts']} &nbsp;|&nbsp; "
                f"lazy images: {fw['lazy_loaded_images']} &nbsp;|&nbsp; "
                f"iframes: {fw['iframes']}</div>"
            )

        region_line = ""
        if blueprint.region:
            rg = blueprint.region.to_dict()
            region_line = (
                f"<div class='env-info'>Page regions: chrome tagged="
                f"{rg['total_chrome_elements']} ({rg['landmark_count']} landmark, "
                f"{rg['structural_chrome_count']} structural) &nbsp;|&nbsp; "
                f"configurator region guess: {rg['configurator_region']}</div>"
            )

        variant_map_html = ""
        if blueprint.variant_map:
            vm_rows = "".join(
                f"<div class='check'><span class='name'>{name}</span>"
                f"<span style='color:#94a3b8'>{info.get('source', '')}"
                f"{(' · ' + info['kind']) if info.get('kind') else ''}"
                f"{(' (score=' + str(info['score']) + ')') if info.get('score') is not None else ''}"
                f"</span></div>"
                for name, info in blueprint.variant_map.items()
            )
            variant_map_html = f"""
    <h3 style="margin-top:12px">Variant Map ({len(blueprint.variant_map)})</h3>
    <div class="mod-grid">{vm_rows}</div>"""

        plan_html = ""
        if plan is not None:
            steps = "".join(
                f"<div class='check'><span class='name'>{s.kind}</span>"
                f"<span style='color:#94a3b8'>{s.plugin_name}</span></div>"
                for s in plan.steps
            )
            new_comp = "".join(
                f"<div class='check'><span class='name'>{c.kind}</span>"
                f"<span style='color:#f59e0b'>NOT IMPLEMENTED</span></div>"
                for c in plan.new_components
            )
            recommendations_html = ""
            if plan.recommendations:
                rec_items = "".join(
                    f"<li style='margin:4px 0;color:#f59e0b;font-size:12px'>{r}</li>"
                    for r in plan.recommendations
                )
                recommendations_html = (
                    "<h3 style='margin-top:14px;color:#f59e0b'>Recommendations</h3>"
                    f"<ul style='padding-left:18px'>{rec_items}</ul>"
                )
            plan_html = f"""
  <div class="mod-block">
    <h3>Execution Plan &nbsp; <span style="color:#94a3b8;font-size:11px">
      ~{plan.estimated_checks} checks/variant &nbsp;|&nbsp; ~{plan.estimated_seconds/60:.1f} min/variant</span></h3>
    <div class="mod-grid">{steps}</div>
    {"<h3 style='margin-top:14px;color:#f59e0b'>New Components Detected — No Validator Implemented</h3><div class='mod-grid'>" + new_comp + "</div>" if plan.new_components else ""}
    {recommendations_html}
  </div>"""

        return f"""
  <div class="section-title">Website Blueprint &amp; Capability Discovery</div>
  <div class="mod-block">
    <div class="env-info">Title: {blueprint.title}</div>
    <div class="env-info">Variants discovered: {len(blueprint.variants)} — {", ".join(blueprint.variants) or "—"}</div>
    <div class="env-info">{one3d_line}</div>
    {inventory_line}
    {framework_line}
    {region_line}
    <h3 style="margin-top:12px">Discovered Components ({len(blueprint.components)})</h3>
    <div class="mod-grid">{comp_rows}</div>
    {variant_map_html}
  </div>
  {plan_html}"""
