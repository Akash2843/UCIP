"""Unit tests — discovery/url_variant_picker.py (cross-page variant
selection via navigation, verified with the multi-channel engine)."""
import pytest

from discovery import url_variant_picker
from discovery.url_variant_picker import UrlVariantPicker

from tests.conftest import FakePlaywrightPage


class _MultiPageWorld:
    """Simulates several distinct pages keyed by URL. `pages[url]` holds
    that page's fixed evidence-channel values; the router reads whichever
    page `driver.url` currently points at."""

    def __init__(self, pages: dict, scan_result=None):
        self.pages = pages
        self.driver = None          # set by .attach()
        self.scan_result = scan_result

    def attach(self, driver):
        self.driver = driver
        return driver

    def _page(self):
        return self.pages.get(self.driver.url, {})

    def router(self, script, arg=None):
        # Unique __UCIP_*__ markers must be checked BEFORE the generic
        # SmartWait substring checks below — _SNAPSHOT_JS itself contains
        # "toDataURL" (its own canvas-hash channel), so a naive ordering
        # would let the generic check intercept the snapshot call.
        if "__UCIP_URL_VARIANT_SCAN__" in script:
            return self.scan_result
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        page = self._page()
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": self.driver.url, "text": page.get("text", 1),
                    "aria": 0, "canvas": "c:1", "dom_shape": f"{page.get('dom', 100)}#1",
                    "resources": page.get("resources", 100),
                    "mutations": page.get("mutations", 100)}
        if "__UCIP_API_SNAPSHOT__" in script:
            return None
        if "readyState" in script:
            return "complete"
        if "getElementsByTagName" in script:
            return page.get("dom", 100)
        if "getEntriesByType" in script:
            return page.get("resources", 100)
        if "toDataURL" in script:
            return []
        return None


@pytest.fixture(autouse=True)
def _fast(monkeypatch, fast_verification):
    monkeypatch.setattr("utils.waits.time.sleep", lambda s: None)
    yield


def _driver_for(world, start_url="https://site/models"):
    d = FakePlaywrightPage(script_router=world.router, url=start_url)
    world.attach(d)
    return d


def test_discover_confirms_and_restores_original_page(fake_logger):
    """A real cross-page cluster: navigating to each candidate shows
    distinct evidence (text/resources change) — confirmed, and the
    browser ends up back on the entry page."""
    scan_hit = {"texts": ["Model A", "Model B"],
               "hrefs": ["https://site/models?modelId=A", "https://site/models?modelId=B"],
               "axis_params": ["modelId"], "count": 2, "score": 3}
    world = _MultiPageWorld({
        "https://site/models": {"text": 1, "resources": 100},
        "https://site/models?modelId=A": {"text": 999, "resources": 500},
    }, scan_result=scan_hit)
    driver = _driver_for(world)

    picker, names = url_variant_picker.discover(driver, fake_logger)

    assert names == ["Model A", "Model B"]
    assert picker is not None
    assert picker.verification["verdict"] == "confirmed"
    assert driver.url == "https://site/models"   # restored


def test_discover_uses_second_candidate_when_first_is_inert(fake_logger):
    """The first option may already be the active page (no change) —
    the second candidate proves the cluster is real."""
    scan_hit = {"texts": ["Model A", "Model B"],
               "hrefs": ["https://site/models?modelId=A", "https://site/models?modelId=B"],
               "axis_params": ["modelId"], "count": 2, "score": 3}
    world = _MultiPageWorld({
        "https://site/models": {"text": 1, "resources": 100},
        "https://site/models?modelId=A": {"text": 1, "resources": 100},   # identical — inert
        "https://site/models?modelId=B": {"text": 777, "resources": 400},  # real change
    }, scan_result=scan_hit)
    driver = _driver_for(world)

    picker, names = url_variant_picker.discover(driver, fake_logger)

    assert picker is not None
    assert names == ["Model A", "Model B"]
    assert driver.url == "https://site/models"


def test_discover_inconclusive_when_neither_candidate_shows_evidence(fake_logger):
    """Navigating always changes the 'url' evidence channel trivially
    (weight 0.3) — below CONFIRM_WEIGHT on its own — so when no OTHER
    channel differs, this tier can never reach a pure zero-evidence
    REJECTED verdict; it correctly lands as INCONCLUSIVE ('weak evidence
    only') instead of fabricating a negative."""
    scan_hit = {"texts": ["Link A", "Link B"],
               "hrefs": ["https://site/models?x=A", "https://site/models?x=B"],
               "axis_params": ["x"], "count": 2, "score": 1}
    world = _MultiPageWorld({
        "https://site/models": {"text": 1, "resources": 100},
        "https://site/models?x=A": {"text": 1, "resources": 100},
        "https://site/models?x=B": {"text": 1, "resources": 100},
    }, scan_result=scan_hit)
    driver = _driver_for(world)

    picker, names = url_variant_picker.discover(driver, fake_logger)

    assert picker is None and names == []
    assert driver.url == "https://site/models"   # still restored
    assert any("Verification Inconclusive" in m for m in fake_logger.messages("WARNING"))


def test_discover_no_scan_hit_returns_empty(fake_logger):
    world = _MultiPageWorld({}, scan_result=None)
    driver = _driver_for(world)
    picker, names = url_variant_picker.discover(driver, fake_logger)
    assert picker is None and names == []


def test_discover_requires_at_least_two_distinct_names(fake_logger):
    scan_hit = {"texts": ["Only One"], "hrefs": ["https://site/models?x=A"],
               "axis_params": ["x"], "count": 1, "score": 1}
    world = _MultiPageWorld({}, scan_result=scan_hit)
    driver = _driver_for(world)
    picker, names = url_variant_picker.discover(driver, fake_logger)
    assert picker is None and names == []


def test_discover_dedupes_identical_names_and_may_drop_below_two(fake_logger):
    scan_hit = {"texts": ["Same", "Same"],
               "hrefs": ["https://site/models?x=A", "https://site/models?x=B"],
               "axis_params": ["x"], "count": 2, "score": 1}
    world = _MultiPageWorld({}, scan_result=scan_hit)
    driver = _driver_for(world)
    picker, names = url_variant_picker.discover(driver, fake_logger)
    assert picker is None and names == []   # deduped to 1 distinct name


# ── UrlVariantPicker protocol ────────────────────────────────────────────────
def test_picker_select_navigates_and_reports_unknown_name(fake_logger):
    world = _MultiPageWorld({"https://site/a": {}, "https://site/b": {}})
    driver = _driver_for(world, start_url="https://site/a")
    picker = UrlVariantPicker(driver, fake_logger, ["A", "B"],
                              {"A": "https://site/a", "B": "https://site/b"})

    assert picker.list_options() == ["A", "B"]
    assert picker.select("B") is True
    assert driver.url == "https://site/b"
    assert picker.select("Nonexistent") is False
    assert picker.reset() is None


def test_picker_select_navigation_failure_is_reported_not_raised(fake_logger):
    class _BrokenDriver(FakePlaywrightPage):
        def goto(self, url):
            raise RuntimeError("navigation blocked")

    driver = _BrokenDriver(script_router=lambda s, arg=None: None)
    picker = UrlVariantPicker(driver, fake_logger, ["A"], {"A": "https://site/a"})
    assert picker.select("A") is False


def test_picker_declares_no_capabilities():
    assert UrlVariantPicker.capabilities == frozenset()
