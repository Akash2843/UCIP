"""Unit tests -- engines/baseline_comparison/comparator.py (pure diff
functions over two WebsiteBlueprint.to_dict()-shaped dicts)."""
from __future__ import annotations

from engines.baseline_comparison import comparator
from engines.baseline_comparison.findings import STATUS_COMPARED


def _component(kind, label, source="pattern", count=1, selectors=None, sample_attrs=None, evidence=None):
    return {
        "kind": kind, "label": label, "source": source, "count": count,
        "selectors": selectors or {}, "sample_attrs": sample_attrs or {}, "evidence": evidence or [],
    }


def _blueprint(variants=None, components=None, runtime_api=None, title="", timestamp="2026-01-01T00:00:00"):
    components = components or []
    return {
        "title": title,
        "timestamp": timestamp,
        "variants": variants or [],
        "variant_count": len(variants or []),
        "components": components,
        "component_count": len(components),
        "runtime_api": runtime_api or {"present": False, "camera_count": 0, "color_count": 0, "variant_list": []},
    }


# ── diff_variants ────────────────────────────────────────────────────────────
def test_diff_variants_detects_added_and_removed():
    before = _blueprint(variants=["Red", "Blue"])
    after = _blueprint(variants=["Red", "Green"])
    added, removed = comparator.diff_variants(before, after)
    assert added == ["Green"]
    assert removed == ["Blue"]


def test_diff_variants_empty_when_unchanged():
    before = _blueprint(variants=["Red"])
    after = _blueprint(variants=["Red"])
    assert comparator.diff_variants(before, after) == ([], [])


# ── diff_variants_modified (entity-level, same variant / changed source) ────
def _blueprint_with_variant_map(variants, variant_map):
    bp = _blueprint(variants=variants)
    bp["variant_map"] = variant_map
    return bp


def test_diff_variants_modified_detects_a_changed_source():
    before = _blueprint_with_variant_map(["SIGMA"], {"SIGMA": {"source": "dom_generic", "kind": "tab", "score": 1}})
    after = _blueprint_with_variant_map(["SIGMA"], {"SIGMA": {"source": "runtime_api", "kind": "tab", "score": 1}})
    modified = comparator.diff_variants_modified(before, after)
    assert modified == [{
        "variant": "SIGMA",
        "changes": [{"field": "source", "previous": "dom_generic", "current": "runtime_api"}],
    }]


def test_diff_variants_modified_ignores_variants_only_present_on_one_side():
    before = _blueprint_with_variant_map(["SIGMA"], {"SIGMA": {"source": "dom_generic", "kind": "tab", "score": 1}})
    after = _blueprint_with_variant_map(["DELTA"], {"DELTA": {"source": "dom_generic", "kind": "tab", "score": 1}})
    assert comparator.diff_variants_modified(before, after) == []


def test_diff_variants_modified_empty_when_variant_map_missing():
    """Older saved baselines (or a blueprint built without the post-hoc
    variant_map attach) simply yield no modified entries -- never a
    crash or a fabricated diff."""
    before = _blueprint(variants=["SIGMA"])
    after = _blueprint(variants=["SIGMA"])
    assert comparator.diff_variants_modified(before, after) == []


def test_diff_variants_modified_empty_when_identical():
    bp = _blueprint_with_variant_map(["SIGMA"], {"SIGMA": {"source": "dom_generic", "kind": "tab", "score": 1}})
    assert comparator.diff_variants_modified(bp, bp) == []


# ── diff_components (colors/accessories/UI components generically) ─────────
def test_diff_components_detects_color_added():
    before = _blueprint(components=[_component("colors", "Pearl White")])
    after = _blueprint(components=[_component("colors", "Pearl White"), _component("colors", "Midnight Black")])
    added, removed, deltas = comparator.diff_components(before, after)
    assert added == [{"kind": "colors", "label": "Midnight Black", "source": "pattern", "count": 1}]
    assert removed == []
    assert deltas == [{"kind": "colors", "baseline_count": 1, "current_count": 2, "delta": 1}]


