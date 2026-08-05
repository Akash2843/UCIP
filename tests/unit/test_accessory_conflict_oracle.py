"""Unit tests — engines/functional_outcome/oracles/accessory_conflict_crosscheck.py.
Pure data-function tests, no driver needed."""
from __future__ import annotations

from engines.functional_outcome.oracles.accessory_conflict_crosscheck import (
    APPEARANCE_OBSERVED,
    CONFLICT_FIRED,
    DEFAULT_RESTORED,
    GHOST_APPEARANCE,
    GHOST_UI_STATE,
    SCENE_RETAINS_STALE_MESH,
    check_appearances,
    check_dom_scene_agreement,
    corroborate_scene_absence,
    detect_conflict,
)


# ── detect_conflict ──────────────────────────────────────────────────────────
def test_no_conflict_on_plain_add():
    assert detect_conflict(["A"], ["A", "B"]) is None


def test_no_conflict_when_nothing_changes():
    assert detect_conflict(["A", "B"], ["A", "B"]) is None


def test_no_conflict_when_either_capture_unavailable():
    assert detect_conflict(None, ["A"]) is None
    assert detect_conflict(["A"], None) is None
    assert detect_conflict(None, None) is None


def test_conflict_detected_when_unrelated_mesh_vanishes():
    finding = detect_conflict(["A", "B"], ["A", "C"])
    assert finding is not None
    assert finding.kind == CONFLICT_FIRED
    assert finding.vanished_from_scene == ["B"]
    assert finding.appeared_in_scene == ["C"]
    assert finding.scene_added_before == 2
    assert finding.scene_added_after == 2


def test_triggering_mesh_excluded_from_vanished_set():
    """A deliberate remove of exactly the mesh we acted on is not a
    side-effect conflict."""
    finding = detect_conflict(["A", "B"], ["B"], triggering_mesh="A")
    assert finding is None


def test_triggering_mesh_accepts_multiple_meshes():
    """One UI accessory can attach multiple meshes (engine-side merged
    companions) — removing it deliberately drops ALL of them, and none
    may be misread as a conflict side effect."""
    finding = detect_conflict(["A", "A_COMPANION", "B"], ["B"],
                              triggering_mesh=["A", "A_COMPANION"])
    assert finding is None

    finding = detect_conflict(["A", "A_COMPANION", "B"], [],
                              triggering_mesh=["A", "A_COMPANION"])
    assert finding is not None
    assert finding.vanished_from_scene == ["B"]


def test_triggering_mesh_does_not_hide_a_real_conflict():
    """We removed A deliberately AND B vanished as a side effect — B must
    still be reported even though A is excluded."""
    finding = detect_conflict(["A", "B", "C"], ["C"], triggering_mesh="A")
    assert finding is not None
    assert finding.vanished_from_scene == ["B"]


def test_never_raises_on_duplicate_or_unordered_input():
    finding = detect_conflict(["B", "A", "A"], ["A"])
    assert finding is not None
    assert finding.vanished_from_scene == ["B"]


# ── check_dom_scene_agreement ────────────────────────────────────────────────
def test_dom_and_scene_agree_stays_conflict_fired_not_a_defect():
    finding = detect_conflict(["A", "B"], ["A", "C"])   # scene net delta 0
    result = check_dom_scene_agreement(finding, dom_added_before=2, dom_added_after=2)
    assert result.kind == CONFLICT_FIRED
    assert result.is_defect is False


def test_dom_drops_more_than_scene_flags_stale_mesh_defect():
    """The exact scenario asked for: UI shows the conflicting accessory
    removed (dom count drops more), but getAddedAccList() didn't drop to
    match — the 3D scene may still be rendering it."""
    finding = detect_conflict(["A", "B"], ["A"])        # scene delta -1
    result = check_dom_scene_agreement(finding, dom_added_before=2, dom_added_after=0)  # dom delta -2
    assert result.kind == SCENE_RETAINS_STALE_MESH
    assert result.is_defect is True
    assert "scene may still be rendering" in result.detail


def test_dom_drops_less_than_scene_flags_ghost_ui_defect():
    """The opposite direction: the scene lost an accessory but the DOM
    still shows the same added-count — a ghost UI state."""
    finding = detect_conflict(["A", "B"], ["A"])        # scene delta -1
    result = check_dom_scene_agreement(finding, dom_added_before=2, dom_added_after=2)  # dom delta 0
    assert result.kind == GHOST_UI_STATE
    assert result.is_defect is True


def test_to_dict_round_trips_all_fields():
    finding = detect_conflict(["A", "B"], ["A"])
    check_dom_scene_agreement(finding, dom_added_before=2, dom_added_after=0)
    d = finding.to_dict()
    assert d["kind"] == SCENE_RETAINS_STALE_MESH
    assert d["is_defect"] is True
    assert d["vanished_from_scene"] == ["B"]
    assert d["dom_added_before"] == 2 and d["dom_added_after"] == 0


