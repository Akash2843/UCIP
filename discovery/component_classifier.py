"""
discovery/component_classifier.py — turns raw DOM/One3D probes into a list
of discovery.blueprint.Component records.

Discovery priority (per the "Understand First" spec):
  1. Try the known pattern_library candidates against the live DOM.
  2. Whatever isn't confirmed by a pattern falls through to the generic
     structural scan in dom_scanner.py.
  3. The DOM is always the final source of truth — a pattern is only
     trusted once verified live; nothing is assumed just because a
     ONE3D-style API happened to be present.

Many features here live behind a collapsed panel (colors, variants,
environment, interior) — at rest, only their *entry control* (the expand
button / tab) is visible in the DOM, not their contents. Classification
therefore checks for the entry control, exactly like the existing page
classes already do (e.g. LaunchPage waits on the same
`button.variant__expand-icon` this module checks for). The plugin that
actually runs the validation still opens the panel and re-confirms
everything itself — the DOM is checked twice, once to plan, once to run.
"""
from __future__ import annotations

from typing import Any, List, Optional

from playwright.sync_api import Page

from discovery import dom_scanner, generic_feature_scanner, pattern_library as pl
from discovery.blueprint import Component, One3DInfo
from discovery.feature_vocabulary import (
    has_ambiguity_qualifier,
    infer_semantic_kind,
    runtime_api_corroborates,
)
from discovery.webgl import bridge as webgl_bridge, detector as webgl_detector

# Universal Discovery Increment 3: the semantic allowlist for
# dom_scanner.py's broadened (title/aria-label) toggle-detection tier —
# exactly the kinds toggle_generic already reaches via its other two
# signals (TOGGLE_PATTERNS' six dedicated-page kinds, plus "sunroof",
# which has never had a dedicated page but is already discoverable via
# the aria/tooltip-target tiers today — see test_unknown_toggle_
# becomes_toggle_generic_with_semantics). Never expanded ad hoc; a new
# entry here should mean a new TOGGLE_PATTERNS kind, not the reverse.
_TOGGLE_FLAVORED_KINDS = frozenset(pl.TOGGLE_PATTERNS.keys()) | {"sunroof"}


# High Priority #4 (2026-08): batches every pattern_library-driven
# selector check (colors/variants/views/environment/interior/accessories/
# toggles) into ONE page.evaluate() round trip, replacing what used to be
# up to 39 individual query_selector_all() calls (verified: 10 fixed +
# 6-26 toggle + already-batched dom_scanner/generic_feature_scanner/
# webgl_detector calls untouched). Verified byte-for-byte equivalent
# against a real browser before this change: document.querySelectorAll()/
# document.evaluate() apply no visibility or chrome-region filtering,
# exactly matching Playwright's own query_selector_all() for every
# selector actually used here — see the High Priority #4 verification
# pass for the empirical comparison.
_CLASSIFY_BATCH_JS = r"""
([toggleSpecs, singleSpecs, viewSelectors, accessoriesXpath]) => {
/* __UCIP_PATTERN_BATCH__ */
const toggles = {};
for (const [kind, selectors] of toggleSpecs) {
    // "First matching selector wins" — identical short-circuit order to
    // the pre-batch Python loop this replaces. Each candidate gets its
    // OWN try/catch so one bad selector only ever costs that ONE
    // candidate a miss, never the whole kind or any other kind.
    let matched = null, count = 0;
    for (const css of selectors) {
        try {
            const n = document.querySelectorAll(css).length;
            if (n) { matched = css; count = n; break; }
        } catch (e) { /* this candidate only — keep trying the rest */ }
    }
    toggles[kind] = [matched, count];
}

const single = {};
for (const [key, css] of singleSpecs) {
    try { single[key] = document.querySelectorAll(css).length; }
    catch (e) { single[key] = 0; }
}

const views = [];
for (const css of viewSelectors) {
    try { views.push(document.querySelectorAll(css).length); }
    catch (e) { views.push(0); }
}

let accessories = 0;
try {
    const result = document.evaluate(
        accessoriesXpath, document, null,
        XPathResult.ORDERED_NODE_SNAPSHOT_TYPE, null);
    accessories = result.snapshotLength;
} catch (e) { accessories = 0; }

return { toggles, single, views, accessories };
}
"""

