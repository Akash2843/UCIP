"""Interior plugin — thin adapter over the existing InteriorPage."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from discovery.blueprint import Component
from pages.interior_page import InteriorPage
from plugins.base import PreconditionResult, ValidationPlugin
from plugins.registry import register_plugin


@register_plugin
class InteriorPlugin(ValidationPlugin):
    kinds = ["interior"]
    name = "interior"
    priority = 60

    def precheck(self, driver, component: Component,
                 context: Optional[Dict[str, Any]] = None) -> PreconditionResult:
        """validate() calls open_interior(), which returns interior_open=False
        (not a skip) when the interior-tab control is missing — the bool
        then normalises to a hard FAIL downstream. The generic precondition
        gate's entry-key re-check picks only ONE selector by fixed priority
        order and may not land on this component's "tab" key at all, so this
        re-checks the exact control validate() actually depends on."""
        sel = component.selectors or {}
        css = sel.get("tab", InteriorPage._INTERIOR_TAB_CSS)
        if not css:
            return PreconditionResult(False, "no interior tab selector configured")
        try:
            els = driver.query_selector_all(css)
        except Exception as exc:
            return PreconditionResult(False, f"interior-tab check raised: {exc}")
        for el in els:
            try:
                if el.is_visible() and el.is_enabled():
                    return PreconditionResult(True)
            except Exception:
                continue
        return PreconditionResult(False, "interior tab control not present/interactive")

    def run(self, driver, logger, component: Component, variant: str = "",
            context: Optional[Dict[str, Any]] = None) -> Any:
        page = InteriorPage(driver, logger)
        sel = component.selectors or {}
        page._INTERIOR_TAB_CSS = sel.get("tab", page._INTERIOR_TAB_CSS)
        page._SEAT_SWITCH_CSS = sel.get("seat_switch", page._SEAT_SWITCH_CSS)
        page._EXTERIOR_TAB_CSS = sel.get("exterior_tab", page._EXTERIOR_TAB_CSS)

        # --- FOVE hook (additive, independent) ------------------------------
        # InteriorPage.validate() performs open->click->click->close
        # internally, so a before/after capture spanning the WHOLE call
        # would show two near-identical exterior-view snapshots, never the
        # front-vs-rear difference — its own round trip is symmetric by
        # design. on_seat_switch (Step 5b: additive optional param on
        # InteriorPage.validate(), zero behavior change when omitted) is the
        # one anchor point that exists between the two clicks; this captures
        # state there instead. Runs strictly AFTER/AROUND the real DOM
        # validation and can never REPLACE `result` — see fold_reconciliation.
        blueprint = (context or {}).get("blueprint")
        capture, captures, on_seat_switch = self._fove_capture_hook(driver, logger, blueprint)
        try:
            result = page.validate(variant=variant, on_seat_switch=on_seat_switch)
        finally:
            # Batch boundary (2026-08-02): closes the frozen window opened
            # (if any) inside _fove_capture_hook, regardless of whether
            # validate() itself raises — see discovery/verification.py's
            # module docstring and StateCapture's own for why this must
            # never be skipped.
            if capture is not None:
                capture.close()

        reconciliation_status = None
        try:
            reconciliation_status = self._fove_reconcile(captures, logger, variant)
        except Exception as exc:
            logger.warning(f"FOVE reconciliation failed (non-fatal): {exc}",
                           variant=variant, module="FOVE")
        # --- end FOVE hook ---------------------------------------------------

        return self.fold_reconciliation(result, reconciliation_status, component, variant, logger)

    # ── FOVE observation (additive; independent of the DOM validation
    # above) — off by default (config.json: "functional_outcome.enabled"),
    # fully isolated via the try/except at the call site in run().
    @staticmethod
    def _fove_capture_hook(
        driver, logger, blueprint,
    ) -> Tuple[Optional[Any], List[Any], Optional[Any]]:
        """Returns (capture, captures, callback). `callback` is None — a
        plain no-op when handed to InteriorPage.validate() — unless
        functional_outcome.enabled, mirroring colors.py's own capture-gate
        exactly. `captures` accumulates one CapturedState per seat-switch
        transition, appended by the callback as validate() invokes it
        between its two existing clicks; the caller reads it back only
        after validate() returns. `capture` (the StateCapture instance
        itself, not the running of it) is returned too so run() can close
        its batch once validate() is done — this method opens that batch's
        frozen window but has no way to know when the caller is finished
        with it."""
        captures: List[Any] = []
        try:
            from config.settings import Settings
            if not bool(Settings().get("functional_outcome.enabled", False)):
                return None, captures, None
            from engines.functional_outcome.state_capture import StateCapture
            runtime_api = getattr(blueprint, "runtime_api", None) if blueprint else None
            inventory = getattr(runtime_api, "inventory", None) if runtime_api else None
            capture = StateCapture(driver, api_inventory=inventory, logger=logger)
        except Exception as exc:
            logger.warning(f"FOVE observation failed to initialize (non-fatal): {exc}",
                           module="FOVE")
            return None, captures, None

        def _on_seat_switch(label: str) -> None:
            try:
                captures.append(capture.capture(label))
            except Exception as exc:
                logger.warning(
                    f"FOVE state capture failed for seat switch (non-fatal): {exc}",
                    module="FOVE",
                )

        return capture, captures, _on_seat_switch

    def _fove_reconcile(self, captures: List[Any], logger, variant: str) -> Optional[str]:
        """Front-vs-rear captures -> reconciled PASS/WARNING/FAIL/SKIP, or
        None when there's nothing to reconcile (disabled, or fewer than 2
        capture points reached — e.g. the seat switch wasn't present)."""
        if len(captures) < 2:
            return None
        from engines.functional_outcome.oracles import self_consistency
        findings = self_consistency.check_capability(captures)
        if not findings:
            logger.info(
                f"FOVE probe for interior: oracles found no corroborating "
                f"evidence across {len(captures)} seat-view capture(s)",
                variant=variant, module="FOVE",
            )
            return None
        status = self.reconcile_findings(findings)
        logger.info(
            f"FOVE observed {len(findings)} finding(s) across "
            f"{len(captures)} seat-view capture(s) — reconciled: {status}",
            variant=variant, module="FOVE",
        )
        return status
