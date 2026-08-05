"""Unit tests -- engines/baseline_comparison/findings.py
(BaselineComparisonReport's own counts()/grouped_by_category()/has_changes()/
summary()/to_dict() behavior), independent of how comparator.compare()
happens to populate the fields."""
from __future__ import annotations

import json

from engines.baseline_comparison.findings import STATUS_COMPARED, BaselineComparisonReport


def _report(**overrides) -> BaselineComparisonReport:
    defaults = dict(identity_url="https://example.com/x", mode="compare", status=STATUS_COMPARED)
    defaults.update(overrides)
    return BaselineComparisonReport(**defaults)


# ── counts() ─────────────────────────────────────────────────────────────────
def test_counts_combines_variants_and_components_per_dimension():
    report = _report(
        variants_added=["Alpha"], variants_removed=[],
        variants_modified=[{"variant": "SIGMA", "changes": []}],
        variants_renamed=[],
        components_added=[{"kind": "colors", "label": "Red"}],
        components_removed=[{"kind": "colors", "label": "Blue"}, {"kind": "colors", "label": "Green"}],
        components_modified=[],
        components_renamed=[{"kind": "accessories", "previous_label": "A", "current_label": "B"}],
    )
    assert report.counts() == {"added": 2, "removed": 2, "modified": 1, "renamed": 1}


def test_counts_all_zero_when_nothing_changed():
    assert _report().counts() == {"added": 0, "removed": 0, "modified": 0, "renamed": 0}


# ── has_changes() ────────────────────────────────────────────────────────────
def test_has_changes_true_when_only_renamed_present():
    """A pure rename (nothing added/removed/modified) must still count as
    a change -- renaming isn't a "no-op" from a drift-tracking perspective."""
    report = _report(components_renamed=[{"kind": "accessories", "previous_label": "A", "current_label": "B"}])
    assert report.has_changes() is True


def test_has_changes_false_when_everything_empty():
    assert _report().has_changes() is False


# ── summary() ────────────────────────────────────────────────────────────────
def test_summary_mentions_renamed_counts():
    report = _report(
        components_renamed=[{"kind": "accessories", "previous_label": "A", "current_label": "B"}],
    )
    assert "1 renamed" in report.summary()


# ── grouped_by_category() ───────────────────────────────────────────────────
def test_grouped_by_category_groups_variants_components_and_runtime_api():
    report = _report(
        variants_added=["Alpha"],
        components_added=[{"kind": "colors", "label": "Red"}],
        components_removed=[{"kind": "colors", "label": "Blue"}],
        components_modified=[{"kind": "accessories", "label": "Premium Mats", "changes": []}],
        components_renamed=[{"kind": "accessories", "previous_label": "Roof Carrier", "current_label": "Roof Rack"}],
        runtime_api_changes=["Camera count changed: 0 -> 3"],
    )
    grouped = report.grouped_by_category()

    assert grouped["variants"]["added"] == ["Alpha"]
    assert grouped["colors"]["added"] == [{"kind": "colors", "label": "Red"}]
    assert grouped["colors"]["removed"] == [{"kind": "colors", "label": "Blue"}]
    assert grouped["accessories"]["modified"] == [{"kind": "accessories", "label": "Premium Mats", "changes": []}]
    assert grouped["accessories"]["renamed"] == [
        {"kind": "accessories", "previous_label": "Roof Carrier", "current_label": "Roof Rack"}
    ]
    assert grouped["runtime_api"] == {"changes": ["Camera count changed: 0 -> 3"]}


def test_grouped_by_category_omits_categories_with_no_changes():
    """A category (or the whole "variants" bucket) with nothing to show
    must be entirely absent, never an empty heading."""
    report = _report(components_added=[{"kind": "colors", "label": "Red"}])
    grouped = report.grouped_by_category()

    assert "variants" not in grouped
    assert "runtime_api" not in grouped
    assert set(grouped) == {"colors"}


def test_grouped_by_category_empty_dict_when_nothing_changed():
    assert _report().grouped_by_category() == {}


# ── to_dict() ────────────────────────────────────────────────────────────────
def test_to_dict_includes_counts_and_grouped_by_category_and_renamed_keys():
    report = _report(components_renamed=[{"kind": "accessories", "previous_label": "A", "current_label": "B"}])
    d = report.to_dict()
    assert "counts" in d
    assert "grouped_by_category" in d
    assert "variants_renamed" in d
    assert "components_renamed" in d
    json.dumps(d)  # must not raise