# What every _classify_* helper below treats as its normal "nothing
# matched" input — the same shape driver.evaluate() would need to fail
# entirely (or a test double with no matching router branch) to produce.
_EMPTY_PATTERN_BATCH: dict = {"toggles": {}, "single": {}, "views": [], "accessories": 0}


def _run_pattern_batch(driver: Page) -> dict:
    """One page.evaluate() round trip computing every pattern_library
    selector count classify() needs. Never raises: an unreadable/
    malformed result degrades to _EMPTY_PATTERN_BATCH, the same "nothing
    matched" shape every _classify_* helper already treats as its normal
    empty case — identical to what happened before this change when a
    query_selector_all() call failed or simply found nothing."""
    toggle_specs = [[kind, list(pat.selectors)] for kind, pat in pl.TOGGLE_PATTERNS.items()]
    single_specs = [
        ["colors", pl.COLOR_PATTERN["expand_arrow"]],
        ["variants", pl.VARIANT_PATTERN["expand_btn"]],
        ["environment", pl.ENVIRONMENT_PATTERN["panel_btn"]],
        ["interior", pl.INTERIOR_PATTERN["tab"]],
    ]
    view_selectors = [v["css"] for v in pl.VIEW_PATTERN["views"]]
    accessories_xpath = pl.VARIANT_PATTERN["customise_xpath"]

    try:
        result = driver.evaluate(
            _CLASSIFY_BATCH_JS,
            [toggle_specs, single_specs, view_selectors, accessories_xpath],
        )
    except Exception:
        return dict(_EMPTY_PATTERN_BATCH)

    if not isinstance(result, dict):
        return dict(_EMPTY_PATTERN_BATCH)
    return result


def _classify_toggles(raw: dict) -> List[Component]:
    found: List[Component] = []
    toggles = raw.get("toggles") or {}
    for kind, pat in pl.TOGGLE_PATTERNS.items():
        matched_css, count = toggles.get(kind) or (None, 0)
        if matched_css:
            found.append(Component(
                kind=kind,
                source="pattern",
                confidence=0.9,
                verification_method="pattern_dom_match",
                count=count,
                selectors={
                    "selectors": list(pat.selectors),
                    "matched": matched_css,
                    "off_tooltip": pat.off_tooltip,
                    "on_tooltip": pat.on_tooltip,
                    "hotspot_mode": pat.hotspot_mode,
                    "module_name": pat.module_name,
                },
                label=pat.module_name,
            ))
    return found


def _classify_colors(raw: dict) -> Optional[Component]:
    count = (raw.get("single") or {}).get("colors", 0)
    if not count:
        return None
    return Component(kind="colors", source="pattern", confidence=0.9,
                      verification_method="pattern_dom_match", count=count,
                      selectors=dict(pl.COLOR_PATTERN), label="COLOR")


def _classify_variants(raw: dict) -> Optional[Component]:
    count = (raw.get("single") or {}).get("variants", 0)
    if not count:
        return None
    return Component(kind="variants", source="pattern", confidence=0.9,
                      verification_method="pattern_dom_match", count=count,
                      selectors=dict(pl.VARIANT_PATTERN), label="VARIANT")


def _classify_environment(raw: dict) -> Optional[Component]:
    count = (raw.get("single") or {}).get("environment", 0)
    if not count:
        return None
    return Component(kind="environment", source="pattern", confidence=0.9,
                      verification_method="pattern_dom_match", count=count,
                      selectors=dict(pl.ENVIRONMENT_PATTERN), label="ENVIRONMENT")


