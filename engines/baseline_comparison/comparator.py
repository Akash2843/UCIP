"""
engines/baseline_comparison/comparator.py -- pure diff functions over two
discovery.blueprint.WebsiteBlueprint.to_dict()-shaped dicts (a saved
baseline vs the current run's blueprint). No Selenium, no discovery, no
live WebsiteBlueprint/Component objects -- everything here reads only
the plain dict shape WebsiteBlueprint.to_dict()/Component.to_dict()
already document, the same "operate on an already-serialized shape, not
a live object" convention engines.ai_assisted/engines.rca apply to
report dicts.

Components are diffed generically by `kind` (whatever kind strings
discovery actually produced this run -- "colors", "accessories",
"toggle_generic", anything), never a hardcoded catalog, per CLAUDE.md's
"never assume feature names" rule. Within a kind, an individual
component's identity is its own `label` when present (how a human would
recognize it -- a color swatch's name, a toggle's label, ...), falling
back to a stable signature built from its selectors when label is blank,
so a component discovered by a generic heuristic (which fills selectors
but not always a friendly label) is still diffable rather than silently
collapsed into a "count only" comparison.

Every collection is compared at entity level, never as a bare count:
diff_components()/diff_variants() report exactly which named item was
added or removed, and diff_components_modified()/diff_variants_modified()
report exactly which item that exists on BOTH sides had one or more of
its own discovered properties change, with the literal previous and
current value for each changed field -- never collapsed into a single
"N changed" tally, and never the whole field when only a nested key of it
changed (a dict-valued field like selectors/sample_attrs is recursed into,
producing dotted-path field names). count_deltas (kind-level cardinality)
and runtime_api_changes/structural_notes (the site's own aggregate totals)
remain as supplementary summary signals alongside the entity-level detail,
not a replacement for it.

match_component_renames()/match_variant_renames() run inside compare() as
a post-process over the raw added/removed sets: an item that disappeared
under one identity and reappeared under another is reported as Renamed
(with a confidence score and which signal matched) only when a stable
identity signal -- selectors/sample_attrs/evidence overlap for components,
variant_map's source/kind for variants -- clears a configurable confidence
bar. There is no label-only fallback: when no stable signal exists on
either side, the pair is never classified as a rename, no matter how
similar their names look -- it is left exactly as separate Added+Removed.
Configured ignored fields (dynamic per-run values such as a session id or
CSRF token) are filtered out of every modified-field diff before it's
built, never merely flagged as noise.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple

from engines.baseline_comparison.findings import STATUS_COMPARED, BaselineComparisonReport

# Every Component.to_dict() field except the two that define identity
# itself ("kind" is the grouping key; "label" is the identity key when
# non-blank) -- diffing those would be tautological. Deliberately
# exhaustive, not a hand-picked subset: per CLAUDE.md's "never assume
# feature names" rule, a real state change (an accessory becoming
# unavailable, a color's selector moving, a capability's confidence
# dropping) can land on any one of these, and this package doesn't get
# to decide in advance which ones "matter".
_COMPONENT_DIFF_FIELDS = [
    "source", "confidence", "count", "selectors", "sample_attrs",
    "region", "evidence", "semantic_kind", "verification_method",
]

# discovery.blueprint.WebsiteBlueprint.variant_map's own per-variant
# record shape (name -> {source, kind, score}) -- the only property data
# a variant carries beyond its bare name.
_VARIANT_DIFF_FIELDS = ["source", "kind", "score"]

# A stable (non-label) signal at or above this overlap ratio is trusted
# for rename matching. Below it, there is no reliable stable identity
# signal at all -- rename detection never falls back to label similarity,
# so the pair is left as separate Added+Removed instead.
_RENAME_STABLE_THRESHOLD = 0.5


def normalize_ignored_fields(ignored_fields: Optional[List[str]]) -> Set[str]:
    """Case-insensitive, exact-name lookup set for _is_ignored() -- never
    substring matching (an "id" entry would silently swallow every
    attribute whose name merely contains "id"), so only the literal field
    names a caller configured are ever suppressed."""
    return {f.strip().lower() for f in (ignored_fields or []) if isinstance(f, str) and f.strip()}


def _is_ignored(name: str, ignored: Optional[Set[str]]) -> bool:
    return bool(ignored) and name.strip().lower() in ignored


def _diff_dict_fields(
    before: Dict[str, Any], after: Dict[str, Any],
    ignored: Optional[Set[str]], prefix: str,
) -> List[Dict[str, Any]]:
    """Recursive field-by-field diff over the union of both dicts' keys --
    used for open-ended attribute dicts (selectors/sample_attrs) where
    there is no fixed field list to iterate, unlike _field_diff's fixed
    Component field list. Produces dotted-path field names (e.g.
    "sample_attrs.class") so a change inside a nested dict is exactly as
    visible as a top-level scalar change, never collapsed into "the whole
    dict changed"."""
    changes: List[Dict[str, Any]] = []
    for key in sorted(set(before) | set(after)):
        if _is_ignored(key, ignored):
            continue
        before_val, after_val = before.get(key), after.get(key)
        if before_val == after_val:
            continue
        path = f"{prefix}{key}"
        if isinstance(before_val, dict) and isinstance(after_val, dict):
            changes.extend(_diff_dict_fields(before_val, after_val, ignored, f"{path}."))
        else:
            changes.append({"field": path, "previous": before_val, "current": after_val})
    return changes


