"""
engines/baseline_comparison/findings.py -- BaselineComparisonReport, the
single output dataclass for this package (mirrors engines/
historical_intelligence/findings.py::HistoricalIntelligenceReport: one
flat report dataclass with List[Dict[str, Any]] detail fields, rather
than a pool of typed per-item Finding objects like engines/ai_assisted
or engines/rca -- this package produces one fixed-shape comparison
report per assess() call, not an open-ended set of independent findings).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List

MODE_CREATE = "create"
MODE_COMPARE = "compare"

# Closed status vocabulary -- what assess() actually did.
STATUS_BASELINE_CREATED = "baseline_created"   # mode="create": snapshot saved
STATUS_NO_BASELINE = "no_baseline"             # mode="compare": nothing saved yet for this identity
STATUS_COMPARED = "compared"                   # mode="compare": a saved baseline was diffed
STATUS_ERROR = "error"                         # assess() caught its own exception


@dataclass
class BaselineComparisonReport:
    """The full output of one BaselineComparisonAssessor.assess() call.

    `identity_url` is the normalized configurator identity (engines.
    historical_intelligence.loader.normalize_url) this report is about --
    the same identity key baselines are stored and looked up under.

    `status` is always one of the STATUS_* constants above -- never a
    bare bool -- so a "no baseline exists yet" run reads as visibly
    different from "compared, zero changes found" rather than both
    collapsing to an empty-looking report (this project's "never report
    PASS/clean simply because something was never discovered" discipline,
    applied to comparison rather than validation).

    The `*_added`/`*_removed`/`*_modified`/`count_deltas`/`kinds_added`/
    `kinds_removed` fields are only ever populated when status is
    STATUS_COMPARED; they stay at their empty defaults for create/
    no_baseline/error, which is the honest shape (there is nothing to
    diff yet in those cases, not a diff that happened to find nothing).

    `variants_modified`/`components_modified` are the entity-level "same
    item, changed properties" dimension -- each entry names the exact
    item (`variant`/`label` + `kind`) and lists every changed field as
    {"field", "previous", "current"}, the literal old and new value, per
    engines.baseline_comparison.comparator._field_diff(). Deliberately
    separate from `*_added`/`*_removed` (an item present on only one
    side) rather than folded together, so a report consumer can always
    tell "this appeared/disappeared" apart from "this was here the whole
    time but changed" without inspecting field contents.

    `variants_renamed`/`components_renamed` are a third, still-separate
    dimension: a pair the comparator's rename matching judged, with
    sufficient confidence, to be the SAME entity under a new name rather
    than an unrelated add+remove. Each entry carries `previous_label`/
    `current_label`, a `confidence` score, and `matched_on` (which stable
    signal won -- "selectors"/"sample_attrs"/"evidence"/"variant_map";
    there is no label-only match, per engines.baseline_comparison.
    comparator.match_component_renames()/match_variant_renames() -- a pair
    with no stable identity signal is never classified as a rename, no
    matter how similar its names look). A matched pair is removed from
    `*_added`/`*_removed` by compare() itself, so it never double-counts
    across dimensions.
    """

    identity_url: str
    mode: str
    status: str
    baseline_timestamp: str = ""
    current_timestamp: str = ""
    variants_added: List[str] = field(default_factory=list)
    variants_removed: List[str] = field(default_factory=list)
    variants_modified: List[Dict[str, Any]] = field(default_factory=list)
    variants_renamed: List[Dict[str, Any]] = field(default_factory=list)
    components_added: List[Dict[str, Any]] = field(default_factory=list)
    components_removed: List[Dict[str, Any]] = field(default_factory=list)
    components_modified: List[Dict[str, Any]] = field(default_factory=list)
    components_renamed: List[Dict[str, Any]] = field(default_factory=list)
    count_deltas: List[Dict[str, Any]] = field(default_factory=list)
    kinds_added: List[str] = field(default_factory=list)
    kinds_removed: List[str] = field(default_factory=list)
    runtime_api_changes: List[str] = field(default_factory=list)
    structural_notes: List[str] = field(default_factory=list)
    generated_at: str = field(default_factory=lambda: datetime.now().isoformat())

    def has_changes(self) -> bool:
        """True only when status is STATUS_COMPARED and at least one
        concrete difference was found -- used by report renderers to
        decide whether this section should still show even though there
        is nothing to enumerate (e.g. status is STATUS_COMPARED with a
        genuinely unchanged site)."""
        return bool(
            self.variants_added or self.variants_removed or self.variants_modified or self.variants_renamed
            or self.components_added or self.components_removed or self.components_modified or self.components_renamed
            or self.count_deltas or self.kinds_added or self.kinds_removed
            or self.runtime_api_changes
        )

    def counts(self) -> Dict[str, int]:
        """Compact Added/Removed/Modified/Renamed totals across variants
        and components combined -- computed on demand from the same
        fields has_changes()/summary() already read, so it can never
        drift out of sync with them. Feeds the GUI's summary dashboard
        (gui.widgets.stat_card.StatCard row) and the equivalent HTML/
        Insights summary line."""
        return {
            "added": len(self.variants_added) + len(self.components_added),
            "removed": len(self.variants_removed) + len(self.components_removed),
            "modified": len(self.variants_modified) + len(self.components_modified),
            "renamed": len(self.variants_renamed) + len(self.components_renamed),
        }

    def grouped_by_category(self) -> Dict[str, Dict[str, list]]:
        """Every entity-level dimension grouped by discovered category --
        "variants" plus whatever component `kind` strings this run
        actually produced (colors/accessories/capabilities/anything,
        never a hardcoded catalog, per CLAUDE.md's "never assume feature
        names" rule), each with its own added/removed/modified/renamed
        lists. Built once here so every renderer (GUI page, Insights
        page, HTML report) shows one category heading with all four
        dimensions inside it, instead of four separately-ordered flat
        lists spanning every category at once. A category with nothing
        to show is simply absent, never an empty heading."""
        groups: Dict[str, Dict[str, list]] = {}

        def _bucket(category: str) -> Dict[str, list]:
            return groups.setdefault(category, {"added": [], "removed": [], "modified": [], "renamed": []})

        if self.variants_added or self.variants_removed or self.variants_modified or self.variants_renamed:
            bucket = _bucket("variants")
            bucket["added"] = list(self.variants_added)
            bucket["removed"] = list(self.variants_removed)
            bucket["modified"] = list(self.variants_modified)
            bucket["renamed"] = list(self.variants_renamed)

        for component in self.components_added:
            _bucket(component.get("kind", "unknown"))["added"].append(component)
        for component in self.components_removed:
            _bucket(component.get("kind", "unknown"))["removed"].append(component)
        for component in self.components_modified:
            _bucket(component.get("kind", "unknown"))["modified"].append(component)
        for component in self.components_renamed:
            _bucket(component.get("kind", "unknown"))["renamed"].append(component)

        if self.runtime_api_changes:
            groups["runtime_api"] = {"changes": list(self.runtime_api_changes)}

        return groups

    def summary(self) -> str:
        """One human-readable sentence -- computed on demand from the
        current field values rather than stored, so it can never drift
        out of sync with them."""
        if self.status == STATUS_BASELINE_CREATED:
            return f"Baseline created for {self.identity_url or 'this configurator'}."
        if self.status == STATUS_NO_BASELINE:
            return (
                f"No saved baseline found for {self.identity_url or 'this configurator'} -- "
                "run with mode=\"create\" first."
            )
        if self.status == STATUS_ERROR:
            reason = self.structural_notes[0] if self.structural_notes else "unknown error"
            return f"Baseline comparison could not complete: {reason}"

        if not self.has_changes():
            return f"No structural differences found versus the saved baseline for {self.identity_url or 'this configurator'}."

        parts = []
        if self.variants_added or self.variants_removed or self.variants_modified or self.variants_renamed:
            parts.append(
                f"{len(self.variants_added)} variant(s) added, {len(self.variants_removed)} removed, "
                f"{len(self.variants_modified)} modified, {len(self.variants_renamed)} renamed"
            )
        if self.components_added or self.components_removed or self.components_modified or self.components_renamed:
            parts.append(
                f"{len(self.components_added)} component(s) added, {len(self.components_removed)} removed, "
                f"{len(self.components_modified)} modified, {len(self.components_renamed)} renamed"
            )
        if self.kinds_added or self.kinds_removed:
            parts.append(f"{len(self.kinds_added)} new kind(s), {len(self.kinds_removed)} kind(s) disappeared")
        if self.count_deltas:
            parts.append(f"{len(self.count_deltas)} kind(s) with a count change")
        if self.runtime_api_changes:
            parts.append(f"{len(self.runtime_api_changes)} runtime API change(s)")
        return "; ".join(parts) + "."

    def to_dict(self) -> Dict[str, Any]:
        return {
            "identity_url": self.identity_url,
            "mode": self.mode,
            "status": self.status,
            "baseline_timestamp": self.baseline_timestamp,
            "current_timestamp": self.current_timestamp,
            "has_changes": self.has_changes(),
            "summary": self.summary(),
            "counts": self.counts(),
            "variants_added": self.variants_added,
            "variants_removed": self.variants_removed,
            "variants_modified": self.variants_modified,
            "variants_renamed": self.variants_renamed,
            "components_added": self.components_added,
            "components_removed": self.components_removed,
            "components_modified": self.components_modified,
            "components_renamed": self.components_renamed,
            "count_deltas": self.count_deltas,
            "kinds_added": self.kinds_added,
            "kinds_removed": self.kinds_removed,
            "runtime_api_changes": self.runtime_api_changes,
            "structural_notes": self.structural_notes,
            "generated_at": self.generated_at,
            "grouped_by_category": self.grouped_by_category(),
        }
