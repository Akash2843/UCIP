"""Unit tests — Phase 4 Self-Evaluation artifact (reports/self_evaluation)."""
import plugins  # noqa: F401

from discovery.blueprint import Component, WebsiteBlueprint
from discovery.capability_engine import build_plan
from discovery.pipeline import PhaseRecord
from reports.self_evaluation import evaluate
from runner.execution_engine import VariantResult


def _vr(name, module, status, reason="", synthetic=False):
    vr = VariantResult(name, 1, synthetic=synthetic)
    checks = [{"name": f"{module}_check", "status": status}]
    if reason:
        checks[0]["reason"] = reason
    vr.add_module(module, status, 0.5, checks, [])
    vr.finish(status)
    return vr


def _blueprint():
    bp = WebsiteBlueprint(
        variants=["A", "B"],
        components=[
            Component(kind="dom_baseline", source="pattern", confidence=1.0,
                      verification_method="always_on"),
            Component(kind="colors", source="pattern", confidence=0.9,
                      verification_method="pattern_dom_match"),
            Component(kind="variants", source="heuristic", confidence=1.0,
                      verification_method="behavioral_verification"),
            Component(kind="feature_cluster", source="heuristic", confidence=0.45,
                      verification_method="keyword_heuristic", label="feature:gallery"),
            Component(kind="mystery_widget", source="heuristic", confidence=0.5,
                      verification_method="structural_heuristic"),
        ],
        variant_map={"A": {"source": "generic_confirmed"},
                     "B": {"source": "generic_confirmed"}},
        phase_records=[PhaseRecord(name="stabilize", duration_s=1.0, summary="ok")],
    )
    return bp


def test_evaluation_sections_and_counts():
    bp = _blueprint()
    plan = build_plan(bp)
    results = [
        _vr("A", "colors", "PASS"),
        _vr("A", "feature_cluster", "FAIL"),
        _vr("B", "colors", "SKIP", reason="verification inconclusive (weak evidence)"),
        _vr("VARIANT_COMPARE", "compare", "SKIP", synthetic=True),
    ]
    ev = evaluate(results, bp, plan)

    ex = ev["execution"]
    assert ex["variants_executed"] == 3            # synthetic excluded
    assert ex["modules_run"] == 4                  # all module rows counted
    assert ex["modules_passed"] == 1
    assert ex["modules_failed"] == 1
    assert ex["modules_skipped"] == 2
    assert ex["inconclusive_checks"] == 1

    disc = ev["discovery"]
    assert disc["components_discovered"] == 5
    assert disc["by_source"] == {"pattern": 2, "heuristic": 3}
    assert {"kind": "feature_cluster", "label": "feature:gallery", "confidence": 0.45} \
        in disc["low_confidence_components"]

    assert ev["variants"]["discovered"] == 2
    assert ev["variants"]["sources"] == ["generic_confirmed"]
    assert ev["variants"]["implicit_run"] is False
    assert ev["phases"][0]["name"] == "stabilize"

    cap = ev["capability"]
    assert cap["capabilities_total"] == 5
    assert cap["supported"] == 4                   # mystery_widget unmatched
    assert cap["unsupported"][0]["capability"] == "mystery_widget"
    assert 0 < cap["plugin_coverage"] < 1


def test_false_positive_candidates_flagged():
    """A LOW-confidence discovery whose validation FAILed is flagged as a
    likely misclassification — engine-improvement signal, not site blame."""
    bp = _blueprint()
    ev = evaluate([_vr("A", "feature_cluster", "FAIL")], bp, build_plan(bp))
    fps = ev["quality"]["false_positive_candidates"]
    assert [c["kind"] for c in fps] == ["feature_cluster"]
    assert any("false positives" in r for r in ev["recommendations"])

    # A HIGH-confidence failure is a real site/validation failure — not flagged.
    ev2 = evaluate([_vr("A", "colors", "FAIL")], bp, build_plan(bp))
    assert ev2["quality"]["false_positive_candidates"] == []


def test_implicit_run_recommendation():
    bp = _blueprint()
    bp.variants = []
    bp.variant_map = {"Some Page": {"source": "implicit_whole_page"}}
    ev = evaluate([], bp, None)
    assert ev["variants"]["implicit_run"] is True
    assert any("stronger signal" in r for r in ev["recommendations"])


def test_inconclusive_recommendation():
    ev = evaluate([_vr("A", "doors", "SKIP",
                       reason="verification inconclusive (no evidence)")])
    assert ev["execution"]["inconclusive_checks"] == 1
    assert any("inconclusive" in r for r in ev["recommendations"])


