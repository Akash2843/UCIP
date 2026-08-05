"""Integration tests — plugins/validators/accessories.py's additive FOVE
reconciliation fold-in.

AccessoriesPage.validate_all() already computes real cross-channel evidence
per item (accessory_conflict_crosscheck's ConflictFinding plus
scene_confirmed_add/remove), and this plugin adapts that already-computed
evidence into reconcile_findings()'s input shape, gated purely by
fold_reconciliation()'s own existing functional_outcome.reconciliation_enabled
check. AccessoriesPage.validate_all is monkeypatched to a fast, controlled
return value so these tests isolate exactly the adapter/fold-in seam in
run(), not the real DOM loop (already covered elsewhere, e.g.
tests/unit/test_accessories_progress.py).

A bare scene_confirmed_add/remove is False is NOT self-corroborating (see
plugins/validators/accessories.py::_accessory_findings — ONE3D's attach
animation can still be resolving when the scene list is read, so "didn't
grow yet" alone is not proof of a defect). _accessory_findings() requires the
DOM's own added-count (dom_added_before_add/after_add,
dom_added_before_remove/after_remove) to independently corroborate the
mismatch before escalating to a FAIL; an uncorroborated read still surfaces
as a finding, just as WARNING rather than FAIL. Tests below cover both the
corroborated (FAIL) and uncorroborated (WARNING) shapes explicitly.
"""
from __future__ import annotations

from discovery.blueprint import Component
from pages.accessories_page import AccessoriesPage
from plugins.validators.accessories import AccessoriesPlugin

from tests.conftest import FakeDriver, FakeLogger


def _component() -> Component:
    return Component(kind="accessories", source="pattern")


def _enable_reconciliation(monkeypatch):
    from config.settings import Settings
    monkeypatch.setattr(
        Settings, "get",
        lambda self, key, default=None: (
            True if key == "functional_outcome.reconciliation_enabled" else default
        ),
    )


def _run(monkeypatch, fake_result, enable=True):
    if enable:
        _enable_reconciliation(monkeypatch)

    def _fake_validate_all(self, variant="", on_progress=None, should_stop=None):
        return fake_result

    monkeypatch.setattr(AccessoriesPage, "validate_all", _fake_validate_all)
    return AccessoriesPlugin().run(
        FakeDriver(), FakeLogger(), _component(), variant="GT+", context={"vp": None},
    )


# ── Non-intrusive / off by default ──────────────────────────────────────────
def test_reconciliation_disabled_by_default_leaves_result_untouched():
    from config.settings import Settings
    assert Settings().functional_outcome_reconciliation_enabled is False


def test_clean_result_untouched_regardless_of_flag(monkeypatch):
    clean = {"Mud Flap": {"add": True, "remove": True, "thumbnail": True,
                          "scene_confirmed_add": True, "scene_confirmed_remove": True,
                          "conflict_finding": None, "conflict_finding_remove": None,
                          "appearance_findings": None}}
    result = _run(monkeypatch, clean, enable=True)
    assert result == clean


def test_defect_result_unaffected_when_reconciliation_disabled(monkeypatch):
    """Same defect scenario, flag off (the real default) — the reported
    result must be byte-identical to today regardless of what the page
    object already computed."""
    defective = {"Mud Flap": {"scene_confirmed_add": False}}
    result = _run(monkeypatch, defective, enable=False)
    assert result == defective


# ── Fold-in per signal ───────────────────────────────────────────────────────
def test_scene_confirmed_add_false_corroborated_folds_in_a_fail(monkeypatch):
    """DOM's own added-count independently agrees something changed while
    the scene list didn't — a genuine, corroborated mismatch."""
    result = _run(monkeypatch, {"Mud Flap": {
        "scene_confirmed_add": False,
        "dom_added_before_add": 1, "dom_added_after_add": 2,
    }})
    assert isinstance(result, list)
    extra = [c for c in result if c["name"] == "accessories FUNCTIONAL OUTCOME"]
    assert len(extra) == 1
    assert extra[0]["status"] == "FAIL"


def test_scene_confirmed_add_false_corroborated_item_itself_reports_fail(monkeypatch):
    """Production Freeze audit, Finding 1 (docs/PRODUCTION_FREEZE_AUDIT.md):
    it's not just the added 'accessories FUNCTIONAL OUTCOME' row that must
    say FAIL — the accessory's OWN entry (here, 'Mud Flap') must too, via
    fold_reconciliation()'s status_from_nested_dict() flattening, not the
    pre-fix stringified-dict repr that could never equal "FAIL"."""
    result = _run(monkeypatch, {"Mud Flap": {
        "scene_confirmed_add": False,
        "dom_added_before_add": 1, "dom_added_after_add": 2,
    }})
    own_entry = [c for c in result if c["name"] == "Mud Flap"]
    assert len(own_entry) == 1
    assert own_entry[0]["status"] == "FAIL"


def test_scene_confirmed_add_false_uncorroborated_folds_in_a_warning(monkeypatch):
    """DOM's own added-count ALSO shows no change — both signals agree
    nothing has happened yet, at least as consistent with a still-resolving
    attach animation as with a real defect. Must surface (never silently
    dropped) but only as WARNING, not a maximum-confidence FAIL."""
    result = _run(monkeypatch, {"Mud Flap": {
        "scene_confirmed_add": False,
        "dom_added_before_add": 1, "dom_added_after_add": 1,
    }})
    extra = [c for c in result if c["name"] == "accessories FUNCTIONAL OUTCOME"]
    assert len(extra) == 1
    assert extra[0]["status"] == "WARNING"


