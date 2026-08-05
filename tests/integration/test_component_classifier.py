"""Integration tests — discovery/component_classifier.py end-to-end over a
fake DOM (Website Discovery + Feature Discovery).

Locks the v2 classification contract: pattern-confirmed components claim
their kinds, unclaimed structures fall through to generic/heuristic kinds,
and the two unconditional injections (dom_baseline, compare) stay exactly
as they are today. (The unconditional `compare` injection is audit item L7,
scheduled for Phase 2 — when that phase lands, THIS test must be updated
consciously, which is the point.)
"""
import pytest

from discovery import component_classifier, generic_capability_confirmation as gcc, pattern_library as pl
from discovery.blueprint import One3DInfo

from tests.conftest import FakePlaywrightPage, FakeLogger


# High Priority #4: component_classifier.py's pattern checks (colors/
# variants/views/environment/interior/accessories/toggles) now come from
# ONE batched page.evaluate() call (marker "__UCIP_PATTERN_BATCH__")
# instead of individual query_selector_all() lookups against `elements=`.
# `pattern_batch`, when omitted, defaults to "nothing matched" — the same
# outcome `elements={}` (or no `elements=` at all) already produced for
# every existing caller of this router before this change.
_EMPTY_PATTERN_BATCH = {"toggles": {}, "single": {}, "views": [], "accessories": 0}


def _script_router(dom_scan_raw, feature_hits, pattern_batch=None):
    def _route(script, arg=None):
        if "__UCIP_PATTERN_BATCH__" in script:
            return pattern_batch if pattern_batch is not None else dict(_EMPTY_PATTERN_BATCH)
        if "const VOCAB" in script:
            return list(feature_hits)
        if "radio_groups" in script:
            return dict(dom_scan_raw)
        return None
    return _route


def _nexa_pattern_batch():
    """The batched-evaluate equivalent of the old elements={...} staging
    below — colors/variants/environment/interior/accessories all matched
    once each, doors matched via its own first candidate selector, and
    nothing else (views, the other 5 toggle kinds) matches at all. Same
    facts the removed `elements` dict encoded, just shaped for the new
    single-round-trip mechanism."""
    return {
        "single": {"colors": 1, "variants": 1, "environment": 1, "interior": 1},
        "views": [0, 0, 0, 0, 0],
        "toggles": {
            "doors": ["button.interaction__doors-btn", 1],
            "windows": [None, 0],
            "orvm": [None, 0],
            "lights": [None, 0],
            "wheels": [None, 0],
            "hotspots": [None, 0],
        },
        "accessories": 1,
    }


def _nexa_like_driver():
    """DOM where the known patterns match (the MSIL/NEXA shape)."""
    dom_raw = {
        "radio_groups": {"carColor": 8, "fuelType": 3},
        "toggle_buttons": [
            {"tooltip": "Open Sunroof", "classes": "", "source": "tooltip-target"},
            {"tooltip": "Open Door", "classes": "", "source": "tooltip-target"},   # known pattern tooltip → skipped
            {"tooltip": "Open Sunroof", "classes": "", "source": "aria"},          # duplicate tooltip → deduped
        ],
        "tabs": 2, "carousels": 0, "sliders": 1, "dropdowns": 0,
        "galleries": 0, "videos": 0, "modals": 0,
    }
    features = [{"kind": "gallery", "score": 3, "count": 4}]
    return FakePlaywrightPage(
        script_router=_script_router(dom_raw, features, pattern_batch=_nexa_pattern_batch()))


def test_pattern_confirmed_kinds_are_claimed():
    comps = component_classifier.classify(_nexa_like_driver(), One3DInfo())
    kinds = [c.kind for c in comps]
    for kind in ("colors", "variants", "environment", "interior",
                 "accessories", "doors"):
        assert kind in kinds, f"pattern-backed kind '{kind}' not classified"
    by_kind = {c.kind: c for c in comps}
    assert by_kind["colors"].source == "pattern"
    assert by_kind["doors"].selectors["matched"] == "button.interaction__doors-btn"


def test_claimed_radio_group_not_double_reported():
    comps = component_classifier.classify(_nexa_like_driver(), One3DInfo())
    radios = [c for c in comps if c.kind == "radio_group"]
    assert [c.evidence[0] for c in radios] == ["fuelType"], (
        "carColor is claimed by the colors pattern and must not also be a radio_group"
    )


