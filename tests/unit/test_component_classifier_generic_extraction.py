"""Unit tests -- discovery/component_classifier.py's _classify_generic()
extraction (Phase 8 Medium: _classify_generic responsibilities, 2026-08).

_classify_generic() used to inline four independent classification passes
(radio groups, toggle_generic candidates, the interactive-control census,
and structural kinds) in one ~200-line function -- the one place in this
file that didn't follow its own established one-function-per-concern
convention (_classify_toggles/_classify_colors/etc. each already get their
own top-level function). Pure code motion: _classify_radio_groups(),
_classify_toggle_generic(), _classify_interactive_clusters(), and
_classify_structural() now hold that logic verbatim, with _classify_
generic() reduced to a thin orchestrator that calls all four and
concatenates their results.

The full classification behavioral matrix (confidence rules, dedup,
confirmation gating, ambiguity handling, ...) is already locked in by
tests/integration/test_component_classifier.py's 30+ tests via the public
classify() entry point -- untouched and still green after this refactor.
These tests instead prove two things specific to the extraction itself:
(1) _classify_generic() genuinely delegates rather than re-inlining the
moved logic, and (2) each extracted helper is independently callable
without the others or a full driver, proving the decoupling is real.
"""
from __future__ import annotations

import inspect

from discovery import component_classifier as cc
from tests.conftest import FakePlaywrightPage


# ── delegation proof ─────────────────────────────────────────────────────────
def test_classify_generic_delegates_to_all_four_helpers():
    src = inspect.getsource(cc._classify_generic)
    assert "_classify_radio_groups(" in src
    assert "_classify_toggle_generic(" in src
    assert "_classify_interactive_clusters(" in src
    assert "_classify_structural(" in src


def test_classify_generic_no_longer_inlines_extracted_logic():
    """The moved-out blocks' own distinctive internals must live ONLY in
    the new helpers now -- if any of these markers still appeared in
    _classify_generic, that would mean the block was copied, not moved."""
    src = inspect.getsource(cc._classify_generic)
    for marker in ("known_tooltips", "seen_tooltips", "structural_original_url",
                   "title_tier_enabled", "CONFIRMABLE_KINDS"):
        assert marker not in src, f"{marker!r} should have moved out of _classify_generic"


def test_classify_generic_body_is_now_short():
    """Not a hard threshold, just a sanity check that the orchestrator is
    actually thin -- the pre-refactor body was ~200 lines."""
    src = inspect.getsource(cc._classify_generic)
    assert len(src.splitlines()) < 30


# ── _classify_radio_groups(): standalone callability ─────────────────────────
def test_classify_radio_groups_standalone():
    raw = {"radio_groups": {"carColor": 8, "fuelType": 3, "zeroCount": 0}}
    comps = cc._classify_radio_groups(raw, claimed_radio_names={"carColor"})
    assert [c.evidence[0] for c in comps] == ["fuelType"]
    assert comps[0].kind == "radio_group"
    assert comps[0].source == "heuristic"
    assert comps[0].confidence == 0.6


def test_classify_radio_groups_empty_raw_is_a_noop():
    assert cc._classify_radio_groups({}, set()) == []


# ── _classify_toggle_generic(): standalone callability ───────────────────────
def test_classify_toggle_generic_standalone_tooltip_target():
    raw = {"toggle_buttons": [
        {"tooltip": "Open Sunroof", "classes": "", "source": "tooltip-target"},
    ]}
    comps = cc._classify_toggle_generic(raw)
    assert len(comps) == 1
    assert comps[0].kind == "toggle_generic"
    assert comps[0].confidence == 0.6
    assert comps[0].semantic_kind == "sunroof"


def test_classify_toggle_generic_dedupes_and_skips_known_pattern_tooltips():
    raw = {"toggle_buttons": [
        {"tooltip": "Open Door", "classes": "", "source": "tooltip-target"},  # known pattern -> skipped
        {"tooltip": "Open Sunroof", "classes": "", "source": "tooltip-target"},
        {"tooltip": "Open Sunroof", "classes": "", "source": "aria"},  # duplicate -> deduped
    ]}
    comps = cc._classify_toggle_generic(raw)
    assert len(comps) == 1
    assert comps[0].selectors["tooltip"] == "Open Sunroof"


def test_classify_toggle_generic_title_signal_off_by_default():
    raw = {"toggle_buttons": [{"tooltip": "Headlights", "classes": "", "source": "title"}]}
    assert cc._classify_toggle_generic(raw) == []


def test_classify_toggle_generic_empty_raw_is_a_noop():
    assert cc._classify_toggle_generic({}) == []


# ── _classify_interactive_clusters(): standalone callability ─────────────────
def test_classify_interactive_clusters_standalone():
    raw = {"interactive_clusters": [
        {"tag": "BUTTON", "class": "icon-btn", "count": 3, "labels": ["Zoom In"]},
    ]}
    comps = cc._classify_interactive_clusters(raw)
    assert len(comps) == 1
    assert comps[0].kind == "interactive_cluster"
    assert comps[0].count == 3
    assert comps[0].label == "controls:Zoom In"
    assert comps[0].selectors["css"] == 'button[class="icon-btn"]'


def test_classify_interactive_clusters_skips_entries_with_no_tag():
    raw = {"interactive_clusters": [{"tag": "", "class": "x", "count": 1, "labels": []}]}
    assert cc._classify_interactive_clusters(raw) == []


def test_classify_interactive_clusters_empty_raw_is_a_noop():
    assert cc._classify_interactive_clusters({}) == []


# ── _classify_structural(): standalone callability ───────────────────────────
def test_classify_structural_standalone_no_confirmation():
    raw = {"tabs": 2, "carousels": 0, "sliders": 1, "dropdowns": 0,
           "galleries": 0, "videos": 0, "modals": 0}
    driver = FakePlaywrightPage(script_router=lambda script, arg=None: None)
    comps = cc._classify_structural(driver, raw)
    by_kind = {c.kind: c for c in comps}
    assert by_kind["tabs"].count == 2
    assert by_kind["tabs"].verification_method == "structural_heuristic"
    assert by_kind["sliders"].count == 1
    assert "carousels" not in by_kind  # zero count -> not reported
    # Confirmation is off by default (discovery_only=True default, flags
    # default False) -- no evaluate() calls beyond what the router logs.
    assert driver.script_calls == []


def test_classify_structural_empty_raw_is_a_noop():
    driver = FakePlaywrightPage(script_router=lambda script, arg=None: None)
    assert cc._classify_structural(driver, {}) == []
