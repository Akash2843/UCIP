"""Colors plugin — thin adapter over the existing ColorPage.

ColorPage's internal logic (fuzzy name matching, stale-element retries,
multi-attribute name fallbacks) is untouched; only the selector constants
are overridden from whatever discovery found, defaulting to ColorPage's
own class constants when discovery found nothing better.
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from discovery.blueprint import Component
from pages.color_page import ColorPage
from plugins.base import PreconditionResult, ValidationPlugin
from plugins.registry import register_plugin

# Values that mean the active-color signal has degenerated rather than
# simply mismatched the expected color -- e.g. a console-injected
# `element.setAttribute('data-color', null)` stringifies to the literal
# text "null", a non-empty/truthy string that would otherwise read as a
# legitimate (if wrong) color name and slip past a plain falsy check.
_LOST_STATE_TOKENS = {"null", "undefined", "none", "nan"}

# Discovery's own runtime-API inventory (discovery/one3d_prober.py) already
# enumerates every method a site's 3D-engine global actually exposes, gated
# strictly on what's really there -- never assumed. getColorData is one of
# those discoverable names, not a hardcoded vendor convention: it's only
# ever called below if the live inventory proves it exists on *this* site.
# When it does, it's a stronger signal than any DOM proxy -- it comes back
# through evaluate()'s native return channel, so a real JS null/
# undefined round-trips to Python None rather than the DOM's stringified
# "null"/"undefined" text, closing that gap entirely for sites that expose it.
_ENGINE_COLOR_GETTER = "getColorData"


@register_plugin
class ColorsPlugin(ValidationPlugin):
    kinds = ["colors"]
    name = "colors"
    priority = 20

    def precheck(self, driver, component: Component,
                 context: Optional[Dict[str, Any]] = None) -> PreconditionResult:
        """validate_all_colors() already self-guards to an empty result on
        failure (never a false FAIL), so this is primarily an efficiency/
        diagnostics gate: skip the ~10-20s of WebDriverWait this component
        would otherwise burn through when none of its color affordances are
        even in the DOM (e.g. a stale/misclassified discovery). Checked via
        find_elements (not is_displayed) so a collapsed/lazy-rendered panel
        — where the radios exist but aren't visible yet — never false-skips."""
        sel = component.selectors or {}
        candidates = [
            sel.get("expand_arrow", ColorPage._EXPAND_ARROW),
            sel.get("collapse_btn", ColorPage._COLLAPSE_BTN),
            sel.get("color_radio", ColorPage._COLOR_RADIO),
            sel.get("color_input", ColorPage._COLOR_INPUT),
        ]
        for css in candidates:
            if not css:
                continue
            try:
                if driver.query_selector_all(css):
                    return PreconditionResult(True)
            except Exception:
                continue
        return PreconditionResult(False, "no color control (expand arrow/radio/input) found")

    def run(self, driver, logger, component: Component, variant: str = "",
            context: Optional[Dict[str, Any]] = None) -> Any:
        page = ColorPage(driver, logger)
        sel = component.selectors or {}
        page._EXPAND_ARROW = sel.get("expand_arrow", page._EXPAND_ARROW)
        page._COLLAPSE_BTN = sel.get("collapse_btn", page._COLLAPSE_BTN)
        page._COLOR_RADIO = sel.get("color_radio", page._COLOR_RADIO)
        page._COLOR_INPUT = sel.get("color_input", page._COLOR_INPUT)
        page._SELECTED_NAME = sel.get("selected_name", page._SELECTED_NAME)
        page._NAME_ATTRS = sel.get("name_attrs", page._NAME_ATTRS)
        blueprint = (context or {}).get("blueprint")

        # `fove_out` is a fresh dict per call (never shared state on self —
        # ColorsPlugin, like every registered plugin, is a shared singleton
        # instance reused across variants and, in parallel mode, across
        # browser threads; stashing anything transient on self would leak
        # across calls). _validate_with_state_guard's own return type and
        # 5-positional-argument contract are completely unchanged — this is
        # the one additive parameter, defaulted to None, that the existing
        # tests calling it directly (tests/unit/test_colors_state_guard.py)
        # never pass, so they exercise zero new code regardless of config
        # state.
        fove_out: Dict[str, Any] = {}
        results = self._validate_with_state_guard(driver, logger, page, variant, blueprint, fove_out)
        return self.fold_reconciliation(results, fove_out.get("status"), component, variant, logger)

    # ------------------------------------------------------------------
    # Strict state-loss guard
    # ------------------------------------------------------------------
    def _validate_with_state_guard(self, driver, logger, page: ColorPage,
                                    variant: str, blueprint,
                                    fove_out: Optional[Dict[str, Any]] = None) -> Dict[str, bool]:
        """Re-orchestrates ColorPage.validate_all_colors()'s loop from the
        outside, calling only its existing public methods (expand_panel /
        discover_colors / select_color / validate_color / collapse_panel —
        none modified), so a hard runtime-state assertion can run between
        each select and verify step. ColorPage's own loop has no such hook
        and stays frozen as the trusted regression baseline; this plugin is
        the universal-verification layer wrapping it.

        Guards against the active-color signal silently going missing
        (null/undefined/empty) mid-run — e.g. a dropped 3D-engine state or
        a console-injected null — which a plain expected-vs-actual name
        mismatch would otherwise log as an ordinary per-color FAIL rather
        than the distinct "verification itself is no longer trustworthy"
        condition it actually is. On detection: mark FAIL, log why, and
        stop testing further colors against a state already known to be
        corrupted instead of burning through the rest of the list.

        Prefers the discovered runtime-API engine signal over the two DOM
        proxies whenever discovery actually found it (see
        _read_engine_color_state) -- it's read through evaluate()'s
        native return channel rather than getAttribute(), so it can't be
        fooled by DOM null/undefined stringification the way the display
        text or checked-radio attribute can. Falls back to the DOM-only
        two-signal check when no such engine getter was discovered.

        `fove_out` (Step 5, Functional Outcome roadmap): when a caller
        supplies a dict, this method writes an optional "status" key into
        it (PASS/WARNING/FAIL/SKIP — see reconcile_findings) before
        returning `results`, unchanged in every other respect. None
        (default, and every call site before this parameter existed) means
        "no caller wants this" — the FOVE block below is skipped entirely,
        not merely disabled, so nothing about this method's existing
        behavior, timing, or side effects changes for a caller that
        doesn't know this parameter exists.
        """
        results: Dict[str, bool] = {}

        if not page.expand_panel(variant):
            # precheck() already confirmed a real color control exists in the
            # DOM before run() was ever called — an expand failure here is a
            # genuine, verified interaction breakdown, not the "nothing to
            # test" case precheck's own empty-result design was for. An empty
            # dict here silently normalises to zero checks and defaults to
            # PASS (Finding: colors silent-pass) — explicit FAIL instead,
            # matching every sibling plugin's own not-found/can't-verify
            # convention (e.g. ToggleMixin.validate_toggle, TogglePlugin.
            # _validate_generic_toggle).
            return [{
                "name": "color_panel_expand", "status": "FAIL",
                "reason": "color panel did not expand or no color elements "
                          "appeared after expanding",
            }]

        colors = page.discover_colors(variant)
        logger.info(
            f"Colors to validate ({len(colors)}): {colors}",
            variant=variant, module="COLOR",
        )

        # FOVE observation (additive; off unless a caller opted in via
        # fove_out AND functional_outcome.enabled). Unlike toggles.py, no
        # extra synthetic click is needed here: every color selection this
        # loop performs is already a real, distinct action, so this only
        # ADDS one labeled state capture after each already-happening
        # selection rather than re-driving the whole loop a second time —
        # which would be real, unwanted extra cost for a capability that
        # can legitimately have a long option list.
        # Delegates to ValidationPlugin.fove_capture_loop_open() — this
        # init block was duplicated verbatim in views.py's own equivalent
        # block until both were promoted to the shared base-class helper
        # (Phase 8 Medium: FOVE plugin boilerplate duplication, 2026-08).
        capture = None
        captures = []
        if fove_out is not None:
            capture = self.fove_capture_loop_open(driver, blueprint, logger, variant)

        try:
            for color in colors:
                clicked = page.select_color(color, variant)
                if not clicked:
                    results[color] = False
                    continue

                # Event-driven wait (Phase 2 Colors optimization, 2026-08):
                # a blind sleep(0.5) used to sit here, in front of a
                # one-shot (never polled) corruption read — live
                # measurement found the underlying DOM/engine color signal
                # settles in tens of milliseconds, and validate_color()'s
                # own SmartWait poll a few lines below (unchanged, same
                # 5s ceiling) is the actual authority on "did this color
                # really take" regardless of what this corruption check
                # observes. Removing the sleep changes neither check's
                # own logic or order — only the guaranteed dead time in
                # front of them is gone.
                engine_available, engine_value = self._read_engine_color_state(driver, blueprint)
                if engine_available:
                    corrupted = self._is_lost_value(engine_value)
                    reason = (
                        f"Engine runtime API ({_ENGINE_COLOR_GETTER}) returned "
                        "null/undefined/empty after selection"
                    )
                else:
                    corrupted = self._dom_state_lost(page)
                    reason = (
                        "Active color state read null/undefined/empty from the "
                        "DOM after selection (3D engine or DOM lost its "
                        "active-color state)"
                    )

                if corrupted:
                    logger.fail(
                        f"Color={color}",
                        f"{reason} — aborting remaining color checks, state is "
                        "no longer trustworthy",
                        variant=variant, module="COLOR",
                    )
                    results[color] = False
                    results["color_state_integrity"] = False
                    break

                results[color] = page.validate_color(color, variant)

                # Event-driven wait (Phase 2 Colors optimization, 2026-08):
                # page._COLOR_DWELL_SECONDS used to be slept here
                # unconditionally after validate_color() already confirmed
                # the color via its own poll above -- ColorPage's own
                # comment on this constant documents it as purely cosmetic
                # ("so a human -- or the model -- can register the
                # change"), not a correctness wait; no screenshot is taken
                # in this path, and live measurement found the validated
                # signal resolves in well under 100ms, decoupled from this
                # 1.5s. Removing it does not change what's captured below
                # when FOVE is enabled -- capture() reads whatever
                # multi-channel state exists at call time exactly as it
                # always has, just sooner.

                if capture is not None:
                    try:
                        captures.append(capture.capture(color))
                    except Exception as exc:
                        logger.warning(
                            f"FOVE state capture failed for color={color} (non-fatal): {exc}",
                            variant=variant, module="FOVE",
                        )
        finally:
            # Batch boundary (2026-08-02): closes the frozen window opened at
            # construction above, regardless of how the loop above ends
            # (normal completion, the early `break` on corrupted state, or an
            # uncaught exception) — see discovery/verification.py's module
            # docstring and StateCapture's own for why this must never be
            # skipped: an unclosed batch means a getter this run proved slow
            # never reaches the shared registry, so the next capability pays
            # for it again.
            if capture is not None:
                capture.close()

        page.collapse_panel()

        # Delegates to ValidationPlugin.fove_capture_loop_close() — this
        # closing block was duplicated verbatim in views.py's own
        # equivalent block until both were promoted to the shared
        # base-class helper (Phase 8 Medium: FOVE plugin boilerplate
        # duplication, 2026-08).
        self.fove_capture_loop_close(
            capture, captures, logger, variant, "colors", "color selection", fove_out,
        )

        return results

    @staticmethod
    def _dom_state_lost(page: ColorPage) -> bool:
        """True only when BOTH independent DOM signals ColorPage reads
        (checked-radio attribute and the display-text span) are missing or
        hold a stringified null/undefined sentinel. Requiring agreement
        from both avoids flagging corruption off one flaky selector, while
        still catching the case a single source's coincidental staleness
        would otherwise mask. Fallback path only -- used when discovery
        found no engine-level getter to read instead."""
        def _is_lost(value: str) -> bool:
            v = (value or "").strip().lower()
            return (not v) or v in _LOST_STATE_TOKENS

        try:
            active_attr = page.get_active_color_from_dom()
        except Exception:
            active_attr = ""
        try:
            display_text = page.get_selected_color_name()
        except Exception:
            display_text = ""

        return _is_lost(active_attr) and _is_lost(display_text)

    @staticmethod
    def _read_engine_color_state(driver, blueprint) -> Tuple[bool, Any]:
        """Independent third signal, read straight from the site's own
        discovered 3D-engine API rather than the DOM.

        Returns (available, value). `available` is False whenever this
        signal doesn't apply -- no blueprint in context, no runtime API
        discovered, or (critically) the discovered inventory never proved
        `_ENGINE_COLOR_GETTER` actually exists on this site's engine. That
        last gate is load-bearing: this must never call a method the live
        inventory didn't confirm, mirroring the same discipline
        discovery/one3d_prober.py already applies to its own seed-getter
        calls, so a differently-shaped engine (or a non-3D configurator)
        gets exactly today's DOM-only behavior, not a spurious failure.

        A script-level exception from the getter call itself (wrapped in
        JS try/catch) collapses to (True, None) -- the getter is known to
        exist, so a live throw is itself corruption evidence, not an
        absent signal. An exception from evaluate()/the driver itself
        (session-level trouble, not color-state trouble) collapses to
        (False, None) instead, so it's never misread as corruption.
        """
        runtime_api = getattr(blueprint, "runtime_api", None) if blueprint else None
        if runtime_api is None or not getattr(runtime_api, "present", False):
            return False, None

        inventory = getattr(runtime_api, "inventory", None)
        methods = set(getattr(inventory, "methods", None) or [])
        if _ENGINE_COLOR_GETTER not in methods:
            return False, None

        global_name = getattr(runtime_api, "global_name", "") or getattr(runtime_api, "alias", "")
        if not global_name:
            return False, None

        try:
            value = driver.evaluate(
                """
                ([globalName, methodName]) => {
                    try {
                        return window[globalName][methodName]();
                    } catch (e) {
                        return undefined;
                    }
                }
                """,
                [global_name, _ENGINE_COLOR_GETTER],
            )
        except Exception:
            return False, None

        return True, value

    @staticmethod
    def _is_lost_value(value: Any) -> bool:
        """Generalizes _LOST_STATE_TOKENS to a JS evaluate() return
        value of any shape -- not just the strings the DOM-attribute path
        produces. None covers real JS null/undefined (no stringification
        involved here); empty string/list/dict all mean "nothing came
        back"; a genuine truthy payload of any other shape means the
        engine reported real state."""
        if value is None:
            return True
        if isinstance(value, str):
            v = value.strip().lower()
            return (not v) or v in _LOST_STATE_TOKENS
        if isinstance(value, (list, dict)):
            return len(value) == 0
        return False