def test_unknown_toggle_becomes_toggle_generic_with_semantics():
    comps = component_classifier.classify(_nexa_like_driver(), One3DInfo())
    generic = [c for c in comps if c.kind == "toggle_generic"]
    assert len(generic) == 1, "known-pattern tooltips and duplicates must be filtered"
    assert generic[0].selectors["tooltip"] == "Open Sunroof"
    assert generic[0].semantic_kind == "sunroof"


def test_structural_and_feature_cluster_fallthrough():
    comps = component_classifier.classify(_nexa_like_driver(), One3DInfo())
    by_kind = {c.kind: c for c in comps if c.kind in ("tabs", "sliders", "feature_cluster")}
    assert by_kind["tabs"].count == 2
    assert by_kind["sliders"].count == 1
    fc = by_kind["feature_cluster"]
    assert fc.semantic_kind == "gallery"
    assert fc.selectors["css"] == "[data-mcap-feature-gallery]"


def test_runtime_api_component_only_when_api_present():
    with_api = component_classifier.classify(
        _nexa_like_driver(),
        One3DInfo(present=True, alias="Visualizer3D", global_name="Visualizer3D"))
    without = component_classifier.classify(_nexa_like_driver(), One3DInfo())
    api_components = [c for c in with_api if c.kind == "runtime_api"]
    assert len(api_components) == 1
    assert api_components[0].evidence == ["global:Visualizer3D"]
    assert not any(c.kind in ("runtime_api", "one3d_api") for c in without)


def test_webgl_runtime_component_only_when_context_present():
    """WebGL Validation Layer: evidence-gated exactly like runtime_api —
    never assumed present just because another framework signal fired."""
    def _router_with_webgl(script, arg=None):
        if "webgl_canvas_count" in script:
            return {"canvas_count": 1, "webgl_canvas_count": 1,
                    "context_type": "webgl2", "engine": "threejs",
                    "engine_confidence": 0.9}
        return _script_router({}, [])(script, arg)

    with_webgl = component_classifier.classify(
        FakePlaywrightPage(script_router=_router_with_webgl), One3DInfo())
    webgl_components = [c for c in with_webgl if c.kind == "webgl_runtime"]
    assert len(webgl_components) == 1
    assert webgl_components[0].evidence == ["engine:threejs", "context:webgl2"]
    assert webgl_components[0].count == 1

    # A real MSIL/NEXA-shaped page has no WebGL canvas signal in its router
    # at all — must never gain a webgl_runtime component just because its
    # other patterns matched.
    without = component_classifier.classify(_nexa_like_driver(), One3DInfo())
    assert not any(c.kind == "webgl_runtime" for c in without)


def test_bare_page_yields_only_baseline__phase2_behavior():
    """Phase 2 contract (audit L7/W6 resolved): the classifier injects ONLY
    dom_baseline unconditionally. `compare` is an adapter-declared picker
    capability (ExecutionEngine._declare_picker_capabilities) — never
    assumed to exist on every configurator."""
    driver = FakePlaywrightPage(script_router=_script_router({}, []))
    comps = component_classifier.classify(driver, One3DInfo())
    kinds = [c.kind for c in comps]
    assert kinds == ["dom_baseline"]  # and nothing else on an empty page
    assert "compare" not in kinds


# ── Universal Discovery Increment 2b: generic capability confirmation ───────
@pytest.fixture(autouse=True)
def _fast_confirmation(fast_verification, monkeypatch):
    import utils.waits
    monkeypatch.setattr(utils.waits.SmartWait, "for_full_stable_state", lambda self: None)
    yield


def _enable_confirmation(monkeypatch):
    """Must delegate to the REAL Settings.get for every other key — a
    blind `else default` here would silently discard fast_verification's
    own in-memory config.set() calls (verification.max_wait etc.),
    reintroducing the real 12s/0.6s timings for any test combining the
    two fixtures."""
    from config.settings import Settings
    real_get = Settings.get

    def _get(self, key, default=None):
        if key == "discovery.generic_capability_confirmation.enabled":
            return True
        return real_get(self, key, default)

    monkeypatch.setattr(Settings, "get", _get)