def _classify_interior(raw: dict) -> Optional[Component]:
    count = (raw.get("single") or {}).get("interior", 0)
    if not count:
        return None
    return Component(kind="interior", source="pattern", confidence=0.9,
                      verification_method="pattern_dom_match", count=count,
                      selectors=dict(pl.INTERIOR_PATTERN), label="INTERIOR")


def _classify_accessories(raw: dict) -> Optional[Component]:
    # Accessories live behind the "Customise" tab, so the DOM at rest (on
    # Explore) only exposes the tab control, not the accessories panel
    # button itself. The accessories plugin opens the Customise tab and
    # re-confirms the panel at run time regardless. The component's ENTRY
    # control is therefore the tab (entry_xpath) — the inner panel
    # selectors only exist after it opens, and gating on them produced
    # guaranteed "no longer present" skips.
    count = raw.get("accessories", 0)
    if not count:
        return None
    selectors = dict(pl.ACCESSORIES_PATTERN)
    selectors["entry_xpath"] = pl.VARIANT_PATTERN["customise_xpath"]
    return Component(kind="accessories", source="pattern", confidence=0.9,
                      verification_method="pattern_dom_match", count=count,
                      selectors=selectors, label="ACCESSORIES")


def _classify_views(raw: dict) -> Optional[Component]:
    total = sum(raw.get("views") or [])
    if not total:
        return None
    return Component(kind="views", source="pattern", confidence=0.9,
                      verification_method="pattern_dom_match", count=total,
                      selectors=dict(pl.VIEW_PATTERN), label="VIEW")


def _classify_radio_groups(raw: dict, claimed_radio_names: set) -> List[Component]:
    out: List[Component] = []
    radio_groups = raw.get("radio_groups") or {}
    for name, count in radio_groups.items():
        if name in claimed_radio_names or not count:
            continue
        out.append(Component(
            kind="radio_group", source="heuristic", count=count,
            confidence=0.6, verification_method="structural_heuristic",
            selectors={"css": f"input[type='radio'][name='{name}']"},
            label=f"radio-group:{name}",
            evidence=[name],
            semantic_kind=infer_semantic_kind(name),
        ))
    return out