def _field_diff(
    before: Dict[str, Any], after: Dict[str, Any], fields: List[str],
    ignored: Optional[Set[str]] = None,
) -> List[Dict[str, Any]]:
    """Field-by-field diff between two same-identity dicts -- one
    {"field", "previous", "current"} entry per field whose value actually
    differs, skipping every field that still matches (never a wall of
    unchanged noise) and every field named in `ignored` (dynamic values
    like a session id or CSRF token -- these must never appear in the
    result at all, not just be flagged). When a field's value is a dict on
    both sides (selectors/sample_attrs), recurses into it via
    _diff_dict_fields() instead of reporting the whole dict as changed."""
    changes: List[Dict[str, Any]] = []
    for field_name in fields:
        if _is_ignored(field_name, ignored):
            continue
        before_val, after_val = before.get(field_name), after.get(field_name)
        if before_val == after_val:
            continue
        if isinstance(before_val, dict) and isinstance(after_val, dict):
            changes.extend(_diff_dict_fields(before_val, after_val, ignored, f"{field_name}."))
        else:
            changes.append({"field": field_name, "previous": before_val, "current": after_val})
    return changes


def _dict_overlap_ratio(a: Dict[str, Any], b: Dict[str, Any]) -> float:
    """0.0-1.0: how much two flat attribute dicts (selectors/sample_attrs)
    agree -- the primary stable (non-label) rename-matching signal, since a
    renamed item typically keeps its underlying DOM selector/attributes
    even when its visible label changes."""
    if not isinstance(a, dict) or not isinstance(b, dict) or not a or not b:
        return 0.0
    shared = sum(1 for k, v in a.items() if k in b and b[k] == v)
    return shared / max(len(a), len(b))


def _list_overlap_ratio(a: Optional[List[Any]], b: Optional[List[Any]]) -> float:
    """Jaccard overlap between two evidence lists."""
    set_a, set_b = set(a or []), set(b or [])
    if not set_a or not set_b:
        return 0.0
    return len(set_a & set_b) / len(set_a | set_b)


def _component_identity(component: Dict[str, Any]) -> str:
    label = component.get("label")
    if isinstance(label, str) and label.strip():
        return label.strip()
    selectors = component.get("selectors")
    selector_sig = sorted(selectors.items()) if isinstance(selectors, dict) else []
    return f"{component.get('kind', 'unknown')}::{selector_sig}"


def _components_by_kind(blueprint: Dict[str, Any]) -> Dict[str, Dict[str, Dict[str, Any]]]:
    grouped: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for component in blueprint.get("components") or []:
        if not isinstance(component, dict):
            continue
        kind = str(component.get("kind") or "unknown")
        grouped.setdefault(kind, {})[_component_identity(component)] = component
    return grouped


