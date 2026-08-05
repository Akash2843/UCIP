"""
config/settings.py — Singleton configuration manager.

Loads config.json exactly once per process.  Every module that
needs a setting imports the singleton:

    from config.settings import Settings
    cfg = Settings()
    print(cfg.timeout)        # 30
    print(cfg.url)            # https://...

Live editing via the GUI Settings Dialog calls:
    cfg.set("debug_mode", True)
    cfg.save()
    cfg.reload()              # no restart needed
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional


class Settings:
    """Thread-safe singleton that owns config.json I/O."""

    _instance: Optional["Settings"] = None
    _lock = threading.Lock()
    _config: Dict[str, Any] = {}
    _config_path: Path = Path(__file__).parent / "config.json"

    # ── Singleton construction ─────────────────────────────────────────────
    def __new__(cls) -> "Settings":
        with cls._lock:
            if cls._instance is None:
                inst = super().__new__(cls)
                inst._initialized = False
                cls._instance = inst
        return cls._instance

    def __init__(self) -> None:
        if self._initialized:
            return
        self._initialized = True
        self._load()

    # ── Persistence ───────────────────────────────────────────────────────
    def _load(self) -> None:
        with open(self._config_path, "r", encoding="utf-8") as fh:
            self._config = json.load(fh)

    def reload(self) -> None:
        """Re-read config.json from disk (no process restart required)."""
        with self._lock:
            self._load()

    def save(self) -> None:
        """Write in-memory config back to config.json."""
        with self._lock:
            with open(self._config_path, "w", encoding="utf-8") as fh:
                json.dump(self._config, fh, indent=2)

    # ── Generic dot-notation accessors ───────────────────────────────────
    def get(self, key: str, default: Any = None) -> Any:
        """Read a key using dot notation, e.g. 'logging.level'."""
        keys = key.split(".")
        node: Any = self._config
        for k in keys:
            if not isinstance(node, dict) or k not in node:
                return default
            node = node[k]
        return node

    def set(self, key: str, value: Any) -> None:
        """Write a key using dot notation without touching disk."""
        keys = key.split(".")
        with self._lock:
            node: Any = self._config
            for k in keys[:-1]:
                node = node.setdefault(k, {})
            node[keys[-1]] = value

    def as_dict(self) -> Dict[str, Any]:
        """Return a shallow copy of the full config dict."""
        return dict(self._config)

    # ── Configurator URL ──────────────────────────────────────────────────
    # No hardcoded vehicle/manufacturer catalog — MCAP discovers everything
    # about a configurator from the URL itself. `url` is just "last used",
    # kept so relaunching pre-fills the GUI's URL field.
    @property
    def url(self) -> str:
        return self.get("url", "")

    def set_url(self, url: str, persist: bool = True) -> None:
        self.set("url", url)
        if persist:
            self.save()

    # ── Browser ───────────────────────────────────────────────────────────
    @property
    def browser(self) -> str:
        return self.get("browser", "chrome")

    @property
    def headless(self) -> bool:
        return bool(self.get("headless", False))

    @property
    def window_size(self) -> str:
        """'maximize' or 'WxH' string, e.g. '1920x1080'."""
        return self.get("window_size", "maximize")

    @property
    def chrome_options_dict(self) -> Dict[str, Any]:
        return self.get("chrome_options", {})

    # ── Timing ────────────────────────────────────────────────────────────
    @property
    def timeout(self) -> int:
        return int(self.get("timeout", 30))

    @property
    def animation_wait(self) -> float:
        return float(self.get("animation_wait", 2.5))

    @property
    def retry_count(self) -> int:
        return int(self.get("retry_count", 3))

    # ── Parallelism ───────────────────────────────────────────────────────
    @property
    def parallel_browsers(self) -> int:
        return int(self.get("parallel_browsers", 1))

    @property
    def max_workers(self) -> int:
        """Hard ceiling on parallel_browsers — ParallelRunner clamps its
        actual worker count to this value and logs a warning when a
        requested count is reduced. Previously defined but never read by
        any runner (config cleanup, 2026); now the one real concurrency
        cap in the platform."""
        return int(self.get("execution.max_workers", 4))

    @property
    def variant_timeout(self) -> int:
        return int(self.get("execution.variant_timeout", 600))

    @property
    def debug_variant_limit(self) -> int:
        """When debug_mode is True, only this many variants are run."""
        return int(self.get("execution.debug_variant_limit", 1))

    # ── Debug / Feature flags ─────────────────────────────────────────────
    @property
    def debug_mode(self) -> bool:
        return bool(self.get("debug_mode", False))

    @property
    def developer_mode(self) -> bool:
        """Developer Mode (spec): dump every discovery/planning artifact
        after a run. Production Mode (default False) keeps output minimal:
        progress, PASS/FAIL, reports, logs."""
        return bool(self.get("developer_mode", False))

    @property
    def performance_logging_enabled(self) -> bool:
        return bool(self.get("performance_logging.enabled", False))

    @property
    def selenium_verbose(self) -> bool:
        return bool(self.get("performance_logging.selenium_verbose", False))

    @property
    def perf_log_types(self) -> List[str]:
        return self.get("performance_logging.enable_log_types", ["browser"])

    # ── On-failure behaviour ──────────────────────────────────────────────
    @property
    def dom_snapshot_on_failure(self) -> bool:
        return bool(self.get("on_failure.dom_snapshot", True))

    @property
    def browser_console_dump_on_failure(self) -> bool:
        return bool(self.get("on_failure.browser_console_dump", True))

    @property
    def continue_on_failure(self) -> bool:
        return bool(self.get("on_failure.continue_on_failure", True))

    # ── Modules ───────────────────────────────────────────────────────────
    # Optional advanced override: disable a discovered capability by kind
    # name without touching code. Defaults to enabled for anything not
    # listed, so new plugin kinds work with no config changes required.
    @property
    def modules(self) -> Dict[str, bool]:
        return self.get("modules", {})

    def is_module_enabled(self, name: str) -> bool:
        return bool(self.modules.get(name, True))

    # ── Logging ───────────────────────────────────────────────────────────
    @property
    def log_level(self) -> str:
        return self.get("logging.level", "INFO")

    @property
    def log_to_console(self) -> bool:
        return bool(self.get("logging.console", True))

    @property
    def log_to_file(self) -> bool:
        return bool(self.get("logging.file", True))

    @property
    def log_max_bytes(self) -> int:
        return int(self.get("logging.max_bytes", 10_485_760))

    @property
    def log_backup_count(self) -> int:
        return int(self.get("logging.backup_count", 5))

    # ── Reports ───────────────────────────────────────────────────────────
    @property
    def report_html(self) -> bool:
        return bool(self.get("reports.html", True))

    @property
    def report_json(self) -> bool:
        return bool(self.get("reports.json", True))

    @property
    def open_on_complete(self) -> bool:
        return bool(self.get("reports.open_on_complete", False))

    @property
    def include_system_info(self) -> bool:
        return bool(self.get("reports.include_system_info", True))

    @property
    def include_js_errors(self) -> bool:
        return bool(self.get("reports.include_js_errors", True))

    # ── Directory paths ───────────────────────────────────────────────────
    @property
    def project_root(self) -> Path:
        return Path(__file__).parent.parent

    @property
    def reports_dir(self) -> Path:
        p = self.project_root / "reports"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def logs_dir(self) -> Path:
        p = self.project_root / "logs"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def assets_dir(self) -> Path:
        return self.project_root / "assets"

    @property
    def templates_dir(self) -> Path:
        p = self.project_root / "reports" / "templates"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def cache_dir(self) -> Path:
        p = self.project_root / "cache" / "blueprints"
        p.mkdir(parents=True, exist_ok=True)
        return p

    # ── Learning Mode (opt-in blueprint cache/reuse) ──────────────────────
    @property
    def learning_mode_enabled(self) -> bool:
        return bool(self.get("learning_mode.enabled", False))

    @property
    def learning_mode_max_age_hours(self) -> float:
        return float(self.get("learning_mode.max_age_hours", 24))

    # ── Functional Outcome reconciliation (Step 5) ─────────────────────────
    @property
    def functional_outcome_reconciliation_enabled(self) -> bool:
        """Whether a FOVE finding may fold into a plugin's reported result
        as an additional FAIL/WARNING check. Independent of
        functional_outcome.enabled (which only controls whether FOVE
        probes and observes at all — reconciliation can stay off
        indefinitely while probing continues in pure-observation mode).
        Disabled by default; enable only after a live dual-run comparison
        against a real site confirms no unexpected regressions."""
        return bool(self.get("functional_outcome.reconciliation_enabled", False))

    # ── Accessories native presentation (additive, accessories-only) ──────
    @property
    def accessories_camera_alignment_enabled(self) -> bool:
        """Whether AccessoriesPage resolves each added accessory's own
        part ID via ONE3D.getAccData() and hands it to
        ONE3D.setAccessorieCamera() — the same native mechanism the
        production site's own accessory-focus interaction uses — before
        capturing any failure screenshot, then calls
        ONE3D.exitAccessoriesView() to restore a clean baseline
        afterward. Shipped ON by default as of 2026-07-20 (see
        config.json's own _comment for the evidence trail); the `False`
        below is only the fallback if the key is ever absent from
        config.json, and remains available as an explicit rollback
        switch. Read only by pages/accessories_page.py — no other kind,
        FOVE, or discovery layer consults this flag."""
        return bool(self.get("accessories.camera_alignment_enabled", False))

    # ── Runtime API check generation ──────────────────────────────────────
    @property
    def runtime_api_require_corroboration(self) -> bool:
        """A toggle's paired state-getter flipping alone no longer proves
        the action worked once this is True — some evidence channel other
        than api_state must also corroborate it. Disabled by default
        (preserves today's exact behavior); enable only after a live
        dual-run comparison against a real site confirms no unexpected
        regressions on the existing regression baseline."""
        return bool(self.get("runtime_api.require_corroboration", False))

    # ── AI Assisted Validation integration (Phase 3, 2026-07-24) ───────────
    @property
    def ai_assisted_validation_enabled(self) -> bool:
        """Whether reports/json_reporter.py folds engines.ai_assisted.
        AIAssessor's cross-source anomaly findings into the primary JSON
        report as a new "ai_assessment" section, and whether gui/app.py
        pushes the same assessment to the GUI Insights page's AI Assisted
        Findings section. Enabled by default: AIAssessor's findings never
        set, upgrade, or downgrade any module's PASS/FAIL/WARNING/SKIP
        status — this layer is read-only synthesis over an already-complete
        run's evidence, so leaving it on cannot regress any existing
        outcome. Disabled restores the exact pre-integration report shape
        (the "ai_assessment" key is omitted entirely, not null) and the GUI
        section stays hidden. The standalone tools/ai_assisted_validate.py
        CLI tool is unaffected either way — it never reads this flag."""
        return bool(self.get("ai_assisted_validation.enabled", True))

    # ── Root Cause Analysis integration (Phase 4, 2026-07-24) ──────────────
    @property
    def root_cause_analysis_enabled(self) -> bool:
        """Whether reports/json_reporter.py folds engines.rca.RCAAssessor's
        correlation findings into the primary JSON report as a new
        "root_cause_analysis" section, and whether gui/app.py pushes the
        same assessment to the GUI Insights page's Root Cause Analysis
        section. Enabled by default: RCAAssessor's findings never set,
        upgrade, or downgrade any module's PASS/FAIL/WARNING/SKIP status,
        never re-judge a FOVE/AI-Assisted verdict, and never invent a
        category without a cited evidence_ref — this layer is read-only
        synthesis over an already-complete run's evidence, so leaving it
        on cannot regress any existing outcome. Disabled restores the
        exact pre-integration report shape (the "root_cause_analysis" key
        is omitted entirely, not null) and the GUI section stays hidden."""
        return bool(self.get("root_cause_analysis.enabled", True))

    # ── Historical Intelligence (Phase 5, 2026-07-25) ──────────────────────
    @property
    def historical_intelligence_enabled(self) -> bool:
        """Whether the Historical Intelligence GUI page (cross-run trend
        analysis over reports already written to reports_dir) is active.
        Unlike ai_assisted_validation_enabled/root_cause_analysis_enabled,
        this layer is NOT folded into reports/json_reporter.py's payload —
        it is a standalone, on-demand subsystem (engines/historical_
        intelligence/) that reads already-completed report_*.json files
        after the fact; it never inspects live Selenium evidence and never
        re-derives AI-Assisted/RCA findings, only reads them as input.
        Enabled by default: purely read-only analysis over historical
        files, so it cannot regress any existing run's outcome. Disabled
        replaces the page's content with a disabled notice and skips the
        on-demand scan; the nav entry itself stays visible."""
        return bool(self.get("historical_intelligence.enabled", True))

    # ── Flight Recorder / Discovery confirmation flags (Phase 7, 2026-07-25) ─
    # Added during the configuration audit: these 6 keys were already read
    # via raw Settings().get("flight_recorder...")/Settings().get("discovery...")
    # dotted-string calls at 9 call sites, with no corresponding typed
    # property, unlike every other config section. Added here and migrated
    # every call site OUTSIDE the frozen manufacturer-adapter boundary (discovery/
    # component_classifier.py, gui/panels/right_panel.py, gui/pages/
    # settings_page.py, reports/unknown_components.py). Two call sites
    # inside runner/browser_manager.py (frozen — "execution flow" per
    # CLAUDE.md) and one in utils/logger.py (frozen-adjacent, conservatively
    # left untouched per the same reasoning applied during this phase's
    # code-quality pass) intentionally keep reading the raw key directly —
    # not an oversight, see docs/PHASE_7_DOCUMENTATION_AND_PRODUCTION_
    # FREEZE_PROPOSAL.md's Configuration Audit section.
    @property
    def flight_recorder_enabled(self) -> bool:
        """docs/FLIGHT_RECORDER_DESIGN.md — optional diagnostic snapshot
        capture. Disabled by default; costs nothing when false, never
        affects pass/fail outcomes."""
        return bool(self.get("flight_recorder.enabled", False))

    @property
    def flight_recorder_confidence_threshold(self) -> float:
        """Discovery-confidence threshold below which Flight Recorder's
        on_low_confidence trigger fires (only meaningful when
        flight_recorder_enabled is True)."""
        return float(self.get("flight_recorder.trigger.confidence_threshold", 0.5))

    @property
    def discovery_broadened_toggle_detection_enabled(self) -> bool:
        return bool(self.get("discovery.broadened_toggle_detection.enabled", False))

    @property
    def discovery_structural_capability_confirmation_enabled(self) -> bool:
        return bool(self.get("discovery.structural_capability_confirmation.enabled", False))

    @property
    def discovery_slider_interaction_confirmation_enabled(self) -> bool:
        return bool(self.get("discovery.slider_interaction_confirmation.enabled", False))

    @property
    def discovery_generic_capability_confirmation_enabled(self) -> bool:
        return bool(self.get("discovery.generic_capability_confirmation.enabled", False))

    # ── Baseline Comparison (optional post-processing engine) ──────────────
    @property
    def baseline_comparison_enabled(self) -> bool:
        """Whether engines.baseline_comparison folds an additional
        "baseline_comparison" section into the report bundle
        (reports/json_reporter.py, reports/html_reporter.py, and the GUI
        Insights page), and whether gui/app.py's/launcher.py's
        _compute_report_sections() import this package at all. Purely a
        post-processing consumer of this run's already-discovered
        WebsiteBlueprint -- never re-runs discovery, never touches the
        frozen execution flow, validators, plugins, or AI layers, never
        sets/upgrades/downgrades any module's PASS/FAIL/WARNING/SKIP
        status. Disabled by default: this is an explicit, user-chosen
        workflow (create a baseline on one run, compare against it on a
        later run), not something that should silently start writing
        files under baselines_dir on every run. Disabled restores the
        exact pre-integration report shape -- the "baseline_comparison"
        key is omitted entirely (not null)."""
        return bool(self.get("baseline_comparison.enabled", False))

    @property
    def baseline_comparison_mode(self) -> str:
        """"create" snapshots this run's WebsiteBlueprint as the new saved
        baseline for its configurator identity (overwriting any prior
        one); "compare" (the default) loads the existing saved baseline
        for that identity and diffs it against this run's blueprint. Only
        read when baseline_comparison_enabled is True. The user's
        explicit per-run choice -- e.g. via the Settings page's Baseline
        Comparison Mode field."""
        return str(self.get("baseline_comparison.mode", "compare"))

    @property
    def baselines_dir(self) -> Path:
        p = self.project_root / "baselines"
        p.mkdir(parents=True, exist_ok=True)
        return p

    # Dynamic per-run values (session ids, CSRF tokens, ...) that must
    # never surface as a false "modified" entity property -- checked by
    # exact, case-insensitive name against every top-level or nested
    # (e.g. sample_attrs.sessionId) diffed field, never a substring match
    # (which could silently swallow unrelated attributes). Ships with a
    # sensible non-empty default covering the common dynamic-value names;
    # fully overridable via config.json.
    _DEFAULT_IGNORED_FIELDS = [
        "timestamp", "sessionid", "requestid", "csrftoken", "nonce", "trackingid",
    ]

    @property
    def baseline_comparison_ignored_fields(self) -> list:
        """Field/nested-key names engines.baseline_comparison.comparator's
        modified-field diff must never surface (Enhancement 8) -- these
        never appear in components_modified/variants_modified at all, not
        merely flagged as noise. Only read when baseline_comparison_
        enabled is True (Full Validation) or by Discovery Compare's own
        always-on comparison path."""
        configured = self.get("baseline_comparison.ignored_fields", None)
        return configured if isinstance(configured, list) else list(self._DEFAULT_IGNORED_FIELDS)

    @property
    def baseline_comparison_rename_detection_enabled(self) -> bool:
        """Whether engines.baseline_comparison.comparator.compare() runs
        rename matching at all (Enhancement 3). Default True: a below-
        threshold or ambiguous case never hides anything -- it only falls
        back to today's Added/Removed -- so leaving this on cannot mask a
        real change, unlike baseline_comparison_enabled's own
        disabled-by-default side-effect concern (mode="create" writing a
        file). Set False to restore the exact pre-Enhancement-3 Added/
        Removed-only behavior if a rename match is ever suspected wrong."""
        return bool(self.get("baseline_comparison.rename_detection.enabled", True))

    @property
    def baseline_comparison_rename_confidence_threshold(self) -> float:
        """Minimum combined match score (0.0-1.0) engines.baseline_
        comparison.comparator.match_component_renames()/
        match_variant_renames() require before reporting a pair as
        Renamed rather than separate Added+Removed. Only read when
        baseline_comparison_rename_detection_enabled is True."""
        try:
            return float(self.get("baseline_comparison.rename_detection.min_confidence", 0.6))
        except (TypeError, ValueError):
            return 0.6