class _ConfirmableWorld:
    """A page with no pattern matches at all, but one feature_cluster
    candidate for `kind`, whose tagged element genuinely changes
    observable page text when clicked (or not, per `click_changes`)."""

    def __init__(self, kind: str, click_changes: bool = True, score: int = 2):
        self.kind = kind
        self.click_changes = click_changes
        self.hits = [{"kind": kind, "score": score, "count": 3}]
        self.clicks = 0
        self.text = "before"
        self.url = "https://example.com/configurator"

    def router(self, script, arg=None):
        if "const VOCAB" in script:
            return list(self.hits)
        if "radio_groups" in script:
            return {}
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if script == gcc._CLICK_JS:
            self.clicks += 1
            if self.click_changes:
                self.text = f"after-{self.clicks}"
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": self.url, "text": self.text, "aria": "x",
                    "canvas": None, "dom_shape": "1#1",
                    "resources": 10, "mutations": 0}
        return None

    def driver(self):
        return FakePlaywrightPage(script_router=self.router, url=self.url)


def test_confirmation_disabled_by_default_leaves_feature_cluster_unchanged():
    """Config flag untouched (real default: false) — even with
    discovery_only=False and a world that WOULD confirm, nothing changes
    from today's exact behavior."""
    world = _ConfirmableWorld("colors", click_changes=True)
    comps = component_classifier.classify(
        world.driver(), One3DInfo(), logger=FakeLogger(), discovery_only=False)
    by_kind = {c.kind: c for c in comps}
    assert "colors_generic" not in by_kind
    assert by_kind["feature_cluster"].semantic_kind == "colors"
    assert world.clicks == 0


def test_confirmation_structurally_gated_during_discovery_only(monkeypatch):
    """THE Increment 2b safety guarantee: even with the config flag
    enabled, a discovery_only=True call (classify()'s own default, and
    what ExecutionEngine.understand() passes unless run() overrides it)
    must never click a candidate — not just leave it unpromoted, but
    never attempt the click in the first place."""
    _enable_confirmation(monkeypatch)
    world = _ConfirmableWorld("environment", click_changes=True)
    comps = component_classifier.classify(
        world.driver(), One3DInfo(), logger=FakeLogger())   # discovery_only defaults True
    by_kind = {c.kind: c for c in comps}
    assert "environment_generic" not in by_kind
    assert by_kind["feature_cluster"].semantic_kind == "environment"
    assert world.clicks == 0


def test_confirmation_promotes_when_flag_enabled_and_not_discovery_only(monkeypatch):
    _enable_confirmation(monkeypatch)
    world = _ConfirmableWorld("interior", click_changes=True)
    comps = component_classifier.classify(
        world.driver(), One3DInfo(), logger=FakeLogger(), discovery_only=False)
    by_kind = {c.kind: c for c in comps}
    assert "feature_cluster" not in by_kind
    promoted = by_kind["interior_generic"]
    assert promoted.semantic_kind == "interior"
    assert promoted.verification_method == "behavioral_verification"
    assert promoted.confidence == 0.85
    assert world.clicks == 1


def test_confirmation_falls_back_to_feature_cluster_when_not_confirmed(monkeypatch):
    _enable_confirmation(monkeypatch)
    world = _ConfirmableWorld("colors", click_changes=False)   # click does nothing observable
    comps = component_classifier.classify(
        world.driver(), One3DInfo(), logger=FakeLogger(), discovery_only=False)
    by_kind = {c.kind: c for c in comps}
    assert "colors_generic" not in by_kind
    assert by_kind["feature_cluster"].semantic_kind == "colors"
    assert world.clicks == 1                      # attempted, just not confirmed


def test_accessories_never_promoted_even_when_conditions_met(monkeypatch):
    """L1/Increment 2b scope: accessories is deliberately excluded from
    CONFIRMABLE_KINDS regardless of config/discovery_only state."""
    _enable_confirmation(monkeypatch)
    world = _ConfirmableWorld("accessories", click_changes=True)
    comps = component_classifier.classify(
        world.driver(), One3DInfo(), logger=FakeLogger(), discovery_only=False)
    by_kind = {c.kind: c for c in comps}
    assert "accessories_generic" not in by_kind
    assert by_kind["feature_cluster"].semantic_kind == "accessories"
    assert world.clicks == 0                       # never attempted