def test_diff_components_detects_accessory_removed():
    before = _blueprint(components=[_component("accessories", "Roof Rack"), _component("accessories", "Floor Mat")])
    after = _blueprint(components=[_component("accessories", "Floor Mat")])
    added, removed, deltas = comparator.diff_components(before, after)
    assert added == []
    assert removed == [{"kind": "accessories", "label": "Roof Rack", "source": "pattern", "count": 1}]
    assert deltas == [{"kind": "accessories", "baseline_count": 2, "current_count": 1, "delta": -1}]


def test_diff_components_falls_back_to_selector_signature_when_label_blank():
    before = _blueprint(components=[_component("toggle_generic", "", selectors={"css": "#a"})])
    after = _blueprint(components=[
        _component("toggle_generic", "", selectors={"css": "#a"}),
        _component("toggle_generic", "", selectors={"css": "#b"}),
    ])
    added, removed, deltas = comparator.diff_components(before, after)
    assert len(added) == 1
    assert added[0]["kind"] == "toggle_generic"
    assert deltas == [{"kind": "toggle_generic", "baseline_count": 1, "current_count": 2, "delta": 1}]


def test_diff_components_no_changes_when_identical():
    bp = _blueprint(components=[_component("colors", "Red"), _component("wheels", "Alloy 17in")])
    added, removed, deltas = comparator.diff_components(bp, bp)
    assert added == removed == deltas == []


# ── diff_components_modified (entity-level, same item / changed properties) ─
def test_diff_components_modified_detects_a_changed_field():
    before = _blueprint(components=[_component("accessories", "Premium Mats", count=1)])
    after = _blueprint(components=[_component("accessories", "Premium Mats", count=0)])
    modified = comparator.diff_components_modified(before, after)
    assert modified == [{
        "kind": "accessories", "label": "Premium Mats",
        "changes": [{"field": "count", "previous": 1, "current": 0}],
    }]


def test_diff_components_modified_detects_a_selector_change():
    """Selectors is a dict-valued field -- the change is reported as the
    dotted-path sub-key that actually changed ("selectors.css"), never
    the whole dict (Enhancement 9: nested property diff)."""
    before = _blueprint(components=[_component("colors", "Pearl White", selectors={"css": "#a"})])
    after = _blueprint(components=[_component("colors", "Pearl White", selectors={"css": "#b"})])
    modified = comparator.diff_components_modified(before, after)
    assert len(modified) == 1
    assert modified[0]["label"] == "Pearl White"
    change = modified[0]["changes"][0]
    assert change["field"] == "selectors.css"
    assert change["previous"] == "#a"
    assert change["current"] == "#b"


def test_diff_components_modified_reports_multiple_changed_fields_on_one_item():
    before = _blueprint(components=[_component("accessories", "Roof Rack", source="pattern", count=1)])
    after = _blueprint(components=[_component("accessories", "Roof Rack", source="heuristic", count=2)])
    modified = comparator.diff_components_modified(before, after)
    assert len(modified) == 1
    fields = {c["field"] for c in modified[0]["changes"]}
    assert fields == {"source", "count"}


def test_diff_components_modified_ignores_items_only_present_on_one_side():
    """Added/removed items must never also show up as "modified" -- that
    dimension is diff_components()'s job, not this one's."""
    before = _blueprint(components=[_component("colors", "Red")])
    after = _blueprint(components=[_component("colors", "Blue")])
    assert comparator.diff_components_modified(before, after) == []


def test_diff_components_modified_empty_when_identical():
    bp = _blueprint(components=[_component("colors", "Red"), _component("wheels", "Alloy 17in")])
    assert comparator.diff_components_modified(bp, bp) == []


