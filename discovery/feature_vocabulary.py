"""
discovery/feature_vocabulary.py — generic English vocabulary used to give
a discovered-but-unmatched component a human-readable semantic label
(Phase 4/6 "classify using text, not just CSS selectors").

Never manufacturer-specific: these are common vehicle-configurator concept
words (color, environment, interior, ...), not brand names, model names,
or CSS conventions — a component only gets a semantic_kind label when its
own tooltip/aria/class/name evidence text actually contains one of these
words. Nothing is assumed to exist just because it's listed here — an
unmatched component still gets discovered and reported exactly as before;
this only enriches classification, it never gates or limits discovery.

Word-boundary matching (not substring): single-word vocabulary entries are
matched against whole tokens (with light plural-stripping), so "Highlight"/
"Flight"/"Moonlight" no longer false-match "light" merely because the
letters appear inside an unrelated compound word. Multi-word phrases
("info point") keep the original substring check — word-boundary
tokenization doesn't meaningfully apply to a phrase, and these are already
specific enough that the compound-word risk doesn't arise.

This alone does NOT resolve genuine semantic ambiguity where the matched
word is a real, correctly-spelled standalone word in both a true positive
and a false positive ("Headlights" vs "Light Mode" — both genuinely
contain "light"). See has_ambiguity_qualifier()/runtime_api_corroborates()
below for that: broadened_toggle_detection's remediation (Universal
Discovery Increment 3 follow-up) treats a qualifier-flagged match as a
CONFIDENCE signal, never a hard include/exclude — a blocklist of "bad"
phrases was considered and rejected (adversarial review found real
counter-examples: "Compare Mode"/"Drive Mode"/"Sound Mode" are legitimate
feature names that a blanket "mode" exclusion would have silently
suppressed, trading one false-assumption risk for a false-silence one).
"""
from __future__ import annotations

import re
from typing import Dict, FrozenSet, List, Optional

FEATURE_VOCABULARY: Dict[str, List[str]] = {
    "doors": ["door"],
    "windows": ["window"],
    "orvm": ["mirror", "orvm"],
    "lights": ["light", "headlamp", "headlight", "lamp"],
    "wheels": ["wheel", "rim"],
    "hotspots": ["hotspot", "info point", "feature point"],
    "sunroof": ["sunroof", "moonroof"],
    "environment": ["environment", "background", "day", "night", "studio", "scene"],
    "interior": ["interior", "cabin", "seat"],
    "exterior": ["exterior"],
    "colors": ["color", "colour", "paint", "shade"],
    "views": ["view", "camera", "angle"],
    "accessories": ["accessory", "accessories", "add-on", "addon"],
    "compare": ["compare", "comparison"],
    "gallery": ["gallery", "thumbnail"],
    "videos": ["video", "clip"],
}

# Generic web-UI qualifier words that, alongside a matched vocabulary word,
# suggest the control might be a site-wide UI preference (dark/light theme,
# display density, ...) rather than a genuine vehicle feature that happens
# to share the same word. Deliberately generic English UI conventions, not
# manufacturer-specific — same rule FEATURE_VOCABULARY itself follows.
# Used ONLY to lower confidence (see component_classifier.py's title-tier
# handling) — never to reject a candidate outright, since a real feature
# can legitimately be named "Compare Mode"/"Drive Mode" too.
AMBIGUITY_QUALIFIERS: FrozenSet[str] = frozenset({
    "mode", "theme", "display", "appearance", "dark", "preference", "settings", "setting",
})

_WORD_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> set:
    """Lowercase word tokens, plus a light plural-stripping normalization
    (trailing 's' on tokens longer than 3 characters) so "Headlights"
    matches the vocabulary's singular "headlight" without per-word
    special-casing. Never raises; "" yields an empty set."""
    if not text:
        return set()
    tokens = set()
    for word in _WORD_RE.findall(text.lower()):
        tokens.add(word)
        if len(word) > 3 and word.endswith("s"):
            tokens.add(word[:-1])
    return tokens


def infer_semantic_kind(evidence_text: str) -> str:
    """Best-effort label from free-text evidence (tooltip/aria/class/name).
    Returns "" if nothing matches — an unmatched component is neither
    dropped nor blocked, it simply has no semantic label attached."""
    if not evidence_text:
        return ""
    hay = evidence_text.lower()
    tokens = _tokenize(hay)
    for kind, synonyms in FEATURE_VOCABULARY.items():
        for word in synonyms:
            if " " in word:
                if word in hay:
                    return kind
            elif word in tokens:
                return kind
    return ""


def has_ambiguity_qualifier(evidence_text: str) -> bool:
    """True when evidence_text contains a generic UI-appearance qualifier
    word (mode/theme/display/...) — a signal to LOWER confidence in an
    already-matched semantic kind, never to hard-reject it. Never raises."""
    if not evidence_text:
        return False
    return bool(_tokenize(evidence_text) & AMBIGUITY_QUALIFIERS)


def runtime_api_corroborates(inventory: Optional[object], kind: str) -> bool:
    """Best-effort, confidence-BOOSTING-only corroboration: does the
    discovered runtime API inventory (discovery.one3d_inventory.
    One3DInventory, or anything exposing the same .methods/.properties
    sets) contain a method/property name that plausibly relates to this
    semantic kind? A real vehicle toggle plausibly has SOME backend
    counterpart on a real 3D configurator; a pure front-end UI preference
    structurally has none. Method names are camelCase (toggleLights/
    isLightsOn) so this is a lowercase substring check against the same
    vocabulary words — not full word-boundary tokenization, since a false
    corroboration here only ever restores (never exceeds) the title
    tier's normal confidence, it doesn't grant trust on its own. False
    (no boost, not a rejection) when inventory is None, empty, or nothing
    correlates — which is the common case on non-API-bearing sites. Never
    raises."""
    if inventory is None or not kind:
        return False
    words = FEATURE_VOCABULARY.get(kind) or []
    if not words:
        return False
    try:
        names = [str(n).lower() for n in
                 (list(getattr(inventory, "methods", None) or [])
                  + list(getattr(inventory, "properties", None) or []))]
    except Exception:
        return False
    return any(word in name for word in words for name in names)
