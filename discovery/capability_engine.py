"""
discovery/capability_engine.py — turns a WebsiteBlueprint into a concrete,
ordered ExecutionPlan by matching each discovered Component against
plugins.registry.

Anything discovered that no plugin declares support for is collected as
`new_components` instead of silently dropped or forced to run — the engine
reports "New Component Detected — Validation Module Not Implemented" and
continues, per spec.

Phase 4: planning also emits the Capability Matrix (per capability —
verification method, discovery confidence, required plugin, supported/
unsupported with the reason) and the Plugin Compatibility Matrix (per
registered plugin — what it handles and what it matched on this
blueprint). A component whose discovery confidence is below its plugin's
declared `min_confidence` is not scheduled: it appears in the matrix as
unsupported with the exact threshold that excluded it.

Expected Outcome additions (Step 1 of the Functional Outcome roadmap):
each `CapabilityEntry` also carries `expected_outcomes` — zero or more
declared `ExpectedOutcomeEntry` records describing what "correct" means
for that capability kind, independent of how it will eventually be
evidenced. Declared here, once, per kind; nothing downstream (Verification
Engine, FOVE, Validation Plugins) is modified or consulted by this step —
this is data only. A kind absent from `EXPECTED_OUTCOMES` gets an empty
list, which callers must treat as "no outcome declared," never as an
implicit PASS — the same honest-absence discipline already used
throughout this engine (e.g. unmatched plugins, sub-threshold confidence).

Two deliberate design decisions, both validated before this code was
written (see project history, not repeated here):
  * A capability may declare MORE THAN ONE ExpectedOutcomeEntry — most
    commonly a `per_action` claim (what one selection/toggle should
    itself produce) alongside an `aggregate` claim (that distinct
    discovered options must be distinguishable from one another, only
    checkable after several actions have already run). Forcing every
    capability into exactly one shape was tried and shown to be
    insufficient for N-option capabilities (colors, environment, views,
    interior, variants) — see `n_way_distinctness` entries below.
  * `runtime_api` / `one3d_api` are deliberately ABSENT from
    `EXPECTED_OUTCOMES` — see `DYNAMICALLY_RESOLVED_KINDS`. Their checks
    don't exist until the runtime API inventory is enumerated per site,
    so their shapes can only be resolved dynamically, by
    discovery/runtime_api/test_generator.py's own toggle/getter/env
    classification, using this same ExpectedOutcomeEntry shape — not
    looked up from a static table here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

from discovery import pattern_library as pl
from discovery.blueprint import Component, WebsiteBlueprint
from plugins.registry import PluginRegistry


@dataclass
class ExpectedOutcomeEntry:
    """One declared claim about what "correct" means for a capability
    kind — pure data, never evidence, never a verdict. See the module
    docstring for why a kind may carry more than one of these.

    `shape` is one of: boolean_flag | scalar_equals | collection_membership
    | composite_multi_field | n_way_distinctness.
    `granularity` is "per_action" (evaluated from one before/after pair)
    or "aggregate" (evaluated across multiple already-run actions — the
    only granularity `n_way_distinctness` claims use).
    `target_predicate` is a short, human-readable description of what the
    observed evidence must satisfy (e.g. "equals(selected_value)",
    "contains(selected_item)") — not an executable expression; no
    predicate-evaluation logic is introduced by this step.
    `evidence_requirements` names abstract evidence CATEGORIES (e.g.
    "runtime_state", "collection_state"), never a literal channel or
    oracle name, so this table never has to change when a new evidence
    source is added later. List order MAY carry a preference (most- to
    least-preferred category) where a capability's entry says so
    explicitly in its own comment/allowed_variations — e.g. "variants"'
    per_action entry lists `runtime_state` first because an identity
    getter, where one exists, is preferred over the weaker fallback
    described in that entry's allowed_variations. Order is not
    meaningful for entries that don't say so.
    """

    shape: str
    granularity: str
    functional_outcome: str = ""
    target_predicate: str = ""
    evidence_requirements: List[str] = field(default_factory=list)
    allowed_variations: List[str] = field(default_factory=list)
    failure_conditions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "shape": self.shape,
            "granularity": self.granularity,
            "functional_outcome": self.functional_outcome,
            "target_predicate": self.target_predicate,
            "evidence_requirements": self.evidence_requirements,
            "allowed_variations": self.allowed_variations,
            "failure_conditions": self.failure_conditions,
        }


@dataclass
class CapabilityEntry:
    """One row of the Capability Matrix."""

    capability: str
    verification_method: str
    confidence: float
    required_plugin: str = ""
    supported: bool = False
    frequency: str = "per_variant"
    reason: str = ""                 # why unsupported, when it is
    expected_outcomes: List[ExpectedOutcomeEntry] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "capability": self.capability,
            "verification_method": self.verification_method,
            "confidence": round(self.confidence, 2),
            "required_plugin": self.required_plugin,
            "supported": self.supported,
            "frequency": self.frequency,
            "reason": self.reason,
            "expected_outcomes": [o.to_dict() for o in self.expected_outcomes],
        }


@dataclass
class PlanStep:
    kind: str
    component: Component
    plugin_name: str
    frequency: str = "per_variant"   # "per_variant" | "once_per_run"

    def to_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "plugin": self.plugin_name,
                "frequency": self.frequency,
                "component": self.component.to_dict()}


@dataclass
class ExecutionPlan:
    steps: List[PlanStep] = field(default_factory=list)
    new_components: List[Component] = field(default_factory=list)
    recommendations: List[str] = field(default_factory=list)
    estimated_checks: int = 0
    estimated_seconds: float = 0.0
    capability_matrix: List[CapabilityEntry] = field(default_factory=list)
    plugin_compatibility: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "steps": [s.to_dict() for s in self.steps],
            "new_components": [c.to_dict() for c in self.new_components],
            "recommendations": self.recommendations,
            "estimated_checks_per_variant": self.estimated_checks,
            "estimated_seconds_per_variant": round(self.estimated_seconds, 1),
            "capability_matrix": [e.to_dict() for e in self.capability_matrix],
            "plugin_compatibility": self.plugin_compatibility,
        }


def _kind_sort_key(kind: str) -> int:
    return pl.KIND_ORDER.index(kind) if kind in pl.KIND_ORDER else len(pl.KIND_ORDER)


def _estimate(component: Component, animation_wait: float) -> Tuple[int, float]:
    """Rough per-variant (checks, seconds) estimate, using today's known
    per-action timing constants (animation_wait, fixed settle pauses) as the
    basis — not a hard guarantee, just enough for the pre-run estimate the
    spec asks for.
    """
    kind = component.kind
    n = max(component.count, 1)

    if kind == "dom_baseline":
        return 2, 0.5
    if kind in ("colors", "colors_generic"):
        return n, n * (animation_wait + 0.5)
    if kind in ("doors", "windows", "orvm", "lights", "wheels", "hotspots", "toggle_generic"):
        return 2, 2 * (animation_wait + 1.0)
    if kind in ("views", "views_generic"):
        return 5, 5 * (animation_wait + 0.5)
    if kind in ("environment", "environment_generic"):
        return 3, 3 * (animation_wait + 3.0)
    if kind == "accessories":
        return n * 3, n * 4.0
    if kind in ("interior", "interior_generic"):
        return 3, 3 * (animation_wait + 1.0)
    if kind in ("one3d_api", "runtime_api"):
        return 20, 20 * animation_wait
    if kind == "compare":
        return 5, 15.0
    if kind in ("tabs_generic", "galleries_generic"):
        return n, n * (animation_wait + 0.5)
    if kind == "sliders_generic":
        # Keyboard-based, no idle-noise calibration wait per item —
        # cheaper than the click-based multi-channel kinds above.
        return n, n * 1.0
    return n, n * 1.0


def _method_for(component: Component) -> str:
    method = getattr(component, "verification_method", "") or ""
    if method:
        return method
    # Fallback for components restored from pre-Phase-4 caches.
    return {
        "pattern": "pattern_dom_match",
        "heuristic": "structural_heuristic",
        "runtime": "api_inventory",
        "one3d": "api_inventory",
        "adapter": "adapter_declared",
    }.get(component.source, "unknown")


# ── Expected Outcome table (Step 1) ─────────────────────────────────────────
# Declared once, per kind, using the SAME universal kind vocabulary discovery
# already produces — nothing here names a manufacturer, a vendor, or a site.
# A kind not listed here simply has no declared outcome yet (honest absence,
# not an oversight) — see DYNAMICALLY_RESOLVED_KINDS for the one kind whose
# absence means something more specific.

_NO_OBSERVABLE_EFFECT = (
    "action reported success but no required evidence category shows any change"
)

EXPECTED_OUTCOMES: Dict[str, List[ExpectedOutcomeEntry]] = {
    "doors": [
        ExpectedOutcomeEntry(
            shape="boolean_flag", granularity="per_action",
            functional_outcome="Door state becomes open",
            target_predicate="becomes(true)",
            evidence_requirements=["structural_dom", "runtime_state"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
        ),
        ExpectedOutcomeEntry(
            shape="boolean_flag", granularity="per_action",
            functional_outcome="Door state becomes closed",
            target_predicate="becomes(false)",
            evidence_requirements=["structural_dom", "runtime_state"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
        ),
    ],
    "windows": [
        ExpectedOutcomeEntry(
            shape="boolean_flag", granularity="per_action",
            functional_outcome="Window state becomes open",
            target_predicate="becomes(true)",
            evidence_requirements=["structural_dom", "runtime_state"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
        ),
        ExpectedOutcomeEntry(
            shape="boolean_flag", granularity="per_action",
            functional_outcome="Window state becomes closed",
            target_predicate="becomes(false)",
            evidence_requirements=["structural_dom", "runtime_state"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
        ),
    ],
    "orvm": [
        ExpectedOutcomeEntry(
            shape="boolean_flag", granularity="per_action",
            functional_outcome="Mirror state becomes folded",
            target_predicate="becomes(true)",
            evidence_requirements=["structural_dom", "runtime_state"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
            allowed_variations=[
                "the paired runtime-API getter for this capability is "
                "empirically unreliable on known vendor engines — it must "
                "never be trusted alone; a mismatch requires corroboration "
                "from a second evidence category before it counts as evidence "
                "of anything",
            ],
        ),
        ExpectedOutcomeEntry(
            shape="boolean_flag", granularity="per_action",
            functional_outcome="Mirror state becomes unfolded",
            target_predicate="becomes(false)",
            evidence_requirements=["structural_dom", "runtime_state"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
            allowed_variations=[
                "same known-unreliable-getter caveat as the fold action",
            ],
        ),
    ],
    "lights": [
        ExpectedOutcomeEntry(
            shape="boolean_flag", granularity="per_action",
            functional_outcome="Light state becomes on",
            target_predicate="becomes(true)",
            evidence_requirements=["structural_dom", "runtime_state"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
        ),
        ExpectedOutcomeEntry(
            shape="boolean_flag", granularity="per_action",
            functional_outcome="Light state becomes off",
            target_predicate="becomes(false)",
            evidence_requirements=["structural_dom", "runtime_state"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
        ),
    ],
    "wheels": [
        # As currently implemented (ToggleMixin-driven, same mechanism as
        # doors/windows/lights) — a state flip, not a style selection. See
        # project history: this reflects what UCIP validates today, not a
        # claim about what "wheel change" means in general.
        #
        # docs/FLIGHT_RECORDER_DESIGN.md (§15, RUNTIME_API_MISMATCH row):
        # "ORVM/WHEEL deliberately excluded — their getters are already
        # documented as unreliable and no longer checked" — the same
        # known-unreliable-getter caveat declared on "orvm" below applies
        # here too; DOORS/LIGHTS are the kinds whose getters are trusted.
        ExpectedOutcomeEntry(
            shape="boolean_flag", granularity="per_action",
            functional_outcome="Wheel control state becomes on",
            target_predicate="becomes(true)",
            evidence_requirements=["structural_dom", "runtime_state"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
            allowed_variations=[
                "the paired runtime-API getter for this capability is "
                "empirically unreliable on known vendor engines — it must "
                "never be trusted alone; a mismatch requires corroboration "
                "from a second evidence category before it counts as evidence "
                "of anything",
            ],
        ),
        ExpectedOutcomeEntry(
            shape="boolean_flag", granularity="per_action",
            functional_outcome="Wheel control state becomes off",
            target_predicate="becomes(false)",
            evidence_requirements=["structural_dom", "runtime_state"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
            allowed_variations=[
                "same known-unreliable-getter caveat as the on action",
            ],
        ),
    ],
    "hotspots": [
        # Verified against pages/hotspots_page.py: toggles hotspot-marker
        # visibility MODE — not "click one marker, reveal its content".
        ExpectedOutcomeEntry(
            shape="boolean_flag", granularity="per_action",
            functional_outcome="Hotspot mode becomes active",
            target_predicate="becomes(true)",
            evidence_requirements=["structural_dom", "runtime_state"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
        ),
        ExpectedOutcomeEntry(
            shape="boolean_flag", granularity="per_action",
            functional_outcome="Hotspot mode becomes inactive",
            target_predicate="becomes(false)",
            evidence_requirements=["structural_dom", "runtime_state"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
        ),
    ],
    "accessories": [
        ExpectedOutcomeEntry(
            shape="collection_membership", granularity="per_action",
            functional_outcome=(
                "The selected accessory becomes part of the configured vehicle"
            ),
            target_predicate="contains(selected_item)",
            evidence_requirements=["collection_state", "structural_dom"],
            failure_conditions=[
                "action reported success but the collection state does not "
                "gain the selected item",
            ],
            allowed_variations=[
                "adding one accessory may trigger a conflict rule that "
                "removes a different, incompatible accessory — a reported "
                "side effect, not a failure of this outcome",
            ],
        ),
        ExpectedOutcomeEntry(
            shape="collection_membership", granularity="per_action",
            functional_outcome=(
                "The selected accessory is no longer part of the configured vehicle"
            ),
            target_predicate="not_contains(selected_item)",
            evidence_requirements=["collection_state", "structural_dom"],
            failure_conditions=[
                "action reported success but the collection state still "
                "contains the selected item",
            ],
            allowed_variations=[
                "removal may restore a factory-default item as a side "
                "effect — an appearance, not a failure, unless the restored "
                "item is itself a catalog item the UI denies adding",
            ],
        ),
    ],
    "colors": [
        ExpectedOutcomeEntry(
            shape="scalar_equals", granularity="per_action",
            functional_outcome="Vehicle color equals the selected color",
            target_predicate="equals(selected_value)",
            evidence_requirements=["runtime_state", "render_presence", "structural_dom"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
            allowed_variations=["a brief transition/fade before the color settles"],
        ),
        ExpectedOutcomeEntry(
            shape="n_way_distinctness", granularity="aggregate",
            functional_outcome=(
                "Every discovered color option produces a state "
                "distinguishable from every other"
            ),
            target_predicate="all_pairs_distinguishable",
            evidence_requirements=["render_presence", "structural_dom", "runtime_state"],
            failure_conditions=[
                "two or more distinct color selections produced "
                "indistinguishable evidence across every available channel",
            ],
            allowed_variations=[
                "an option with no observable visual footprint at all (e.g. "
                "an administrative/no-op entry) is out of scope for this "
                "check, not a failure",
            ],
        ),
    ],
    "environment": [
        ExpectedOutcomeEntry(
            shape="scalar_equals", granularity="per_action",
            functional_outcome="Environment/background equals the selected value",
            target_predicate="equals(selected_value)",
            evidence_requirements=["runtime_state", "render_presence", "structural_dom"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
        ),
        ExpectedOutcomeEntry(
            shape="n_way_distinctness", granularity="aggregate",
            functional_outcome=(
                "Every discovered environment option produces a state "
                "distinguishable from every other"
            ),
            target_predicate="all_pairs_distinguishable",
            evidence_requirements=["render_presence", "structural_dom", "runtime_state"],
            failure_conditions=[
                "two or more distinct environment selections produced "
                "indistinguishable evidence across every available channel",
            ],
        ),
    ],
    "views": [
        ExpectedOutcomeEntry(
            shape="scalar_equals", granularity="per_action",
            functional_outcome="Camera view equals the selected view",
            target_predicate="equals(selected_value)",
            evidence_requirements=["runtime_state", "render_presence", "structural_dom"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
        ),
        ExpectedOutcomeEntry(
            shape="n_way_distinctness", granularity="aggregate",
            functional_outcome=(
                "Every discovered camera view produces a state "
                "distinguishable from every other"
            ),
            target_predicate="all_pairs_distinguishable",
            evidence_requirements=["render_presence", "structural_dom", "runtime_state"],
            failure_conditions=[
                "two or more distinct views produced indistinguishable "
                "evidence across every available channel",
            ],
        ),
    ],
    "interior": [
        ExpectedOutcomeEntry(
            shape="scalar_equals", granularity="per_action",
            functional_outcome="Interior view equals the selected seat position",
            target_predicate="equals(selected_value)",
            evidence_requirements=["runtime_state", "render_presence", "structural_dom"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
        ),
        ExpectedOutcomeEntry(
            shape="n_way_distinctness", granularity="aggregate",
            functional_outcome=(
                "Front and rear seat views produce mutually distinguishable states"
            ),
            target_predicate="all_pairs_distinguishable",
            evidence_requirements=["render_presence", "structural_dom", "runtime_state"],
            failure_conditions=[
                "the seat-position options produced indistinguishable "
                "evidence across every available channel",
            ],
        ),
    ],
    "variants": [
        ExpectedOutcomeEntry(
            shape="scalar_equals", granularity="per_action",
            functional_outcome="Configuration reflects the selected variant's identity",
            target_predicate="equals(selected_variant_identity)",
            evidence_requirements=["runtime_state", "structural_dom", "render_presence"],
            failure_conditions=[_NO_OBSERVABLE_EFFECT],
            allowed_variations=[
                "on a site with no runtime identity getter, this outcome is "
                "confirmed by corroborating evidence of a distinct "
                "configuration rather than an exact identity match — a "
                "materially weaker, still-honest confirmation, never "
                "fabricated as an exact match",
            ],
        ),
        ExpectedOutcomeEntry(
            shape="n_way_distinctness", granularity="aggregate",
            functional_outcome=(
                "Every discovered variant produces a mutually "
                "distinguishable configuration"
            ),
            target_predicate="all_pairs_distinguishable",
            evidence_requirements=["runtime_state", "structural_dom", "render_presence"],
            failure_conditions=[
                "two or more distinct variants produced indistinguishable "
                "evidence across every available channel",
            ],
        ),
    ],
}

# Kinds whose Expected Outcomes cannot be declared statically: their checks
# are generated per site, after the runtime API inventory is enumerated
# (discovery/runtime_api/test_generator.py's own toggle/getter/env
# classification), each generated check getting its own ExpectedOutcomeEntry
# at generation time — the same record type used above, just built
# dynamically instead of looked up here. Absence from EXPECTED_OUTCOMES for
# these two kinds means "resolved elsewhere", not "undeclared".
DYNAMICALLY_RESOLVED_KINDS = frozenset({"runtime_api", "one3d_api"})


def _expected_outcomes_for(kind: str) -> List[ExpectedOutcomeEntry]:
    """Declared Expected Outcomes for one capability kind. Empty for a
    kind not in the table — honest absence, never fabricated, and
    distinct in meaning (see DYNAMICALLY_RESOLVED_KINDS) for kinds whose
    outcomes are resolved dynamically rather than simply undeclared."""
    return list(EXPECTED_OUTCOMES.get(kind, []))


def build_plan(blueprint: WebsiteBlueprint, animation_wait: float = 2.5) -> ExecutionPlan:
    """Build the per-variant ExecutionPlan (+ Capability Matrix) for one
    discovered blueprint."""
    plan = ExecutionPlan()

    ordered = sorted(blueprint.components, key=lambda c: _kind_sort_key(c.kind))

    for component in ordered:
        entry = CapabilityEntry(
            capability=component.kind,
            verification_method=_method_for(component),
            confidence=component.confidence,
            expected_outcomes=_expected_outcomes_for(component.kind),
        )
        matches = PluginRegistry.plugins_for(component.kind)
        if not matches:
            entry.reason = "no validation plugin registered for this kind"
            plan.capability_matrix.append(entry)
            plan.new_components.append(component)
            hint = f" (looks like '{component.semantic_kind}')" if getattr(component, "semantic_kind", "") else ""
            plan.recommendations.append(
                f"No validator for kind='{component.kind}'{hint} — "
                f"{component.count} element(s) found under label "
                f"'{component.label or component.kind}'; add a plugin under "
                f"plugins/validators/ to cover it."
            )
            continue

        plugin = matches[0]
        entry.required_plugin = plugin.name
        entry.frequency = getattr(plugin, "frequency", "per_variant")

        min_confidence = float(getattr(plugin, "min_confidence", 0.0) or 0.0)
        if component.confidence < min_confidence:
            entry.reason = (
                f"discovery confidence {component.confidence:.2f} below "
                f"plugin '{plugin.name}' minimum {min_confidence:.2f}"
            )
            plan.capability_matrix.append(entry)
            plan.recommendations.append(
                f"Capability '{component.kind}' not scheduled: {entry.reason} — "
                f"strengthen the discovery evidence or lower the plugin threshold."
            )
            continue

        entry.supported = True
        plan.capability_matrix.append(entry)
        plan.steps.append(PlanStep(
            kind=component.kind, component=component, plugin_name=plugin.name,
            frequency=entry.frequency,
        ))

        checks, seconds = _estimate(component, animation_wait)
        plan.estimated_checks += checks
        plan.estimated_seconds += seconds

    # Plugin Compatibility Matrix — every registered plugin vs this blueprint.
    discovered_kinds = set(blueprint.kinds())
    for plugin in PluginRegistry.all():
        plan.plugin_compatibility.append({
            "plugin": plugin.name,
            "kinds": sorted(plugin.kinds),
            "priority": plugin.priority,
            "frequency": getattr(plugin, "frequency", "per_variant"),
            "min_confidence": float(getattr(plugin, "min_confidence", 0.0) or 0.0),
            "requires": [
                {"kind": r.kind, "min_confidence": r.min_confidence}
                for r in (getattr(plugin, "requires", None) or [])
            ],
            "matched_kinds": sorted(discovered_kinds.intersection(plugin.kinds)),
        })

    return plan


def total_estimate(plan: ExecutionPlan, variant_count: int) -> Tuple[int, float]:
    """Scale the per-variant estimate by how many variants will actually run."""
    n = max(variant_count, 1)
    return plan.estimated_checks * n, plan.estimated_seconds * n