# ── Nested property diff (Enhancement 9) ────────────────────────────────────
def test_diff_components_modified_detects_a_nested_sample_attrs_change():
    before = _blueprint(components=[_component("accessories", "Premium Mats", sample_attrs={"class": "active"})])
    after = _blueprint(components=[_component("accessories", "Premium Mats", sample_attrs={"class": "disabled"})])
    modified = comparator.diff_components_modified(before, after)
    assert modified == [{
        "kind": "accessories", "label": "Premium Mats",
        "changes": [{"field": "sample_attrs.class", "previous": "active", "current": "disabled"}],
    }]


def test_diff_components_modified_nested_diff_only_reports_the_changed_sub_key():
    """Multiple sample_attrs keys, only one actually differs -- the
    unchanged sibling key must not appear at all."""
    before = _blueprint(components=[_component(
        "accessories", "Premium Mats", sample_attrs={"class": "active", "aria-label": "Mats"},
    )])
    after = _blueprint(components=[_component(
        "accessories", "Premium Mats", sample_attrs={"class": "disabled", "aria-label": "Mats"},
    )])
    modified = comparator.diff_components_modified(before, after)
    assert len(modified) == 1
    assert modified[0]["changes"] == [{"field": "sample_attrs.class", "previous": "active", "current": "disabled"}]


# ── Ignored fields (Enhancement 8) ──────────────────────────────────────────
def test_diff_components_modified_suppresses_ignored_top_level_field():
    before = _blueprint(components=[_component("accessories", "Premium Mats", count=1, source="pattern")])
    after = _blueprint(components=[_component("accessories", "Premium Mats", count=2, source="heuristic")])
    ignored = comparator.normalize_ignored_fields(["source"])
    modified = comparator.diff_components_modified(before, after, ignored)
    assert modified == [{
        "kind": "accessories", "label": "Premium Mats",
        "changes": [{"field": "count", "previous": 1, "current": 2}],
    }]


def test_diff_components_modified_suppresses_ignored_nested_key():
    """A dynamic per-run value (a session id embedded in sample_attrs)
    must never appear in the result at all, not merely be flagged."""
    before = _blueprint(components=[_component(
        "accessories", "Premium Mats", sample_attrs={"class": "active", "sessionId": "abc123"},
    )])
    after = _blueprint(components=[_component(
        "accessories", "Premium Mats", sample_attrs={"class": "disabled", "sessionId": "xyz789"},
    )])
    ignored = comparator.normalize_ignored_fields(["sessionId"])
    modified = comparator.diff_components_modified(before, after, ignored)
    assert modified == [{
        "kind": "accessories", "label": "Premium Mats",
        "changes": [{"field": "sample_attrs.class", "previous": "active", "current": "disabled"}],
    }]


def test_diff_components_modified_all_ignored_yields_no_entry():
    """When every differing field/sub-key is ignored, the item must not
    appear in the modified list at all -- not an empty-changes entry."""
    before = _blueprint(components=[_component("accessories", "Premium Mats", sample_attrs={"sessionId": "abc"})])
    after = _blueprint(components=[_component("accessories", "Premium Mats", sample_attrs={"sessionId": "xyz"})])
    ignored = comparator.normalize_ignored_fields(["sessionId"])
    assert comparator.diff_components_modified(before, after, ignored) == []


def test_diff_variants_modified_suppresses_ignored_field():
    before = _blueprint_with_variant_map(["SIGMA"], {"SIGMA": {"source": "dom_generic", "kind": "tab", "score": 1}})
    after = _blueprint_with_variant_map(["SIGMA"], {"SIGMA": {"source": "runtime_api", "kind": "tab", "score": 2}})
    ignored = comparator.normalize_ignored_fields(["source"])
    modified = comparator.diff_variants_modified(before, after, ignored)
    assert modified == [{"variant": "SIGMA", "changes": [{"field": "score", "previous": 1, "current": 2}]}]


