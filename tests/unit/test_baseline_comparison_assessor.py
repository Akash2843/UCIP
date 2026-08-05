"""Unit tests -- engines/baseline_comparison/assessor.py
(BaselineComparisonAssessor), the package's single public facade.

Every test passes `baselines_dir=tmp_path` explicitly so nothing here
ever touches the real project's baselines/ directory.
"""
from __future__ import annotations

from discovery.blueprint import Component, WebsiteBlueprint
from engines.baseline_comparison.assessor import BaselineComparisonAssessor
from engines.baseline_comparison.findings import (
    STATUS_BASELINE_CREATED,
    STATUS_COMPARED,
    STATUS_ERROR,
    STATUS_NO_BASELINE,
)


def _blueprint(url="https://example.com/x", variants=None, components=None):
    return WebsiteBlueprint(
        url=url, title="Example Configurator",
        variants=variants or ["Red", "Blue"],
        components=components or [Component(kind="colors", source="pattern", label="Red")],
    )


def test_assess_returns_none_when_blueprint_is_none(tmp_path):
    result = BaselineComparisonAssessor().assess(None, mode="compare", baselines_dir=tmp_path)
    assert result is None


def test_create_mode_saves_a_baseline_and_reports_created(tmp_path):
    result = BaselineComparisonAssessor().assess(_blueprint(), mode="create", baselines_dir=tmp_path)
    assert result.status == STATUS_BASELINE_CREATED
    assert result.mode == "create"
    assert list(tmp_path.glob("*.json"))  # a file was actually written


def test_compare_mode_with_no_prior_baseline_reports_no_baseline(tmp_path):
    result = BaselineComparisonAssessor().assess(_blueprint(), mode="compare", baselines_dir=tmp_path)
    assert result.status == STATUS_NO_BASELINE
    assert result.has_changes() is False


def test_create_then_compare_with_identical_blueprint_finds_no_changes(tmp_path):
    bp = _blueprint()
    BaselineComparisonAssessor().assess(bp, mode="create", baselines_dir=tmp_path)
    result = BaselineComparisonAssessor().assess(bp, mode="compare", baselines_dir=tmp_path)
    assert result.status == STATUS_COMPARED
    assert result.has_changes() is False


def test_create_then_compare_with_changed_blueprint_detects_the_diff(tmp_path):
    original = _blueprint(components=[Component(kind="colors", source="pattern", label="Red")])
    BaselineComparisonAssessor().assess(original, mode="create", baselines_dir=tmp_path)

    changed = _blueprint(
        variants=["Red", "Green"],
        components=[
            Component(kind="colors", source="pattern", label="Red"),
            Component(kind="accessories", source="pattern", label="Roof Rack"),
        ],
    )
    result = BaselineComparisonAssessor().assess(changed, mode="compare", baselines_dir=tmp_path)

    assert result.status == STATUS_COMPARED
    assert result.variants_added == ["Green"]
    assert result.variants_removed == ["Blue"]
    assert any(c["label"] == "Roof Rack" for c in result.components_added)
    assert result.has_changes() is True


def test_create_then_compare_detects_a_modified_property_on_a_persisting_item(tmp_path):
    """An accessory/color/etc. that exists in both runs but had one of its
    own discovered properties change (not just added/removed) must show
    up as an entity-level modification, with the exact previous/current
    value -- not just a kind-level count that happens not to move."""
    original = _blueprint(components=[Component(kind="accessories", source="pattern", label="Premium Mats", count=1)])
    BaselineComparisonAssessor().assess(original, mode="create", baselines_dir=tmp_path)

    changed = _blueprint(components=[Component(kind="accessories", source="pattern", label="Premium Mats", count=0)])
    result = BaselineComparisonAssessor().assess(changed, mode="compare", baselines_dir=tmp_path)

    assert result.status == STATUS_COMPARED
    assert result.components_added == []
    assert result.components_removed == []
    assert result.components_modified == [{
        "kind": "accessories", "label": "Premium Mats",
        "changes": [{"field": "count", "previous": 1, "current": 0}],
    }]
    assert result.has_changes() is True


def test_default_mode_is_compare_when_none_given(tmp_path):
    """No `mode` argument and no `settings` -- falls back to Settings()
    real default (config/config.json's "baseline_comparison.mode":
    "compare"), never crashes just because a full config object wasn't
    threaded through."""
    result = BaselineComparisonAssessor().assess(_blueprint(), baselines_dir=tmp_path)
    assert result.mode == "compare"
    assert result.status == STATUS_NO_BASELINE


def test_assess_never_raises_when_comparator_blows_up(tmp_path, monkeypatch):
    import engines.baseline_comparison.assessor as assessor_module

    def _boom(*a, **kw):
        raise RuntimeError("boom")

    bp = _blueprint()
    BaselineComparisonAssessor().assess(bp, mode="create", baselines_dir=tmp_path)
    monkeypatch.setattr(assessor_module.comparator, "compare", _boom)

    result = BaselineComparisonAssessor().assess(bp, mode="compare", baselines_dir=tmp_path)
    assert result.status == STATUS_ERROR
    assert "boom" in result.structural_notes[0]