# ── Universal Discovery Increment 3: broadened toggle detection ─────────────
def _enable_title_tier(monkeypatch):
    """Must delegate to the REAL Settings.get for every other key — see
    _enable_confirmation's own docstring for why a blind else-default
    monkeypatch is a real bug, not just a style nit."""
    from config.settings import Settings
    real_get = Settings.get

    def _get(self, key, default=None):
        if key == "discovery.broadened_toggle_detection.enabled":
            return True
        return real_get(self, key, default)

    monkeypatch.setattr(Settings, "get", _get)


def _title_only_driver(title: str, extra_toggle_buttons=None):
    """No pattern matches, no aria-pressed/tooltip-target — a single
    plain title-bearing candidate for the new third tier."""
    dom_raw = {
        "radio_groups": {},
        "toggle_buttons": [
            {"tooltip": title, "classes": "", "source": "title"},
            *(extra_toggle_buttons or []),
        ],
        "tabs": 0, "carousels": 0, "sliders": 0, "dropdowns": 0,
        "galleries": 0, "videos": 0, "modals": 0,
    }
    return FakePlaywrightPage(script_router=_script_router(dom_raw, []))


def test_title_tier_disabled_by_default():
    driver = _title_only_driver("Headlights")
    comps = component_classifier.classify(driver, One3DInfo())
    assert not any(c.kind == "toggle_generic" for c in comps)


def test_title_tier_enabled_promotes_semantically_matching_candidate(monkeypatch):
    """"Headlights" (not one of TOGGLE_PATTERNS' own exact tooltip
    phrases, e.g. "Turn On Lights" — deliberately avoided so this test
    exercises the NEW title-tier match, not the pre-existing dedup
    against a known pattern tooltip)."""
    _enable_title_tier(monkeypatch)
    driver = _title_only_driver("Headlights")
    comps = component_classifier.classify(driver, One3DInfo())
    generic = [c for c in comps if c.kind == "toggle_generic"]
    assert len(generic) == 1
    comp = generic[0]
    assert comp.semantic_kind == "lights"
    assert comp.selectors["signal"] == "title"
    assert comp.selectors["css"] == "[aria-label='Headlights'], [title='Headlights']"
    assert comp.confidence == 0.5                  # weaker evidence than aria/tooltip-target (0.6)


def test_title_tier_enabled_rejects_non_matching_candidate(monkeypatch):
    """The semantic gate (not just the config flag) still applies —
    a titled button unrelated to any toggle-flavored vocabulary word
    must never become a false toggle_generic entry."""
    _enable_title_tier(monkeypatch)
    driver = _title_only_driver("Download Brochure")
    comps = component_classifier.classify(driver, One3DInfo())
    assert not any(c.kind == "toggle_generic" for c in comps)


def test_title_tier_known_pattern_tooltip_still_deduped(monkeypatch):
    """A title-tier candidate whose text exactly matches an existing
    dedicated-page tooltip (e.g. doors' own "Open Door") is claimed by
    the pattern, not double-reported as a heuristic toggle_generic."""
    _enable_title_tier(monkeypatch)
    driver = _title_only_driver("Open Door")   # == TOGGLE_PATTERNS["doors"].off_tooltip
    comps = component_classifier.classify(driver, One3DInfo())
    assert not any(c.kind == "toggle_generic" for c in comps)


def test_title_tier_sunroof_allowed_though_not_in_toggle_patterns(monkeypatch):
    """Sunroof has no dedicated page/TOGGLE_PATTERNS entry but IS already
    reachable via the aria/tooltip-target tiers — the title tier's
    allowlist must include it too, not just TOGGLE_PATTERNS' six keys."""
    _enable_title_tier(monkeypatch)
    driver = _title_only_driver("Open Sunroof")
    generic = [c for c in component_classifier.classify(driver, One3DInfo())
               if c.kind == "toggle_generic"]
    assert len(generic) == 1
    assert generic[0].semantic_kind == "sunroof"


