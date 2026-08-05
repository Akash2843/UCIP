"""Unit tests — framework_detector, region_segmenter, dom_scanner and the
generic scanner wrappers (Website Discovery + Feature Discovery plumbing).

The JS payloads themselves run in a browser; what these tests lock down is
the Python contract around them: result coercion, never-raise guarantees,
and template hygiene (no unsubstituted placeholders shipped to the page).
"""
from discovery import dom_scanner, generic_feature_scanner, generic_variant_scanner
from discovery.framework_detector import FrameworkInfo, detect
from discovery.region_segmenter import CHROME_SELECTOR, RegionMap, segment


# ── framework_detector ───────────────────────────────────────────────────────
def test_detect_coerces_raw_dict():
    raw = {"frameworks": ["React", "jQuery"], "shadow_dom_hosts": 2,
           "lazy_loaded_images": 7, "canvases": 1, "webgl_canvases": 1, "iframes": 3}
    info = detect(lambda s: raw)
    assert info.frameworks == ["React", "jQuery"]
    assert info.webgl_canvases == 1
    assert info.iframes == 3


def test_detect_never_raises():
    def _boom(script):
        raise RuntimeError("no page")
    assert detect(_boom) == FrameworkInfo()
    assert detect(lambda s: "not a dict") == FrameworkInfo()
    assert detect(lambda s: None) == FrameworkInfo()


def test_framework_to_dict_reports_unknown():
    assert FrameworkInfo().to_dict()["frameworks"] == ["unknown"]


# ── region_segmenter ─────────────────────────────────────────────────────────
def test_segment_coerces_raw_dict():
    rm = segment(lambda s: {"landmark_count": 3, "structural_chrome_count": 1,
                            "configurator_region": "div#one3d"})
    assert rm.landmark_count == 3
    assert rm.configurator_region == "div#one3d"
    assert rm.to_dict()["total_chrome_elements"] == 4


def test_segment_never_raises():
    def _boom(script):
        raise RuntimeError("mid-navigation")
    assert segment(_boom) == RegionMap()
    assert segment(lambda s: None) == RegionMap()


def test_chrome_selector_is_standards_based_only():
    """The shared chrome-exclusion selector must never contain a
    site-specific class/id — only the mcap tag + HTML/ARIA landmarks."""
    allowed_tokens = {"[data-mcap-chrome]", "header", "nav", "footer",
                      "[role='banner']", "[role='navigation']", "[role='contentinfo']"}
    tokens = {t.strip() for t in CHROME_SELECTOR.split(",")}
    assert tokens == allowed_tokens


# ── dom_scanner ──────────────────────────────────────────────────────────────
def test_dom_scan_passthrough_and_never_raises():
    raw = {"radio_groups": {"fuel": 3}, "toggle_buttons": [], "tabs": 2}
    assert dom_scanner.scan(lambda s: raw) == raw
    assert dom_scanner.scan(lambda s: None) == {}
    assert dom_scanner.scan(lambda s: [1, 2]) == {}

    def _boom(script):
        raise RuntimeError("boom")
    assert dom_scanner.scan(_boom) == {}


def test_dom_scan_js_excludes_chrome():
    captured = {}
    dom_scanner.scan(lambda s: captured.setdefault("js", s) and {})
    assert "data-mcap-chrome" in captured["js"]


# ── generic_variant_scanner ──────────────────────────────────────────────────
def test_variant_scan_wrapper_contract():
    hit = {"kind": "cards", "texts": ["A", "B"], "count": 2, "score": 3}
    assert generic_variant_scanner.scan(lambda s: hit) == hit
    assert generic_variant_scanner.scan(lambda s: None) is None
    assert generic_variant_scanner.scan(lambda s: "junk") is None

    def _boom(script):
        raise RuntimeError("boom")
    assert generic_variant_scanner.scan(_boom) is None


def test_variant_scan_template_fully_substituted():
    captured = {}
    generic_variant_scanner.scan(lambda s: captured.setdefault("js", s) and None)
    assert "__CHROME_SELECTOR__" not in captured["js"]
    assert "data-mcap-chrome" in captured["js"]


# ── generic_feature_scanner ──────────────────────────────────────────────────
def test_feature_scan_excludes_claimed_kinds_from_vocab():
    captured = {}

    def _capture(script):
        captured["js"] = script
        return []

    generic_feature_scanner.scan(_capture, exclude_kinds={"colors", "views"})
    assert '"doors"' in captured["js"]      # unclaimed kind still scanned
    assert '"colors"' not in captured["js"]  # claimed kind excluded
    assert '"views"' not in captured["js"]
    assert "__VOCAB_JSON__" not in captured["js"]
    assert "__CHROME_SELECTOR__" not in captured["js"]


def test_feature_scan_all_kinds_claimed_short_circuits():
    from discovery.feature_vocabulary import FEATURE_VOCABULARY
    calls = []
    result = generic_feature_scanner.scan(
        lambda s: calls.append(s), exclude_kinds=set(FEATURE_VOCABULARY)
    )
    assert result == []
    assert calls == []  # no JS round-trip when there is nothing to look for


def test_feature_scan_never_raises():
    def _boom(script):
        raise RuntimeError("boom")
    assert generic_feature_scanner.scan(_boom) == []
    assert generic_feature_scanner.scan(lambda s: {"not": "a list"}) == []
