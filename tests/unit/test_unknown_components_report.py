"""Unit tests — reports/unknown_components.py (detailed Unknown Interactive
Component reporting). Pure reporting logic: every case constructs a
blueprint by hand and checks the derived diagnostic entry, never touching
a real browser."""
from __future__ import annotations

import json

from discovery.blueprint import Component, WebsiteBlueprint
from reports.unknown_components import build_section


def _bp(components):
    return WebsiteBlueprint(variants=["A"], components=components)


# ── Degrades gracefully ──────────────────────────────────────────────────
def test_none_blueprint_returns_empty_list():
    assert build_section(None) == []


def test_no_unresolved_components_returns_empty_list():
    bp = _bp([Component(kind="colors", source="pattern", confidence=0.9)])
    assert build_section(bp) == []


# ── interactive_cluster ──────────────────────────────────────────────────
def test_interactive_cluster_with_semantic_guess():
    bp = _bp([Component(
        kind="interactive_cluster", source="heuristic", confidence=0.4,
        label="controls:Exterior", evidence=["Exterior"],
        semantic_kind="views", selectors={"css": 'button[class="ext-btn"]'},
    )])
    entries = build_section(bp)
    assert len(entries) == 1
    e = entries[0]
    assert e["kind"] == "interactive_cluster"
    assert e["label"] == "controls:Exterior"
    assert e["confidence"] == 0.4
    assert e["evidence"] == ["Exterior"]
    assert e["dom_location"] == {"source": "css_selector", "css": 'button[class="ext-btn"]'}
    assert e["screenshot_reference"] is None    # flight_recorder off by default
    assert "structural census" in e["reason_unresolved"]
    assert "'views'" in e["reason_unresolved"]
    assert "views" in e["recommendation"]


def test_interactive_cluster_without_semantic_guess():
    bp = _bp([Component(
        kind="interactive_cluster", source="heuristic", confidence=0.4,
        label="controls:5 unlabeled", evidence=[],
        selectors={"css": "div"},
    )])
    e = build_section(bp)[0]
    assert "No semantic guess" in e["recommendation"]
    assert "Best-effort semantic guess" not in e["reason_unresolved"]


# ── feature_cluster ───────────────────────────────────────────────────────
def test_feature_cluster_confirmation_disabled(monkeypatch):
    from config.settings import Settings
    monkeypatch.setattr(Settings, "get", lambda self, key, default=None: (
        False if key == "discovery.generic_capability_confirmation.enabled" else default))

    bp = _bp([Component(
        kind="feature_cluster", source="heuristic", confidence=0.45,
        label="feature:gallery", semantic_kind="colors",
        selectors={"recipe": {"tag": "DIV", "class": "swatch-row"}},
    )])
    e = build_section(bp)[0]
    assert "confirmation.enabled is off" in e["reason_unresolved"]
    assert "Enable discovery.generic_capability_confirmation.enabled" in e["recommendation"]
    assert e["dom_location"] == {"source": "recipe", "tag": "DIV", "class": "swatch-row"}


def test_feature_cluster_confirmation_enabled_kind_not_confirmable(monkeypatch):
    from config.settings import Settings
    monkeypatch.setattr(Settings, "get", lambda self, key, default=None: (
        True if key == "discovery.generic_capability_confirmation.enabled" else default))

    bp = _bp([Component(
        kind="feature_cluster", source="heuristic", confidence=0.5,
        label="feature:carousel", semantic_kind="carousels",
    )])
    e = build_section(bp)[0]
    assert "not one of the kinds" in e["reason_unresolved"]
    assert "dedicated confirmation module" in e["recommendation"] or "own confirmation module" in e["recommendation"]


def test_feature_cluster_confirmation_enabled_kind_confirmable_but_unconfirmed(monkeypatch):
    from config.settings import Settings
    monkeypatch.setattr(Settings, "get", lambda self, key, default=None: (
        True if key == "discovery.generic_capability_confirmation.enabled" else default))

    bp = _bp([Component(
        kind="feature_cluster", source="heuristic", confidence=0.6,
        label="feature:colors", semantic_kind="colors",
    )])
    e = build_section(bp)[0]
    assert "confirmation click was attempted" in e["reason_unresolved"]
    assert "independently observable side effect" in e["recommendation"]


# ── dom_location fallbacks ────────────────────────────────────────────────
def test_dom_location_none_when_no_selectors():
    bp = _bp([Component(kind="interactive_cluster", source="heuristic", confidence=0.4)])
    assert build_section(bp)[0]["dom_location"] is None


# ── screenshot_reference correlation ─────────────────────────────────────
def test_screenshot_reference_none_when_flight_recorder_disabled():
    """The default, permanent config state — must stay None."""
    bp = _bp([Component(kind="interactive_cluster", source="heuristic",
                        confidence=0.4, label="controls:X")])
    assert build_section(bp)[0]["screenshot_reference"] is None


def test_screenshot_reference_found_when_a_real_snapshot_correlates(monkeypatch, tmp_path):
    from config.settings import Settings
    from diagnostics import storage, flight_recorder

    monkeypatch.setattr(Settings, "get", lambda self, key, default=None: (
        True if key == "flight_recorder.enabled" else default))
    monkeypatch.setattr(storage, "snapshots_root", lambda: tmp_path)

    class _FakeRecorder:
        _run_id = "testrun123"

    monkeypatch.setattr(flight_recorder, "get_recorder", lambda: _FakeRecorder())

    run_dir = storage.run_dir("testrun123")
    snap_dir = run_dir / "snap1"
    snap_dir.mkdir(parents=True)
    (run_dir / "snapshots_index.json").write_text(json.dumps([
        {"dir": "snap1", "status": "FAIL", "variant": "A",
         "module": "interactive_cluster", "check_name": "controls:X check"},
    ]), encoding="utf-8")
    (snap_dir / "manifest.json").write_text(json.dumps({
        "captures": {"screenshot": {"ok": True, "detail": {"file": "shot.png"}}},
    }), encoding="utf-8")

    bp = _bp([Component(kind="interactive_cluster", source="heuristic",
                        confidence=0.4, label="controls:X")])
    ref = build_section(bp)[0]["screenshot_reference"]
    assert ref is not None
    assert ref.replace("\\", "/") == "diagnostics/snapshots/testrun123/snap1/shot.png"


def test_screenshot_reference_none_when_no_correlating_entry(monkeypatch, tmp_path):
    from config.settings import Settings
    from diagnostics import storage, flight_recorder

    monkeypatch.setattr(Settings, "get", lambda self, key, default=None: (
        True if key == "flight_recorder.enabled" else default))
    monkeypatch.setattr(storage, "snapshots_root", lambda: tmp_path)

    class _FakeRecorder:
        _run_id = "testrun456"

    monkeypatch.setattr(flight_recorder, "get_recorder", lambda: _FakeRecorder())

    run_dir = storage.run_dir("testrun456")
    (run_dir / "snapshots_index.json").write_text(json.dumps([
        {"dir": "snap1", "status": "FAIL", "variant": "A",
         "module": "doors", "check_name": "doors on/off"},
    ]), encoding="utf-8")

    bp = _bp([Component(kind="interactive_cluster", source="heuristic",
                        confidence=0.4, label="controls:Unrelated")])
    assert build_section(bp)[0]["screenshot_reference"] is None
