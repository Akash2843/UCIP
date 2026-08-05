"""
discovery/api_variant_picker.py — variant selection via a discovered
ONE3D-style runtime API.

Tried only when neither an adapter (adapters/) nor the generic DOM scanner
(generic_variant_scanner.py) found a clickable picker. If a ONE3D-style
runtime API is present and reports a variant list (one3d_prober /
one3d_inventory), this searches the *actual* enumerated method surface for
a plausible "select variant" method — never a hardcoded method name — and
behaviorally confirms a candidate really changes rendered state (same
signature-diff technique discovery/behavioral_probe.py already uses for the
DOM fallback) before trusting it. Only a verified method may ever be called
during real selection.

Mirrors discovery/variant_discovery.py's own rule for the generic DOM tier:
"found" and "verified selectable" are the same event. A variant name the
API reports but that no method could be confirmed to actually select is not
returned at all — surfacing it anyway would just move today's "Variant card
not found" false FAIL from the DOM path to the API path.
"""
from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Tuple

from playwright.sync_api import Page

from adapters.base import VariantPicker
from discovery.blueprint import One3DInfo
from discovery.verification import INCONCLUSIVE, VerificationEngine, VerificationResult
from utils.logger import AutoLogger

# Same noun vocabulary discovery/generic_variant_scanner.py already scores
# DOM candidates against, combined with generic verbs a "select this option"
# method commonly uses. Never a manufacturer-specific method name.
_VERBS = r"select|set|change|load|switch|apply|choose|pick"
_NOUNS = r"variant|trim|grade|model|version|configuration"
_METHOD_PATTERN = re.compile(rf"(?:{_VERBS}).*(?:{_NOUNS})|(?:{_NOUNS}).*(?:{_VERBS})", re.I)

_SETTLE_WAIT = 1.5

_CALL_JS = r"""
([method, arg, globalName]) => {
/* __UCIP_API_CALL__ */
try { window[globalName][method](arg); return null; }
catch(e) { return e.toString(); }
}
"""


def _call(driver: Page, method: str, arg, global_name: str = "ONE3D") -> Optional[str]:
    """Invoke window[global_name][method](arg), returning None on success
    or the thrown error string on failure. Never raises. The global name
    comes from detection (Phase 3) — never assumed."""
    try:
        return driver.evaluate(_CALL_JS, [method, arg, global_name])
    except Exception as exc:
        return str(exc)


class ApiVariantPicker(VariantPicker):
    """Variant picker backed by a verified runtime-API method instead of a
    clickable DOM element. Implements the universal VariantPicker protocol
    so it drops in anywhere a `vp` is expected (ExecutionEngine,
    variants/compare plugins) without any other code changing."""

    # Declared capabilities: none — an API-only picker has no compare
    # tray or tab concepts to declare.
    capabilities = frozenset()

    # Legacy flag kept for transitional callers.
    supports_compare = False

    def __init__(
        self,
        driver: Page,
        logger: AutoLogger,
        names: List[str],
        method: str,
        by_index: bool,
        global_name: str = "ONE3D",
    ) -> None:
        self._driver = driver
        self._logger = logger
        self._names = names
        self._method = method
        self._by_index = by_index
        self._global = global_name or "ONE3D"
        # Populated by discover(): VerificationResult.to_dict() for the
        # evidence that proved this method actually selects variants.
        self.verification: Optional[Dict[str, Any]] = None

    # ── Universal VariantPicker protocol ───────────────────────────────
    def list_options(self) -> List[str]:
        return list(self._names)

    def select(self, name: str) -> bool:
        return self.select_and_confirm(name)

    def reset(self) -> None:
        # API-driven selection needs no UI reset between variants.
        return None

    # ── Legacy surface (transitional) ──────────────────────────────────
    def open_panel(self) -> bool:
        return True

    def open_change_variant_dialog(self) -> bool:
        return True

    def reset_filters(self) -> None:
        return None

    def discover_variants(self) -> List[str]:
        return list(self._names)

    def select_and_confirm(self, target_name: str) -> bool:
        if self._by_index:
            if target_name not in self._names:
                self._logger.error(
                    f"API variant selection failed: unknown name {target_name!r}",
                    module="VARIANT",
                )
                return False
            arg = self._names.index(target_name)
        else:
            arg = target_name

        err = _call(self._driver, self._method, arg, self._global)
        if err:
            self._logger.error(f"API variant call raised: {err}", module="VARIANT")
            return False
        time.sleep(_SETTLE_WAIT)
        self._logger.info(
            f"Selected variant via runtime API ({self._global}.{self._method}): {target_name}",
            module="VARIANT",
        )
        return True

    # No generic equivalent — same documented rationale as
    # GenericVariantPage: return False, not raise, so callers degrade to a
    # clean SKIP/FAIL instead of crashing the run.
    def click_customise(self, variant: str = "") -> bool:
        return False

    def click_explore(self, variant: str = "") -> bool:
        return False

    def add_to_compare(self, variant_name: str, variant: str = "") -> bool:
        return False


