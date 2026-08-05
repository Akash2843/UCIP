"""Integration tests — discovery/generic_variant_page.py fallback picker
(Variant Discovery)."""
import pytest

from discovery.generic_variant_page import GenericVariantPage

from tests.conftest import FakePlaywrightPage


class _FakeCardElement:
    """Minimal Playwright ElementHandle stand-in for this file's own needs:
    el.evaluate("el => el.innerText") (a live rendered-text property read,
    not a static attribute — see generic_variant_page.py's own _click_tagged
    comment) is the only element-level call this production code makes."""

    def __init__(self, text=""):
        self._text = text

    def evaluate(self, script):
        if "innerText" in script:
            return self._text
        return None


@pytest.fixture(autouse=True)
def _fast_sleep(monkeypatch):
    monkeypatch.setattr("discovery.generic_variant_page.time.sleep", lambda s: None)
    yield


def _page_with_scan(fake_logger, scan_result, elements=None):
    driver = FakePlaywrightPage(elements=elements or {},
                                script_router=lambda s, arg=None: scan_result)
    return GenericVariantPage(driver, fake_logger), driver


def test_discover_variants_dedupes_and_records_kind(fake_logger):
    scan = {"kind": "cards", "texts": [" A ", "B", "A", "", "C"], "count": 5, "score": 4}
    page, _ = _page_with_scan(fake_logger, scan)
    names = page.discover_variants()
    assert names == ["A", "B", "C"]      # stripped, deduped, order-preserving
    assert page.kind == "cards"
    assert page.score == 4


def test_discover_variants_no_candidate_is_empty_not_error(fake_logger):
    page, _ = _page_with_scan(fake_logger, None)
    assert page.discover_variants() == []
    assert page.kind is None


def test_select_and_confirm_clicks_tagged_card(fake_logger):
    scan = {"kind": "cards", "texts": ["A", "B"], "count": 2, "score": 2}
    cards = [_FakeCardElement(text="A"), _FakeCardElement(text="B")]
    page, driver = _page_with_scan(fake_logger, scan,
                                   elements={"[data-mcap-variant-card]": cards})
    page.discover_variants()

    # Selection issues scroll + click JS against the matched element
    driver.script_calls.clear()
    assert page.select_and_confirm("B") is True
    clicked = [arg for s, arg in driver.script_calls if "click()" in s]
    assert clicked and clicked[0] is cards[1]


def test_select_and_confirm_unknown_name_fails_cleanly(fake_logger):
    scan = {"kind": "cards", "texts": ["A"], "count": 1, "score": 2}
    page, _ = _page_with_scan(fake_logger, scan,
                              elements={"[data-mcap-variant-card]": [_FakeCardElement(text="A")]})
    page.discover_variants()
    assert page.select_and_confirm("NOT_THERE") is False
    assert any("not found" in m for m in fake_logger.messages("ERROR"))


def test_phase2_protocol_capabilities_replace_faked_nexa_surface(fake_logger):
    """Phase 2 contract (audit W1/L9 resolved): the generic picker is a
    real VariantPicker declaring NO optional capabilities — it no longer
    has to fake a Nexa surface as its identity. The legacy methods remain
    only as a transitional surface with their old semantics."""
    page, _ = _page_with_scan(fake_logger, None)

    # Universal protocol
    assert page.capabilities == frozenset()
    assert page.supports("compare") is False
    assert page.supports("customise") is False
    assert page.reset() is None
    assert page.list_options() == []          # scan found nothing

    # Transitional legacy surface (unchanged semantics)
    assert page.supports_compare is False
    assert page.click_customise() is False
    assert page.click_explore() is False
    assert page.add_to_compare("A") is False
    assert page.open_panel() is True
    assert page.open_change_variant_dialog() is True
    assert page.reset_filters() is None


def test_protocol_select_delegates_to_select_and_confirm(fake_logger):
    scan = {"kind": "cards", "texts": ["A"], "count": 1, "score": 2}
    page, _ = _page_with_scan(fake_logger, scan,
                              elements={"[data-mcap-variant-card]": [_FakeCardElement(text="A")]})
    assert page.list_options() == ["A"]
    assert page.select("A") is True


def test_selection_self_heals_after_rerender_wipes_tags(fake_logger):
    """Phase 5 (audit D6): a framework re-render replaced the tagged DOM
    nodes — selection re-tags them from the durable recipe and proceeds
    instead of failing with 'element not found'."""
    css = "[data-mcap-variant-card]"
    scan = {"kind": "cards", "texts": ["A", "B"], "count": 2, "score": 3,
            "recipe": {"attr": "data-mcap-variant-card", "tag": "DIV",
                       "class": "trim-card", "texts": ["A", "B"]}}
    state = {"healed": False}

    def router(script, arg=None):
        if "__UCIP_RECIPE_RESOLVE__" in script:
            state["healed"] = True
            return 2
        return scan

    driver = FakePlaywrightPage(script_router=router)
    cards = [_FakeCardElement(text="A"), _FakeCardElement(text="B")]
    # tags exist only after healing (simulating the re-render wipe)
    driver.query_selector_all = lambda sel: (
        cards if state["healed"] and sel == css else [])

    from discovery.generic_variant_page import GenericVariantPage
    page = GenericVariantPage(driver, fake_logger)
    assert page.discover_variants() == ["A", "B"]
    assert page.select_and_confirm("B") is True
    assert state["healed"] is True
    assert any("Re-tagged" in m for m in fake_logger.messages("INFO"))