def diff_variants(baseline: Dict[str, Any], current: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    before = set(v for v in (baseline.get("variants") or []) if isinstance(v, str))
    after = set(v for v in (current.get("variants") or []) if isinstance(v, str))
    return sorted(after - before), sorted(before - after)


def diff_variants_modified(
    baseline: Dict[str, Any], current: Dict[str, Any],
    ignored_fields: Optional[Set[str]] = None,
) -> List[Dict[str, Any]]:
    """Entity-level "same variant name, changed discovery properties" --
    diff_variants() above only ever sees the bare name, so a variant that
    persists but was found a different way (e.g. runtime-API tier instead
    of the generic DOM tier after a markup change) would otherwise vanish
    into "no change". Reads variant_map (name -> {source, kind, score}),
    populated post-hoc by runner.execution_engine.ExecutionEngine.
    understand() -- blank/missing on either side (an older saved
    baseline, or a blueprint built without that post-hoc attach) simply
    yields no modified entries, never a crash or a fabricated diff."""
    before_names = set(v for v in (baseline.get("variants") or []) if isinstance(v, str))
    after_names = set(v for v in (current.get("variants") or []) if isinstance(v, str))
    before_map = baseline.get("variant_map")
    after_map = current.get("variant_map")
    if not isinstance(before_map, dict) or not isinstance(after_map, dict):
        return []

    modified: List[Dict[str, Any]] = []
    for name in sorted(before_names & after_names):
        before_entry = before_map.get(name)
        after_entry = after_map.get(name)
        if not isinstance(before_entry, dict) or not isinstance(after_entry, dict):
            continue
        changes = _field_diff(before_entry, after_entry, _VARIANT_DIFF_FIELDS, ignored_fields)
        if changes:
            modified.append({"variant": name, "changes": changes})
    return modified


def diff_kinds(baseline: Dict[str, Any], current: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    before_kinds = set(_components_by_kind(baseline))
    after_kinds = set(_components_by_kind(current))
    return sorted(after_kinds - before_kinds), sorted(before_kinds - after_kinds)


def diff_components(
    baseline: Dict[str, Any], current: Dict[str, Any]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Returns (added, removed, count_deltas). `added`/`removed` are
    per-item, per-kind differences (e.g. one new color, one accessory
    that disappeared); `count_deltas` is the coarser "this kind now has
    N items where it used to have M" signal, reported even when the
    per-item identities are unstable (e.g. two generically-discovered
    components with no distinguishing label both fall back to the same
    selector-derived signature) so a real change is never silently lost
    between the two views."""
    before_by_kind = _components_by_kind(baseline)
    after_by_kind = _components_by_kind(current)

    added: List[Dict[str, Any]] = []
    removed: List[Dict[str, Any]] = []
    count_deltas: List[Dict[str, Any]] = []

    for kind in sorted(set(before_by_kind) | set(after_by_kind)):
        before_items = before_by_kind.get(kind, {})
        after_items = after_by_kind.get(kind, {})

        for identity in sorted(set(after_items) - set(before_items)):
            comp = after_items[identity]
            added.append({
                "kind": kind, "label": identity,
                "source": comp.get("source", ""), "count": comp.get("count", 0),
            })
        for identity in sorted(set(before_items) - set(after_items)):
            comp = before_items[identity]
            removed.append({
                "kind": kind, "label": identity,
                "source": comp.get("source", ""), "count": comp.get("count", 0),
            })

        before_count, after_count = len(before_items), len(after_items)
        if before_count != after_count:
            count_deltas.append({
                "kind": kind,
                "baseline_count": before_count,
                "current_count": after_count,
                "delta": after_count - before_count,
            })

    return added, removed, count_deltas


def diff_components_modified(
    baseline: Dict[str, Any], current: Dict[str, Any],
    ignored_fields: Optional[Set[str]] = None,
) -> List[Dict[str, Any]]:
    """Entity-level "same item, changed properties" detection -- the
    dimension diff_components() (added/removed) deliberately does not
    cover. An item counts as "the same entity" exactly when diff_
    components() would already treat it as such (same kind + same
    _component_identity()); this only fires for identities present on
    BOTH sides, reporting the exact changed field(s) with their literal
    previous/current value (e.g. an accessory's sample_attrs picking up
    a disabled-state class, a color's selector moving, a capability's
    confidence dropping) -- never collapsed into a bare "kind changed"
    tally."""
    before_by_kind = _components_by_kind(baseline)
    after_by_kind = _components_by_kind(current)

    modified: List[Dict[str, Any]] = []
    for kind in sorted(set(before_by_kind) & set(after_by_kind)):
        before_items = before_by_kind[kind]
        after_items = after_by_kind[kind]
        for identity in sorted(set(before_items) & set(after_items)):
            changes = _field_diff(before_items[identity], after_items[identity], _COMPONENT_DIFF_FIELDS, ignored_fields)
            if changes:
                modified.append({"kind": kind, "label": identity, "changes": changes})
    return modified


def _component_match_score(r_comp: Dict[str, Any], a_comp: Dict[str, Any]) -> Optional[Tuple[float, str]]:
    """Signal priority for rename matching, stable info first: selectors,
    then sample_attrs, then evidence overlap -- whichever is strongest.
    Returns None when none of those clears _RENAME_STABLE_THRESHOLD --
    there is no label-only fallback; a pair with no stable identity
    signal is never eligible to be classified as a rename at all, per
    "rename detection must only succeed when at least one stable identity
    signal exists"."""
    selector_score = _dict_overlap_ratio(r_comp.get("selectors") or {}, a_comp.get("selectors") or {})
    attrs_score = _dict_overlap_ratio(r_comp.get("sample_attrs") or {}, a_comp.get("sample_attrs") or {})
    evidence_score = _list_overlap_ratio(r_comp.get("evidence"), a_comp.get("evidence"))
    best_score, best_signal = max(
        [(selector_score, "selectors"), (attrs_score, "sample_attrs"), (evidence_score, "evidence")],
        key=lambda t: t[0],
    )
    if best_score >= _RENAME_STABLE_THRESHOLD:
        return best_score, best_signal
    return None


def match_component_renames(
    baseline: Dict[str, Any], current: Dict[str, Any], min_confidence: float = 0.6,
) -> List[Dict[str, Any]]:
    """Entity-level rename detection: within each kind, matches identities
    only in the baseline (would otherwise report as Removed) against
    identities only in current (would otherwise report as Added) --
    exactly the sets diff_components() computes internally. Highest-score-
    first greedy assignment, each identity consumed at most once, so no
    item is ever claimed by two matches. A pair is only ever a candidate
    when _component_match_score() found a stable identity signal (never
    label-only); below `min_confidence`, a candidate is still never
    reported as a rename -- either way it is left for diff_components()
    to report as ordinary Added/Removed (this function only ever narrows
    that set, via engines.baseline_comparison.comparator.compare(), never
    invents a rename on top of it)."""
    before_by_kind = _components_by_kind(baseline)
    after_by_kind = _components_by_kind(current)

    renamed: List[Dict[str, Any]] = []
    for kind in sorted(set(before_by_kind) | set(after_by_kind)):
        before_items = before_by_kind.get(kind, {})
        after_items = after_by_kind.get(kind, {})
        removed_only = {i: before_items[i] for i in set(before_items) - set(after_items)}
        added_only = {i: after_items[i] for i in set(after_items) - set(before_items)}
        if not removed_only or not added_only:
            continue

        candidates: List[Tuple[float, str, str, str]] = []
        for r_id, r_comp in removed_only.items():
            for a_id, a_comp in added_only.items():
                result = _component_match_score(r_comp, a_comp)
                if result is None:
                    continue
                score, matched_on = result
                candidates.append((score, r_id, a_id, matched_on))
        candidates.sort(key=lambda c: c[0], reverse=True)

        used_removed: Set[str] = set()
        used_added: Set[str] = set()
        for score, r_id, a_id, matched_on in candidates:
            if score < min_confidence or r_id in used_removed or a_id in used_added:
                continue
            used_removed.add(r_id)
            used_added.add(a_id)
            renamed.append({
                "kind": kind, "previous_label": r_id, "current_label": a_id,
                "confidence": round(score, 2), "matched_on": matched_on,
            })
    return sorted(renamed, key=lambda r: (r["kind"], r["previous_label"]))


def _variant_match_score(
    r_name: str, a_name: str, before_map: Dict[str, Any], after_map: Dict[str, Any],
) -> Optional[Tuple[float, str]]:
    """Variants have no selectors/sample_attrs -- their only stable signal
    is variant_map's own source/kind fields (score is a confidence number,
    not an identity signal, so it's excluded here). Returns None when
    variant_map is missing/blank on either side or doesn't clear
    _RENAME_STABLE_THRESHOLD -- there is no label-only fallback; a pair
    with no stable identity signal is never eligible to be classified as
    a rename at all."""
    r_entry = before_map.get(r_name) if isinstance(before_map, dict) else None
    a_entry = after_map.get(a_name) if isinstance(after_map, dict) else None
    if isinstance(r_entry, dict) and isinstance(a_entry, dict):
        keys = ("source", "kind")
        matches = sum(1 for k in keys if r_entry.get(k) and r_entry.get(k) == a_entry.get(k))
        stable_score = matches / len(keys)
        if stable_score >= _RENAME_STABLE_THRESHOLD:
            return stable_score, "variant_map"
    return None


def match_variant_renames(
    baseline: Dict[str, Any], current: Dict[str, Any], min_confidence: float = 0.6,
) -> List[Dict[str, Any]]:
    """Variant counterpart to match_component_renames() -- same greedy,
    highest-score-first, each-name-used-once assignment. A pair is only
    ever a candidate when _variant_match_score() found a stable
    variant_map signal (never label-only); below `min_confidence`, a
    candidate is still never reported as a rename."""
    before_names = set(v for v in (baseline.get("variants") or []) if isinstance(v, str))
    after_names = set(v for v in (current.get("variants") or []) if isinstance(v, str))
    removed_only = before_names - after_names
    added_only = after_names - before_names
    if not removed_only or not added_only:
        return []

    before_map = baseline.get("variant_map") or {}
    after_map = current.get("variant_map") or {}

    candidates: List[Tuple[float, str, str, str]] = []
    for r_name in removed_only:
        for a_name in added_only:
            result = _variant_match_score(r_name, a_name, before_map, after_map)
            if result is None:
                continue
            score, matched_on = result
            candidates.append((score, r_name, a_name, matched_on))
    candidates.sort(key=lambda c: c[0], reverse=True)

    used_removed: Set[str] = set()
    used_added: Set[str] = set()
    renamed: List[Dict[str, Any]] = []
    for score, r_name, a_name, matched_on in candidates:
        if score < min_confidence or r_name in used_removed or a_name in used_added:
            continue
        used_removed.add(r_name)
        used_added.add(a_name)
        renamed.append({
            "previous_label": r_name, "current_label": a_name,
            "confidence": round(score, 2), "matched_on": matched_on,
        })
    return sorted(renamed, key=lambda r: r["previous_label"])


def diff_runtime_api(baseline: Dict[str, Any], current: Dict[str, Any]) -> List[str]:
    """Compares the discovered runtime API surface (RuntimeApiInfo.
    to_dict()'s "runtime_api"/legacy "one3d" key -- both mirror the same
    payload, "runtime_api" preferred). This is CLAUDE.md's "Runtime API
    Discovery"/"Capability Verification" phase's own output, so a change
    here is a real capability-level signal distinct from the generic
    per-component diff above."""
    before = baseline.get("runtime_api") or baseline.get("one3d") or {}
    after = current.get("runtime_api") or current.get("one3d") or {}
    if not isinstance(before, dict) or not isinstance(after, dict):
        return []

    notes: List[str] = []
    if bool(before.get("present")) != bool(after.get("present")):
        notes.append(f"Runtime API presence changed: {bool(before.get('present'))} -> {bool(after.get('present'))}")

    before_name = before.get("global_name") or before.get("alias") or ""
    after_name = after.get("global_name") or after.get("alias") or ""
    if before_name != after_name:
        notes.append(f"Runtime API global name changed: '{before_name}' -> '{after_name}'")

    if before.get("camera_count", 0) != after.get("camera_count", 0):
        notes.append(f"Camera count changed: {before.get('camera_count', 0)} -> {after.get('camera_count', 0)}")

    if before.get("color_count", 0) != after.get("color_count", 0):
        notes.append(f"Runtime color count changed: {before.get('color_count', 0)} -> {after.get('color_count', 0)}")

    before_variants = set(v for v in (before.get("variant_list") or []) if isinstance(v, str))
    after_variants = set(v for v in (after.get("variant_list") or []) if isinstance(v, str))
    if before_variants != after_variants:
        notes.append("Runtime API variant list changed.")

    return notes


def diff_structure(baseline: Dict[str, Any], current: Dict[str, Any]) -> List[str]:
    """Coarse "did anything about the overall shape of this discovery
    change" signal -- title, and the two headline totals WebsiteBlueprint.
    to_dict() already carries (component_count/variant_count), catching a
    structural change even when the per-item diffs above happen not to
    itemize it (e.g. a count changed inside a kind that already existed
    on both sides but every individual item's identity happened to match)."""
    notes: List[str] = []
    before_title, after_title = baseline.get("title"), current.get("title")
    if before_title and after_title and before_title != after_title:
        notes.append(f"Page title changed: '{before_title}' -> '{after_title}'")

    before_components = baseline.get("component_count", 0)
    after_components = current.get("component_count", 0)
    if before_components != after_components:
        notes.append(f"Total component count changed: {before_components} -> {after_components}")

    before_variants = baseline.get("variant_count", 0)
    after_variants = current.get("variant_count", 0)
    if before_variants != after_variants:
        notes.append(f"Total variant count changed: {before_variants} -> {after_variants}")

    return notes


def compare(
    baseline: Dict[str, Any],
    current: Dict[str, Any],
    *,
    identity_url: str,
    baseline_timestamp: str = "",
    ignored_fields: Optional[List[str]] = None,
    rename_detection_enabled: bool = True,
    rename_min_confidence: float = 0.6,
) -> BaselineComparisonReport:
    """Assembles every diff dimension above into one report. The single
    entry point engines.baseline_comparison.assessor.BaselineComparisonAssessor
    calls for mode="compare".

    `ignored_fields` (case-insensitive field/nested-key names -- session
    ids, CSRF tokens, timestamps, ...) are filtered out of every
    modified-field diff entirely, never merely flagged.

    `rename_detection_enabled` (default True -- a below-threshold or
    ambiguous case never hides anything, it only falls back to today's
    Added/Removed, so leaving this on cannot mask a real change) runs
    match_component_renames()/match_variant_renames() and pulls any
    matched pair out of the raw added/removed sets diff_components()/
    diff_variants() already computed, into components_renamed/
    variants_renamed instead."""
    ignored = normalize_ignored_fields(ignored_fields)

    variants_added, variants_removed = diff_variants(baseline, current)
    components_added, components_removed, count_deltas = diff_components(baseline, current)
    kinds_added, kinds_removed = diff_kinds(baseline, current)

    variants_renamed: List[Dict[str, Any]] = []
    components_renamed: List[Dict[str, Any]] = []
    if rename_detection_enabled:
        components_renamed = match_component_renames(baseline, current, rename_min_confidence)
        renamed_removed = {(r["kind"], r["previous_label"]) for r in components_renamed}
        renamed_added = {(r["kind"], r["current_label"]) for r in components_renamed}
        components_removed = [c for c in components_removed if (c["kind"], c["label"]) not in renamed_removed]
        components_added = [c for c in components_added if (c["kind"], c["label"]) not in renamed_added]

        variants_renamed = match_variant_renames(baseline, current, rename_min_confidence)
        renamed_variant_removed = {r["previous_label"] for r in variants_renamed}
        renamed_variant_added = {r["current_label"] for r in variants_renamed}
        variants_removed = [v for v in variants_removed if v not in renamed_variant_removed]
        variants_added = [v for v in variants_added if v not in renamed_variant_added]

    return BaselineComparisonReport(
        identity_url=identity_url,
        mode="compare",
        status=STATUS_COMPARED,
        baseline_timestamp=baseline_timestamp,
        current_timestamp=str(current.get("timestamp", "")),
        variants_added=variants_added,
        variants_removed=variants_removed,
        variants_modified=diff_variants_modified(baseline, current, ignored),
        variants_renamed=variants_renamed,
        components_added=components_added,
        components_removed=components_removed,
        components_modified=diff_components_modified(baseline, current, ignored),
        components_renamed=components_renamed,
        count_deltas=count_deltas,
        kinds_added=kinds_added,
        kinds_removed=kinds_removed,
        runtime_api_changes=diff_runtime_api(baseline, current),
        structural_notes=diff_structure(baseline, current),
    )
