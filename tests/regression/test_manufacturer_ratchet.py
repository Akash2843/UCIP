"""Regression — manufacturer-assumption ratchet.

The audit's end-state rule: zero manufacturer strings outside adapters/
(and the legacy pages/ tree that will move under adapters/ in Phase 2).
Phase 0 must not change engine behavior, so today's violations are frozen
as a known list; this test fails when a NEW file in the universal layers
acquires a manufacturer string, and also fails when a violation is cleaned
up without shrinking the list — so the list only ever ratchets downward,
consciously, phase by phase.
"""
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# The audit's CI-grep pattern (Section 8, deletion criteria).
FORBIDDEN = re.compile(
    r"nexa|msil|variant__expand|GrandVitara|carColor|Customise|DEFAULT_VARIANT",
    re.IGNORECASE,
)

# Universal layers only — adapters/ and pages/ are ALLOWED to contain
# manufacturer knowledge (pages/ moves under adapters/ in Phase 2).
SCANNED_DIRS = ("discovery", "runner", "plugins", "validators",
                "utils", "config", "reports")

# Frozen at the Phase 0 baseline (2026-07-02). Shrink me — never grow me.
# Phase 1 (2026-07-02) cleaned: runner/execution_engine.py,
# runner/parallel_runner.py (DEFAULT_VARIANT + legacy comments eliminated).
# Phase 3 (2026-07-03) cleaned: discovery/one3d_prober.py,
# discovery/one3d_inventory.py (vendor-agnostic detection + enumeration).
# Phase 6 (2026-07-03) cleaned: utils/logger.py (default name → UCIP).
KNOWN_VIOLATIONS = {
    "discovery/api_variant_picker.py",
    "discovery/behavioral_probe.py",
    "discovery/component_classifier.py",
    "discovery/generic_feature_scanner.py",
    "discovery/generic_variant_page.py",
    "discovery/generic_variant_scanner.py",
    "discovery/pattern_library.py",
    "discovery/variant_discovery.py",
    "runner/precondition_gate.py",
    "plugins/validators/accessories.py",
    "validators/one3d_api_validator.py",
}


def _current_violations():
    hits = set()
    for d in SCANNED_DIRS:
        for path in (PROJECT_ROOT / d).rglob("*.py"):
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                text = path.read_text(encoding="latin-1")
            if FORBIDDEN.search(text):
                hits.add(path.relative_to(PROJECT_ROOT).as_posix())
    return hits


def test_no_new_manufacturer_strings_in_universal_layers():
    current = _current_violations()
    new = current - KNOWN_VIOLATIONS
    assert not new, (
        "NEW manufacturer-specific strings introduced in universal layers "
        f"(forbidden by the audit's engineering rules): {sorted(new)}"
    )


def test_ratchet_list_shrinks_with_cleanups():
    current = _current_violations()
    stale = KNOWN_VIOLATIONS - current
    assert not stale, (
        "These files were cleaned up — remove them from KNOWN_VIOLATIONS "
        f"so the ratchet tightens: {sorted(stale)}"
    )