def _verify_method(
    engine: VerificationEngine,
    driver: Page,
    method: str,
    names: List[str],
    by_index: bool,
    global_name: str = "ONE3D",
) -> VerificationResult:
    """At most 2 calls: the first candidate may already be the active
    variant (legitimately no visible change), so a second name is tried
    before giving up. Verification is multi-channel (runtime-API state,
    network activity, DOM mutations, visible text, ARIA, canvas) with
    adaptive polling — a full 3D model swap can legitimately take longer
    to render than a quick toggle animation, and a single blind channel
    can no longer veto a real change."""
    arg0 = 0 if by_index else names[0]
    result = engine.verify(lambda: _call(driver, method, arg0, global_name) is None)
    if result.confirmed or len(names) < 2:
        return result

    arg1 = 1 if by_index else names[1]
    return engine.verify(lambda: _call(driver, method, arg1, global_name) is None)


def _current_variant_name(driver: Page, engine: VerificationEngine,
                          names: List[str]) -> Optional[str]:
    """Best-effort: if any inventory-verified read-only getter currently
    reports a value containing exactly one known variant name, that's the
    active variant — used to restore state after verification probing."""
    try:
        snap = engine.snapshot().get("api_state") or {}
    except Exception:
        return None
    for value in snap.values():
        if not isinstance(value, str):
            continue
        hits = [n for n in names if n and n in value]
        if len(hits) == 1:
            return hits[0]
    return None


def _restore_original(driver: Page, logger: AutoLogger, method: str,
                      names: List[str], by_index: bool,
                      original: Optional[str],
                      global_name: str = "ONE3D") -> None:
    """Discovery hygiene: verification probing changed the live variant;
    put it back so the run starts from the state the page loaded with.
    Best-effort — a failed restore is logged, never fatal.

    `original` is itself only ever a best-effort guess (see
    _current_variant_name's own docstring — it depends on some verified
    getter reporting a value that contains a recognizable display name).
    When it could not be determined at all, there is no known-good target
    to restore TO — silently returning would leave the page on whatever
    variant the verification loop's own last confirmed call selected,
    with no record that this happened. Logging it instead turns a silent
    state-integrity gap into an honest, reported uncertainty."""
    if not original or original not in names:
        logger.warning(
            "Runtime-API variant probing changed live state during "
            "verification, but the page's original variant could not be "
            "determined beforehand (no verified getter reported a "
            "recognizable name) — it was NOT restored; live state may "
            "still reflect a variant this discovery pass merely probed",
            module="VARIANT",
        )
        return
    arg = names.index(original) if by_index else original
    err = _call(driver, method, arg, global_name)
    if err:
        logger.warning(
            f"Could not restore original variant '{original}' after "
            f"verification probing: {err}",
            module="VARIANT",
        )
    else:
        logger.info(
            f"Restored original variant '{original}' after verification probing",
            module="VARIANT",
        )
        time.sleep(_SETTLE_WAIT)


