"""
Unit tests — discovery/component_classifier.py's pattern-check batching
(High Priority #4, 2026-08).

Locks the Python-side contract between _run_pattern_batch() (the single
page.evaluate() round trip) and the rewritten _classify_* helpers that
consume its result — the part of this change that's meaningfully testable
without a real browser. The JS payload's own correctness (real CSS/XPath
matching, no visibility/chrome filtering, per-selector failure isolation
inside the script) was verified empirically against a real Chromium
instance during investigation and is re-verified by a standalone script
at scratchpad/verify_batch_equivalence.py — this suite intentionally does
NOT launch a real browser, matching every other test in this project
(grepped: zero existing tests use sync_playwright).
"""
from discovery import component_classifier as cc
from discovery import pattern_library as pl

from tests.conftest import FakePlaywrightPage


def _script_calls_matching(driver, marker):
    return [(s, a) for s, a in driver.script_calls if marker in s]


# ── _run_pattern_batch(): exactly one round trip, safe on every failure ────
def test_run_pattern_batch_makes_exactly_one_evaluate_call():
    driver = FakePlaywrightPage(script_router=lambda script, arg=None: {})
    cc._run_pattern_batch(driver)
    calls = _script_calls_matching(driver, "__UCIP_PATTERN_BATCH__")
    assert len(calls) == 1


def test_run_pattern_batch_sends_selectors_from_pattern_library_in_order():
    """The spec handed to the JS payload must reflect pattern_library.py's
    own selector lists and ordering exactly — this is what makes "first
    matching selector wins" reproducible byte-for-byte in JS."""
    captured = {}

    def router(script, arg=None):
        if "__UCIP_PATTERN_BATCH__" in script:
            captured["arg"] = arg
        return {}

    cc._run_pattern_batch(FakePlaywrightPage(script_router=router))
    toggle_specs, single_specs, view_selectors, accessories_xpath = captured["arg"]

    assert [kind for kind, _ in toggle_specs] == list(pl.TOGGLE_PATTERNS.keys())
    for kind, selectors in toggle_specs:
        assert selectors == list(pl.TOGGLE_PATTERNS[kind].selectors)
    assert dict(single_specs) == {
        "colors": pl.COLOR_PATTERN["expand_arrow"],
        "variants": pl.VARIANT_PATTERN["expand_btn"],
        "environment": pl.ENVIRONMENT_PATTERN["panel_btn"],
        "interior": pl.INTERIOR_PATTERN["tab"],
    }
    assert view_selectors == [v["css"] for v in pl.VIEW_PATTERN["views"]]
    assert accessories_xpath == pl.VARIANT_PATTERN["customise_xpath"]


def test_run_pattern_batch_returns_empty_shape_on_evaluate_exception():
    def router(script, arg=None):
        raise RuntimeError("page navigated away mid-evaluate")
    result = cc._run_pattern_batch(FakePlaywrightPage(script_router=router))
    assert result == cc._EMPTY_PATTERN_BATCH


def test_run_pattern_batch_returns_empty_shape_on_non_dict_result():
    for bad_result in (None, [], "unexpected", 42):
        driver = FakePlaywrightPage(script_router=lambda s, a=None, r=bad_result: r)
        assert cc._run_pattern_batch(driver) == cc._EMPTY_PATTERN_BATCH


def test_run_pattern_batch_never_raises_even_on_malformed_router():
    """A test double (or a genuinely broken page) whose router has no
    matching branch at all returns None -- must degrade gracefully, the
    same as it always has for every other evaluate()-based scan in this
    file (dom_scanner.scan(), generic_feature_scanner.scan())."""
    driver = FakePlaywrightPage(script_router=lambda script, arg=None: None)
    assert cc._run_pattern_batch(driver) == cc._EMPTY_PATTERN_BATCH


# ── Python-side consumption contract: each _classify_* helper ──────────────
def test_classify_toggles_consumes_batch_first_match_and_count():
    raw = {"toggles": {
        "doors": ["button[class*='door']", 3],
        "windows": [None, 0],
        "orvm": [None, 0],
        "lights": ["button.interaction__lights-btn", 1],
        "wheels": [None, 0],
        "hotspots": [None, 0],
    }}
    comps = cc._classify_toggles(raw)
    by_kind = {c.kind: c for c in comps}
    assert set(by_kind) == {"doors", "lights"}
    assert by_kind["doors"].count == 3
    assert by_kind["doors"].selectors["matched"] == "button[class*='door']"
    assert by_kind["doors"].selectors["selectors"] == list(pl.TOGGLE_PATTERNS["doors"].selectors)
    assert by_kind["lights"].count == 1


def test_classify_toggles_missing_kind_in_batch_is_treated_as_no_match():
    """Python-side resilience: if the batch result is missing a kind
    entirely (a partially-populated/malformed result), that kind is
    simply not matched -- never a KeyError, never a fabricated match."""
    comps = cc._classify_toggles({"toggles": {"doors": ["button.x", 1]}})
    assert {c.kind for c in comps} == {"doors"}


def test_classify_toggles_empty_batch_yields_no_components():
    assert cc._classify_toggles({}) == []
    assert cc._classify_toggles(cc._EMPTY_PATTERN_BATCH) == []


def test_classify_colors_consumes_single_count():
    assert cc._classify_colors({"single": {"colors": 0}}) is None
    comp = cc._classify_colors({"single": {"colors": 5}})
    assert comp.kind == "colors" and comp.count == 5
    assert comp.selectors == dict(pl.COLOR_PATTERN)


def test_classify_variants_consumes_single_count():
    assert cc._classify_variants({"single": {"variants": 0}}) is None
    comp = cc._classify_variants({"single": {"variants": 2}})
    assert comp.kind == "variants" and comp.count == 2


def test_classify_environment_consumes_single_count():
    assert cc._classify_environment({"single": {"environment": 0}}) is None
    comp = cc._classify_environment({"single": {"environment": 1}})
    assert comp.kind == "environment" and comp.count == 1


def test_classify_interior_consumes_single_count():
    assert cc._classify_interior({"single": {"interior": 0}}) is None
    comp = cc._classify_interior({"single": {"interior": 4}})
    assert comp.kind == "interior" and comp.count == 4


def test_classify_accessories_consumes_top_level_count():
    assert cc._classify_accessories({"accessories": 0}) is None
    comp = cc._classify_accessories({"accessories": 1})
    assert comp.kind == "accessories"
    assert comp.selectors["entry_xpath"] == pl.VARIANT_PATTERN["customise_xpath"]


def test_classify_views_sums_all_five_and_never_short_circuits():
    assert cc._classify_views({"views": [0, 0, 0, 0, 0]}) is None
    comp = cc._classify_views({"views": [1, 0, 2, 0, 1]})
    assert comp.kind == "views" and comp.count == 4   # summed, not first-match
    assert cc._classify_views({}) is None              # missing key -> empty sum


# ── Integration point: classify() itself only ever pays for ONE batch ──────
def test_classify_calls_the_pattern_batch_exactly_once():
    from discovery.blueprint import One3DInfo

    def router(script, arg=None):
        if "__UCIP_PATTERN_BATCH__" in script:
            return dict(cc._EMPTY_PATTERN_BATCH)
        if "const VOCAB" in script:
            return []
        if "radio_groups" in script:
            return {}
        return None

    driver = FakePlaywrightPage(script_router=router)
    comps = cc.classify(driver, One3DInfo())

    assert [c.kind for c in comps] == ["dom_baseline"]   # bare page, nothing else
    assert len(_script_calls_matching(driver, "__UCIP_PATTERN_BATCH__")) == 1
