"""
Accessories plugin — thin adapter over the existing AccessoriesPage.

Accessories live behind the "Customise" tab, so this plugin uses the
run's shared VariantPage instance (passed via context["vp"]) to switch
into Customise before validating and back to Explore afterwards — exactly
the tab-switch dance ExecutionEngine._run_accessories used to do directly.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from discovery.blueprint import Component
from pages.accessories_page import AccessoriesPage
from plugins.base import ValidationPlugin
from plugins.registry import register_plugin


@register_plugin
class AccessoriesPlugin(ValidationPlugin):
    kinds = ["accessories"]
    name = "accessories"
    priority = 50

    def run(self, driver, logger, component: Component, variant: str = "",
            context: Optional[Dict[str, Any]] = None) -> Any:
        # Vehicle Runtime Reset (Accessories precondition): the accessory
        # preset camera is only meaningful starting from the vehicle's
        # default presentation — a discovered toggle-kind component
        # (doors/windows/orvm/lights/wheels/hotspots/toggle_generic) left
        # "active" by an earlier module would otherwise carry into this
        # validation's own camera framing. Runs here, unconditionally,
        # before the tab switch below — not as a generic per-module
        # lifecycle cleanup — because this is specifically what
        # Accessories needs to start correctly, not a universal invariant
        # every kind must satisfy. Purely structural/OEM-agnostic; see
        # discovery/vehicle_state_guard.py. Must run before click_customise()
        # below: the toggle controls live in the Explore chrome and may not
        # be reachable once the Customise tab is active.
        from discovery import vehicle_state_guard
        blueprint = (context or {}).get("blueprint")
        vehicle_state_guard.reset_active_toggles(driver, blueprint, logger)

        vp = (context or {}).get("vp")
        if vp is not None:
            vp.click_customise(variant=variant)

        page = AccessoriesPage(driver, logger)
        sel = component.selectors or {}
        page._EXPAND_BTN = sel.get("expand_btn", page._EXPAND_BTN)
        page._ITEM = sel.get("item", page._ITEM)
        page._HEADING = sel.get("heading", page._HEADING)
        page._PRICE = sel.get("price", page._PRICE)
        page._ADD_BTN = sel.get("add_btn", page._ADD_BTN)
        page._COUNT_MINUS = sel.get("count_minus", page._COUNT_MINUS)
        page._LOAD_MORE = sel.get("load_more", page._LOAD_MORE)

        # Accessories can validate dozens of items over several minutes with
        # no other externally-visible signal — live use showed this looks
        # identical to a frozen browser. Report a heartbeat through the
        # engine's progress callback (context["notify"], when supplied) so
        # the GUI status bar visibly ticks up instead of appearing stuck.
        # pct reuses execution_engine._run_module()'s own already-computed,
        # real percentage for this module (Critical Bug #2 fix) instead of
        # hardcoding None/0 — this heartbeat only ever changes the module
        # label to prove liveness; it was never meant to move progress
        # backwards to 0 for the several minutes ACCESSORIES can run.
        notify = (context or {}).get("notify")
        current_pct = (context or {}).get("_current_pct")
        on_progress = (
            (lambda count: notify(variant, f"ACCESSORIES ({count} checked)", current_pct))
            if notify else None
        )

        # Stop-button fix (2026-08): validate_all() below can run for
        # several minutes over dozens of items with no other check-in point
        # — the engine's own _should_stop() is only re-polled at the NEXT
        # module boundary, so without this a Stop click was silently
        # ignored until the entire accessories pass finished on its own.
        # context["should_stop"] is the same stop_event the engine already
        # checks; passing it through lets validate_all() bail out between
        # items instead of after all of them.
        should_stop = (context or {}).get("should_stop")

        # --- FOVE hook (additive, independent) ------------------------------
        # Medium 9 (accessories.py bypasses VerificationEngine, 2026-08):
        # AccessoriesPage's own ground truth (scene_confirmed_add/remove,
        # conflict/appearance findings) is entirely gated on
        # ONE3D.getAddedAccList() — on a site with no such global, every one
        # of those signals degrades to None/[] and contributes nothing (see
        # _accessory_findings()'s own docstring below), unlike every sibling
        # capability, which still gets an independent, engine-agnostic
        # signal from VerificationEngine (via StateCapture) regardless of
        # runtime-API presence. This closes that gap the same way
        # environment.py does: ONE before/after capture pair spanning the
        # WHOLE validation pass, not a per-item loop like colors.py/
        # views.py — validate_all() is one opaque public entry point (like
        # EnvironmentPage.validate_all_environments()), so there is no
        # per-item hook to capture through without touching its internals,
        # which is explicitly out of scope for this change (AccessoriesPage
        # itself is never modified here).
        #
        # The "before" snapshot is taken here — after click_customise()
        # above, before validate_all() opens the panel — rather than any
        # earlier, so it and the "after" snapshot (taken right after
        # validate_all() returns, before click_explore() switches tabs back)
        # are structurally comparable: both on the Customise tab, panel
        # closed either side. Snapshotting across the tab switch itself
        # would let that switch's own DOM/aria/text churn dominate the
        # diff — a false "confirmed" verdict for the wrong reason.
        #
        # Uses ValidationPlugin.fove_single_capture_before() unchanged for
        # the "before" half; the "after" half is accessories-specific
        # (_verification_findings() below) because this evidence must be
        # FOLDED INTO _accessory_findings()'s existing list and reconciled
        # together in ONE combined call — the same combine-then-reconcile-
        # once pattern plugins/validators/toggles.py's own _fove_after()
        # already uses for its two independent oracle sources — rather than
        # reconciled independently via fove_single_capture_after().
        capture, before = None, None
        try:
            capture, before = self.fove_single_capture_before(
                driver, blueprint, logger, "accessories_pass")
        except Exception as fove_exc:
            logger.warning(f"FOVE observation failed (non-fatal): {fove_exc}",
                           variant=variant, module="FOVE")

        verification_findings: List[Dict[str, Any]] = []
        try:
            result = page.validate_all(
                variant=variant, on_progress=on_progress, should_stop=should_stop)
            try:
                verification_findings = self._verification_findings(capture, before)
            except Exception as fove_exc:
                logger.warning(f"FOVE observation failed (non-fatal): {fove_exc}",
                               variant=variant, module="FOVE")
        finally:
            if capture is not None:
                capture.close()
        # --- end FOVE hook ---------------------------------------------------

        if vp is not None:
            vp.click_explore(variant=variant)

        # --- FOVE reconciliation (additive, independent) -------------------
        # AccessoriesPage.validate_all() already computes real cross-channel
        # evidence per item — accessory_conflict_crosscheck's ConflictFinding
        # (conflict_finding/conflict_finding_remove/appearance_findings) plus
        # the direct DOM-vs-runtime-API scene_confirmed_add/remove check —
        # and already logs each as a FAIL via its own logger.fail() calls.
        # This adapts that already-computed evidence into
        # reconcile_findings()'s input shape and folds the reconciled verdict
        # in. A failure here is swallowed exactly like every other plugin's
        # FOVE hook — `result` is always returned either way.
        #
        # Root-cause fix (evidence-based investigation, see
        # docs/ONE3D_API_INVENTORY.md): ONE3D.addAccessory() only mutates
        # getAddedAccList() inside the attach animation's completion
        # callback, an async delay the page object's fixed post-click sleep
        # could previously lose the race against — reading a bare "scene
        # list didn't grow" as a maximum-confidence DEFECT_CONFIRMED with no
        # corroborating signal. AccessoriesPage now extends its wait for a
        # slow animation (never shortens it) and captures the DOM's own
        # added-count before/after unconditionally; _accessory_findings()
        # below now requires that DOM count to independently corroborate a
        # bare scene-list "no change" before treating it as a confirmed
        # defect, downgrading an uncorroborated read to a WARNING-shaped
        # finding instead of silently dropping it.
        #
        # verification_findings (Medium 9, see the FOVE hook above) is
        # folded into this same list before reconciling once — an empty
        # list (no independently-observable change found, or the probe
        # itself failed to initialize) leaves this byte-for-byte identical
        # to before this change. Note: functional_outcome.enabled is
        # actually `true` by default in config.json (only reconciliation_
        # enabled — the gate that lets a finding visibly change the
        # reported verdict — is off by default), so this probe genuinely
        # runs on every real accessories pass already, exactly like every
        # sibling FOVE-integrated plugin's own probe already does.
        reconciliation_status = None
        try:
            findings = self._accessory_findings(result) + verification_findings
            reconciliation_status = self.reconcile_findings(findings)
        except Exception as exc:
            logger.warning(f"FOVE reconciliation failed (non-fatal): {exc}",
                           variant=variant, module="FOVE")
        return self.fold_reconciliation(result, reconciliation_status, component, variant, logger)

    @staticmethod
    def _verification_findings(capture, before) -> List[Dict[str, Any]]:
        """The new, additive VerificationEngine-based evidence (Medium 9:
        accessories.py bypasses VerificationEngine, 2026-08) for the single
        before/after capture pair opened around the whole accessories
        validation pass (see run()'s own FOVE-hook comment for why this is
        a before/after pair, not a per-item loop). Returns [] whenever
        there's nothing to reconcile — disabled (capture/before are None),
        or the oracle found no independently-observable change across the
        whole pass.

        Deliberately returns RAW findings rather than a reconciled status:
        this evidence is folded into _accessory_findings()'s own list and
        reconciled together in ONE combined call by the caller, not
        independently — see run()'s own comment for why
        ValidationPlugin.fove_single_capture_after() isn't used here.
        Never raises."""
        if capture is None or before is None:
            return []
        from engines.functional_outcome.oracles import self_consistency
        after = capture.capture("after_accessories_pass")
        return self_consistency.check_pair(before, after)

    @staticmethod
    def _accessory_findings(result: Any) -> List[Dict[str, Any]]:
        """Adapts AccessoriesPage.validate_all()'s already-computed per-item
        evidence into the {"confidence_result": {"verdict": ...}} shape
        reconcile_findings() expects.

        ConflictFinding.is_defect (conflict_finding/conflict_finding_remove/
        appearance_findings) is already corroborated by construction —
        accessory_conflict_crosscheck.check_dom_scene_agreement() only
        classifies a defect when the DOM's own added-count independently
        disagrees with getAddedAccList() — so those map straight to
        DEFECT_CONFIRMED, unchanged.

        A bare scene_confirmed_add/remove is False is NOT self-corroborating
        on its own: ONE3D's attach animation can still be resolving when the
        scene list is read (see docs/ONE3D_API_INVENTORY.md), so "the list
        didn't grow yet" is not proof of a real defect. This now requires
        the DOM's own added-count (dom_added_before_add/after_add,
        dom_added_before_remove/after_remove — captured unconditionally by
        AccessoriesPage) to independently agree something should have
        changed via accessory_conflict_crosscheck.corroborate_scene_absence()
        before escalating to DEFECT_CONFIRMED; an uncorroborated or
        unavailable-DOM-count read still surfaces as a finding (never
        silently dropped — CLAUDE.md's False Pass Prevention applies to
        suspicious-but-unconfirmed evidence too), just at NOT_EVALUABLE
        confidence, which reconcile_findings() folds in as WARNING rather
        than FAIL.

        Never raises; a malformed result yields no findings rather than a
        guessed one."""
        if not isinstance(result, dict):
            return []
        from engines.functional_outcome.confidence import DEFECT_CONFIRMED, NOT_EVALUABLE
        from engines.functional_outcome.oracles.accessory_conflict_crosscheck import (
            corroborate_scene_absence,
        )

        def _defect() -> Dict[str, Any]:
            return {"confidence_result": {"verdict": DEFECT_CONFIRMED, "confidence": 1.0}}

        def _uncorroborated() -> Dict[str, Any]:
            return {"confidence_result": {"verdict": NOT_EVALUABLE, "confidence": 0.5}}

        findings: List[Dict[str, Any]] = []
        for item in result.values():
            if not isinstance(item, dict):
                continue
            if item.get("scene_confirmed_add") is False:
                corroborated = corroborate_scene_absence(
                    item.get("dom_added_before_add"), item.get("dom_added_after_add"))
                findings.append(_defect() if corroborated else _uncorroborated())
            if item.get("scene_confirmed_remove") is False:
                corroborated = corroborate_scene_absence(
                    item.get("dom_added_before_remove"), item.get("dom_added_after_remove"))
                findings.append(_defect() if corroborated else _uncorroborated())
            for key in ("conflict_finding", "conflict_finding_remove"):
                cf = item.get(key)
                if isinstance(cf, dict) and cf.get("is_defect"):
                    findings.append(_defect())
            for af in (item.get("appearance_findings") or []):
                if isinstance(af, dict) and af.get("is_defect"):
                    findings.append(_defect())
        return findings
