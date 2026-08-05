"""
UCIP GUI
gui/panels/right_panel.py — Run page right panel.

Six collapsible sections, each backed by real, already-computed backend
data (nothing invented — see docs of the GUI redesign plan):

  Discovery Summary    <- discovery.blueprint.WebsiteBlueprint
  Capability Summary   <- discovery.capability_engine.ExecutionPlan
                          + reports.self_evaluation.evaluate()["capability"]
  Flight Recorder      <- config.json "flight_recorder.enabled" (read-only)
                          + diagnostics/snapshots/ folder shortcut
  Warnings             <- VariantResult.error / .js_errors
                          + capability_matrix unsupported reasons
                          + VariantResult.modules[*].checks[*] WARNING entries
                            (FOVE reconciliation findings, plugins/base.py
                            fold_reconciliation())
                          + engines.functional_outcome regression findings
                            (update_functional_outcome())
  Recommendations      <- ExecutionPlan.recommendations
                          + self_evaluation.evaluate()["recommendations"]
  Developer Mode       <- reports.developer_mode.render_text(), only shown
                          when Settings().developer_mode is True

Public API
----------
reset()
update_blueprint(blueprint)
update_plan(plan)
update_self_evaluation(evaluation: dict)
update_warnings(results)
update_functional_outcome(fove_section: dict)
refresh_flight_recorder_status()
refresh_developer_mode(blueprint, plan)
"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from typing import Callable, Optional

from gui.themes.palette import Theme
from gui.widgets.buttons import make_button
from gui.widgets.collapsible import CollapsibleSection

_LBL_FONT  = Theme.FONT_SMALL
_MONO_FONT = Theme.FONT_MONO_BODY


_KV_KEY_WIDTH = 34  # character units -- see gui/pages/discovery_compare_page.py's
                    # _KV_KEY_WIDTH for the same fix/reasoning; the previous
                    # width=140 measured ~986px on this Tk build.


def _kv(parent, key: str, value: str) -> None:
    row = tk.Frame(parent, bg=Theme.CARD_BG)
    row.pack(fill=tk.X, pady=1)
    tk.Label(row, text=key, font=_LBL_FONT, width=_KV_KEY_WIDTH, anchor="w",
              bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED).pack(side=tk.LEFT)
    tk.Label(row, text=value, font=_LBL_FONT, anchor="w",
              bg=Theme.CARD_BG, fg=Theme.TEXT).pack(
        side=tk.LEFT, fill=tk.X, expand=True
    )


class RightPanel(tk.Frame):
    # Plain tk.Frame — this panel is embedded directly into the Run page's
    # single outer StableScrollableFrame (see run_page.py) rather than
    # scrolling on its own, so the whole page (Execution Status, this
    # panel, Console, Timeline) shares one continuous scrollbar.
    def __init__(self, parent, open_path_callback: Optional[Callable[[Path], None]] = None, **kwargs) -> None:
        super().__init__(parent, **kwargs)
        self._open_path = open_path_callback
        # Running count across update_warnings()/update_functional_outcome() —
        # both append to the same warnings_section without clearing each
        # other's rows, so the badge needs a total tracked here rather than
        # derived fresh from a single call's local list.
        self._warning_count = 0

        self.discovery_section = CollapsibleSection(self, "Discovery Summary")
        self.discovery_section.pack(fill=tk.X, pady=(0, 8))

        self.capability_section = CollapsibleSection(self, "Capability Summary")
        self.capability_section.pack(fill=tk.X, pady=(0, 8))

        self.flight_section = CollapsibleSection(self, "Flight Recorder Status")
        self.flight_section.pack(fill=tk.X, pady=(0, 8))

        self.warnings_section = CollapsibleSection(self, "Warnings")
        self.warnings_section.pack(fill=tk.X, pady=(0, 8))

        self.recommendations_section = CollapsibleSection(self, "Recommendations")
        self.recommendations_section.pack(fill=tk.X, pady=(0, 8))

        self.dev_section = CollapsibleSection(self, "Developer Mode", start_expanded=False)
        # Only packed when Settings().developer_mode is True — see refresh_developer_mode()

        self.reset()
        self.refresh_flight_recorder_status()

    # ── Reset ─────────────────────────────────────────────────────────────
    def reset(self) -> None:
        self._warning_count = 0
        for section, placeholder in (
            (self.discovery_section, "No discovery data yet — start a run."),
            (self.capability_section, "No capability data yet — start a run."),
            (self.warnings_section, "No warnings."),
            (self.recommendations_section, "No recommendations."),
        ):
            section.clear()
            section.set_badge("")
            tk.Label(section.body, text=placeholder, font=_LBL_FONT,
                      bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED).pack(
                anchor="w"
            )
        self.dev_section.clear()
        self.dev_section.pack_forget()

    # ── Discovery Summary (from WebsiteBlueprint, available mid-run) ──────
    def update_blueprint(self, blueprint) -> None:
        if blueprint is None:
            return
        self.discovery_section.clear()
        self.discovery_section.set_badge(f"{len(blueprint.components)} components")

        _kv(self.discovery_section.body, "URL", blueprint.url or "—")
        _kv(self.discovery_section.body, "Title", blueprint.title or "—")
        _kv(self.discovery_section.body, "Variants discovered", str(len(blueprint.variants)))
        _kv(self.discovery_section.body, "Components discovered", str(len(blueprint.components)))

        if blueprint.framework is not None:
            frameworks = ", ".join(getattr(blueprint.framework, "frameworks", []) or []) or "none detected"
            _kv(self.discovery_section.body, "Frameworks", frameworks)

        if blueprint.region is not None:
            _kv(self.discovery_section.body, "Configurator region", str(
                getattr(blueprint.region, "configurator_region", "—")
            ))

        if blueprint.runtime_api and blueprint.runtime_api.present:
            _kv(self.discovery_section.body, "Runtime API", blueprint.runtime_api.global_name or "detected")

        kinds: dict[str, int] = {}
        for c in blueprint.components:
            kinds[c.kind] = kinds.get(c.kind, 0) + 1
        if kinds:
            tk.Label(
                self.discovery_section.body, text="Component kinds:",
                font=_LBL_FONT, anchor="w", bg=Theme.CARD_BG, fg=Theme.TEXT,
            ).pack(fill=tk.X, pady=(6, 0))
            for kind, count in sorted(kinds.items(), key=lambda kv: -kv[1]):
                _kv(self.discovery_section.body, f"  {kind}", str(count))

    # ── Capability Summary (from ExecutionPlan) ────────────────────────────
    def update_plan(self, plan) -> None:
        if plan is None:
            return
        self.capability_section.clear()
        matrix = plan.capability_matrix or []
        supported = [e for e in matrix if e.supported]
        self.capability_section.set_badge(f"{len(supported)}/{len(matrix)} supported")

        _kv(self.capability_section.body, "Capabilities total", str(len(matrix)))
        _kv(self.capability_section.body, "Supported", str(len(supported)))
        _kv(self.capability_section.body, "Unsupported", str(len(matrix) - len(supported)))
        _kv(self.capability_section.body, "Est. checks/variant", str(plan.estimated_checks))
        _kv(self.capability_section.body, "Est. seconds/variant", f"{plan.estimated_seconds:.1f}s")

        unsupported = [e for e in matrix if not e.supported]
        if unsupported:
            tk.Label(
                self.capability_section.body, text="Unsupported capabilities:",
                font=_LBL_FONT, anchor="w", bg=Theme.CARD_BG, fg=Theme.TEXT,
            ).pack(fill=tk.X, pady=(6, 0))
            for e in unsupported:
                _kv(self.capability_section.body, f"  {e.capability}", e.reason or "—")

    def update_self_evaluation(self, evaluation: dict) -> None:
        """Authoritative post-run refinement — reports.self_evaluation.evaluate()."""
        if not evaluation:
            return
        cap = evaluation.get("capability")
        if cap:
            _kv(self.capability_section.body, "Plugin coverage",
                f"{cap.get('plugin_coverage', 0) * 100:.0f}%")
            never_run = cap.get("supported_but_never_executed") or []
            if never_run:
                _kv(self.capability_section.body, "Supported but never executed",
                    ", ".join(never_run))

        disc = evaluation.get("discovery")
        if disc:
            _kv(self.discovery_section.body, "Avg. confidence", f"{disc.get('avg_confidence', 0):.2f}")
            by_source = disc.get("by_source") or {}
            if by_source:
                _kv(self.discovery_section.body, "By source",
                    ", ".join(f"{k}={v}" for k, v in by_source.items()))

        # Recommendations
        recs = evaluation.get("recommendations") or []
        self._render_recommendations(recs)

        # Warnings from quality flags
        quality = evaluation.get("quality") or {}
        fp = quality.get("false_positive_candidates") or []
        if fp:
            self.warnings_section.clear()
            self.warnings_section.set_badge(str(len(fp)))
            for c in fp:
                _kv(self.warnings_section.body,
                    f"Low-confidence: {c['kind']}",
                    f"conf={c['confidence']} FAILed validation")

    # ── Warnings (from VariantResult) ──────────────────────────────────────
    def update_warnings(self, results) -> None:
        if not results:
            return
        warnings = []
        for r in results:
            if r.error:
                warnings.append((r.variant_name, r.error))
            for msg in (r.js_errors or []):
                warnings.append((r.variant_name, f"JS error: {msg}"))
            # FOVE reconciliation findings (plugins/base.py fold_reconciliation())
            # land as extra check entries, not on .error/.js_errors — surface
            # them here too, or they're invisible outside the report files.
            for module_name, mod in (r.modules or {}).items():
                for check in (mod or {}).get("checks", []) or []:
                    if isinstance(check, dict) and check.get("status") == "WARNING":
                        label = f"{module_name}: {check.get('name', '')}"
                        warnings.append((r.variant_name, f"{label} — {check.get('reason', '')}"))

        if not warnings:
            return
        self.warnings_section.clear()
        self._warning_count = len(warnings)
        self.warnings_section.set_badge(str(self._warning_count))
        for variant, msg in warnings:
            _kv(self.warnings_section.body, variant, msg)

    # ── Functional Outcome regressions (engines/functional_outcome) ───────
    def update_functional_outcome(self, fove_section: dict) -> None:
        """Appends confirmed cross-run regression findings to the same
        Warnings section update_warnings() already populated — never
        clears it, since this is always called after update_warnings()
        in the run lifecycle (see gui/app.py._generate_reports()) and
        must not wipe the rows already rendered there."""
        if not fove_section:
            return
        try:
            from engines.functional_outcome.confidence import DEFECT_CONFIRMED
            regressions = (fove_section.get("regression_intelligence") or {}).get("regressions") or []
            confirmed = [f for f in regressions
                         if (f.get("confidence_result") or {}).get("verdict") == DEFECT_CONFIRMED]
            if not confirmed:
                return

            if self._warning_count == 0:
                self.warnings_section.clear()
            self._warning_count += len(confirmed)
            self.warnings_section.set_badge(str(self._warning_count))
            for f in confirmed:
                msg = (f"{f.get('capability_kind', '?')} regressed: "
                       f"{f.get('prior_status', '?')} → {f.get('current_status', '?')} "
                       f"(vs run {f.get('prior_run_id', '?')})")
                _kv(self.warnings_section.body, f.get("variant", "?"), msg)
        except Exception:
            pass

    def _render_recommendations(self, recs: list) -> None:
        self.recommendations_section.clear()
        self.recommendations_section.set_badge(str(len(recs)) if recs else "")
        if not recs:
            tk.Label(
                self.recommendations_section.body, text="No recommendations.",
                font=_LBL_FONT, bg=Theme.CARD_BG, fg=Theme.TEXT_MUTED,
            ).pack(anchor="w")
            return
        for text in recs:
            tk.Label(
                self.recommendations_section.body, text=f"•  {text}",
                font=_LBL_FONT, anchor="w", justify=tk.LEFT, wraplength=300,
                bg=Theme.CARD_BG, fg=Theme.TEXT,
            ).pack(fill=tk.X, pady=2, anchor="w")

    # ── Flight Recorder Status (config only — no live counters exist) ─────
    def refresh_flight_recorder_status(self) -> None:
        from config.settings import Settings
        enabled = Settings().flight_recorder_enabled

        self.flight_section.clear()
        self.flight_section.set_badge("ON" if enabled else "OFF")
        _kv(self.flight_section.body, "Status", "Enabled" if enabled else "Disabled (default)")

        if enabled:
            make_button(
                self.flight_section.body, text="Open Snapshots Folder",
                command=self._open_snapshots_folder,
                variant="secondary", font=_LBL_FONT,
            ).pack(anchor="w", pady=(6, 0))

    def _open_snapshots_folder(self) -> None:
        if not self._open_path:
            return
        from diagnostics.storage import snapshots_root
        self._open_path(snapshots_root())

    # ── Developer Mode (existing reports.developer_mode.render_text) ──────
    def refresh_developer_mode(self, blueprint, plan) -> None:
        from config.settings import Settings
        if not bool(Settings().developer_mode):
            self.dev_section.pack_forget()
            return

        from reports.developer_mode import render_text
        text = render_text(blueprint, plan)

        self.dev_section.clear()
        if not self.dev_section.winfo_ismapped():
            self.dev_section.pack(fill=tk.X, pady=(0, 8))
        box = tk.Text(
            self.dev_section.body, height=16,
            font=_MONO_FONT, wrap="none",
            relief=tk.FLAT, borderwidth=0,
            padx=10, pady=6,
            bg=Theme.CARD_BG, fg=Theme.TEXT,
        )
        box.pack(fill=tk.BOTH, expand=True)
        box.insert("1.0", text)
        box.configure(state="disabled")
