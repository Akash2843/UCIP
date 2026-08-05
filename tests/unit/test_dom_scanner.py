"""Unit tests — discovery/dom_scanner.py.

The scan itself needs a real DOM (element visibility, computed styles)
to exercise meaningfully — real-browser coverage lives in this session's
live-confirmation runs, not here. These are source-level guards against
the specific regression that would matter most: the new (Universal
Discovery Increment 3) title/aria-label tier double-reporting an element
the two existing tiers already claim, or the scan itself raising."""
from discovery import dom_scanner


def test_title_tier_present_in_scan_js():
    assert "source: 'title'" in dom_scanner._SCAN_JS


def test_title_tier_excludes_tooltip_target_elements():
    js = dom_scanner._SCAN_JS
    title_tier_start = js.index("source: 'title'")
    title_tier_js = js[max(0, title_tier_start - 400):title_tier_start]
    assert "hasAttribute('tooltip-target')" in title_tier_js


def test_title_tier_excludes_aria_pressed_and_role_switch_elements():
    js = dom_scanner._SCAN_JS
    title_tier_start = js.index("source: 'title'")
    title_tier_js = js[max(0, title_tier_start - 400):title_tier_start]
    assert "hasAttribute('aria-pressed')" in title_tier_js
    assert "getAttribute('role') === 'switch'" in title_tier_js


def test_scan_never_raises():
    def boom(script, *args):
        raise RuntimeError("page died")
    assert dom_scanner.scan(boom) == {}


def test_scan_returns_dict_passthrough():
    result = {"toggle_buttons": [{"tooltip": "x", "classes": "", "source": "title"}]}
    assert dom_scanner.scan(lambda script: result) == result