def test_scene_confirmed_add_false_dom_count_unavailable_folds_in_a_warning(monkeypatch):
    """No DOM count captured at all (None) — can't corroborate either way,
    so this must never escalate to FAIL from a single channel alone."""
    result = _run(monkeypatch, {"Mud Flap": {"scene_confirmed_add": False}})
    extra = [c for c in result if c["name"] == "accessories FUNCTIONAL OUTCOME"]
    assert len(extra) == 1
    assert extra[0]["status"] == "WARNING"


def test_scene_confirmed_remove_false_corroborated_folds_in_a_fail(monkeypatch):
    result = _run(monkeypatch, {"Roof Rail": {
        "scene_confirmed_remove": False,
        "dom_added_before_remove": 2, "dom_added_after_remove": 1,
    }})
    extra = [c for c in result if c["name"] == "accessories FUNCTIONAL OUTCOME"]
    assert len(extra) == 1
    assert extra[0]["status"] == "FAIL"


def test_scene_confirmed_remove_false_uncorroborated_folds_in_a_warning(monkeypatch):
    result = _run(monkeypatch, {"Roof Rail": {
        "scene_confirmed_remove": False,
        "dom_added_before_remove": 2, "dom_added_after_remove": 2,
    }})
    extra = [c for c in result if c["name"] == "accessories FUNCTIONAL OUTCOME"]
    assert len(extra) == 1
    assert extra[0]["status"] == "WARNING"


def test_conflict_finding_is_defect_folds_in_a_fail(monkeypatch):
    result = _run(monkeypatch, {
        "Door Visor": {"conflict_finding": {"kind": "scene_retains_stale_mesh",
                                            "is_defect": True, "detail": "x"}},
    })
    extra = [c for c in result if c["name"] == "accessories FUNCTIONAL OUTCOME"]
    assert len(extra) == 1
    assert extra[0]["status"] == "FAIL"


def test_conflict_finding_not_defect_never_folds_in(monkeypatch):
    """CONFLICT_FIRED (both sides agree — a real business rule, not a
    defect) must never surface as a finding."""
    result = _run(monkeypatch, {
        "Door Visor": {"conflict_finding": {"kind": "conflict_fired",
                                            "is_defect": False, "detail": "x"}},
    })
    assert result == {
        "Door Visor": {"conflict_finding": {"kind": "conflict_fired",
                                            "is_defect": False, "detail": "x"}},
    }


def test_appearance_finding_is_defect_folds_in_a_fail(monkeypatch):
    result = _run(monkeypatch, {
        "Seat Cover": {"appearance_findings": [
            {"kind": "ghost_appearance", "is_defect": True, "detail": "x"},
        ]},
    })
    extra = [c for c in result if c["name"] == "accessories FUNCTIONAL OUTCOME"]
    assert len(extra) == 1
    assert extra[0]["status"] == "FAIL"


def test_multiple_defects_still_fold_in_exactly_one_check(monkeypatch):
    """Severity reconciliation, not accumulation — many defect signals
    across many items still add exactly one FUNCTIONAL OUTCOME entry."""
    result = _run(monkeypatch, {
        "A": {"scene_confirmed_add": False},
        "B": {"conflict_finding_remove": {"kind": "ghost_ui_state", "is_defect": True}},
        "C": {"appearance_findings": [{"kind": "ghost_appearance", "is_defect": True}]},
    })
    extra = [c for c in result if c["name"] == "accessories FUNCTIONAL OUTCOME"]
    assert len(extra) == 1


# ── Fault tolerance ──────────────────────────────────────────────────────────
def test_malformed_result_never_raises(monkeypatch):
    _enable_reconciliation(monkeypatch)
    for bad in (None, [], "not a dict", 42):
        def _fake_validate_all(self, variant="", on_progress=None, should_stop=None, _bad=bad):
            return _bad

        monkeypatch.setattr(AccessoriesPage, "validate_all", _fake_validate_all)
        result = AccessoriesPlugin().run(
            FakeDriver(), FakeLogger(), _component(), variant="GT+", context={"vp": None},
        )
        assert result == bad   # untouched — no findings extractable, no crash


def test_reconciliation_failure_never_propagates(monkeypatch):
    _enable_reconciliation(monkeypatch)
    monkeypatch.setattr(AccessoriesPage, "validate_all",
                        lambda self, variant="", on_progress=None, should_stop=None: {"X": {"scene_confirmed_add": False}})
    monkeypatch.setattr(AccessoriesPlugin, "_accessory_findings",
                        lambda result: (_ for _ in ()).throw(RuntimeError("boom")))
    logger = FakeLogger()
    result = AccessoriesPlugin().run(
        FakeDriver(), logger, _component(), variant="GT+", context={"vp": None},
    )
    assert result == {"X": {"scene_confirmed_add": False}}   # degraded to original, not raised
    assert any("FOVE reconciliation failed" in m for m in logger.messages("WARNING"))