# ── Stable entity matching / rename detection (Enhancements 3/10) ──────────
def test_match_component_renames_detects_via_matching_selectors():
    """The realistic mechanism: a renamed accessory tile keeps its
    underlying DOM selector even though its visible label changed --
    selectors (a stable signal) wins over/without needing weak label
    similarity."""
    before = _blueprint(components=[_component("accessories", "Roof Carrier", selectors={"css": "#acc-42"})])
    after = _blueprint(components=[_component("accessories", "Roof Rack", selectors={"css": "#acc-42"})])
    renamed = comparator.match_component_renames(before, after, min_confidence=0.6)
    assert len(renamed) == 1
    assert renamed[0]["kind"] == "accessories"
    assert renamed[0]["previous_label"] == "Roof Carrier"
    assert renamed[0]["current_label"] == "Roof Rack"
    assert renamed[0]["matched_on"] == "selectors"
    assert renamed[0]["confidence"] == 1.0


def test_match_component_renames_falls_back_to_added_removed_when_no_signal_and_low_similarity():
    """No selectors/sample_attrs/evidence overlap and dissimilar labels --
    must NOT be reported as a rename (avoid false rename detection);
    diff_components() reports these as ordinary Added/Removed instead."""
    before = _blueprint(components=[_component("accessories", "Roof Carrier")])
    after = _blueprint(components=[_component("accessories", "Wireless Charger")])
    assert comparator.match_component_renames(before, after, min_confidence=0.6) == []


def test_component_match_score_returns_none_with_no_stable_signal_regardless_of_labels():
    """There is no label-only rename detection: _component_match_score()
    must return None (never fall back to label similarity) whenever no
    selectors/sample_attrs/evidence overlap clears the stable threshold --
    even for identical-looking or highly similar labels."""
    r_comp = {"selectors": {}, "sample_attrs": {}, "evidence": []}
    a_comp = {"selectors": {}, "sample_attrs": {}, "evidence": []}
    assert comparator._component_match_score(r_comp, a_comp) is None


def test_match_component_renames_never_matches_on_label_similarity_alone():
    """Regression for "remove label-only rename detection": "Premium
    Mats" -> "Premium Floor Mats" is a 0.8 label-similarity match (would
    have passed any reasonable min_confidence under the old label
    fallback) but has NO selectors/sample_attrs/evidence overlap at all --
    must be reported as ordinary Added+Removed, never as Renamed."""
    before = _blueprint(components=[_component("accessories", "Premium Mats")])
    after = _blueprint(components=[_component("accessories", "Premium Floor Mats")])
    assert comparator.match_component_renames(before, after, min_confidence=0.1) == []

    report = comparator.compare(before, after, identity_url="https://example.com/x")
    assert report.components_renamed == []
    assert report.components_removed == [{"kind": "accessories", "label": "Premium Mats", "source": "pattern", "count": 1}]
    assert report.components_added == [{"kind": "accessories", "label": "Premium Floor Mats", "source": "pattern", "count": 1}]


def test_match_component_renames_greedy_assignment_uses_each_item_once():
    before = _blueprint(components=[
        _component("accessories", "Roof Carrier", selectors={"css": "#a"}),
        _component("accessories", "Premium Mats", selectors={"css": "#b"}),
    ])
    after = _blueprint(components=[
        _component("accessories", "Roof Rack", selectors={"css": "#a"}),
        _component("accessories", "Deluxe Mats", selectors={"css": "#b"}),
    ])
    renamed = comparator.match_component_renames(before, after, min_confidence=0.6)
    assert len(renamed) == 2
    pairs = {(r["previous_label"], r["current_label"]) for r in renamed}
    assert pairs == {("Roof Carrier", "Roof Rack"), ("Premium Mats", "Deluxe Mats")}


def test_match_variant_renames_detects_via_variant_map():
    before = _blueprint_with_variant_map(["Alpha"], {"Alpha": {"source": "dom_generic", "kind": "tab", "score": 1}})
    after = _blueprint_with_variant_map(["Delta"], {"Delta": {"source": "dom_generic", "kind": "tab", "score": 1}})
    renamed = comparator.match_variant_renames(before, after, min_confidence=0.6)
    assert renamed == [{
        "previous_label": "Alpha", "current_label": "Delta",
        "confidence": 1.0, "matched_on": "variant_map",
    }]