def _classify_toggle_generic(raw: dict, inventory: Optional[Any] = None) -> List[Component]:
    """`inventory` (broadened_toggle_detection remediation): optional
    discovery.one3d_inventory.One3DInventory, used only as a confidence
    BOOSTER for an ambiguity-qualifier-flagged title-tier candidate (see
    the title-tier branch below) — omitting it (the default) preserves
    this function's exact prior behavior for every other caller."""
    out: List[Component] = []

    # Dedupe by tooltip text (the aria-based signal can legitimately overlap
    # a tooltip-target-based one on the same button) and skip anything a
    # known pattern already claims.
    known_tooltips = {
        t for pat in pl.TOGGLE_PATTERNS.values() for t in (pat.off_tooltip, pat.on_tooltip)
    }
    from config.settings import Settings
    title_tier_enabled = Settings().discovery_broadened_toggle_detection_enabled
    seen_tooltips: set = set()
    for b in raw.get("toggle_buttons") or []:
        tooltip = b.get("tooltip")
        if not tooltip or tooltip in known_tooltips or tooltip in seen_tooltips:
            continue
        signal = b.get("source", "tooltip-target")
        semantic_kind = infer_semantic_kind(tooltip)

        # Universal Discovery Increment 3: the title/aria-label tier is
        # vocabulary-blind at the JS scan level (dom_scanner.py) — the
        # semantic gate lives here, in Python, against the SAME toggle-
        # flavored kinds toggle_generic already reaches via the other two
        # signals. Off by default (config flag) and, even enabled, a
        # candidate whose text doesn't resolve to one of these kinds is
        # correctly left for the interactive_cluster census below rather
        # than reported as a toggle it was never evidenced to be.
        #
        # broadened_toggle_detection remediation: a genuine, correctly-
        # spelled vocabulary word can appear in BOTH a real vehicle feature
        # ("Headlights") and an unrelated site-wide UI preference ("Light
        # Mode") — word-boundary matching alone cannot distinguish these
        # (see feature_vocabulary.py's own docstring; adversarial review
        # found real counter-examples — "Compare Mode"/"Drive Mode"/"Sound
        # Mode" — that rule out a hard qualifier-based rejection). A
        # qualifier-flagged candidate is therefore never hard-rejected NOR
        # silently trusted at full confidence: it's surfaced at a visibly
        # lower confidence unless an independent runtime-API signal
        # corroborates it, so it's neither silently promoted nor silently
        # discarded — the ambiguity itself becomes a reportable fact.
        title_ambiguous = False
        title_corroborated = False
        if signal == "title":
            if not title_tier_enabled:
                continue
            if semantic_kind not in _TOGGLE_FLAVORED_KINDS:
                continue
            title_ambiguous = has_ambiguity_qualifier(tooltip)
            if title_ambiguous:
                title_corroborated = runtime_api_corroborates(inventory, semantic_kind)

        seen_tooltips.add(tooltip)
        css = (
            f"[aria-label='{tooltip}'], [title='{tooltip}']" if signal in ("aria", "title")
            else f"button[tooltip-target='{tooltip}']"
        )
        if signal != "title":
            confidence = 0.6
        elif title_ambiguous and not title_corroborated:
            confidence = 0.3
        else:
            confidence = 0.5
        selectors = {"css": css, "tooltip": tooltip, "signal": signal}
        if signal == "title":
            selectors["ambiguous_semantic_kind"] = title_ambiguous
            selectors["runtime_api_corroborated"] = title_corroborated
        out.append(Component(
            kind="toggle_generic", source="heuristic", count=1,
            confidence=confidence,
            verification_method="tooltip_evidence",
            selectors=selectors,
            label=f"toggle:{tooltip}",
            evidence=[tooltip],
            semantic_kind=semantic_kind,
        ))
    return out


def _classify_interactive_clusters(raw: dict) -> List[Component]:
    # Interactive-control census (discovery completeness): every clickable
    # cluster outside the chrome becomes a discovered component, labeled
    # from its own aria/title/text evidence — a configurator whose UI
    # matches no known structural convention still has all of its
    # controls found, reported, and existence-validated.
    out: List[Component] = []
    for cluster in raw.get("interactive_clusters") or []:
        tag = str(cluster.get("tag") or "").lower()
        cls = str(cluster.get("class") or "")
        labels = [str(l) for l in (cluster.get("labels") or []) if l]
        if not tag:
            continue
        css = f'{tag}[class="{cls}"]' if cls else tag
        display = labels[0] if labels else f"{cluster.get('count', 0)} unlabeled"
        # No data-mcap recipe needed: the tag[class=…] selector is already
        # re-derivable on any fresh page load or after a re-render.
        out.append(Component(
            kind="interactive_cluster", source="heuristic",
            count=int(cluster.get("count") or 0),
            confidence=0.4, verification_method="structural_heuristic",
            selectors={"css": css},
            label=f"controls:{display}",
            evidence=labels or [f"tag={tag} class={cls}"],
            semantic_kind=infer_semantic_kind(" ".join(labels)),
        ))
    return out


