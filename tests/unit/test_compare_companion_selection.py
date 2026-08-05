"""Unit tests — plugins/validators/compare.py's _pick_companion().

2026-07-20: the companion-selection algorithm was changed from "always
pair against the first discovered variant" to a circular next-variant
selection over discovery order: A->B, B->C, C->D, D->A. Nothing else in
the Compare module changed -- validation logic, video checks, and
execution architecture are untouched; this file tests only the
companion-selection function itself, which previously had zero direct
unit-test coverage.

Requirements this locks in: exactly one companion per variant (never
all-pairs), no nested loops, no hardcoded variant names, order derived
entirely from the `target_variants` list already passed to every plugin.
"""
from __future__ import annotations

from plugins.validators.compare import _pick_companion


def test_circular_next_four_variants():
    variants = ["A", "B", "C", "D"]
    assert _pick_companion("A", variants) == "B"
    assert _pick_companion("B", variants) == "C"
    assert _pick_companion("C", variants) == "D"
    assert _pick_companion("D", variants) == "A"   # wraps to the first


def test_circular_next_three_variants():
    variants = ["Alpha", "Zeta", "Delta"]
    assert _pick_companion("Alpha", variants) == "Zeta"
    assert _pick_companion("Zeta", variants) == "Delta"
    assert _pick_companion("Delta", variants) == "Alpha"


def test_circular_next_two_variants():
    variants = ["Alpha", "Zeta"]
    assert _pick_companion("Alpha", variants) == "Zeta"
    assert _pick_companion("Zeta", variants) == "Alpha"


def test_order_follows_discovery_order_not_alphabetical_or_hardcoded():
    """The algorithm must derive purely from list position -- proven by
    using an order that is neither alphabetical nor any recognizable
    fixed sequence, and names that don't exist anywhere in the plugin's
    own source (ruling out any hardcoded name)."""
    variants = ["Zulu-Trim", "Bravo-Trim", "Mike-Trim"]
    assert _pick_companion("Zulu-Trim", variants) == "Bravo-Trim"
    assert _pick_companion("Bravo-Trim", variants) == "Mike-Trim"
    assert _pick_companion("Mike-Trim", variants) == "Zulu-Trim"


def test_single_variant_has_no_companion():
    """Fewer than 2 variants means there is nothing to pair with --
    already gated upstream by ComparePlugin.precheck(), but the function
    itself must degrade safely rather than returning the variant as its
    own companion."""
    assert _pick_companion("A", ["A"]) is None


def test_empty_list_has_no_companion():
    assert _pick_companion("A", []) is None


def test_variant_not_in_list_returns_none_rather_than_guessing():
    """Defensive: if the current variant somehow isn't in the discovered
    list, never guess an index -- return None rather than raising or
    fabricating a companion."""
    assert _pick_companion("Not-Discovered", ["A", "B", "C"]) is None


def test_never_produces_all_pairs_across_a_full_round():
    """Running _pick_companion for every variant in the list must yield
    exactly one companion per variant (a single circular round), never
    the full combinatorial set an all-pairs design would produce."""
    variants = ["A", "B", "C", "D", "E"]
    pairs = [(v, _pick_companion(v, variants)) for v in variants]
    assert len(pairs) == len(variants)   # one companion per variant, no more
    assert all(companion is not None for _, companion in pairs)
    # Each variant pairs with exactly the next one in discovery order.
    expected = [("A", "B"), ("B", "C"), ("C", "D"), ("D", "E"), ("E", "A")]
    assert pairs == expected