def test_modules_warned_bucket_counted_and_sums_with_the_rest():
    """Finding 5 follow-on: once ExecutionEngine actually produces a
    WARNING module status (fold_reconciliation()'s reconciliation folded
    into a module with no other FAIL), self_evaluation's execution section
    must count it — not silently omit it the way PASS/FAIL/SKIP-only
    counting did before this bucket existed."""
    bp = _blueprint()
    results = [
        _vr("A", "colors", "PASS"),
        _vr("A", "doors", "WARNING",
            reason="FOVE observed a specific, unconfirmed discrepancy"),
        _vr("B", "feature_cluster", "FAIL"),
    ]
    ex = evaluate(results, bp, build_plan(bp))["execution"]

    assert ex["modules_warned"] == 1
    assert ex["modules_passed"] == 1
    assert ex["modules_failed"] == 1
    assert ex["modules_skipped"] == 0
    assert (ex["modules_passed"] + ex["modules_failed"]
            + ex["modules_skipped"] + ex["modules_warned"]) == ex["modules_run"]


def test_evaluation_degrades_without_blueprint_or_plan():
    ev = evaluate([_vr("A", "colors", "PASS")])
    assert ev["execution"]["modules_passed"] == 1
    assert "discovery" not in ev and "capability" not in ev
    assert "coverage" not in ev
    assert ev["recommendations"] == []
    ev_empty = evaluate([])
    assert ev_empty["execution"]["variants_executed"] == 0


# ── Discovery Coverage Analyzer (additive "coverage" section) ──────────────
def test_coverage_metrics_hand_calculated():
    """Every value hand-calculated against the shared fixture's 5
    components: dom_baseline (excluded — non-interactive infra check),
    colors (conf 0.9), variants (conf 1.0), feature_cluster (conf 0.45,
    the "unknown" bucket), mystery_widget (conf 0.5, no registered plugin
    -> unsupported). 4 of the 5 count as "interactive"."""
    bp = _blueprint()
    plan = build_plan(bp)
    results = [
        _vr("A", "colors", "PASS"),
        _vr("A", "feature_cluster", "FAIL"),
        _vr("B", "colors", "SKIP", reason="verification inconclusive (weak evidence)"),
        _vr("VARIANT_COMPARE", "compare", "SKIP", synthetic=True),
    ]
    ev = evaluate(results, bp, plan)
    cov = ev["coverage"]

    assert cov["total_interactive_components"] == 4        # 5 minus dom_baseline

    assert cov["unknown_components"] == 1                   # feature_cluster only
    assert cov["discovery_coverage"] == 0.75                 # (4-1)/4

    assert cov["verification_coverage"] == 0.5               # colors+variants >= 0.9 -> 2/4

    # executed this run: colors (A+B), feature_cluster (A) — variants and
    # mystery_widget never ran at all.
    assert cov["execution_coverage"] == 0.5                  # 2/4

    # interacted (reached a non-SKIP status at least once): colors (has a
    # PASS row despite one SKIP), feature_cluster (FAIL row).
    assert cov["interaction_coverage"] == 0.5                # 2/4

    assert cov["unsupported_components"] == 1                # mystery_widget

    # Plugin coverage / confidence score mirror the existing top-level values
    # (aliased, not recomputed differently) — same source of truth.
    assert cov["plugin_coverage"] == ev["capability"]["plugin_coverage"]
    assert cov["confidence_score"] == ev["discovery"]["avg_confidence"]


def test_execution_coverage_and_interaction_coverage_diverge_on_all_skip():
    """A capability that was attempted but every attempt SKIPped (e.g.
    compare with <2 variants) must count toward Execution Coverage (an
    attempt happened) but NOT Interaction Coverage (nothing was actually
    observed) — proving the two metrics are genuinely distinct, not
    coincidentally identical."""
    bp = WebsiteBlueprint(
        variants=["A"],
        components=[
            Component(kind="dom_baseline", source="pattern", confidence=1.0),
            Component(kind="doors", source="pattern", confidence=1.0),
        ],
    )
    plan = build_plan(bp)
    results = [_vr("A", "doors", "SKIP", reason="component not interactive")]

    cov = evaluate(results, bp, plan)["coverage"]
    assert cov["total_interactive_components"] == 1          # doors only
    assert cov["execution_coverage"] == 1.0                  # doors WAS attempted
    assert cov["interaction_coverage"] == 0.0                # ...but only ever SKIPped


def test_coverage_zero_interactive_components_never_divides_by_zero():
    """Every discovered component is dom_baseline (no real interactive
    control at all) — every percentage must degrade to 0.0, never raise."""
    bp = WebsiteBlueprint(
        variants=[],
        components=[Component(kind="dom_baseline", source="pattern", confidence=1.0)],
    )
    plan = build_plan(bp)
    cov = evaluate([], bp, plan)["coverage"]

    assert cov["total_interactive_components"] == 0
    assert cov["discovery_coverage"] == 0.0
    assert cov["verification_coverage"] == 0.0
    assert cov["execution_coverage"] == 0.0
    assert cov["interaction_coverage"] == 0.0
