"""
Toggle plugin — one plugin family covering doors/windows/orvm/lights/wheels/
hotspots, all driven by the existing _toggle_mixin.validate_toggle() logic.

Where a dedicated page class already exists (DoorsPage, WindowsPage,
ORVMPage, LightsPage, WheelsPage, HotspotsPage) it's used directly — those
classes' constants already match pattern_library.TOGGLE_PATTERNS exactly,
so this is a real (if usually no-op) override, not a bypass. For a toggle
discovered only heuristically (tooltip-target button that doesn't match any
known kind — "toggle_generic"), there's no pre-existing page class, so a
minimal helper combining BasePage + ToggleMixin runs the same validation
logic directly.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from discovery.blueprint import Component
from pages.doors_page import DoorsPage
from pages.windows_page import WindowsPage
from pages.orvm_page import ORVMPage
from pages.lights_page import LightsPage
from pages.wheels_page import WheelsPage
from pages.hotspots_page import HotspotsPage
from plugins.base import PreconditionResult, ValidationPlugin
from plugins.registry import register_plugin

_PAGE_FOR_KIND = {
    "doors": DoorsPage,
    "windows": WindowsPage,
    "orvm": ORVMPage,
    "lights": LightsPage,
    "wheels": WheelsPage,
    "hotspots": HotspotsPage,
}
# Only these page classes expose an overridable `_SELECTORS` class constant.
_OVERRIDABLE_SELECTORS = {"doors", "windows", "orvm"}


@register_plugin
class TogglePlugin(ValidationPlugin):
    kinds = list(_PAGE_FOR_KIND.keys()) + ["toggle_generic"]
    name = "toggles"
    priority = 40

    @staticmethod
    def _effective_selectors(component: Component) -> List[str]:
        """The candidate-selector list precheck() (and, additively, the
        FOVE probe below) resolve a dedicated-page-kind component's live
        entry control from — factored out so both share one resolution
        path instead of duplicating it. Pure refactor of precheck()'s
        pre-existing inline logic; output-equivalent, no behavior change."""
        sel = component.selectors or {}
        page_cls = _PAGE_FOR_KIND.get(component.kind)
        candidates = sel.get("selectors")
        if not candidates:
            matched = sel.get("matched")
            candidates = [matched] if matched else None
        if not candidates and page_cls is not None and component.kind in _OVERRIDABLE_SELECTORS:
            candidates = getattr(page_cls, "_SELECTORS", None)
        if not candidates:
            return []
        if isinstance(candidates, str):
            candidates = [candidates]
        return [c for c in candidates if c]

    @staticmethod
    def _any_live(driver, candidates) -> bool:
        for css in candidates:
            if not css:
                continue
            try:
                els = driver.query_selector_all(css)
            except Exception:
                continue
            for el in els:
                try:
                    if el.is_visible() and el.is_enabled():
                        return True
                except Exception:
                    continue
        return False

    def precheck(self, driver, component: Component,
                 context: Optional[Dict[str, Any]] = None) -> PreconditionResult:
        """validate_toggle() (_toggle_mixin.py) returns {"on": False,
        "off": False} — two hard FAILs once normalised — when none of its
        candidate selectors resolve, only after burning up to
        len(candidates) x 5s of WebDriverWait first. discovery/pattern_
        library.py's _classify_toggles always records the exact candidate
        list (and the one that matched) it discovered under selectors
        ["selectors"]/["matched"], identical to what each dedicated page
        class would try — re-confirming at least one still resolves live
        turns a slow, repeated false FAIL into one fast, honest SKIP.
        toggle_generic mirrors the same guard _validate_generic_toggle()
        already performs inline, just moved earlier."""
        sel = component.selectors or {}

        if component.kind == "toggle_generic":
            css = sel.get("css", "")
            if not css:
                return PreconditionResult(False, "no selector discovered for this toggle")
            if self._any_live(driver, [css]):
                return PreconditionResult(True)
            return PreconditionResult(False, "toggle control not present")

        page_cls = _PAGE_FOR_KIND.get(component.kind)
        if page_cls is None:
            return PreconditionResult(True)

        candidates = self._effective_selectors(component)
        if not candidates:
            # No discovered candidate list and (for lights/wheels/hotspots)
            # no overridable class default to fall back to — nothing to
            # verify here, so defer to run() rather than guessing.
            return PreconditionResult(True)

        if self._any_live(driver, candidates):
            return PreconditionResult(True)
        return PreconditionResult(False, f"no live {component.kind} toggle control among known selectors")

    def run(self, driver, logger, component: Component, variant: str = "",
            context: Optional[Dict[str, Any]] = None) -> Any:
        sel = component.selectors or {}
        page_cls = _PAGE_FOR_KIND.get(component.kind)

        if page_cls:
            page = page_cls(driver, logger)
            if component.kind in _OVERRIDABLE_SELECTORS and "selectors" in sel:
                page._SELECTORS = sel["selectors"]

            # --- FOVE hook (additive, independent) ----------------------
            # on_active (2026-08-02) rides along with validate_toggle()'s
            # own ON transition instead of driving a separate probe+restore
            # click cycle afterward — see _fove_before()'s docstring. Errors
            # here can never replace `result` — at most, when reconciliation
            # is explicitly enabled, this ADDS one extra check entry
            # alongside whatever page.validate() already decided.
            capture, before, on_active, open_state = None, None, None, {}
            try:
                capture, before, on_active, open_state = self._fove_before(
                    driver, logger, component, variant, context)
            except Exception as fove_exc:
                logger.warning(f"FOVE observation failed (non-fatal): {fove_exc}",
                               variant=variant, module="FOVE")

            try:
                result = page.validate(variant=variant, on_active=on_active)   # UNCHANGED — the DOM validation is never altered or skipped
            finally:
                # Batch boundary + tracer cleanup: both no-ops when FOVE is
                # disabled or no live control was found (capture is None).
                if capture is not None:
                    try:
                        from diagnostics import function_tracer
                        function_tracer.uninstall(driver)
                    except Exception:
                        pass
                    capture.close()

            reconciliation_status = None
            try:
                reconciliation_status = self._fove_after(
                    driver, capture, before, open_state, component, variant, logger, context)
            except Exception as fove_exc:
                logger.warning(f"FOVE observation failed (non-fatal): {fove_exc}",
                               variant=variant, module="FOVE")
            # --- end FOVE hook -------------------------------------------

            return self.fold_reconciliation(result, reconciliation_status, component, variant, logger)

        # toggle_generic — discovered heuristically. A tooltip-bearing
        # button is only a CANDIDATE toggle: many are action/panel buttons
        # (help guides, screenshot, panel openers) that never flip a
        # two-state class — validating those as toggles produced false
        # FAILs and, worse, left their opened overlays up, blocking every
        # later step. Behavioral gate first: no observed state flip →
        # restore whatever the click opened and SKIP, never FAIL.
        return self._validate_generic_toggle(
            driver, logger, sel.get("css", ""),
            label=component.label or "TOGGLE", variant=variant,
        )

    # ── FOVE observation (additive; independent of the DOM validation
    # above) ─────────────────────────────────────────────────────────────
    # Off by default (config.json: "functional_outcome.enabled") and fully
    # isolated — see the try/except at each call site in run().
    #
    # Redesigned 2026-08-02: validate_toggle() is symmetric (click ON,
    # click OFF — ends exactly where it started), so capturing before/after
    # that WHOLE call would hand both oracles two near-identical snapshots
    # and misfire: a correctly-working toggle would report "identical,
    # unexpected" on canvas/dom_shape/text (self_consistency) and "getter
    # didn't flip, but other channels moved" (runtime_api_crosscheck) even
    # though returning to the start state is exactly correct. Both oracles
    # need a state genuinely DIFFERENT from the resting one. Previously
    # this drove one extra open/close transition of its own, purely for
    # observation, after the real validation had already finished — two
    # extra clicks (and, on this site, a full extra 3D animation) per
    # toggle capability. ToggleMixin.validate_toggle()'s additive,
    # optional on_active callback (pages/_toggle_mixin.py) removes the
    # need for that: it fires once, synchronously, the instant
    # validate_toggle()'s OWN ON click is confirmed, so this rides the
    # already-happening transition instead of recreating it, and
    # validate_toggle()'s own OFF click (already happening regardless)
    # is what restores rest — no separate restore click needed either.
    _FOVE_PROBE_SETTLE_S = 0.8

    def _fove_before(self, driver, logger, component: Component, variant: str,
                      context: Optional[Dict[str, Any]]):
        """Returns (capture, before, on_active, open_state) — every
        early-out degrades to (None, None, None, {}), which run()/
        _fove_after() treat as "nothing to reconcile", exactly like every
        other FOVE hook's before/after split (environment.py, variants.py).

        `on_active` is handed to page.validate() (-> ToggleMixin.
        validate_toggle()'s own additive parameter); it captures the ON
        state and this transition's traced engine calls the moment
        validate_toggle() confirms it, into `open_state` — the mutable
        container _fove_after() reads back once page.validate() returns.
        A capture failure inside on_active() is swallowed exactly like
        InteriorPage.validate()'s own on_seat_switch guard — a diagnostic
        observer riding along with real validation must never affect it.

        Every early-return path below logs exactly why — a first live run
        against a real, slow site produced zero fove: records with nothing
        in the logs to explain it; each branch names itself so a live run
        is self-diagnosing.
        """
        from config.settings import Settings
        if not bool(Settings().get("functional_outcome.enabled", False)):
            return None, None, None, {}  # disabled — routine, not a fail-safe tripping; no log needed

        candidates = self._effective_selectors(component)
        css = next(
            (c for c in candidates if c and driver.query_selector_all(c)),
            None,
        )
        if not css:
            logger.info(
                f"FOVE probe for {component.kind}: skipped — no live toggle "
                f"control resolved among {len(candidates)} known selector(s)",
                variant=variant, module="FOVE",
            )
            return None, None, None, {}

        context = context or {}
        blueprint = context.get("blueprint")
        inventory = getattr(getattr(blueprint, "runtime_api", None), "inventory", None)
        if inventory is None or not getattr(inventory, "methods", None):
            logger.info(
                f"FOVE probe for {component.kind}: no runtime API inventory "
                "discovered for this site — runtime_api_crosscheck will "
                "contribute nothing; self_consistency will still run",
                variant=variant, module="FOVE",
            )

        try:
            from engines.functional_outcome.state_capture import StateCapture
            capture = StateCapture(driver, api_inventory=inventory, logger=logger)
            before = capture.capture("closed")
        except Exception as exc:
            logger.warning(f"FOVE observation failed to initialize (non-fatal): {exc}",
                           variant=variant, module="FOVE")
            return None, None, None, {}

        # Transition evidence: install the engine-call tracer before the
        # real ON click happens, so every fove: record can say not just
        # what the scene did (state) but which runtime-API methods the
        # click actually invoked (transition) — distinguishing "the UI
        # never called the engine" from "the engine was called but the
        # scene ignored it". Harvested and uninstalled inside on_active()
        # itself, the moment ON is confirmed — the real OFF click that
        # follows always runs against the untouched engine surface, same
        # guarantee as before.
        from diagnostics import function_tracer
        try:
            function_tracer.install(driver)
            function_tracer.clear(driver)
        except Exception:
            pass

        open_state: Dict[str, Any] = {}

        def on_active() -> None:
            try:
                time.sleep(self._FOVE_PROBE_SETTLE_S)
                open_state["traced_calls"] = function_tracer.harvest(driver)
                open_state["after_open"] = capture.capture("open")
            except Exception as exc:
                logger.warning(f"FOVE ON-state capture failed (non-fatal): {exc}",
                               variant=variant, module="FOVE")
            finally:
                function_tracer.uninstall(driver)

        return capture, before, on_active, open_state

    def _fove_after(self, driver, capture, before, open_state: Dict[str, Any],
                     component: Component, variant: str, logger,
                     context: Optional[Dict[str, Any]]) -> Optional[str]:
        """Runs the oracles once page.validate() (and, if the ON state was
        confirmed, on_active()) have both completed. Identical scoring/
        reconciliation logic to the pre-callback design — only where
        before/after_open/engine_calls come from changed. Returns the
        reconciled PASS/WARNING/FAIL/SKIP verdict for the caller to
        optionally fold in, or None when there's nothing to reconcile."""
        if capture is None or before is None:
            return None
        after_open = open_state.get("after_open")
        if after_open is None:
            # on_active() never fired — the ON state was never confirmed
            # (a genuine toggle failure, already reported by validate_
            # toggle()'s own "ON" FAIL check) or its own capture raised
            # before reaching the point that sets this. Either way there
            # is nothing genuinely different to compare, mirroring the
            # earlier design's "probe click did not find/click the
            # control" early return.
            logger.info(
                f"FOVE probe for {component.kind}: skipped — ON state was "
                "never confirmed/captured",
                variant=variant, module="FOVE",
            )
            return None

        from engines.functional_outcome import baseline_store
        from engines.functional_outcome.confidence import DEFECT_CONFIRMED
        from engines.functional_outcome.oracles import runtime_api_crosscheck, self_consistency
        from engines.functional_outcome.state_capture import available_channel_count
        from diagnostics import function_tracer

        traced_calls = open_state.get("traced_calls") or []
        engine_calls = function_tracer.format_calls(traced_calls)

        # StateCapture.capture() already logs its own failure reason
        # (module="FOVE") the moment it happens; this adds the
        # capability-level context (which component, which variant) so
        # the two log lines together tell the full story.
        if before.capture_failed or after_open.capture_failed:
            logger.warning(
                f"FOVE probe for {component.kind}: StateCapture degraded/"
                f"failed — before={'ok' if not before.capture_failed else before.failure_reason}, "
                f"after={'ok' if not after_open.capture_failed else after_open.failure_reason}",
                variant=variant, module="FOVE",
            )

        context = context or {}
        blueprint = context.get("blueprint")
        inventory = getattr(getattr(blueprint, "runtime_api", None), "inventory", None)

        available = available_channel_count(before, after_open)

        findings: List[Dict[str, Any]] = []
        findings.extend(self_consistency.check_capability([before, after_open]))
        if inventory is not None and getattr(inventory, "methods", None):
            # Scope runtime_api_crosscheck to toggles this probe actually
            # invoked (Tier 2 real-world finding: hotspots) — the full
            # inventory produced a false-positive cascade, misattributing
            # every untouched toggle's stable getter as a confirmed defect
            # whenever the real action moved any generic channel elsewhere.
            #
            # Also exclude calls using more than one argument (Tier 2
            # real-world finding: doors/wheels) — a genuine simple
            # two-state toggle is invoked with at most one argument by its
            # own real UI handler (toggleDoors(true), toggleWheel(true),
            # viewFeatureHotspot(false)); a real production probe traced
            # toggleAnimation called with 9-10 positional arguments (a
            # part id, rotation/position floats, a callback) as part of
            # BOTH doors and wheels — a low-level, parameterized 3D
            # animation primitive, not a simple toggle. Its noun-matched
            # partner getter (getModelAnimations) is a static animation
            # catalog, never a real-time state flag, so it always reads
            # "unchanged" and got misattributed as a confirmed defect on
            # every probe that legitimately called it.
            traced_action_methods = {
                c.get("name") for c in traced_calls
                if isinstance(c, dict) and c.get("name")
                and len(c.get("args") or []) <= 1
            }
            # driver/logger (2026-08): let the corroboration gate inside
            # check_all_pairs run its own short-lived, local calibration
            # first, so an idle-noisy channel (an ambient camera frame, a
            # lazy-loaded string — nothing to do with this toggle at all)
            # can no longer flip a permanently-stuck ORVM/WHEEL-shaped
            # getter's verdict between "no finding" and a confirmed
            # mismatch depending on incidental timing. Scoped entirely
            # inside runtime_api_crosscheck.py — see its own docstrings;
            # never touches StateCapture or self_consistency's own,
            # intentionally-uncalibrated comparisons.
            findings.extend(runtime_api_crosscheck.check_all_pairs(
                inventory.methods, before, after_open,
                traced_action_methods=traced_action_methods,
                driver=driver, logger=logger))
        if not findings:
            logger.info(
                f"FOVE probe for {component.kind}: oracles found no "
                f"corroborating evidence ({available} channel(s) were "
                f"comparable between captures; {len(engine_calls)} engine "
                "call(s) traced)",
                variant=variant, module="FOVE",
            )
            return None

        site_url = getattr(blueprint, "url", "") if blueprint else ""
        run_id = time.strftime("%Y%m%dT%H%M%S")

        # Console Evidence: the moment any oracle confirms a defect, pull
        # the latest severe console lines (asset 404s, WebGL crashes,
        # uncaught errors) once, and attach them to every confirmed record
        # from this probe — a mismatch plus the error that explains it is
        # forensics; a mismatch alone is just a symptom. Harvested through
        # the shared buffer, so the engine's per-module js_errors report
        # still sees the same entries.
        confirmed_verdicts = [
            (finding.get("confidence_result") or {}).get("verdict") == DEFECT_CONFIRMED
            for finding in findings
        ]
        console_evidence: List[str] = []
        if any(confirmed_verdicts):
            from diagnostics import console_harvester
            console_evidence = [
                f"{e['kind']}: {e['message']}"
                for e in console_harvester.severe_evidence(driver)
            ]

        confirmed = 0
        for finding, is_confirmed in zip(findings, confirmed_verdicts):
            result = finding.get("confidence_result") or {}
            if is_confirmed:
                confirmed += 1
            baseline_store.record_outcome(baseline_store.OutcomeRecord(
                site_url=site_url,
                capability_kind=f"fove:{component.kind}",
                status=str(result.get("verdict", "not_evaluable")),
                confidence=float(result.get("confidence", 0.0) or 0.0),
                reason=str(result.get("reasoning", "")),
                variant=variant,
                run_id=run_id,
                console_evidence=console_evidence if is_confirmed else [],
                # Transition evidence rides on EVERY record from this
                # probe, not just confirmed defects — an empty list on a
                # runtime-API site is itself a finding (the click never
                # reached the engine).
                engine_calls=engine_calls,
            ))
        reconciled = self.reconcile_findings(findings)
        logger.info(
            f"FOVE observed {len(findings)} finding(s) for {component.kind} "
            f"({confirmed} confirmed, {available} channel(s) comparable, "
            f"{len(engine_calls)} engine call(s) traced) — reconciled: {reconciled}",
            variant=variant, module="FOVE",
        )
        return reconciled

    # ── Generic-toggle behavioral validation ──────────────────────────────
    _FLIP_TIMEOUT_S = 4.0
    _FLIP_POLL_S = 0.25

    @classmethod
    def _wait_class_state(cls, driver, css: str, want_active: bool) -> bool:
        deadline = time.monotonic() + cls._FLIP_TIMEOUT_S
        while time.monotonic() < deadline:
            try:
                els = driver.query_selector_all(css)
                if els:
                    is_active = "active" in (els[0].get_attribute("class") or "")
                    if is_active == want_active:
                        return True
            except Exception:
                pass
            time.sleep(cls._FLIP_POLL_S)
        return False

    @staticmethod
    def _js_click(driver, css: str) -> bool:
        try:
            els = driver.query_selector_all(css)
            if not els:
                return False
            els[0].click()
            return True
        except Exception:
            return False

    def _validate_generic_toggle(self, driver, logger, css: str,
                                 label: str, variant: str = "") -> List[dict]:
        from discovery import overlay_guard

        if not css or not driver.query_selector_all(css):
            return [{"name": label, "status": "SKIP",
                     "reason": "control not present"}]

        overlay_guard.mark_visible_baseline(driver)

        # Universal Discovery Increment 2a (L4): a cheap, no-idle-wait
        # pre-click snapshot, captured unconditionally so the
        # multi-channel fallback below has a true baseline if the
        # class-based check ends up needing it. Never raises — engine
        # stays None on any failure, and the fallback then simply never
        # fires, identical to today's behavior. Opens a frozen window
        # (2026-08-02) the moment `before_snapshot` is taken — this
        # baseline must stay comparable to whatever _multi_channel_
        # toggle_check() captures later, however this method returns; see
        # its own docstring and discovery/verification.py's module
        # docstring's "Frozen windows" section.
        engine = None
        before_snapshot = None
        try:
            from discovery.verification import VerificationEngine
            engine = VerificationEngine(driver, logger=logger)
            engine._begin_frozen_window()
            before_snapshot = engine.snapshot()
        except Exception:
            engine = None

        try:
            if not self._js_click(driver, css):
                return [{"name": label, "status": "SKIP", "reason": "click failed"}]

            if not self._wait_class_state(driver, css, want_active=True):
                # Not a two-state toggle — this probe click opened something
                # that isn't itself the validated control. Two shapes exist: a
                # simple one-shot action/panel (help guide, screenshot
                # download, ...) or a multi-step guided tour (Next/Previous
                # navigation, one caption per step). The latter is itself full
                # of undiscovered interactive content — CLAUDE.md's Interactive
                # Component Discovery says never silently ignore an interactive
                # component — so it's stepped through and each step reported as
                # its own check instead of being SKIPped as one opaque action.
                if overlay_guard.find_floating_panel(driver):
                    tour_checks = self._step_tour(driver, logger, label, variant=variant)
                    if tour_checks:
                        self._js_click(driver, css)
                        cleaned = overlay_guard.confirm_ui_clean(driver, logger)
                        if not cleaned:
                            tour_checks.append({
                                "name": f"{label} closed cleanly", "status": "FAIL",
                                "reason": "UI cleanup could not be fully confirmed "
                                          "after the tour",
                            })
                        return tour_checks

                # Not a tour either — the "active" class convention the check
                # above relies on is only ONE way a real site can represent
                # toggle state (Universal Discovery L4: aria-pressed, a
                # different class token, or any other DOM/canvas/text signal
                # is invisible to a bare class-string check). Before
                # concluding "not a toggle", ask the same multi-channel engine
                # that already confirms generic variant candidates
                # (discovery/verification.py) whether this click produced ANY
                # independently observable change.
                if engine is not None:
                    multi_channel = self._multi_channel_toggle_check(
                        driver, logger, css, label, engine, before_snapshot,
                        variant=variant)
                    if multi_channel is not None:
                        return multi_channel

                # Not steppable, not multi-channel-confirmed either — undo it
                # and CONFIRM the UI is actually clean before reporting SKIP,
                # so whatever module runs next never starts behind a leftover
                # panel. Re-click first (many panels close on re-click); confirm_ui_clean()
                # then polls the real DOM state (never a fixed wait) and
                # keeps retrying dismissal until either nothing new remains
                # and no full-viewport blocker is up, or its own bounded
                # timeout is reached — at which point it's logged either
                # way, so the outcome is never ambiguous the way a bare
                # fire-and-forget attempt would be.
                self._js_click(driver, css)
                cleaned = overlay_guard.confirm_ui_clean(driver, logger)
                reason = ("no two-state 'active' behavior observed — likely an "
                          "action/panel control, not a toggle")
                if not cleaned:
                    reason += " (UI cleanup could not be fully confirmed)"
                logger.skip(label, reason=reason)
                return [{"name": label, "status": "SKIP", "reason": reason}]

            checks = [{"name": f"{label} ON", "status": "PASS"}]

            if self._js_click(driver, css) and self._wait_class_state(
                    driver, css, want_active=False):
                checks.append({"name": f"{label} OFF", "status": "PASS"})
            else:
                checks.append({"name": f"{label} OFF", "status": "FAIL",
                               "reason": "toggle switched ON but never back OFF"})
                overlay_guard.clear_blockers(driver, logger)
            return checks
        finally:
            # Batch boundary (2026-08-02): closes the frozen window opened
            # above, on every return path this method has — see
            # discovery/verification.py's module docstring.
            if engine is not None:
                engine._end_frozen_window()

    def _multi_channel_toggle_check(
        self, driver, logger, css: str, label: str, engine, before,
        variant: str = "",
    ) -> Optional[List[dict]]:
        """Universal Discovery Increment 2a (L4 fix): the class-based
        check in _validate_generic_toggle only recognises ONE state
        convention (a literal "active" class token on the clicked
        element). A control that represents its two states any other
        way — aria-pressed, a different class name, a sibling element,
        page text/canvas/DOM shape — is invisible to it and would be
        reported SKIP even though the click genuinely worked. Reuses
        discovery.verification.VerificationEngine exactly as built for
        generic variant confirmation — never modified here — purely to
        ask "did ANYTHING independently observable change", never to
        guess WHAT changed.

        `engine`/`before` are the instance and pre-click snapshot
        already captured by the caller (a fresh baseline captured here,
        after the first click already fired, would be too late). This
        method never fires the first click itself.

        Calibration (idle-noise measurement) happens here, not before
        the first click, so its wait is only ever paid on this rare
        fallback path — never on every toggle_generic check.

        allow_getter_reduction=False (2026-08-02): `before` was already
        captured by the caller, inside the same frozen window
        _validate_generic_toggle() opened, before this method ever ran —
        calibrate()'s own default correction redoes ITS OWN first
        snapshot the instant it finds a newly-slow getter, which would
        shrink _active_getters out from under `before` and desync its
        shape against on_snapshot/off_snapshot below (see calibrate()'s
        own docstring for why that default is safe for verify() but not
        here). Disabling it costs nothing extra here beyond what any
        frozen window already accepts: a getter discovered slow is still
        recorded and still excluded starting the NEXT window, just not
        one call earlier within this one.

        Returns finished PASS/FAIL checks when the engine confirms a
        real ON transition (and drives + checks the OFF transition too),
        or None when it doesn't confirm or anything about the engine
        fails — None tells the caller to fall through to the existing
        undo+SKIP path unchanged. Never raises.
        """
        if before is None:
            return None
        try:
            engine.calibrate(allow_getter_reduction=False)
            on_snapshot = engine.snapshot()
            result_on = engine.assess(before, on_snapshot)
            if not result_on.confirmed:
                return None

            from discovery import overlay_guard
            checks: List[dict] = [{
                "name": f"{label} ON", "status": "PASS",
                "reason": f"confirmed via multi-channel verification "
                          f"(channels={result_on.channels_used()}; no "
                          "class-state flip observed on click)",
            }]
            off_confirmed = False
            if self._js_click(driver, css):
                off_snapshot = engine.snapshot()
                off_confirmed = engine.assess(on_snapshot, off_snapshot).confirmed
            if off_confirmed:
                checks.append({"name": f"{label} OFF", "status": "PASS"})
            else:
                checks.append({
                    "name": f"{label} OFF", "status": "FAIL",
                    "reason": "toggle switched ON but never back OFF",
                })
                overlay_guard.clear_blockers(driver, logger)
            return checks
        except Exception as exc:
            logger.warning(
                f"Multi-channel toggle fallback failed for {label} "
                f"(non-fatal — falls back to existing SKIP path): {exc}",
                variant=variant, module="TOGGLE",
            )
            return None

    # ── Guided-tour stepping ────────────────────────────────────────────
    _TOUR_MAX_STEPS = 20
    _TOUR_STEP_SETTLE_S = 0.4

    def _step_tour(self, driver, logger, label: str, variant: str = "") -> List[dict]:
        """Walk a floating multi-step panel (already located by
        overlay_guard.find_floating_panel()) one step at a time, capturing
        each step's text as its own check. Bounded by _TOUR_MAX_STEPS as a
        safety cap against a tour whose "next" control never disappears
        (e.g. a looping carousel) — never assumes step count or content in
        advance. Returns [] if nothing steppable was actually found (the
        floating panel turned out to have no next-like control at all),
        so the caller can fall back to the ordinary SKIP path unchanged."""
        from discovery import overlay_guard

        checks: List[dict] = []
        seen_texts = set()
        for i in range(1, self._TOUR_MAX_STEPS + 1):
            result = overlay_guard.step_tour_panel(driver)
            if not result:
                break
            text = (result.get("text") or "").strip()
            advanced = bool(result.get("advanced"))
            if text and text not in seen_texts:
                seen_texts.add(text)
                checks.append({
                    "name": f"{label} step {i}: {text[:60]}",
                    "status": "PASS",
                })
            elif not text:
                checks.append({
                    "name": f"{label} step {i}", "status": "SKIP",
                    "reason": "no readable step content",
                })
            if not advanced:
                break
            time.sleep(self._TOUR_STEP_SETTLE_S)
        if checks:
            logger.info(
                f"{label}: guided tour discovered {len(checks)} step(s)",
                variant=variant, module="TOGGLE_GENERIC",
            )
        return checks