def test_title_tier_never_interferes_with_pattern_matched_site(monkeypatch):
    """Enabling the flag on a real MSIL-pattern-matching site changes
    nothing about the pattern-confirmed components — only adds candidates
    dom_scanner's other two tiers wouldn't already have found."""
    _enable_title_tier(monkeypatch)
    comps = component_classifier.classify(_nexa_like_driver(), One3DInfo())
    by_kind = {c.kind: c for c in comps}
    assert by_kind["colors"].source == "pattern"
    assert by_kind["doors"].selectors["matched"] == "button.interaction__doors-btn"


# ── broadened_toggle_detection remediation: semantic ambiguity handling ────
class _FakeInventory:
    def __init__(self, methods=()):
        self.methods = set(methods)
        self.properties = set()


def _toggle_generic_comp(comps):
    generic = [c for c in comps if c.kind == "toggle_generic"]
    assert len(generic) == 1
    return generic[0]


def test_light_mode_flagged_ambiguous_not_hard_rejected(monkeypatch):
    """The named adversarial case: "Light Mode" genuinely contains the
    word "light" (same as a real "Headlights" toggle) — it must NOT be
    silently dropped (that would violate "never silently skip" just as
    the original bug violated "never assume"), but it must also not be
    trusted at full title-tier confidence without corroboration."""
    _enable_title_tier(monkeypatch)
    driver = _title_only_driver("Light Mode")
    comp = _toggle_generic_comp(component_classifier.classify(driver, One3DInfo()))
    assert comp.semantic_kind == "lights"                       # not silently discarded
    assert comp.confidence == 0.3                                # not silently trusted either
    assert comp.selectors["ambiguous_semantic_kind"] is True
    assert comp.selectors["runtime_api_corroborated"] is False


def test_light_mode_corroborated_by_runtime_api_restores_confidence(monkeypatch):
    """When an independent runtime-API signal plausibly corroborates the
    same semantic kind, the ambiguity-lowered confidence is restored to
    the normal title-tier level — never boosted beyond it."""
    _enable_title_tier(monkeypatch)
    driver = _title_only_driver("Light Mode")
    inventory = _FakeInventory(methods={"toggleLights", "isLightsOn"})
    comp = _toggle_generic_comp(
        component_classifier.classify(driver, One3DInfo(inventory=inventory)))
    assert comp.semantic_kind == "lights"
    assert comp.confidence == 0.5
    assert comp.selectors["ambiguous_semantic_kind"] is True
    assert comp.selectors["runtime_api_corroborated"] is True


def test_light_mode_uncorroborated_when_inventory_unrelated(monkeypatch):
    """A present-but-unrelated inventory must not corroborate — only a
    plausibly-matching method name counts."""
    _enable_title_tier(monkeypatch)
    driver = _title_only_driver("Light Mode")
    inventory = _FakeInventory(methods={"toggleDoors", "isDoorOpen"})
    comp = _toggle_generic_comp(
        component_classifier.classify(driver, One3DInfo(inventory=inventory)))
    assert comp.confidence == 0.3
    assert comp.selectors["runtime_api_corroborated"] is False


def test_highlight_and_moonlight_never_become_toggle_candidates(monkeypatch):
    """Compound words merely containing "light" as a substring must not
    even reach the toggle_generic pipeline — the word-boundary fix, not
    the ambiguity/confidence layer, is what rejects these."""
    _enable_title_tier(monkeypatch)
    for title in ("Highlight this feature", "Moonlight decor trim"):
        comps = component_classifier.classify(_title_only_driver(title), One3DInfo())
        assert not any(c.kind == "toggle_generic" for c in comps), title


def test_drive_mode_never_becomes_a_toggle_candidate(monkeypatch):
    """"drive" isn't in FEATURE_VOCABULARY at all — no semantic match, so
    it's filtered before the ambiguity qualifier is ever considered,
    regardless of the word "Mode" being present."""
    _enable_title_tier(monkeypatch)
    comps = component_classifier.classify(_title_only_driver("Drive Mode"), One3DInfo())
    assert not any(c.kind == "toggle_generic" for c in comps)


def test_compare_mode_never_becomes_a_toggle_candidate(monkeypatch):
    """"compare" IS a real vocabulary word, but "compare" is not one of
    _TOGGLE_FLAVORED_KINDS — filtered on kind eligibility before ambiguity
    is ever considered. Demonstrates why a blanket "reject anything with
    the word Mode" design (considered and rejected during design review)
    was never actually necessary here: a legitimately-named "Compare
    Mode" feature was never at risk of being toggle_generic in the first
    place."""
    _enable_title_tier(monkeypatch)
    comps = component_classifier.classify(_title_only_driver("Compare Mode"), One3DInfo())
    assert not any(c.kind == "toggle_generic" for c in comps)


