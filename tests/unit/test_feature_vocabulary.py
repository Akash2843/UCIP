"""Unit tests — discovery/feature_vocabulary.py (Feature Discovery)."""
from discovery.feature_vocabulary import (
    FEATURE_VOCABULARY,
    has_ambiguity_qualifier,
    infer_semantic_kind,
    runtime_api_corroborates,
)


def test_direct_synonyms_map_to_kinds():
    assert infer_semantic_kind("Open Door") == "doors"
    assert infer_semantic_kind("colour picker") == "colors"
    assert infer_semantic_kind("Turn On Headlamp") == "lights"
    assert infer_semantic_kind("moonroof toggle") == "sunroof"
    assert infer_semantic_kind("CABIN controls") == "interior"


def test_first_match_wins_in_vocabulary_order():
    """Locked semantics: when evidence text contains synonyms of several
    kinds, the FIRST kind in FEATURE_VOCABULARY insertion order wins —
    e.g. 'exterior colour picker' labels as 'exterior', not 'colors'.
    (Also: 'interior' precedes 'exterior', and 'view' inside 'interior
    view' resolves to 'interior' because 'seat'/'cabin'/'interior' are
    checked earlier.) Any reordering of the vocabulary dict is therefore a
    behavior change and must fail here first."""
    assert infer_semantic_kind("exterior colour picker") == "exterior"
    assert infer_semantic_kind("interior view switch") == "interior"
    vocab_order = list(FEATURE_VOCABULARY)
    assert vocab_order.index("exterior") < vocab_order.index("colors")
    assert vocab_order.index("interior") < vocab_order.index("views")


def test_no_match_returns_empty_never_raises():
    assert infer_semantic_kind("frobnicator") == ""
    assert infer_semantic_kind("") == ""
    assert infer_semantic_kind(None) == ""


def test_vocabulary_is_manufacturer_free():
    """Regression guard: the universal vocabulary must never contain brand,
    manufacturer, or model names."""
    forbidden = {"nexa", "msil", "maruti", "suzuki", "arena", "mg", "tata",
                 "hyundai", "vitara", "brezza", "majestor", "creta"}
    for kind, synonyms in FEATURE_VOCABULARY.items():
        for word in synonyms:
            assert word.lower() not in forbidden, (
                f"manufacturer term '{word}' found in FEATURE_VOCABULARY[{kind}]"
            )


# ── Word-boundary matching (broadened_toggle_detection remediation) ───────
def test_compound_word_no_longer_false_matches():
    """"light" embedded inside an unrelated compound word must not match —
    exactly the false-positive class plain substring matching used to
    produce."""
    assert infer_semantic_kind("Highlight this feature") == ""
    assert infer_semantic_kind("Flight Mode") == ""
    assert infer_semantic_kind("Moonlight decor trim") == ""
    assert infer_semantic_kind("Delight package") == ""


def test_headlights_still_resolves_via_plural_normalization():
    """The vocabulary's singular "headlight" must still match the plural
    "Headlights" — word-boundary matching must not regress the legitimate
    case while fixing the compound-word one."""
    assert infer_semantic_kind("Headlights") == "lights"
    assert infer_semantic_kind("Turn On Headlights") == "lights"


def test_light_mode_still_resolves_the_word_but_is_flagged_ambiguous():
    """"Light Mode" genuinely contains the standalone word "light" — word-
    boundary matching alone cannot and should not reject it. That's what
    has_ambiguity_qualifier is for (checked separately by the caller,
    never folded into infer_semantic_kind itself)."""
    assert infer_semantic_kind("Light Mode") == "lights"
    assert has_ambiguity_qualifier("Light Mode") is True


def test_multiword_phrases_still_match_via_substring():
    """Multi-word vocabulary entries ("info point") keep substring
    matching — word-boundary tokenization doesn't meaningfully apply to a
    phrase, and these are already specific enough not to need it."""
    assert infer_semantic_kind("Show info point here") == "hotspots"


# ── has_ambiguity_qualifier ─────────────────────────────────────────────────
def test_ambiguity_qualifier_detected_for_known_ui_preference_phrasing():
    assert has_ambiguity_qualifier("Light Mode") is True
    assert has_ambiguity_qualifier("Dark Theme") is True
    assert has_ambiguity_qualifier("Display Settings") is True


def test_ambiguity_qualifier_not_flagged_for_genuine_feature_names():
    assert has_ambiguity_qualifier("Headlights") is False
    assert has_ambiguity_qualifier("Open Sunroof") is False


def test_ambiguity_qualifier_never_raises():
    assert has_ambiguity_qualifier("") is False
    assert has_ambiguity_qualifier(None) is False


# ── runtime_api_corroborates ─────────────────────────────────────────────────
class _FakeInventory:
    def __init__(self, methods=(), properties=()):
        self.methods = set(methods)
        self.properties = set(properties)


def test_runtime_api_corroborates_when_method_name_matches():
    inv = _FakeInventory(methods={"toggleLights", "isLightsOn"})
    assert runtime_api_corroborates(inv, "lights") is True


def test_runtime_api_does_not_corroborate_when_nothing_matches():
    inv = _FakeInventory(methods={"toggleDoors", "isDoorOpen"})
    assert runtime_api_corroborates(inv, "lights") is False


def test_runtime_api_corroboration_false_when_inventory_absent():
    assert runtime_api_corroborates(None, "lights") is False


def test_runtime_api_corroboration_never_raises_on_garbage():
    assert runtime_api_corroborates(object(), "lights") is False
    assert runtime_api_corroborates(_FakeInventory(), "") is False