def _restore_after_unverified_probing(
    driver: Page, logger: AutoLogger, original_url: str
) -> None:
    """Best-effort cleanup when NO candidate method was ever confirmed:
    every candidate/by_index combination the loop below still invoked a
    real `_call()` against the live page, so the page can be left on an
    arbitrary probed variant even though nothing was verified enough to
    trust as a picker. Unlike _restore_original above, there is no
    verified-good method here to call for a targeted restore — using an
    unverified candidate for that would risk exactly the kind of arbitrary
    unverified action this platform's other restoration paths
    (discovery/url_variant_picker.py, discovery/
    generic_capability_confirmation.py) deliberately avoid.

    Mirrors those same two precedents instead: navigate back to the URL
    captured before probing began (a plain reload if probing never left
    it), then wait for the page to settle again.

    This can NEVER be reported as a guaranteed restore — a site that
    persists the selected variant independent of its own URL (localStorage,
    sessionStorage, a cookie) can still reload into the just-probed
    variant rather than the one the page actually loaded with. Every call
    to this function logs that plainly; it must never be read as "state
    restored", only as "best-effort cleanup attempted"."""
    from config.settings import Settings
    from utils.waits import SmartWait

    try:
        if driver.url != original_url:
            driver.goto(original_url)
        else:
            driver.reload()
        SmartWait(driver, Settings().timeout).for_full_stable_state()
    except Exception as exc:
        logger.warning(
            "Runtime-API variant probing found no verified selector, and "
            f"the best-effort reload to recover the original page failed: "
            f"{exc} — live state after discovery may not match the page's "
            "original state",
            module="VARIANT",
        )
        return
    logger.warning(
        "Runtime-API variant probing found no verified selector — reloaded "
        "back to the original page as best-effort cleanup. This cannot be "
        "guaranteed to reflect the site's original variant if it persists "
        "selection independent of its own URL (e.g. localStorage/a "
        "cookie) — treat any variant-dependent state from before this "
        "point as unverified",
        module="VARIANT",
    )


def discover(
    driver: Page, logger: AutoLogger, one3d_info: One3DInfo
) -> Tuple[Optional[ApiVariantPicker], List[str]]:
    """Return (picker, names) — both empty/None together unless a candidate
    method was verified (multi-channel evidence) to actually change state.
    The winning picker carries `verification` (VerificationResult.to_dict())
    so the Variant Map can report confidence and evidence sources."""
    if not one3d_info.present or not one3d_info.variant_list or not one3d_info.inventory:
        return None, []

    names = list(one3d_info.variant_list)
    candidates = [m for m in one3d_info.inventory.methods if _METHOD_PATTERN.search(m)]
    if not candidates:
        return None, []

    # The global name comes from detection (RuntimeApiInfo.global_name) —
    # "ONE3D" is only the transitional default for pre-Phase-3 info objects.
    global_name = getattr(one3d_info, "global_name", "") or one3d_info.alias or "ONE3D"

    engine = VerificationEngine(
        driver, api_global=global_name, api_inventory=one3d_info.inventory,
        logger=logger)
    original = _current_variant_name(driver, engine, names)
    # Captured before the loop below makes a single real _call() — the only
    # thing _restore_after_unverified_probing() can safely return to if no
    # candidate is ever confirmed (see its own docstring for why a targeted
    # re-select isn't safe to attempt in that branch).
    original_url = driver.url

    last_result: Optional[VerificationResult] = None
    for method in candidates:
        for by_index in (False, True):
            result = _verify_method(engine, driver, method, names, by_index, global_name)
            last_result = result
            if result.confirmed:
                logger.info(
                    f"Verified runtime-API variant selector: {global_name}.{method}() "
                    f"({'by index' if by_index else 'by name'}) — "
                    f"confidence={result.confidence:.2f}, "
                    f"evidence={result.channels_used()}",
                    module="VARIANT",
                )
                _restore_original(driver, logger, method, names, by_index,
                                  original, global_name)
                picker = ApiVariantPicker(driver, logger, names, method, by_index,
                                          global_name=global_name)
                picker.verification = result.to_dict()
                return picker, names

    if last_result is not None and last_result.verdict == INCONCLUSIVE:
        logger.warning(
            f"Verification Inconclusive: runtime API reports {len(names)} "
            f"variant(s) and candidate method(s) {sorted(candidates)} were "
            f"called, but the page offered insufficient evidence either way "
            f"({last_result.failure_reason}) — not inventing placeholder "
            f"variants",
            module="VARIANT",
        )
    else:
        logger.warning(
            f"Runtime API reports {len(names)} variant(s) but no candidate "
            f"method ({sorted(candidates)}) could be verified to select one "
            f"— cannot drive variant selection via this API",
            module="VARIANT",
        )
    # Every candidate/by_index combination above made a real _call() against
    # the live page even though none was confirmed — best-effort cleanup so
    # this discovery pass never leaves the session on an arbitrary probed
    # variant, mirroring discovery/url_variant_picker.py's and discovery/
    # generic_capability_confirmation.py's own restoration discipline.
    _restore_after_unverified_probing(driver, logger, original_url)
    return None, []