def test_sound_mode_never_becomes_a_toggle_candidate(monkeypatch):
    """"sound" isn't in FEATURE_VOCABULARY at all — no false positive,
    same shape as Drive Mode."""
    _enable_title_tier(monkeypatch)
    comps = component_classifier.classify(_title_only_driver("Sound Mode"), One3DInfo())
    assert not any(c.kind == "toggle_generic" for c in comps)


def test_non_title_signals_never_carry_the_new_ambiguity_selectors(monkeypatch):
    """aria/tooltip-target-sourced components must stay byte-identical —
    no new selector keys leak into signals the remediation doesn't touch."""
    _enable_title_tier(monkeypatch)
    driver = _title_only_driver(
        "Light Mode",
        extra_toggle_buttons=[{"tooltip": "Open Trunk", "classes": "", "source": "aria"}],
    )
    comps = component_classifier.classify(driver, One3DInfo())
    generic = [c for c in comps if c.kind == "toggle_generic"]
    assert len(generic) == 2
    aria_comp = next(c for c in generic if c.selectors["signal"] == "aria")
    assert aria_comp.confidence == 0.6
    assert "ambiguous_semantic_kind" not in aria_comp.selectors
    assert "runtime_api_corroborated" not in aria_comp.selectors


# ── Universal Discovery Increment 4: views/tabs/galleries ───────────────────
def test_views_promoted_via_existing_generic_capability_confirmation_flag(monkeypatch):
    """"views" reaches promotion through the SAME feature_cluster pipeline
    colors/environment/interior already use — reusing _ConfirmableWorld
    and _enable_confirmation exactly as Increment 2b's own tests do,
    since discovery.generic_capability_confirmation.CONFIRMABLE_KINDS
    is the only thing that changed for this kind."""
    _enable_confirmation(monkeypatch)
    world = _ConfirmableWorld("views", click_changes=True)
    comps = component_classifier.classify(
        world.driver(), One3DInfo(), logger=FakeLogger(), discovery_only=False)
    by_kind = {c.kind: c for c in comps}
    assert "feature_cluster" not in by_kind
    promoted = by_kind["views_generic"]
    assert promoted.semantic_kind == "views"
    assert promoted.verification_method == "behavioral_verification"


def _enable_structural_confirmation(monkeypatch):
    from config.settings import Settings
    real_get = Settings.get

    def _get(self, key, default=None):
        if key == "discovery.structural_capability_confirmation.enabled":
            return True
        return real_get(self, key, default)

    monkeypatch.setattr(Settings, "get", _get)


class _StructuralWorld:
    """No pattern matches; a single structural-kind candidate (tabs or
    galleries) reachable only via dom_scanner's fixed, un-tagged CSS
    selector — a genuinely different discovery path from _ConfirmableWorld's
    data-mcap-feature-* tagged clusters."""

    def __init__(self, kind: str, css: str, click_changes: bool = True):
        self.kind = kind
        self.css = css
        self.click_changes = click_changes
        self.clicks = 0
        self.text = "before"
        self.url = "https://example.com/configurator"

    def router(self, script, arg=None):
        if "const VOCAB" in script:
            return []
        if "radio_groups" in script:
            return {
                "radio_groups": {}, "toggle_buttons": [],
                "tabs": 0, "carousels": 0, "sliders": 0, "dropdowns": 0,
                "galleries": 0, "videos": 0, "modals": 0,
                self.kind: 2,
            }
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if script == gcc._CLICK_JS:
            self.clicks += 1
            if self.click_changes:
                self.text = f"after-{self.clicks}"
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": self.url, "text": self.text, "aria": "x",
                    "canvas": None, "dom_shape": "1#1",
                    "resources": 10, "mutations": 0}
        return None

    def driver(self):
        return FakePlaywrightPage(script_router=self.router, url=self.url)


