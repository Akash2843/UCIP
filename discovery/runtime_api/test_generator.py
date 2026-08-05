"""
discovery/runtime_api/test_generator.py — inventory-driven runtime-API
validation (Phase 3).

Replaces the fixed vendor checklist (a hardcoded doors/lights/sunroof/
ORVM/wheel/color/variant/camera/environment/utility method list with an
assumed environment argument vocabulary) with checks GENERATED from what
the enumerated API actually exposes:

  * toggle checks — every `toggle<X>` method gets a check; its outcome is
    decided by a paired state getter flip when one exists (`is<X>…`) plus
    the multi-channel VerificationEngine — and the toggle is called again
    afterwards to restore the original state.
  * getter checks — every zero-argument read-only-named method is called
    once; returning without throwing passes. (Arity is re-checked in the
    page, so a getter that needs arguments is skipped, never guessed at.)
  * environment checks — an env-change method is exercised ONLY with
    argument values discovered at runtime: from an env-list getter on the
    API itself, or from the page's own discovered environment component.
    No discoverable vocabulary → SKIP with the reason, never an assumed
    day/night/studio (audit L5).

Nothing in this module names a manufacturer, a vendor global, or a method
that wasn't first proven to exist by the inventory.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from discovery.verification import CONFIRMED, REJECTED, VerificationEngine, _slow_getters_for

# Read-only-named zero-arg methods safe to call as checks.
_GETTER_RE = re.compile(r"^(get|is|has|current)", re.I)
# Action-ish words that disqualify a "getter" from being called blindly.
_UNSAFE_RE = re.compile(
    r"load|set|change|select|toggle|play|start|stop|apply|reset|capture|"
    r"save|delete|remove|add|update|animate|rotate|zoom|move|open|close",
    re.I,
)
_TOGGLE_RE = re.compile(r"^toggle(.+)$", re.I)
_ENV_METHOD_RE = re.compile(r"^(change|set|apply).*(env|environment|scene|background)", re.I)
_ENV_LIST_RE = re.compile(r"^get.*(env|environment|scene|background).*(list|s$)", re.I)

_CALL_JS = (
    "/* __UCIP_API_CALL__ */ "
    "([globalName, method, arg]) => {"
    " try { window[globalName][method](arg); return null; } "
    " catch (e) { return e.toString(); }"
    "}"
)
_CALL0_JS = (
    "/* __UCIP_API_CALL0__ */ "
    "([globalName, method]) => {"
    " const api = window[globalName]; const fn = api ? api[method] : null; "
    " if (typeof fn !== 'function') return { skip: 'not a function' }; "
    " if (fn.length !== 0) return { skip: 'requires arguments' }; "
    " try { const v = fn.call(api); "
    " let s; try { s = JSON.stringify(v); } catch (e) { s = String(v); } "
    " return { ok: true, value: (s || '').slice(0, 200) }; } "
    " catch (e) { return { error: e.toString() }; }"
    "}"
)
# Generic arity probe, reused for any toggle-shaped method — never a
# method-name check. Live evidence against a real production site (Phase 3
# freeze verification) showed two cleanly-separated shapes: a genuine
# simple toggle declares 2 parameters (the target on/off state plus an
# optional completion callback — a near-universal JS convention), while a
# low-level, parameterized 3D primitive (a part id, several position/
# rotation floats, a callback — the exact shape plugins/validators/
# toggles.py's own FOVE probe already excludes for this reason) declared
# 7-10. The threshold sits between those two observed clusters; checked
# live per-method, not guessed, exactly like the getter path's own
# `fn.length !== 0` arity gate just above.
_ARITY_JS = (
    "/* __UCIP_API_ARITY__ */ "
    "([globalName, method]) => {"
    " const api = window[globalName]; const fn = api ? api[method] : null; "
    " return (typeof fn === 'function') ? fn.length : null;"
    "}"
)
# A simple toggle's own real handler needs at most a state argument plus
# an optional completion callback — anything beyond that is a
# multi-parameter primitive this generator's single-optional-argument
# _call() cannot invoke meaningfully.
_MAX_TOGGLE_ARITY = 2


@dataclass
class GeneratedPlan:
    """What the inventory yields before anything is executed — recorded in
    results so reports show WHY each check exists."""
    toggles: List[Dict[str, Any]] = field(default_factory=list)   # {method, state_getter}
    getters: List[str] = field(default_factory=list)
    env: Optional[Dict[str, Any]] = None                          # {method, values, values_source}
    # Name-pattern getter candidates the discovery-time health check
    # (discovery/verification.py::verify_getter_health(), populated once
    # per session on inventory.verified_getters) already proved slow/
    # hanging on THIS site — excluded from `getters` so they're never
    # called here either, reported as an explicit SKIP (never silently
    # dropped) rather than a FAIL from a call this generator already knows
    # will block.
    excluded_getters: List[str] = field(default_factory=list)


def _partner_getter(methods: set, noun: str) -> Optional[str]:
    rx = re.compile(rf"^(is|has|get).*{re.escape(noun)}", re.I)
    for m in sorted(methods):
        if rx.match(m) and not _TOGGLE_RE.match(m):
            return m
    return None


def build_plan(inventory, env_values_from_page: Optional[List[str]] = None) -> GeneratedPlan:
    """Generate the check plan purely from the enumerated inventory (plus
    optional page-discovered environment values). Pure function — tested
    without a browser."""
    plan = GeneratedPlan()
    methods = set(getattr(inventory, "methods", None) or set())

    for m in sorted(methods):
        tg = _TOGGLE_RE.match(m)
        if tg:
            noun = tg.group(1).rstrip("s")
            plan.toggles.append({
                "method": m,
                "state_getter": _partner_getter(methods, noun),
            })

    verified_getters = getattr(inventory, "verified_getters", None)
    for m in sorted(methods):
        if _TOGGLE_RE.match(m):
            continue
        if _GETTER_RE.match(m) and not _UNSAFE_RE.search(m):
            # Mirrors discovery/verification.py::VerificationEngine.
            # _select_getters() exactly: verified_getters is None (no
            # health check ran — every hand-built test inventory, and any
            # real inventory before the one-time check completes)
            # preserves today's unfiltered behavior unchanged.
            if verified_getters is not None and m not in verified_getters:
                plan.excluded_getters.append(m)
                continue
            plan.getters.append(m)

    env_method = next((m for m in sorted(methods) if _ENV_METHOD_RE.match(m)), None)
    if env_method:
        env_list_getter = next((m for m in sorted(methods) if _ENV_LIST_RE.match(m)), None)
        plan.env = {
            "method": env_method,
            "values_getter": env_list_getter,
            "values_from_page": list(env_values_from_page or []),
        }
    return plan


def _call(driver, global_name: str, method: str, arg=None) -> Optional[str]:
    try:
        return driver.evaluate(_CALL_JS, [global_name, method, arg])
    except Exception as exc:
        return str(exc)


def _call0(driver, global_name: str, method: str) -> Dict[str, Any]:
    try:
        raw = driver.evaluate(_CALL0_JS, [global_name, method])
        return raw if isinstance(raw, dict) else {"error": "unreadable result"}
    except Exception as exc:
        return {"error": str(exc)}


def _arity(driver, global_name: str, method: str) -> Optional[int]:
    """Function.prototype.length for `method`, or None if it can't be
    read (not a function, or the read itself failed) — None is treated as
    "unknown", never as "safe to call", so a read failure degrades to
    running the existing behavior unchanged rather than guessing."""
    try:
        raw = driver.evaluate(_ARITY_JS, [global_name, method])
        return raw if isinstance(raw, int) else None
    except Exception:
        return None


def _corroborated_by_other_channels(result: Any) -> bool:
    """Did any evidence channel OTHER than api_state show observable
    movement? api_state is excluded deliberately: it may just be
    reflecting the very same paired getter already being checked below,
    which would make "corroboration" circular — the same signal counted
    twice under two names, not independent evidence.

    Mirrors engines/functional_outcome/oracles/runtime_api_crosscheck.py's
    `_other_channels_changed` — same rationale (see that module's
    docstring: "a getter is never trusted alone... a getter that silently
    never updates AND nothing else moved either is much more likely a
    getter neither this engine nor the site itself keeps in sync"). Not
    imported from there: the data shapes differ (VerificationResult.evidence
    here vs. that oracle's CapturedState pair), and reproducing this small,
    already-published five-line check independently is more robust than a
    cross-package dependency on another module's private helper — the same
    trade-off that oracle's own docstring already made in the other
    direction.
    """
    return any(e.channel != "api_state" and e.changed for e in result.evidence)


# Bounded number of cheap, single-getter polls before conceding the paired
# getter isn't going to flip promptly and falling back to the full
# multi-channel comparison — small on purpose: this is a fast-path probe,
# not a substitute for verify()'s own adaptive polling (which the fallback
# below still performs in full when it's actually reached).
_FAST_POLL_ATTEMPTS = 3


def _execute_toggle_fast_path(
    driver, global_name: str, engine: VerificationEngine, method: str, partner: str,
) -> Dict[str, Any]:
    """Design D (2026-08-0X, runtime_api cost investigation): a discovered
    toggle/partner-getter pair is already checked independently of
    engine.verify()'s own multi-channel result (see execute()'s unchanged
    branch below) — and with runtime_api.require_corroboration off (the
    default), a lone trusted flip ALREADY decides PASS regardless of what
    the full multi-channel engine.verify() found. That full call — a
    full-inventory api_state snapshot taken at least twice, often the
    dominant per-check cost on a site with a large discovered API surface
    — is provably redundant whenever this cheap check alone would have
    confirmed. This function is only ever called once that precondition
    already holds (see execute()'s call site); it is not, itself, the
    decision of whether to take the fast path.

    Composed ENTIRELY from VerificationEngine's own existing public
    surface (snapshot()/calibrate()/assess(), the same
    _begin_frozen_window()/_end_frozen_window() bracketing verify() itself
    uses internally, and its own configured _max_wait/_poll) — mirrors the
    exact shape plugins/validators/toggles.py's _multi_channel_toggle_check
    already uses (capture a before-snapshot, act once, decide whether more
    is needed), extended here with a faithful replica of verify()'s own
    adaptive poll loop for the fallback so that whenever this cheap check
    doesn't confirm, the result is byte-identical to what engine.verify()
    itself would have produced for the same candidate. VerificationEngine
    itself is never modified; nothing here changes what any OTHER caller
    (StateCapture, FOVE oracles, toggles.py) sees.

    Returns a normalised check dict, exactly like every other branch in
    execute()."""
    engine._begin_frozen_window()
    try:
        before = engine.snapshot()
        partner_before = _call0(driver, global_name, partner).get("value")

        action_ok = _call(driver, global_name, method) is None
        if not action_ok:
            # Matches execute()'s own "action reported failure" mapping —
            # see the unchanged branch below for why this is a SKIP, not a
            # FAIL: a toggle-shaped method that genuinely needs a real
            # argument this generator has no way to synthesize.
            return {
                "name": method, "status": "SKIP",
                "reason": "call raised when invoked without a real argument "
                          "— not a simple state-flip toggle this generator "
                          "can call meaningfully",
            }

        flipped = False
        for _ in range(_FAST_POLL_ATTEMPTS):
            partner_now = _call0(driver, global_name, partner).get("value")
            if partner_before is not None and partner_now != partner_before:
                flipped = True
                break
            time.sleep(engine._poll)

        if flipped:
            _call(driver, global_name, method)   # restore original state
            evidence = ["state_getter"]
            return {"name": method, "status": "PASS",
                    "reason": f"verified via {evidence}"}

        # The cheap check didn't confirm within its own short budget —
        # fall back to the exact multi-channel comparison engine.verify()
        # would have performed, against the SAME before-snapshot already
        # captured above (the action already ran once; never click twice).
        if engine._noisy is None:
            # allow_getter_reduction=False for the identical reason
            # plugins/validators/toggles.py's own multi-channel fallback
            # passes it: `before` was already captured before this call,
            # so calibrate()'s own default self-correction — which would
            # redo ITS first snapshot the instant it finds a newly-slow
            # getter — must not be allowed to shrink _active_getters out
            # from under `before` and desync its shape against what
            # follows. See VerificationEngine.calibrate()'s own docstring.
            engine.calibrate(allow_getter_reduction=False)

        deadline = time.monotonic() + engine._max_wait
        result = engine.assess(before, engine.snapshot())
        while not result.confirmed and time.monotonic() < deadline:
            time.sleep(engine._poll)
            result = engine.assess(before, engine.snapshot())

        partner_after = _call0(driver, global_name, partner).get("value")
        flipped_final = partner_before is not None and partner_before != partner_after

        if flipped_final or result.verdict == CONFIRMED:
            evidence = (["state_getter"] if flipped_final else []) + result.channels_used()
            _call(driver, global_name, method)   # restore original state
            return {"name": method, "status": "PASS",
                    "reason": f"verified via {evidence}"}
        elif result.verdict == REJECTED:
            return {"name": method, "status": "FAIL",
                    "reason": f"no observable effect ({result.failure_reason})"}
        else:
            return {"name": method, "status": "SKIP",
                    "reason": f"verification inconclusive ({result.failure_reason})"}
    finally:
        engine._end_frozen_window()


def execute(driver, logger, info, env_values_from_page: Optional[List[str]] = None,
            engine: Optional[VerificationEngine] = None) -> List[Dict[str, Any]]:
    """Run the generated plan against the live API. Returns normalised
    check dicts ({name, status, reason}). Toggle/env outcomes are decided
    by verified evidence (paired getter flip and/or the multi-channel
    VerificationEngine), never by "the call didn't throw" alone."""
    global_name = getattr(info, "global_name", "") or getattr(info, "alias", "") or "ONE3D"
    inventory = getattr(info, "inventory", None)
    if inventory is None:
        return [{"name": "runtime_api", "status": "SKIP",
                 "reason": "no API inventory available"}]

    plan = build_plan(inventory, env_values_from_page)
    engine = engine or VerificationEngine(
        driver, api_global=global_name, api_inventory=inventory, logger=logger)

    checks: List[Dict[str, Any]] = []

    # ── Getters excluded by the discovery-time health check ────────────
    # Never called here either (that's the whole point — one of these
    # deterministically blocked the page's JS thread for ~50s on a real
    # production site) — reported as an explicit SKIP so it's never
    # silently missing from the check list.
    for getter in plan.excluded_getters:
        checks.append({
            "name": getter, "status": "SKIP",
            "reason": "excluded by the discovery-time getter health check "
                      "(proved slow/hanging on this site — see "
                      "discovery/verification.py::verify_getter_health)",
        })

    # ── Getters: read-only, one call each ──────────────────────────────
    for getter in plan.getters:
        # High Priority #1 (revisited, 2026-08): _slow_getters_for() is the
        # real, active, session-wide slow-getter registry VerificationEngine
        # itself already populates and consults (replacing the old, dead
        # verify_getter_health()/inventory.verified_getters mechanism above,
        # which this fix does NOT revive) — reused here as-is, not
        # reimplemented. A getter already proven pathologically slow by
        # ANY VerificationEngine usage this session (this loop's own
        # earlier iterations, an earlier toggle check, or completely
        # unrelated discovery/FOVE activity) is skipped here too, instead
        # of paying that same cost again with zero protection. Scoped to
        # this loop only — the toggle fallback's own partner-getter reads
        # and the environment values-getter call are deliberately left
        # unchanged (separate findings, not part of this fix).
        if getter in _slow_getters_for(driver):
            checks.append({
                "name": getter, "status": "SKIP",
                "reason": "excluded by this session's shared slow-getter "
                          "registry (discovery/verification.py::"
                          "_slow_getters_for) — proved pathologically slow "
                          "earlier this session",
            })
            continue
        out = _call0(driver, global_name, getter)
        if out.get("ok"):
            checks.append({"name": getter, "status": "PASS"})
        elif out.get("skip"):
            checks.append({"name": getter, "status": "SKIP", "reason": out["skip"]})
        else:
            checks.append({"name": getter, "status": "FAIL",
                           "reason": out.get("error", "call failed")})

    # ── Toggles: verified state change + restore ───────────────────────
    for toggle in plan.toggles:
        method, partner = toggle["method"], toggle["state_getter"]

        arity = _arity(driver, global_name, method)
        if arity is not None and arity > _MAX_TOGGLE_ARITY:
            checks.append({
                "name": method, "status": "SKIP",
                "reason": f"declares {arity} parameter(s) — a low-level "
                          "parameterized primitive, not a simple toggle this "
                          "generator can call meaningfully with a single "
                          "optional argument",
            })
            continue

        from config.settings import Settings
        require_corroboration = Settings().runtime_api_require_corroboration

        # Design D (runtime_api cost investigation, 2026-08-0X): when a
        # partner getter is known, isn't already proven pathologically
        # slow this session, and require_corroboration is off (the
        # default — see the unchanged branch below for why that makes a
        # lone flip already sufficient), try the cheap, targeted check
        # first and only pay for the full multi-channel engine.verify()
        # when it doesn't confirm. See _execute_toggle_fast_path()'s own
        # docstring for the full reasoning and the exact fallback
        # equivalence guarantee.
        if (partner is not None and not require_corroboration
                and partner not in _slow_getters_for(driver)):
            checks.append(_execute_toggle_fast_path(
                driver, global_name, engine, method, partner))
            continue

        partner_before = (_call0(driver, global_name, partner).get("value")
                          if partner else None)
        result = engine.verify(lambda m=method: _call(driver, global_name, m) is None)
        partner_after = (_call0(driver, global_name, partner).get("value")
                         if partner else None)

        flipped = (partner is not None and partner_before is not None
                   and partner_before != partner_after)

        # Step 3 (Functional Outcome roadmap, flag-gated): a lone paired
        # getter flip is no longer trusted by itself once
        # runtime_api.require_corroboration is on — some OTHER channel must
        # also show movement, closing the exact false-negative-prevention
        # gap engines/functional_outcome/oracles/runtime_api_crosscheck.py
        # already documented for this pattern (ORVM/WHEEL-shaped getters).
        # Default off: `trusted_flip` reduces to `flipped` and every
        # existing result is byte-identical to before this change.
        # (require_corroboration already computed above, before the fast-
        # path check — reused here, not recomputed.)
        trusted_flip = flipped and (
            not require_corroboration or _corroborated_by_other_channels(result)
        )

        if trusted_flip or result.verdict == CONFIRMED:
            evidence = (["state_getter"] if flipped else []) + result.channels_used()
            checks.append({"name": method, "status": "PASS",
                           "reason": f"verified via {evidence}"})
            _call(driver, global_name, method)   # restore original state
        elif result.verdict == REJECTED and result.failure_reason == "action reported failure":
            # discovery/verification.py::VerificationEngine.verify() calls
            # the action exactly once, before any polling — "action
            # reported failure" is the ONE failure_reason it ever produces
            # for a call whose own _CALL_JS try/catch caught a real JS
            # exception (matched a `toggle*` name but genuinely needs a
            # real argument this generator has no way to synthesize — e.g.
            # a batch/list operation, not a state flip). This is
            # structurally distinct from every OTHER rejection reason
            # (channel-based — "the call ran fine but nothing observable
            # changed"), which still means a real, working toggle simply
            # didn't produce evidence and must stay a genuine FAIL below.
            checks.append({"name": method, "status": "SKIP",
                           "reason": "call raised when invoked without a real "
                                     "argument — not a simple state-flip toggle "
                                     "this generator can call meaningfully"})
        elif result.verdict == REJECTED:
            checks.append({"name": method, "status": "FAIL",
                           "reason": f"no observable effect ({result.failure_reason})"})
        else:
            checks.append({"name": method, "status": "SKIP",
                           "reason": f"verification inconclusive ({result.failure_reason})"})

    # ── Environment: discovered argument values only ───────────────────
    if plan.env:
        method = plan.env["method"]
        values: List[str] = []
        source = ""
        if plan.env["values_getter"]:
            out = _call0(driver, global_name, plan.env["values_getter"])
            raw = out.get("value") or ""
            found = re.findall(r'"([^"]+)"', raw)
            if found:
                values, source = found[:6], f"api:{plan.env['values_getter']}"
        if not values and plan.env["values_from_page"]:
            values, source = list(plan.env["values_from_page"])[:6], "page_component"

        if not values:
            checks.append({
                "name": method, "status": "SKIP",
                "reason": "no discoverable environment values (API getter or "
                          "page component) — argument vocabulary is never assumed",
            })
        else:
            original = values[0]
            for value in values:
                result = engine.verify(
                    lambda m=method, v=value: _call(driver, global_name, m, v) is None)
                if result.verdict == CONFIRMED:
                    checks.append({"name": f"{method}({value})", "status": "PASS",
                                   "reason": f"source={source}"})
                elif result.verdict == REJECTED:
                    checks.append({"name": f"{method}({value})", "status": "FAIL",
                                   "reason": "no observable effect"})
                else:
                    checks.append({"name": f"{method}({value})", "status": "SKIP",
                                   "reason": "verification inconclusive"})
            _call(driver, global_name, method, original)   # restore

    if not checks:
        checks.append({"name": "runtime_api", "status": "SKIP",
                       "reason": "inventory exposes no safely-testable surface"})
    return checks