def _classify_structural(
    driver: Page, raw: dict, logger=None, discovery_only: bool = True,
) -> List[Component]:
    """`logger`/`discovery_only` (Universal Discovery Increment 4): both
    optional and additive, threaded through only for the tabs/galleries
    confirm-and-promote step below — every other code path here is
    completely unaffected by either."""
    out: List[Component] = []

    structural = {
        "tabs":       "[role='tab'], [class*='tab-'], [class*='-tab']",
        "carousels":  "[class*='carousel'], [class*='swiper'], [class*='slick']",
        "sliders":    "input[type='range'], [role='slider']",
        "dropdowns":  "select, [role='listbox'], [role='combobox']",
        "galleries":  "[class*='gallery'], [class*='thumbnail-list'], [class*='thumb-list']",
        "videos":     "video, iframe[src*='youtube'], iframe[src*='vimeo'], [class*='video-player']",
        "modals":     "[role='dialog'], [class*='modal'], [class*='popup']",
    }

    # Universal Discovery Increment 4: tabs/galleries share the N-way-
    # cluster shape already proven for colors/environment/interior/views
    # (click index 0, confirm via the multi-channel engine). The Slider
    # Interaction Milestone adds "sliders" via a DIFFERENT mechanism (its
    # own directly-readable ground-truth value, real keyboard interaction
    # — see discovery.slider_confirmation's own module docstring for why
    # it deliberately does NOT reuse the click-based multi-channel path).
    # carousels/dropdowns/videos/modals each still need their own
    # interaction primitive this platform doesn't have yet (see
    # generic_capability_confirmation.CONFIRMABLE_KINDS's own comment)
    # and are deliberately left alone. Each confirmable kind has its OWN
    # opt-in flag, separate from generic_capability_confirmation.enabled:
    # unlike a feature_cluster promotion (which only ever adds a NEW
    # kind), confirming an EXISTING kind changes what it reports (one
    # presence check today -> N per-item PASS/FAIL), a more visible
    # behavior change that deserves its own opt-in per mechanism.
    from config.settings import Settings
    from discovery import generic_capability_confirmation as gcc
    from discovery import slider_confirmation
    structural_confirmation_enabled = Settings().discovery_structural_capability_confirmation_enabled
    slider_confirmation_enabled = Settings().discovery_slider_interaction_confirmation_enabled
    may_confirm_structural = structural_confirmation_enabled and not discovery_only
    may_confirm_sliders = slider_confirmation_enabled and not discovery_only
    structural_original_url = (
        driver.url if (may_confirm_structural or may_confirm_sliders) else ""
    )
    structural_any_attempted = False

    for kind, css in structural.items():
        count = raw.get(kind, 0)
        if not count:
            continue

        component_kind = kind
        confidence = 0.5
        verification_method = "structural_heuristic"
        evidence = [kind]

        if kind == "sliders":
            if may_confirm_sliders:
                structural_any_attempted = True
                if slider_confirmation.confirm(driver, logger, css):
                    component_kind = "sliders_generic"
                    confidence = 0.85
                    verification_method = "behavioral_verification"
                    evidence = evidence + [
                        "keyboard interaction confirmation "
                        "(Universal Discovery Slider Interaction Milestone)",
                    ]
        elif may_confirm_structural and kind in gcc.CONFIRMABLE_KINDS:
            structural_any_attempted = True
            if gcc.confirm(driver, logger, kind, css):
                component_kind = f"{kind}_generic"
                confidence = 0.85
                verification_method = "behavioral_verification"
                evidence = evidence + [
                    "multi-channel click confirmation "
                    "(Universal Discovery Increment 4)",
                ]

        out.append(Component(
            kind=component_kind, source="heuristic", count=count,
            confidence=confidence, verification_method=verification_method,
            selectors={"css": css}, label=kind,
            evidence=evidence,
        ))

    if structural_any_attempted:
        gcc.restore(driver, logger, structural_original_url)

    return out


