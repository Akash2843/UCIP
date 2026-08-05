"""Unit tests — discovery/url_variant_scanner.py (cross-page variant/model
link cluster detection)."""
from discovery import url_variant_scanner


def test_scan_wrapper_passthrough_and_never_raises():
    hit = {"texts": ["A", "B"], "hrefs": ["https://x/a", "https://x/b"],
           "axis_params": ["modelId"], "count": 2, "score": 3}
    assert url_variant_scanner.scan(lambda s: hit) == hit
    assert url_variant_scanner.scan(lambda s: None) is None
    assert url_variant_scanner.scan(lambda s: "junk") is None

    def _boom(script):
        raise RuntimeError("page mid-navigation")
    assert url_variant_scanner.scan(_boom) is None


def test_scan_js_template_fully_substituted_and_chrome_excluded():
    captured = {}
    url_variant_scanner.scan(lambda s: captured.setdefault("js", s) and None)
    assert "__CHROME_SELECTOR__" not in captured["js"]
    assert "data-mcap-chrome" in captured["js"]


def test_scan_js_is_manufacturer_and_vendor_free():
    """The axis-detection heuristic must never hardcode a manufacturer
    query-parameter name (e.g. 'modelId', 'pplId') — only the same
    generic vocabulary generic_variant_scanner.py already uses."""
    js = url_variant_scanner._SCAN_JS
    for forbidden in ("modelId", "pplId", "nexa", "msil", "tata", "mgmotor"):
        assert forbidden not in js, f"vendor/manufacturer token '{forbidden}' in scanner JS"
    for keyword in ("variant", "trim", "version", "grade", "configuration", "pack", "model"):
        assert keyword in js


def test_scan_js_requires_same_origin_and_query_params():
    """Structural guards that must exist in the payload: cross-origin
    hrefs are rejected, and a link with no query string can never be a
    variant-axis candidate (nothing to vary)."""
    js = url_variant_scanner._SCAN_JS
    assert "u.origin !== location.origin" in js
    assert "Object.keys(parsed.params).length" in js


def test_scan_js_tags_winners_with_durable_attribute():
    js = url_variant_scanner._SCAN_JS
    assert "data-mcap-url-variant" in js
