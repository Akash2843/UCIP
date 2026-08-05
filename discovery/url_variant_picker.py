"""
discovery/url_variant_picker.py — variant selection via cross-page
navigation.

Tried only as the LAST discovery tier (see discovery/variant_discovery.py)
— after adapters, the generic in-page DOM picker, and the runtime-API
picker all found nothing. Some configurators put each model/trim on its
own page, distinguished only by a URL query-parameter value
(discovery/url_variant_scanner.py finds the structural signature of that
pattern); "selecting" such a variant means navigating to a different URL,
not clicking something inside the current page.

A structurally plausible link cluster is not enough on its own — exactly
like every other heuristic tier, each candidate is behaviorally verified
(discovery.verification.VerificationEngine, the same multi-channel
evidence every other tier uses) before being trusted. Verification here
necessarily means a full page navigation per attempt, so at most 2
candidates are tried, and the browser is always restored to the page it
started on afterward — discovery must never leave the session on an
arbitrary candidate page, confirmed or not.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from playwright.sync_api import Page

from config.settings import Settings
from discovery import url_variant_scanner
from discovery.verification import INCONCLUSIVE, VerificationEngine
from discovery.webgl import bridge as webgl_bridge
from adapters.base import VariantPicker
from utils.logger import AutoLogger
from utils.waits import SmartWait


def _navigate(driver: Page, href: str, timeout: int) -> bool:
    """The 'action' a cross-page variant selection actually is. Returns
    True once the navigation completes and the destination settles;
    lets a real exception propagate to the caller's verify()/discover()
    exception handling rather than swallowing it silently."""
    driver.goto(href)
    SmartWait(driver, timeout).for_full_stable_state()
    return True


class UrlVariantPicker(VariantPicker):
    """Variant picker backed by navigating to a different URL per option,
    rather than clicking within one loaded page. Implements the universal
    VariantPicker protocol so it drops in anywhere a `vp` is expected."""

    # Declared capabilities: none — a bare cross-page picker has no
    # compare tray or accessories-panel concept to declare.
    capabilities = frozenset()

    def __init__(
        self,
        driver: Page,
        logger: AutoLogger,
        names: List[str],
        href_map: Dict[str, str],
        timeout: Optional[int] = None,
    ) -> None:
        self._driver = driver
        self._logger = logger
        self._names = list(names)
        self._href_map = dict(href_map)
        self._timeout = timeout or Settings().timeout
        # Populated by discover(): VerificationResult.to_dict() for the
        # evidence that proved this link cluster actually selects variants.
        self.verification: Optional[Dict[str, Any]] = None

    # ── Universal VariantPicker protocol ───────────────────────────────
    def list_options(self) -> List[str]:
        return list(self._names)

    def select(self, name: str) -> bool:
        href = self._href_map.get(name)
        if href is None:
            self._logger.error(
                f"Cross-page variant selection failed: unknown name {name!r}",
                module="VARIANT",
            )
            return False
        try:
            _navigate(self._driver, href, self._timeout)
        except Exception as exc:
            self._logger.error(f"Cross-page variant navigation raised: {exc}", module="VARIANT")
            return False
        self._logger.info(
            f"Selected variant via page navigation: {name}", module="VARIANT",
        )
        return True

    def reset(self) -> None:
        # Each select() already fully reloads the page — nothing to reset.
        return None


def discover(driver: Page, logger: AutoLogger) -> Tuple[Optional[UrlVariantPicker], List[str]]:
    """Return (picker, names) — both empty/None together unless a
    candidate link cluster was verified (multi-channel evidence) to
    actually load a different vehicle/spec when navigated to."""
    result = url_variant_scanner.scan(webgl_bridge.make_js_exec(driver))
    if not result:
        return None, []

    texts = result.get("texts") or []
    hrefs = result.get("hrefs") or []
    if len(texts) < 2 or len(texts) != len(hrefs):
        return None, []

    names: List[str] = []
    href_map: Dict[str, str] = {}
    for raw_text, href in zip(texts, hrefs):
        name = (raw_text or "").strip()
        if name and name not in href_map:
            names.append(name)
            href_map[name] = href
    if len(names) < 2:
        return None, []

    timeout = Settings().timeout
    original_url = driver.url
    engine = VerificationEngine(driver, logger=logger)

    last_result = None
    for idx, candidate in enumerate(names[:2]):
        if idx > 0:
            try:
                _navigate(driver, original_url, timeout)
            except Exception as exc:
                logger.warning(
                    f"Could not restore original page between candidates: {exc}",
                    module="VARIANT",
                )
                break

        result_v = engine.verify(lambda c=candidate: _navigate(driver, href_map[c], timeout))
        last_result = result_v

        if result_v.confirmed:
            logger.info(
                f"Verified cross-page variant link cluster ({result.get('axis_params')}) — "
                f"confidence={result_v.confidence:.2f}, evidence={result_v.channels_used()}",
                module="VARIANT",
            )
            try:
                _navigate(driver, original_url, timeout)
            except Exception as exc:
                logger.warning(f"Could not restore original page after verification: {exc}", module="VARIANT")
            picker = UrlVariantPicker(driver, logger, names, href_map, timeout=timeout)
            picker.verification = result_v.to_dict()
            return picker, names

    try:
        _navigate(driver, original_url, timeout)
    except Exception as exc:
        logger.warning(f"Could not restore original page after rejection: {exc}", module="VARIANT")

    if last_result is not None and last_result.verdict == INCONCLUSIVE:
        logger.warning(
            "Verification Inconclusive for the cross-page variant candidate — "
            f"{last_result.failure_reason}; a heuristic candidate is only "
            "trusted on positive evidence, so it is not used",
            module="VARIANT",
        )
    elif last_result is not None:
        logger.warning(
            "Cross-page variant candidate rejected — navigating to it "
            f"produced no verified state change ({last_result.failure_reason}); "
            "not a real variant/model link cluster (e.g. site navigation)",
            module="VARIANT",
        )
    return None, []
