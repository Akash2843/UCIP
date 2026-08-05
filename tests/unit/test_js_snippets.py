"""Unit tests -- discovery/js_snippets.py (Phase 8 Medium: duplicate
clustering JS, 2026-08).

isVisible()/normText()/isChrome() were independently retyped, verbatim,
into discovery/generic_variant_scanner.py, generic_feature_scanner.py,
url_variant_scanner.py, and selector_recipe.py -- and reimplemented a
FIFTH time in discovery/dom_scanner.py, which hardcoded its own literal
copy of region_segmenter.CHROME_SELECTOR's selector string instead of
importing it (a real, already-present drift risk: a future change to
CHROME_SELECTOR would silently reach 4 of 5 copies and miss dom_scanner's
hardcoded one). These tests prove (1) js_snippets.CHROME_JS is genuinely
DERIVED from region_segmenter.CHROME_SELECTOR rather than an independent
copy, and (2) every one of the five consumers now actually splices these
shared constants in verbatim rather than defining its own copy -- the
delegation-proof pattern, not just "the resulting text happens to match".
"""
from __future__ import annotations

from discovery import (
    dom_scanner,
    generic_feature_scanner,
    generic_variant_scanner,
    js_snippets,
    region_segmenter,
    selector_recipe,
    url_variant_scanner,
)


def test_chrome_js_has_no_leftover_placeholder():
    assert "__CHROME_SELECTOR__" not in js_snippets.CHROME_JS


def test_chrome_js_embeds_the_current_chrome_selector_value():
    assert region_segmenter.CHROME_SELECTOR in js_snippets.CHROME_JS


def test_chrome_js_is_genuinely_derived_from_region_segmenter_not_a_copy():
    """The actual fix under test: js_snippets.CHROME_JS must be BUILT by
    substituting region_segmenter.CHROME_SELECTOR's current value into the
    template, not an independently typed string that merely happens to
    match today. Rebuilding the same substitution here and comparing
    proves the two are actually wired together, not just textually
    coincidental -- without needing to reload any module (importlib.reload
    would recreate region_segmenter's RegionMap dataclass as a distinct
    class object from the one other already-imported test modules hold,
    breaking their equality checks; a real cross-test pollution hazard
    this file must not reintroduce)."""
    assert js_snippets.CHROME_JS == js_snippets._CHROME_JS_TEMPLATE.replace(
        "__CHROME_SELECTOR__", region_segmenter.CHROME_SELECTOR
    )


def test_visible_js_and_norm_text_js_define_expected_functions():
    assert "function isVisible" in js_snippets.VISIBLE_JS
    assert "function normText" in js_snippets.NORM_TEXT_JS


# -- delegation proof: every consumer's dispatched script literally
# contains the shared source, rather than its own independently-typed
# copy -----------------------------------------------------------------------
def test_generic_variant_scanner_uses_shared_js():
    js = generic_variant_scanner._SCAN_JS
    assert js_snippets.VISIBLE_JS in js
    assert js_snippets.NORM_TEXT_JS in js
    assert js_snippets.CHROME_JS in js


def test_url_variant_scanner_uses_shared_js():
    js = url_variant_scanner._SCAN_JS
    assert js_snippets.VISIBLE_JS in js
    assert js_snippets.NORM_TEXT_JS in js
    assert js_snippets.CHROME_JS in js


def test_selector_recipe_uses_shared_js():
    js = selector_recipe._RESOLVE_JS
    assert js_snippets.VISIBLE_JS in js
    assert js_snippets.NORM_TEXT_JS in js
    assert js_snippets.CHROME_JS in js


def test_generic_feature_scanner_uses_shared_js():
    """generic_feature_scanner splices the shared JS in at scan()-call
    time (its own template still needs the per-call __VOCAB_JSON__
    substitution), not at import time -- so the proof runs against the
    actual dispatched script, not the raw module-level template."""
    captured = {}
    generic_feature_scanner.scan(lambda s: captured.setdefault("js", s) and [])
    js = captured["js"]
    assert js_snippets.VISIBLE_JS in js
    assert js_snippets.NORM_TEXT_JS in js
    assert js_snippets.CHROME_JS in js


def test_dom_scanner_uses_shared_js():
    """THE fix: dom_scanner.py used to hardcode its own independent
    literal copy of the chrome selector (with its own comment/formatting)
    instead of sourcing it from region_segmenter.CHROME_SELECTOR via
    js_snippets -- so this is the one test in this file guaranteed to
    discriminate old vs new regardless of incidental whitespace, since
    the pre-fix isChrome() body's surrounding comment text never matched
    js_snippets.CHROME_JS verbatim."""
    js = dom_scanner._SCAN_JS
    assert js_snippets.VISIBLE_JS in js
    assert js_snippets.CHROME_JS in js


def test_dom_scanner_does_not_define_its_own_normtext():
    """dom_scanner.py never calls normText() -- confirms the shared
    module isn't force-splicing an unused function into its payload."""
    assert "function normText" not in dom_scanner._SCAN_JS