def test_match_variant_renames_empty_when_no_variant_map_and_dissimilar_names():
    before = _blueprint(variants=["Alpha"])
    after = _blueprint(variants=["Delta"])
    assert comparator.match_variant_renames(before, after, min_confidence=0.6) == []


def test_variant_match_score_returns_none_with_no_variant_map_regardless_of_labels():
    """No label-only fallback for variants either: _variant_match_score()
    must return None whenever variant_map is missing/blank on either
    side, never fall back to comparing the bare names."""
    assert comparator._variant_match_score("Delta", "Zeta", {}, {}) is None
    assert comparator._variant_match_score("Delta", "Zeta", None, None) is None


def test_match_variant_renames_never_matches_on_label_similarity_alone():
    """Regression for "remove label-only rename detection": "Delta" and
    "Zeta" score 0.667 on pure label similarity (SequenceMatcher) -- above
    any reasonable min_confidence -- but with no variant_map on either
    side there is no stable identity signal, so this must NOT be reported
    as a rename."""
    before = _blueprint(variants=["Alpha", "Delta"])
    after = _blueprint(variants=["Alpha", "Zeta"])
    assert comparator.match_variant_renames(before, after, min_confidence=0.1) == []

    report = comparator.compare(before, after, identity_url="https://example.com/x")
    assert report.variants_renamed == []
    assert report.variants_removed == ["Delta"]
    assert report.variants_added == ["Zeta"]


def test_compare_pulls_renamed_pair_out_of_added_and_removed():
    before = _blueprint(components=[_component("accessories", "Roof Carrier", selectors={"css": "#acc-42"})])
    after = _blueprint(components=[_component("accessories", "Roof Rack", selectors={"css": "#acc-42"})])
    report = comparator.compare(before, after, identity_url="https://example.com/x")

    assert report.components_added == []
    assert report.components_removed == []
    assert len(report.components_renamed) == 1
    assert report.components_renamed[0]["previous_label"] == "Roof Carrier"
    assert report.components_renamed[0]["current_label"] == "Roof Rack"


def test_compare_rename_detection_disabled_keeps_added_removed():
    before = _blueprint(components=[_component("accessories", "Roof Carrier", selectors={"css": "#acc-42"})])
    after = _blueprint(components=[_component("accessories", "Roof Rack", selectors={"css": "#acc-42"})])
    report = comparator.compare(before, after, identity_url="https://example.com/x", rename_detection_enabled=False)

    assert report.components_renamed == []
    assert len(report.components_added) == 1
    assert len(report.components_removed) == 1


def test_compare_ignored_fields_never_appear_in_modified_entries():
    before = _blueprint(components=[_component(
        "accessories", "Premium Mats", sample_attrs={"class": "active", "sessionId": "abc"},
    )])
    after = _blueprint(components=[_component(
        "accessories", "Premium Mats", sample_attrs={"class": "active", "sessionId": "xyz"},
    )])
    report = comparator.compare(before, after, identity_url="https://example.com/x", ignored_fields=["sessionId"])
    assert report.components_modified == []
    assert report.has_changes() is False


# ── diff_kinds (capability / UI component category appears or disappears) ──
def test_diff_kinds_detects_new_and_disappeared_kind():
    before = _blueprint(components=[_component("colors", "Red")])
    after = _blueprint(components=[_component("colors", "Red"), _component("capabilities", "360 View")])
    kinds_added, kinds_removed = comparator.diff_kinds(before, after)
    assert kinds_added == ["capabilities"]
    assert kinds_removed == []


# ── diff_runtime_api ──────────────────────────────────────────────────────────
def test_diff_runtime_api_detects_presence_and_camera_change():
    before = _blueprint(runtime_api={"present": False, "camera_count": 0, "color_count": 0, "variant_list": []})
    after = _blueprint(runtime_api={"present": True, "global_name": "ONE3D", "camera_count": 3, "color_count": 5, "variant_list": ["A"]})
    notes = comparator.diff_runtime_api(before, after)
    assert any("presence changed" in n for n in notes)
    assert any("Camera count changed" in n for n in notes)
    assert any("Runtime color count changed" in n for n in notes)
    assert any("variant list changed" in n for n in notes)