# ── check_appearances (symmetric REMOVE-side check) ──────────────────────────
def test_no_appearances_reports_nothing():
    assert check_appearances(["A", "B"], ["A"], triggering_mesh=["B"]) == []


def test_unreadable_captures_report_nothing():
    assert check_appearances(None, ["A"]) == []
    assert check_appearances(["A"], None) == []


def test_unknown_mesh_returning_is_default_restoration_not_a_defect():
    """The engine restoring a factory-default mesh (never part of the
    accessory catalog's behavioral mapping) is expected business logic."""
    findings = check_appearances(
        ["ACC_SEAT_COVER"], ["DEFAULT_SEAT"],
        triggering_mesh=["ACC_SEAT_COVER"],
        known_catalog_meshes={"ACC_SEAT_COVER", "ACC_ROOF_RAILS"},
        ui_added_count=0,
    )
    assert len(findings) == 1
    assert findings[0].kind == DEFAULT_RESTORED
    assert findings[0].is_defect is False
    assert findings[0].appeared_in_scene == ["DEFAULT_SEAT"]


def test_known_catalog_mesh_with_no_ui_add_is_ghost_appearance_defect():
    findings = check_appearances(
        ["ACC_SEAT_COVER"], ["ACC_ROOF_RAILS"],
        triggering_mesh=["ACC_SEAT_COVER"],
        known_catalog_meshes={"ACC_SEAT_COVER", "ACC_ROOF_RAILS"},
        ui_added_count=0,
    )
    assert len(findings) == 1
    assert findings[0].kind == GHOST_APPEARANCE
    assert findings[0].is_defect is True
    assert findings[0].appeared_in_scene == ["ACC_ROOF_RAILS"]


def test_known_catalog_mesh_with_ui_agreement_is_observed_not_defect():
    findings = check_appearances(
        ["ACC_SEAT_COVER"], ["ACC_ROOF_RAILS"],
        triggering_mesh=["ACC_SEAT_COVER"],
        known_catalog_meshes={"ACC_SEAT_COVER", "ACC_ROOF_RAILS"},
        ui_added_count=1,
    )
    assert len(findings) == 1
    assert findings[0].kind == APPEARANCE_OBSERVED
    assert findings[0].is_defect is False


def test_known_catalog_mesh_without_ui_count_degrades_to_observed():
    """No DOM corroboration available -> observed, never a guessed defect
    (the ORVM lesson, applied symmetrically)."""
    findings = check_appearances(
        ["ACC_SEAT_COVER"], ["ACC_ROOF_RAILS"],
        triggering_mesh=["ACC_SEAT_COVER"],
        known_catalog_meshes={"ACC_SEAT_COVER", "ACC_ROOF_RAILS"},
        ui_added_count=None,
    )
    assert len(findings) == 1
    assert findings[0].kind == APPEARANCE_OBSERVED
    assert findings[0].is_defect is False


def test_mixed_appearances_produce_one_finding_per_group():
    findings = check_appearances(
        ["ACC_SEAT_COVER"], ["DEFAULT_SEAT", "ACC_ROOF_RAILS"],
        triggering_mesh=["ACC_SEAT_COVER"],
        known_catalog_meshes={"ACC_SEAT_COVER", "ACC_ROOF_RAILS"},
        ui_added_count=0,
    )
    kinds = {f.kind for f in findings}
    assert kinds == {DEFAULT_RESTORED, GHOST_APPEARANCE}


def test_triggering_meshes_never_count_as_appearances():
    findings = check_appearances(
        [], ["ACC_SEAT_COVER"],
        triggering_mesh=["ACC_SEAT_COVER"],
        known_catalog_meshes={"ACC_SEAT_COVER"},
        ui_added_count=0,
    )
    assert findings == []


def test_check_appearances_never_raises_on_garbage():
    assert check_appearances(None, None, triggering_mesh=42) == []  # type: ignore[arg-type]


# ── corroborate_scene_absence ────────────────────────────────────────────────
def test_dom_count_moved_corroborates_the_defect():
    """DOM's own added-count independently agrees something should have
    changed while the scene list didn't — a genuine, corroborated mismatch."""
    assert corroborate_scene_absence(1, 2) is True
    assert corroborate_scene_absence(2, 1) is True


def test_dom_count_unchanged_does_not_corroborate():
    """Both signals agree nothing has happened yet — at least as consistent
    with a still-resolving attach animation as with a real defect, so this
    alone must never corroborate a confirmed-defect verdict."""
    assert corroborate_scene_absence(1, 1) is False
    assert corroborate_scene_absence(0, 0) is False


def test_dom_count_unavailable_never_guessed():
    assert corroborate_scene_absence(None, 1) is None
    assert corroborate_scene_absence(1, None) is None
    assert corroborate_scene_absence(None, None) is None