def test_second_create_overwrites_the_first_baseline(tmp_path):
    BaselineComparisonAssessor().assess(_blueprint(variants=["Red"]), mode="create", baselines_dir=tmp_path)
    BaselineComparisonAssessor().assess(_blueprint(variants=["Red", "Green"]), mode="create", baselines_dir=tmp_path)

    result = BaselineComparisonAssessor().assess(_blueprint(variants=["Red", "Green"]), mode="compare", baselines_dir=tmp_path)
    assert result.status == STATUS_COMPARED
    assert result.has_changes() is False


def test_against_run_loads_a_specific_historical_snapshot(tmp_path):
    """Enhancement 4: comparing against any previously saved snapshot,
    not just the canonical baseline -- archive_snapshot() (not
    save_baseline()) is how Discovery Compare's automatic history gets
    populated in production; assess(against_run=...) must read from it."""
    from engines.baseline_comparison.storage import archive_snapshot

    archive_snapshot(tmp_path, "https://example.com/x", {
        "url": "https://example.com/x", "variants": ["Red"], "variant_count": 1,
        "components": [], "component_count": 0,
        "runtime_api": {"present": False, "camera_count": 0, "color_count": 0, "variant_list": []},
    })
    archive_snapshot(tmp_path, "https://example.com/x", {
        "url": "https://example.com/x", "variants": ["Red", "Blue"], "variant_count": 2,
        "components": [], "component_count": 0,
        "runtime_api": {"present": False, "camera_count": 0, "color_count": 0, "variant_list": []},
    })

    current = _blueprint(variants=["Red", "Blue", "Green"])
    result = BaselineComparisonAssessor().assess(current, mode="compare", baselines_dir=tmp_path, against_run=1)

    assert result.status == STATUS_COMPARED
    # Against run #1 (["Red"]), both Blue and Green are new.
    assert set(result.variants_added) == {"Blue", "Green"}


def test_against_run_not_found_reports_no_baseline(tmp_path):
    result = BaselineComparisonAssessor().assess(_blueprint(), mode="compare", baselines_dir=tmp_path, against_run=5)
    assert result.status == STATUS_NO_BASELINE
    assert "5" in result.structural_notes[0]


def test_against_run_omitted_uses_the_canonical_baseline_as_before(tmp_path):
    """Backward compatibility: every existing caller (Full Validation's
    _compute_report_sections in gui/app.py and launcher.py, and Discovery
    Compare's own default path) never passes against_run and must keep
    getting today's exact behavior."""
    bp = _blueprint(variants=["Red"])
    BaselineComparisonAssessor().assess(bp, mode="create", baselines_dir=tmp_path)

    changed = _blueprint(variants=["Red", "Blue"])
    result = BaselineComparisonAssessor().assess(changed, mode="compare", baselines_dir=tmp_path)
    assert result.status == STATUS_COMPARED
    assert result.variants_added == ["Blue"]


def test_assess_threads_ignored_fields_and_rename_settings_from_cfg(tmp_path):
    """Settings-driven config (Enhancements 3/8) must actually reach
    comparator.compare(), not just exist as unused properties."""
    class _FakeSettings:
        baseline_comparison_mode = "compare"
        baseline_comparison_ignored_fields = ["sessionId"]
        baseline_comparison_rename_detection_enabled = False
        baseline_comparison_rename_confidence_threshold = 0.6

        def get(self, *a, **k):
            return None

    original = _blueprint(components=[
        Component(kind="accessories", source="pattern", label="Premium Mats",
                  sample_attrs={"class": "active", "sessionId": "abc"}),
    ])
    BaselineComparisonAssessor().assess(original, mode="create", baselines_dir=tmp_path)

    changed = _blueprint(components=[
        Component(kind="accessories", source="pattern", label="Roof Rack",
                  sample_attrs={"class": "active", "sessionId": "xyz"}),
    ])
    result = BaselineComparisonAssessor().assess(changed, settings=_FakeSettings(), baselines_dir=tmp_path)

    # rename_detection_enabled=False -- must NOT match "Premium Mats" -> "Roof Rack".
    assert result.components_renamed == []
    assert any(c["label"] == "Premium Mats" for c in result.components_removed)
    assert any(c["label"] == "Roof Rack" for c in result.components_added)


def test_disabled_by_default_in_real_settings():
    """The actual production default (config/config.json) must be False
    -- this is the "disabled by default" contract the feature spec
    requires, asserted directly against the real config rather than a
    fake."""
    from config.settings import Settings
    assert Settings().baseline_comparison_enabled is False