_TABS_CSS = "[role='tab'], [class*='tab-'], [class*='-tab']"
_GALLERIES_CSS = "[class*='gallery'], [class*='thumbnail-list'], [class*='thumb-list']"


def test_structural_confirmation_disabled_by_default():
    world = _StructuralWorld("tabs", _TABS_CSS, click_changes=True)
    comps = component_classifier.classify(
        world.driver(), One3DInfo(), logger=FakeLogger(), discovery_only=False)
    by_kind = {c.kind: c for c in comps}
    assert "tabs_generic" not in by_kind
    assert by_kind["tabs"].verification_method == "structural_heuristic"
    assert world.clicks == 0


def test_structural_confirmation_gated_during_discovery_only(monkeypatch):
    _enable_structural_confirmation(monkeypatch)
    world = _StructuralWorld("tabs", _TABS_CSS, click_changes=True)
    comps = component_classifier.classify(
        world.driver(), One3DInfo(), logger=FakeLogger())   # discovery_only defaults True
    by_kind = {c.kind: c for c in comps}
    assert "tabs_generic" not in by_kind
    assert world.clicks == 0


def test_structural_confirmation_promotes_tabs_when_confirmed(monkeypatch):
    _enable_structural_confirmation(monkeypatch)
    world = _StructuralWorld("tabs", _TABS_CSS, click_changes=True)
    comps = component_classifier.classify(
        world.driver(), One3DInfo(), logger=FakeLogger(), discovery_only=False)
    by_kind = {c.kind: c for c in comps}
    assert "tabs" not in by_kind
    promoted = by_kind["tabs_generic"]
    assert promoted.verification_method == "behavioral_verification"
    assert promoted.confidence == 0.85
    assert promoted.count == 2
    assert world.clicks == 1


def test_structural_confirmation_promotes_galleries_when_confirmed(monkeypatch):
    _enable_structural_confirmation(monkeypatch)
    world = _StructuralWorld("galleries", _GALLERIES_CSS, click_changes=True)
    comps = component_classifier.classify(
        world.driver(), One3DInfo(), logger=FakeLogger(), discovery_only=False)
    by_kind = {c.kind: c for c in comps}
    assert "galleries" not in by_kind
    assert by_kind["galleries_generic"].verification_method == "behavioral_verification"


def test_structural_confirmation_falls_back_when_not_confirmed(monkeypatch):
    _enable_structural_confirmation(monkeypatch)
    world = _StructuralWorld("tabs", _TABS_CSS, click_changes=False)
    comps = component_classifier.classify(
        world.driver(), One3DInfo(), logger=FakeLogger(), discovery_only=False)
    by_kind = {c.kind: c for c in comps}
    assert "tabs_generic" not in by_kind
    assert by_kind["tabs"].verification_method == "structural_heuristic"
    assert world.clicks == 1                       # attempted, just not confirmed


def test_structural_confirmation_never_applies_to_out_of_scope_kinds(monkeypatch):
    """carousels/sliders/dropdowns/videos/modals are deliberately excluded
    from CONFIRMABLE_KINDS — the flag being on must never promote them,
    even when a candidate exists and would behaviorally confirm."""
    _enable_structural_confirmation(monkeypatch)
    for kind, css in (
        ("carousels", "[class*='carousel'], [class*='swiper'], [class*='slick']"),
        ("sliders", "input[type='range'], [role='slider']"),
        ("dropdowns", "select, [role='listbox'], [role='combobox']"),
        ("videos", "video, iframe[src*='youtube'], iframe[src*='vimeo'], [class*='video-player']"),
        ("modals", "[role='dialog'], [class*='modal'], [class*='popup']"),
    ):
        world = _StructuralWorld(kind, css, click_changes=True)
        comps = component_classifier.classify(
            world.driver(), One3DInfo(), logger=FakeLogger(), discovery_only=False)
        by_kind = {c.kind: c for c in comps}
        assert f"{kind}_generic" not in by_kind, f"{kind} must never be promoted"
        assert by_kind[kind].verification_method == "structural_heuristic"
        assert world.clicks == 0, f"{kind} must never be clicked"


# ── Universal Discovery Slider Interaction Milestone ─────────────────────────
def _enable_slider_confirmation(monkeypatch):
    from config.settings import Settings
    real_get = Settings.get

    def _get(self, key, default=None):
        if key == "discovery.slider_interaction_confirmation.enabled":
            return True
        return real_get(self, key, default)

    monkeypatch.setattr(Settings, "get", _get)


