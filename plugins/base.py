"""
plugins/base.py — the contract every validation plugin implements.

A plugin declares which discovered component `kinds` it can validate.
The execution engine never needs to know about a plugin's internals — it
just asks plugins.registry for whoever handles a given kind and calls
`run()`. Adding a new validator is adding a new plugin file; the engine
never changes.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from discovery.blueprint import Component

# Step 5 (Functional Outcome roadmap): severity order for reconciling
# several oracle findings into one reported verdict — the worst one wins,
# so a real finding can never be averaged away by quieter ones alongside it.
_VERDICT_SEVERITY = {"FAIL": 3, "WARNING": 2, "SKIP": 1, "PASS": 0}


def _reconcile_one(confidence_result: Dict[str, Any]) -> str:
    """One oracle finding's confidence_result dict (the exact shape every
    shipped FOVE oracle that scores through engines.functional_outcome.
    confidence.score() already produces:
    self_consistency.check_pair/check_capability,
    runtime_api_crosscheck.check_pair/check_all_pairs) -> PASS/WARNING/
    FAIL/SKIP. Never raises — a malformed row degrades to SKIP, never a
    fabricated verdict.

    DEFECT_CONFIRMED -> FAIL. FUNCTIONALLY_CONSISTENT -> PASS.
    NOT_EVALUABLE splits into two real cases confidence.score() already
    distinguishes internally: some defect-supporting evidence existed but
    fell short of the confirm bar (confidence > 0) -> WARNING, a specific,
    named reason to be suspicious short of proof; no usable evidence at
    all (confidence == 0) -> SKIP, honestly "we couldn't look", never
    silently folded into either PASS or FAIL.
    """
    try:
        from engines.functional_outcome.confidence import (
            DEFECT_CONFIRMED,
            FUNCTIONALLY_CONSISTENT,
        )
        verdict = confidence_result.get("verdict")
        if verdict == DEFECT_CONFIRMED:
            return "FAIL"
        if verdict == FUNCTIONALLY_CONSISTENT:
            return "PASS"
        confidence = float(confidence_result.get("confidence", 0.0) or 0.0)
        return "WARNING" if confidence > 0 else "SKIP"
    except Exception:
        return "SKIP"


def status_from_nested_dict(item: Dict[str, Any]) -> str:
    """Derives a real PASS/FAIL for one nested per-item result dict — e.g.
    one accessory's own add/remove/thumbnail/... fields from
    AccessoriesPage.validate_all()'s {item_name: {field: value, ...}} shape
    — never assuming specific field names, so this works for any plugin
    that returns this shape, not only accessories.

    Prefers an explicit string "status" key if the item already carries
    one. Otherwise FAILs if any bool-valued field inside is False, PASSes
    if every bool-valued field is True — the same {name: bool} -> PASS/FAIL
    convention already applied one level up for shapes like ToggleMixin.
    validate_toggle()'s {"on": bool, "off": bool}. Falls back to the item's
    own stringified repr only when it carries no bool field to judge at all
    (nothing to derive a verdict from — stays inert rather than guessed at;
    it will never equal the literal "FAIL"/"PASS" strings a caller compares
    against, so an unjudgeable item is never mistaken for a passing one).

    Production Freeze audit, Finding 1 (docs/PRODUCTION_FREEZE_AUDIT.md):
    without this, a nested dict value stringifies as a whole in both of
    this function's call sites (this module's fold_reconciliation and
    runner/execution_engine.py's _normalise_result), so a real accessory
    add/remove/thumbnail failure could never surface as "FAIL" and the
    module-level status stayed "PASS" no matter what happened underneath.
    """
    status = item.get("status")
    if isinstance(status, str):
        return status
    bool_values = [v for v in item.values() if isinstance(v, bool)]
    if not bool_values:
        return str(item)
    return "PASS" if all(bool_values) else "FAIL"


@dataclass
class PreconditionResult:
    """Returned by ValidationPlugin.precheck(). runner/precondition_gate.py
    treats ok=False as "skip silently" — never as a FAIL: declining to run
    means a plugin doesn't apply to this discovered component/state right
    now, not that a check failed."""

    ok: bool
    reason: str = ""


@dataclass
class CapabilityRequirement:
    """A capability this plugin needs the blueprint to have discovered
    before it may run (Phase 4). Checked by runner/precondition_gate.py
    against the discovered components: the kind must exist with at least
    `min_confidence` — an unmet requirement is a silent SKIP, never a FAIL."""

    kind: str
    min_confidence: float = 0.0


class ValidationPlugin(ABC):
    """Base class for all validation plugins."""

    kinds: List[str] = []
    name: str = "plugin"
    priority: int = 100  # lower runs first within a variant

    # Scheduling contract (Phase 2): "per_variant" steps run inside the
    # per-variant loop; "once_per_run" steps run exactly once after it
    # (e.g. variant compare). The engine schedules purely off this field —
    # no plugin kind is ever special-cased in engine code.
    frequency: str = "per_variant"

    # Capability contract (Phase 4):
    #  * min_confidence — the minimum discovery confidence a component of
    #    this plugin's kind must carry to be scheduled at all (0.0 keeps
    #    the pre-Phase-4 behavior: everything discovered is scheduled).
    #  * requires — other capabilities the blueprint must have discovered
    #    before this plugin may run, enforced by the precondition gate.
    min_confidence: float = 0.0
    requires: List[CapabilityRequirement] = []

    def precheck(
        self,
        driver,
        component: Component,
        context: Optional[Dict[str, Any]] = None,
    ) -> PreconditionResult:
        """Optional Phase-9 compatibility check, run by
        runner/precondition_gate.py before `run()` is ever called. Default
        is always-compatible so existing plugins don't need to override
        this — only override to declare a plugin-specific precondition
        (e.g. compare needs >=2 variants to have actually run)."""
        return PreconditionResult(ok=True)

    def expected_outcomes_for(
        self,
        component: Component,
        context: Optional[Dict[str, Any]] = None,
    ) -> List[Any]:
        """This component's declared Expected Outcomes (Step 1 of the
        Functional Outcome roadmap — discovery.capability_engine's
        ExpectedOutcomeEntry list), read from the ExecutionPlan's
        Capability Matrix already carried in `context["plan"]`.

        Purely optional: no plugin is required to call this, and calling
        it never affects `run()`'s return value on its own — a plugin
        only starts reconciling against these once it explicitly chooses
        to (a later, separate step). Never raises, degrades to []
        whenever the data isn't there: no context, no "plan" key, or no
        matrix entry for this component's kind — a missing declaration
        is not evidence of anything and must never be treated as one.

        Matching is by `component.kind` against each CapabilityEntry's
        `.capability` — the Capability Matrix builds one entry per
        discovered component, but every component of the same kind
        receives an identical expected_outcomes list (Step 1's table is
        keyed by kind, not by component instance), so the first match is
        always correct, never ambiguous.
        """
        try:
            plan = (context or {}).get("plan")
            if plan is None:
                return []
            matrix = getattr(plan, "capability_matrix", None) or []
            for entry in matrix:
                if getattr(entry, "capability", None) == component.kind:
                    return list(getattr(entry, "expected_outcomes", None) or [])
            return []
        except Exception:
            return []

    def reconcile_findings(self, findings: List[Dict[str, Any]]) -> str:
        """The worst (most severe) PASS/WARNING/FAIL/SKIP verdict among
        several oracle finding rows — each carrying a "confidence_result"
        dict, exactly what self_consistency.check_capability()/check_pair()
        and runtime_api_crosscheck.check_all_pairs()/check_pair() already
        produce (a row without one, or one from an oracle that classifies
        directly rather than scoring through confidence.score(), is
        skipped rather than guessed at). Severity: FAIL > WARNING > SKIP
        > PASS, so one confirmed defect is never averaged away by several
        quieter findings alongside it. Empty input -> SKIP: nothing was
        evaluated, which must never read as a silent pass. Never raises;
        a plugin that never calls this is completely unaffected — see
        each caller's own feature-flag gate for whether the result is
        used to decide anything.
        """
        try:
            rows = [
                f.get("confidence_result") for f in (findings or [])
                if isinstance(f, dict) and isinstance(f.get("confidence_result"), dict)
            ]
            if not rows:
                return "SKIP"
            verdicts = [_reconcile_one(r) for r in rows]
            return max(verdicts, key=lambda v: _VERDICT_SEVERITY.get(v, 0))
        except Exception:
            return "SKIP"

    def fold_reconciliation(
        self,
        result: Any,
        reconciliation_status: Optional[str],
        component: Component,
        variant: str,
        logger: Any,
    ) -> Any:
        """Step 5 (Functional Outcome roadmap): when reconciliation is
        enabled AND a FOVE probe produced a real finding (FAIL/WARNING —
        never PASS/SKIP/None, which all mean "nothing to add"), append
        ONE additional check entry to `result` rather than mutate or
        replace anything the plugin's own validation already decided.
        Flag off (default, config.json: functional_outcome.
        reconciliation_enabled), no adverse finding, or any error while
        folding: returns `result` completely untouched.

        Originally written inside plugins/validators/toggles.py; promoted
        here once plugins/validators/colors.py needed the identical
        logic — the fold-in behavior was never toggle-specific, only its
        first caller was. Generic across the shapes a plugin's own
        validation actually returns (a {name: bool} dict — the common
        case for both ToggleMixin.validate_toggle() and ColorsPlugin's
        {color: bool} results — a {name: {field: value, ...}} nested dict
        — AccessoriesPage.validate_all()'s shape, via status_from_nested_
        dict() above — a list, a bare bool, or None) plus the generic
        list/bool/None fallbacks runner.execution_engine.
        ExecutionEngine._normalise_result() already handles for every
        other plugin. Does not import that method — plugins never depend
        on runner/, the reverse direction — and instead produces exactly
        the List[dict] shape that normaliser already knows how to
        consume unchanged.
        """
        if reconciliation_status not in ("FAIL", "WARNING"):
            return result
        try:
            from config.settings import Settings
            if not Settings().functional_outcome_reconciliation_enabled:
                return result

            label = component.label or component.kind
            extra = {
                "name": f"{label} FUNCTIONAL OUTCOME",
                "status": reconciliation_status,
                "reason": (
                    "FOVE-confirmed evidence mismatch between reported success "
                    "and observed state" if reconciliation_status == "FAIL" else
                    "FOVE observed a specific, unconfirmed discrepancy — see the "
                    "functional_outcome report for detail"
                ),
            }
            logger.warning(
                f"Reconciliation: {label} FOVE finding folded into the reported "
                f"result as {reconciliation_status}",
                variant=variant, module="FOVE",
            )
            if isinstance(result, dict):
                checks = [
                    {"name": k, "status": (
                        ("PASS" if v else "FAIL") if isinstance(v, bool)
                        else status_from_nested_dict(v) if isinstance(v, dict)
                        else str(v)
                    )}
                    for k, v in result.items()
                ]
                return checks + [extra]
            if isinstance(result, list):
                return list(result) + [extra]
            if result is None:
                return [extra]
            return [{"status": "PASS" if result else "FAIL"}, extra]
        except Exception as exc:
            logger.warning(f"Reconciliation fold-in failed (non-fatal): {exc}",
                           variant=variant, module="FOVE")
            return result

    # ── Shared FOVE capture boilerplate (Phase 8 Medium: FOVE plugin
    # boilerplate duplication, 2026-08) ─────────────────────────────────
    # Two of this codebase's several FOVE integration shapes were each
    # independently duplicated verbatim across a pair of plugins:
    #  * fove_single_capture_before/after — originally written in
    #    plugins/validators/variants.py, then retyped byte-for-byte
    #    (only the capture label and log wording differing) in
    #    plugins/validators/environment.py.
    #  * fove_capture_loop_open/close — originally written in
    #    plugins/validators/colors.py, then retyped byte-for-byte (only
    #    the capability name and per-item noun phrase differing) in
    #    plugins/validators/views.py.
    # toggles.py (function-tracer engine-call tracing + runtime-API
    # crosscheck + baseline_store persistence), interior.py (a callback
    # anchored between two internal clicks), and accessories.py (reuses
    # already-computed conflict-oracle evidence, no StateCapture at all)
    # each have a genuinely different shape for real structural reasons —
    # none of those three are touched by or route through these helpers.
    def fove_single_capture_before(
        self, driver, blueprint, logger, label: str,
    ) -> Tuple[Any, Any]:
        """The "single before/after capture pair" FOVE shape. `label` is
        this capability's own capture-label stem (e.g. "variant_select"/
        "environment_test") — captured as "before_{label}". Returns
        (capture_or_None, before_state_or_None); never raises — every
        early-out degrades to (None, None), which the paired
        fove_single_capture_after() treats as "nothing to reconcile"."""
        from config.settings import Settings
        if not bool(Settings().get("functional_outcome.enabled", False)):
            return None, None
        try:
            from engines.functional_outcome.state_capture import StateCapture
            runtime_api = getattr(blueprint, "runtime_api", None) if blueprint else None
            inventory = getattr(runtime_api, "inventory", None) if runtime_api else None
            capture = StateCapture(driver, api_inventory=inventory, logger=logger)
            before = capture.capture(f"before_{label}")
            return capture, before
        except Exception as exc:
            logger.warning(f"FOVE observation failed to initialize (non-fatal): {exc}",
                           module="FOVE")
            return None, None

    def fove_single_capture_after(
        self, capture, before, logger, variant: str, label: str,
        capability_name: str, no_evidence_detail: str,
    ) -> Optional[str]:
        """Paired with fove_single_capture_before(). `label` mirrors the
        "before_{label}" stem used at capture time (captured again here
        as "after_{label}"). `capability_name` names this capability in
        the "observed N finding" log line (e.g. "variants"/
        "environment"). `no_evidence_detail` is the exact trailing
        clause of the "no corroborating evidence" log line — a
        caller-supplied string rather than a derived one, so each
        plugin's existing wording is preserved byte-for-byte rather than
        approximated by one generic template. Returns the reconciled
        PASS/WARNING/FAIL/SKIP verdict, or None when there's nothing to
        reconcile (disabled, init failed, or the oracle found no
        evidence at all)."""
        if capture is None or before is None:
            return None
        from engines.functional_outcome.oracles import self_consistency
        after = capture.capture(f"after_{label}")
        findings = self_consistency.check_pair(before, after)
        if not findings:
            logger.info(
                f"FOVE probe for {capability_name}: oracles found no corroborating "
                f"evidence {no_evidence_detail}",
                variant=variant, module="FOVE",
            )
            return None
        from engines.functional_outcome.confidence import score
        result = score(findings)
        reconciled = self.reconcile_findings([{"confidence_result": result.to_dict()}])
        logger.info(
            f"FOVE observed 1 finding for {capability_name} "
            f"({len(findings)} channel(s) of evidence) — reconciled: {reconciled}",
            variant=variant, module="FOVE",
        )
        return reconciled

    def fove_capture_loop_open(
        self, driver, blueprint, logger, variant: str,
    ) -> Optional[Any]:
        """The "per-option accumulating capture loop" FOVE shape's
        init half. Returns a StateCapture instance when
        functional_outcome.enabled is on and construction succeeds, else
        None — the caller's own per-item loop treats None as "FOVE
        observation is off for this run" and skips every per-item
        capture accordingly. Never raises."""
        try:
            from config.settings import Settings
            if bool(Settings().get("functional_outcome.enabled", False)):
                from engines.functional_outcome.state_capture import StateCapture
                runtime_api = getattr(blueprint, "runtime_api", None) if blueprint else None
                inventory = getattr(runtime_api, "inventory", None) if runtime_api else None
                return StateCapture(driver, api_inventory=inventory, logger=logger)
        except Exception as exc:
            logger.warning(f"FOVE observation failed to initialize (non-fatal): {exc}",
                           variant=variant, module="FOVE")
        return None

    def fove_capture_loop_close(
        self, capture, captures: List[Any], logger, variant: str,
        capability_name: str, item_label: str,
        fove_out: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Paired with fove_capture_loop_open(). `capability_name` names
        this capability in the "no corroborating evidence" log line
        (e.g. "colors"/"views"). `item_label` is the singular per-item
        noun phrase used in both count phrasings (e.g. "color
        selection"/"view selection") — pluralized here as
        "{item_label}(s)", matching each plugin's own original wording
        exactly. Writes fove_out["status"] exactly like each plugin's
        own original inline block did — only when at least 2 captures
        were gathered AND the oracle found real evidence; every other
        outcome (including fove_out=None) leaves fove_out untouched,
        matching pre-refactor behavior exactly. Never raises."""
        if capture is None or len(captures) < 2:
            return
        try:
            from engines.functional_outcome.oracles import self_consistency
            findings = self_consistency.check_capability(captures)
            if findings:
                status = self.reconcile_findings(findings)
                if fove_out is not None:
                    fove_out["status"] = status
                logger.info(
                    f"FOVE observed {len(findings)} finding(s) across "
                    f"{len(captures)} {item_label}(s) — reconciled: {status}",
                    variant=variant, module="FOVE",
                )
            else:
                logger.info(
                    f"FOVE probe for {capability_name}: oracles found no corroborating "
                    f"evidence across {len(captures)} {item_label}(s)",
                    variant=variant, module="FOVE",
                )
        except Exception as exc:
            logger.warning(f"FOVE reconciliation failed (non-fatal): {exc}",
                           variant=variant, module="FOVE")

    @abstractmethod
    def run(
        self,
        driver,
        logger,
        component: Component,
        variant: str = "",
        context: Optional[Dict[str, Any]] = None,
    ) -> Any:
        """
        Validate one discovered component.

        Returns whatever shape the underlying page/validator naturally
        produces (dict/list/bool/List[CheckResult]) — ExecutionEngine's
        existing result-normalisation handles all of those uniformly, so
        plugins don't need to force a specific return type.
        """
        raise NotImplementedError