def test_diff_runtime_api_empty_when_unchanged():
    api = {"present": True, "global_name": "ONE3D", "camera_count": 2, "color_count": 4, "variant_list": ["A"]}
    before = _blueprint(runtime_api=api)
    after = _blueprint(runtime_api=api)
    assert comparator.diff_runtime_api(before, after) == []


# ── diff_structure ────────────────────────────────────────────────────────────
def test_diff_structure_detects_title_and_count_changes():
    before = _blueprint(title="Configurator A", components=[_component("colors", "Red")])
    after = _blueprint(title="Configurator B", components=[])
    notes = comparator.diff_structure(before, after)
    assert any("Page title changed" in n for n in notes)
    assert any("Total component count changed" in n for n in notes)


# ── compare() end-to-end ──────────────────────────────────────────────────────
def test_compare_assembles_a_full_report():
    before = _blueprint(
        variants=["Red", "Blue"],
        components=[_component("colors", "Pearl White", count=1), _component("accessories", "Roof Rack")],
        runtime_api={"present": True, "camera_count": 2, "color_count": 2, "variant_list": ["Red", "Blue"]},
        title="Site",
    )
    after = _blueprint(
        variants=["Red", "Green"],
        components=[_component("colors", "Pearl White", count=2), _component("colors", "Midnight Black")],
        runtime_api={"present": True, "camera_count": 3, "color_count": 2, "variant_list": ["Red", "Green"]},
        title="Site",
    )
    report = comparator.compare(before, after, identity_url="https://example.com/x", baseline_timestamp="2026-01-01T00:00:00")

    assert report.status == STATUS_COMPARED
    assert report.variants_added == ["Green"]
    assert report.variants_removed == ["Blue"]
    assert {"kind": "colors", "label": "Midnight Black", "source": "pattern", "count": 1} in report.components_added
    assert {"kind": "accessories", "label": "Roof Rack", "source": "pattern", "count": 1} in report.components_removed
    # "Pearl White" exists on both sides but its own count changed --
    # exact entity-level modified detection, not folded into the
    # kind-level count_deltas aggregate.
    assert report.components_modified == [{
        "kind": "colors", "label": "Pearl White",
        "changes": [{"field": "count", "previous": 1, "current": 2}],
    }]
    assert report.kinds_removed == ["accessories"]
    assert any("Camera count changed" in n for n in report.runtime_api_changes)
    assert report.has_changes() is True
    assert report.summary() != ""


def test_compare_reports_only_modified_items_still_has_changes():
    """An entity that persists on both sides with a changed property, and
    nothing else different, must still register as a change -- not get
    silently dropped just because no item was added or removed."""
    before = _blueprint(components=[_component("accessories", "Premium Mats", count=1)])
    after = _blueprint(components=[_component("accessories", "Premium Mats", count=0)])
    report = comparator.compare(before, after, identity_url="https://example.com/x")

    assert report.components_added == []
    assert report.components_removed == []
    assert len(report.components_modified) == 1
    assert report.has_changes() is True
    assert "1 modified" in report.summary()


def test_compare_reports_no_changes_when_blueprints_are_identical():
    bp = _blueprint(variants=["Red"], components=[_component("colors", "Red")])
    report = comparator.compare(bp, bp, identity_url="https://example.com/x")
    assert report.has_changes() is False
    assert "No structural differences" in report.summary()


def test_compare_to_dict_is_json_serializable():
    import json
    before = _blueprint(variants=["Red"])
    after = _blueprint(variants=["Red", "Blue"])
    report = comparator.compare(before, after, identity_url="https://example.com/x")
    json.dumps(report.to_dict())  # must not raise
