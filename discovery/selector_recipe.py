"""
discovery/selector_recipe.py — durable selectors for generically-discovered
components (Phase 5, audit D6/D7).

The generic scanners tag their winning elements with `data-mcap-*`
attributes so discovery and later selection agree on exactly the same
elements. Those tags are ephemeral: a framework re-render replaces the DOM
nodes (D6), and a Learning Mode cache hit restores components whose
selectors reference tags that were never applied to the fresh page (D7).

A *recipe* is the re-derivable description recorded at tag time — the
element's tag name, exact class signature, normalized option texts (when
the cluster is text-bearing), or the radio-group name — everything needed
to re-find the same elements on the live page and re-apply the tag. All
signals are structural/generic; nothing manufacturer-specific can appear
in a recipe.

Consumers call `ensure_component_tagged()` (or `re_resolve()`) whenever a
`data-mcap-*` selector comes up empty: the elements are re-found by
recipe, re-tagged, and the original selector works again — self-healing
instead of a false SKIP/FAIL.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from discovery import js_snippets

_RESOLVE_JS_BODY = r"""
(recipe) => {
/* __UCIP_RECIPE_RESOLVE__ */
if (!recipe || !recipe.attr) return 0;

__SHARED_JS__

let matched = [];

if (recipe.radio_name) {
    matched = [...document.querySelectorAll(
        "input[type='radio'][name='" + CSS.escape(recipe.radio_name) + "']"
    )].filter(isVisible);
} else if (recipe.tag) {
    const cls = (recipe.class || '').trim();
    matched = [...document.getElementsByTagName(recipe.tag)].filter(el => {
        if (!isVisible(el) || isChrome(el)) return false;
        return (el.getAttribute('class') || '').trim() === cls;
    });
    if (recipe.texts && recipe.texts.length) {
        const wanted = new Set(recipe.texts.map(t => (t || '').trim()));
        const byText = matched.filter(el => wanted.has(normText(el)));
        // Text is corroborating evidence: use it when it still matches,
        // fall back to the structural match when labels re-rendered.
        if (byText.length) matched = byText;
    }
}

matched.forEach((el, i) => el.setAttribute(recipe.attr, String(i)));
return matched.length;
}
"""

_SHARED_JS = js_snippets.VISIBLE_JS + js_snippets.CHROME_JS + js_snippets.NORM_TEXT_JS
_RESOLVE_JS = _RESOLVE_JS_BODY.replace("__SHARED_JS__", _SHARED_JS)


def re_resolve(js_exec: Callable[..., Any], recipe: Optional[Dict[str, Any]]) -> int:
    """Re-find the recipe's elements on the live page and re-apply the
    data-mcap tag. Returns how many elements were tagged; 0 means the
    recipe no longer matches this page. Never raises."""
    if not recipe or not recipe.get("attr"):
        return 0
    try:
        count = js_exec(_RESOLVE_JS, recipe)
        return int(count or 0)
    except Exception:
        return 0


def component_recipe(component) -> Optional[Dict[str, Any]]:
    selectors = getattr(component, "selectors", None) or {}
    recipe = selectors.get("recipe")
    return recipe if isinstance(recipe, dict) else None


def ensure_component_tagged(driver, component) -> int:
    """Self-healing for a component addressed by a `data-mcap-*` selector:
    when the tag is gone (re-render / cache restore), re-tag via the
    recipe. Returns the live element count for the component's selector
    afterwards (0 when there is nothing to heal with)."""
    css = (getattr(component, "selectors", None) or {}).get("css") or ""
    if not css.startswith("[data-mcap-"):
        return 0
    try:
        if driver.query_selector_all(css):
            return len(driver.query_selector_all(css))
    except Exception:
        return 0

    recipe = component_recipe(component)
    if not recipe:
        return 0
    re_resolve(driver.evaluate, recipe)
    try:
        return len(driver.query_selector_all(css))
    except Exception:
        return 0


def re_resolve_components(driver, components) -> Tuple[int, List[Any]]:
    """Re-tag every recipe-bearing component (the Learning Mode cache-hit
    validation pass). Returns (resolved_count, failed_components) — a
    component whose recipe matches nothing on the live page is 'failed':
    the page no longer contains what the cache remembers."""
    resolved = 0
    failed: List[Any] = []
    for component in components:
        recipe = component_recipe(component)
        if not recipe:
            continue
        count = re_resolve(driver.evaluate, recipe)
        if count > 0:
            resolved += 1
        else:
            failed.append(component)
    return resolved, failed


# CSS keys a pattern component may record its primary control under —
# mirrors runner/precondition_gate's entry-control convention.
_PATTERN_CSS_KEYS = ("matched", "expand_arrow", "expand_btn", "panel_btn", "tab", "css")


def spot_check_pattern_components(driver, components, limit: int = 3) -> bool:
    """Cheap cache-validity strengthening: verify that a few pattern-
    confirmed components' primary selectors still find elements on the
    live page. Any miss means the cached shape no longer matches. True
    when nothing checkable exists (no evidence against the cache)."""
    checked = 0
    for component in components:
        if getattr(component, "source", "") != "pattern":
            continue
        if component.kind == "dom_baseline":
            continue
        selectors = getattr(component, "selectors", None) or {}
        css = next((selectors[k] for k in _PATTERN_CSS_KEYS
                    if isinstance(selectors.get(k), str) and selectors.get(k)), None)
        if not css:
            continue
        checked += 1
        try:
            if not driver.query_selector_all(css):
                return False
        except Exception:
            return False
        if checked >= limit:
            break
    return True
