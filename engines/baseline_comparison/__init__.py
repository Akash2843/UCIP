"""
engines/baseline_comparison/ -- Baseline Data Comparison (optional
post-processing engine).

UCIP already discovers a configurator's WebsiteBlueprint (variants,
components, runtime API surface) on every run. This package adds an
opt-in way to snapshot that discovery output as a named "baseline" and,
on a later run, diff the newly-discovered blueprint against it -- so a
site's structural drift (a color added, an accessory removed, a
capability that disappeared, ...) becomes a visible, reported fact
instead of something only noticed by accident.

Mirrors the shape every sibling package under engines/ already uses
(engines/ai_assisted/, engines/rca/, engines/historical_intelligence/):
a facade class with one public method, pure functions doing the actual
work, a dataclass output vocabulary with to_dict(), never raises.

Layout
------
storage.py     Persists/loads a saved baseline as JSON under
               Settings.baselines_dir, one file per normalized
               configurator identity (reuses engines.historical_
               intelligence.loader.normalize_url -- the same identity
               key that package already established, not a second
               competing notion of "which site is this").
comparator.py  Pure diff functions over two WebsiteBlueprint.to_dict()
               -shaped dicts (baseline vs current). Every collection is
               compared entity-by-entity, never as a bare count: which
               named item was added, which was removed, and -- for an
               item present on both sides -- exactly which of its own
               discovered properties changed, with the literal previous
               and current value for each. Never inspects a live
               WebsiteBlueprint/Component object directly and never
               imports Selenium/discovery -- exactly like ai_assisted/
               rca operate on already-serialized report dicts, not live
               objects.
findings.py    BaselineComparisonReport -- the single output dataclass.
assessor.py    BaselineComparisonAssessor, the single public facade
               ("create" a new baseline from the current blueprint, or
               "compare" the current blueprint against the saved one).

What this package deliberately does NOT do
--------------------------------------------
- Never re-runs or duplicates discovery -- it only ever consumes a
  WebsiteBlueprint that discovery already produced this run.
- Never sets, upgrades, or downgrades any module's PASS/FAIL/WARNING/
  SKIP status, and never touches MSIL/NEXA execution flow, validators,
  plugins, or AI layers -- read-only synthesis over an already-complete
  blueprint, exactly like ai_assisted/rca are read-only over an
  already-complete run's evidence.
- Never assumes a fixed vocabulary of "colors"/"variants"/"accessories"
  -- component kinds are diffed generically by whatever kind strings
  discovery actually produced, per CLAUDE.md's "never assume feature
  names" rule. The category names in this package's own docs (color,
  variant, accessory, capability, UI component) are illustrative
  outcomes of that generic diff, not hardcoded categories.
- Never mutates WebsiteBlueprint/Component/VariantResult, and never
  imports from discovery/runner/plugins/validators -- only from
  discovery.blueprint's already-public to_dict() output shape and
  engines.historical_intelligence.loader's identity helper.

Disabled by default (config/config.json's "baseline_comparison.enabled",
config/settings.py's Settings.baseline_comparison_enabled) -- when off,
gui/app.py's and launcher.py's _compute_report_sections() never import
this package at all, and ReportSections.baseline_comparison stays None
(the key is omitted entirely from the JSON report, not null), matching
the exact "disabled restores the exact pre-integration report shape"
contract ai_assisted_validation_enabled/root_cause_analysis_enabled
already document.
"""