def _classify_generic(
    driver: Page, claimed_radio_names: set, logger=None, discovery_only: bool = True,
    inventory: Optional[Any] = None,
) -> List[Component]:
    """Generic structural fallback for anything patterns didn't confirm —
    a thin orchestrator over four independent classification passes, each
    reading the same dom_scanner.py scan result but sharing no mutable
    state with one another: radio groups, toggle_generic candidates,
    the interactive-control census, and structural kinds (tabs/carousels/
    sliders/dropdowns/galleries/videos/modals, including their two
    independent confirmation mechanisms). See each _classify_* helper's
    own docstring for its specific contract.

    `logger`/`discovery_only`/`inventory` are passed straight through to
    the helpers that use them (_classify_structural, _classify_toggle_
    generic respectively) — omitting them preserves this function's exact
    prior behavior for every other caller."""
    raw = dom_scanner.scan(webgl_bridge.make_js_exec(driver))
    if not raw:
        return []

    out: List[Component] = []
    out.extend(_classify_radio_groups(raw, claimed_radio_names))
    out.extend(_classify_toggle_generic(raw, inventory))
    out.extend(_classify_interactive_clusters(raw))
    out.extend(_classify_structural(driver, raw, logger, discovery_only))
    return out


def _classify_generic_features(
    driver: Page, claimed_kinds: set, logger=None, discovery_only: bool = True,
) -> List[Component]:
    """Phase 6 "Universal Feature Discovery": catches a named feature
    picker (colors/environment/interior/views/accessories/gallery/...)
    built with a DOM convention no pattern_library entry recognizes — e.g.
    clickable swatches instead of radio inputs. Reported under the
    structure-agnostic "feature_cluster" kind (existence-only validation
    via GenericComponentPlugin) rather than pretending it matches a
    specific plugin's rigid internal DOM assumptions.

    Universal Discovery Increment 2b: for the three L1 kinds with a rich
    dedicated MSIL plugin but no generic fallback to the SAME kind
    (colors/environment/interior — discovery.generic_capability_
    confirmation.CONFIRMABLE_KINDS; accessories deliberately excluded),
    a behaviorally-confirmed candidate is promoted from "feature_cluster"
    to its own "<kind>_generic" kind, dispatched to plugins.validators.
    generic_capability.GenericCapabilityPlugin instead of the existence-
    only GenericComponentPlugin. Confirmation only ever fires when BOTH
    the config flag (discovery.generic_capability_confirmation.enabled,
    off by default) AND discovery_only is False — the latter a
    structural gate, not just a config convention, threaded all the way
    from ExecutionEngine.understand()'s own default of True. An
    unconfirmed or not-attempted candidate falls through to today's
    exact "feature_cluster" behavior, unchanged."""
    hits = generic_feature_scanner.scan(webgl_bridge.make_js_exec(driver), exclude_kinds=claimed_kinds)
    out: List[Component] = []

    from config.settings import Settings
    from discovery import generic_capability_confirmation as gcc
    confirmation_enabled = Settings().discovery_generic_capability_confirmation_enabled
    may_confirm = confirmation_enabled and not discovery_only
    original_url = driver.url if may_confirm else ""
    any_attempted = False

    for hit in hits:
        kind = hit.get("kind", "")
        if not kind:
            continue
        score = int(hit.get("score") or 0)
        css = f"[data-mcap-feature-{kind}]"
        selectors = {"css": css}
        # Durable selector recipe (Phase 5): rides with the component (and
        # therefore the Learning Mode cache) so the ephemeral tag can be
        # re-applied after a re-render or cache restore.
        if isinstance(hit.get("recipe"), dict):
            selectors["recipe"] = hit["recipe"]

        component_kind = "feature_cluster"
        # Keyword clusters carry graded confidence: stronger vocabulary
        # evidence → higher, capped below the pattern/behavior tiers.
        confidence = min(0.4 + 0.05 * score, 0.7)
        verification_method = "keyword_heuristic"
        evidence = [f"keyword-cluster score={score}"]

        if may_confirm and kind in gcc.CONFIRMABLE_KINDS:
            any_attempted = True
            if gcc.confirm(driver, logger, kind, css):
                component_kind = f"{kind}_generic"
                confidence = 0.85
                verification_method = "behavioral_verification"
                evidence = evidence + [
                    "multi-channel click confirmation "
                    "(Universal Discovery Increment 2b)",
                ]

        out.append(Component(
            kind=component_kind, source="heuristic", count=hit.get("count", 0),
            confidence=confidence,
            verification_method=verification_method,
            selectors=selectors,
            label=f"feature:{kind}",
            evidence=evidence,
            semantic_kind=kind,
        ))

    if any_attempted:
        gcc.restore(driver, logger, original_url)

    return out