class _FakeSliderElement:
    """Minimal Playwright ElementHandle stand-in — mirrors
    test_slider_confirmation.py's own fake element shape (evaluate() for
    el.tagName/el.value reads, get_attribute(), press())."""

    def __init__(self, value="5", changes=True):
        self.tag_name = "input"
        self.attrs = {"value": value}
        self.press_calls = []
        self._changes = changes

    def get_attribute(self, name):
        return self.attrs.get(name)

    def evaluate(self, script):
        if "el.tagName" in script:
            return self.tag_name.upper()
        if "el.value" in script:
            return self.attrs.get("value")
        return None

    def press(self, key):
        self.press_calls.append(key)
        if not self._changes:
            return
        cur = float(self.attrs["value"])
        delta = 1 if key == "ArrowRight" else -1
        self.attrs["value"] = str(cur + delta)


_SLIDERS_CSS = "input[type='range'], [role='slider']"


def _slider_driver(el, url="https://example.com/configurator"):
    def router(script, arg=None):
        if "const VOCAB" in script:
            return []
        if "radio_groups" in script:
            return {
                "radio_groups": {}, "toggle_buttons": [],
                "tabs": 0, "carousels": 0, "sliders": 1, "dropdowns": 0,
                "galleries": 0, "videos": 0, "modals": 0,
            }
        return None
    d = FakePlaywrightPage(script_router=router, url=url)
    d.query_selector_all = lambda sel: ([el] if sel == _SLIDERS_CSS else [])
    return d


def test_slider_confirmation_disabled_by_default():
    driver = _slider_driver(_FakeSliderElement(changes=True))
    comps = component_classifier.classify(
        driver, One3DInfo(), logger=FakeLogger(), discovery_only=False)
    by_kind = {c.kind: c for c in comps}
    assert "sliders_generic" not in by_kind
    assert by_kind["sliders"].verification_method == "structural_heuristic"


def test_slider_confirmation_gated_during_discovery_only(monkeypatch):
    _enable_slider_confirmation(monkeypatch)
    el = _FakeSliderElement(changes=True)
    driver = _slider_driver(el)
    comps = component_classifier.classify(
        driver, One3DInfo(), logger=FakeLogger())   # discovery_only defaults True
    by_kind = {c.kind: c for c in comps}
    assert "sliders_generic" not in by_kind
    assert el.press_calls == []


def test_slider_confirmation_promotes_when_confirmed(monkeypatch):
    _enable_slider_confirmation(monkeypatch)
    el = _FakeSliderElement(changes=True)
    driver = _slider_driver(el)
    comps = component_classifier.classify(
        driver, One3DInfo(), logger=FakeLogger(), discovery_only=False)
    by_kind = {c.kind: c for c in comps}
    assert "sliders" not in by_kind
    promoted = by_kind["sliders_generic"]
    assert promoted.verification_method == "behavioral_verification"
    assert promoted.confidence == 0.85


def test_slider_confirmation_falls_back_when_not_confirmed(monkeypatch):
    _enable_slider_confirmation(monkeypatch)
    el = _FakeSliderElement(changes=False)
    driver = _slider_driver(el)
    comps = component_classifier.classify(
        driver, One3DInfo(), logger=FakeLogger(), discovery_only=False)
    by_kind = {c.kind: c for c in comps}
    assert "sliders_generic" not in by_kind
    assert by_kind["sliders"].verification_method == "structural_heuristic"
    assert el.press_calls  # attempted, just not confirmed


def test_slider_confirmation_independent_of_structural_flag(monkeypatch):
    """Enabling structural_capability_confirmation alone (tabs/galleries'
    own flag) must never promote sliders -- it's a genuinely separate
    mechanism with its own opt-in."""
    _enable_structural_confirmation(monkeypatch)
    el = _FakeSliderElement(changes=True)
    driver = _slider_driver(el)
    comps = component_classifier.classify(
        driver, One3DInfo(), logger=FakeLogger(), discovery_only=False)
    by_kind = {c.kind: c for c in comps}
    assert "sliders_generic" not in by_kind
    assert el.press_calls == []