def classify(
    driver: Page, one3d: One3DInfo, logger=None, discovery_only: bool = True,
) -> List[Component]:
    """Build the full discovered-component list for the current page state.

    `logger`/`discovery_only` (Universal Discovery Increment 2b): both
    optional and additive — omitting either preserves this function's
    exact prior behavior (no logging, no generic-capability confirmation
    clicks) for any existing caller. See _classify_generic_features()."""
    components: List[Component] = [
        Component(kind="dom_baseline", source="pattern", count=1, label="DOM_BASELINE",
                  confidence=1.0, verification_method="always_on"),
    ]

    claimed_radio_names: set = set()
    claimed_kinds: set = set()

    # High Priority #4: one page.evaluate() round trip for every
    # pattern_library-driven check below, instead of one round trip per
    # selector (see _run_pattern_batch()'s own docstring).
    raw_pattern = _run_pattern_batch(driver)

    colors = _classify_colors(raw_pattern)
    if colors:
        components.append(colors)
        claimed_radio_names.add("carColor")
        claimed_kinds.add("colors")

    for maybe in (
        _classify_variants(raw_pattern),
        _classify_views(raw_pattern),
        _classify_environment(raw_pattern),
        _classify_interior(raw_pattern),
        _classify_accessories(raw_pattern),
    ):
        if maybe:
            components.append(maybe)
            claimed_kinds.add(maybe.kind)

    components.extend(_classify_toggles(raw_pattern))

    if one3d.present:
        # Vendor-neutral kind (Phase 3): validated by the inventory-driven
        # RuntimeApiPlugin. The legacy "one3d_api" kind still resolves for
        # blueprints restored from pre-Phase-3 Learning Mode caches.
        components.append(Component(
            kind="runtime_api", source="runtime", count=1, label="RUNTIME_API",
            confidence=0.9, verification_method="api_inventory",
            evidence=[f"global:{getattr(one3d, 'global_name', '') or one3d.alias}"],
        ))

    # WebGL Runtime kind (WebGL Validation Layer): a live 3D rendering
    # context on the page, confirmed with the same cheap synchronous probe
    # discovery/webgl/detector.py already uses for its own is_available()
    # check — evidence-gated exactly like runtime_api above, never assumed
    # present just because one3d or another framework signal fired. This
    # is the only place discovery/webgl/ is called from outside its own
    # package: a plain read, no prototype wrapping, no persistent state
    # left on the page (see discovery/webgl/bridge.py's own contract).
    webgl_detection = webgl_detector.detect(webgl_bridge.make_js_exec(driver))
    if webgl_detection.present:
        components.append(Component(
            kind="webgl_runtime", source="runtime",
            count=webgl_detection.webgl_canvas_count, label="WEBGL_RUNTIME",
            confidence=0.9, verification_method="webgl_context_probe",
            evidence=[f"engine:{webgl_detection.engine}",
                      f"context:{webgl_detection.context_type}"],
        ))

    # Compare is NOT injected here (Phase 2): a compare tray is an adapter
    # convention, so the compare capability is declared by the discovered
    # picker (ExecutionEngine._declare_picker_capabilities) — never assumed
    # to exist on every configurator.

    components.extend(_classify_generic(
        driver, claimed_radio_names, logger=logger, discovery_only=discovery_only,
        inventory=getattr(one3d, "inventory", None)))
    components.extend(_classify_generic_features(
        driver, claimed_kinds, logger=logger, discovery_only=discovery_only))

    return components
