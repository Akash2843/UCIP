from typing import List
from urllib.parse import urlparse

from playwright.sync_api import Page

from diagnostics import console_harvester
from validators.base_validator import BaseValidator, CheckResult
from utils.logger import AutoLogger

# Console noise that says nothing about the configurator's own health:
# failed resource loads (missing gifs, blocked trackers) are network
# events, not script errors.
_RESOURCE_NOISE = ("Failed to load resource", "Loading the image",
                   "net::ERR_", "the server responded with a status")

# Known analytics/tag-manager vendor scripts. Sites increasingly proxy these
# under their own domain to dodge ad-blockers, so origin alone can't tell
# "our own bug" from "vendor SDK we host ourselves." Matched by filename,
# not domain, so this stays manufacturer-neutral — any site using one of
# these vendors benefits, not just a specific configurator.
_VENDOR_SCRIPT_NAMES = (
    "alloy.min.js", "alloy.js", "appmeasurement.js",   # Adobe Experience Platform
    "gtm.js", "gtag.js", "ga.js", "analytics.js",       # Google Tag Manager / Analytics
    "fbevents.js",                                      # Meta Pixel
    "analytics.min.js",                                 # Segment
    "clarity.js",                                       # Microsoft Clarity
)

# Some vendor SDKs log their own self-diagnostic messages (not stack-traced
# exceptions) with a bracketed tag and no source URL at all, so the
# URL-shaped check below never sees them. Matched by message prefix — same
# vendor-neutral spirit as _VENDOR_SCRIPT_NAMES, just for the shape of
# message a given vendor emits instead of the filename it emits from.
_VENDOR_MESSAGE_PREFIXES = (
    "[alloy]",   # Adobe Experience Platform Web SDK self-diagnostics
)


class DOMValidator(BaseValidator):
    """Validates DOM state via JavaScript execution."""

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)

    def page_ready(self) -> CheckResult:
        state = self.js("return document.readyState;")
        if state == "complete":
            return self._pass("DOM ready state", actual=state)
        return self._fail("DOM ready state", f"readyState='{state}'", actual=state, expected="complete")

    def _is_relevant_error(self, entry: dict) -> bool:
        """Only the page's OWN script errors count. Third-party trackers,
        ad pixels, and failed resource loads fail on most commercial sites
        without meaning anything about the configurator — counting them
        failed every variant's baseline on perfectly healthy pages."""
        message = entry.get("message", "") or ""
        if any(noise in message for noise in _RESOURCE_NOISE):
            return False
        stripped = message.lstrip()
        if any(stripped.startswith(prefix) for prefix in _VENDOR_MESSAGE_PREFIXES):
            return False   # known vendor SDK self-diagnostic, not a source-attributed error
        source = message.split(" ", 1)[0]
        if source.startswith("http"):
            try:
                parsed = urlparse(source)
                filename = parsed.path.rsplit("/", 1)[-1].lower()
                if any(vendor in filename for vendor in _VENDOR_SCRIPT_NAMES):
                    return False   # known analytics/tag-manager vendor script
                page_host = urlparse(self._driver.url).netloc
                if parsed.netloc != page_host:
                    return False   # third-party origin
            except Exception:
                pass
        return True

    def no_js_errors(self) -> CheckResult:
        try:
            # Cursor-based, not driver._ucip_console_log directly: that raw
            # buffer only ever grows for the life of the page, and variant
            # switching is in-page navigation (never a fresh page), so a
            # raw read would accumulate every earlier variant's errors onto
            # every later variant's baseline. "dom_baseline" is seeded at
            # the end of each variant by ExecutionEngine._reset_for_next(),
            # so this only ever sees what's new since that boundary.
            logs = console_harvester.read_new(self._driver, "dom_baseline")
            errors = [e for e in logs
                      if e.get("level") in ("SEVERE", "ERROR")
                      and self._is_relevant_error(e)]
            if not errors:
                return self._pass("No JS console errors")
            msgs = "; ".join(e.get("message", "")[:80] for e in errors[:3])
            return self._fail("No JS console errors", f"{len(errors)} errors: {msgs}")
        except Exception:
            return self._skip("No JS console errors", "Browser log unavailable")

    def element_count(self, css: str, expected_min: int, name: str = "") -> CheckResult:
        """Count selector matches that are actually visible on the page.

        A raw DOM match count alone is a false-pass risk: a hidden/detached
        (display:none, an unmounted carousel slide, a stale leftover from a
        prior render) element still satisfies a plain query_selector_all() count,
        so a component could report PASS while nothing a user could actually
        see or interact with backs it up. Visibility is the cheapest signal
        available without knowing the component's semantics — it doesn't
        require clicking anything, so it stays safe for a generic fallback
        that may be looking at an unknown widget.
        """
        label = name or css
        elements = self._driver.query_selector_all(css)
        visible = [el for el in elements if self._safe_displayed(el)]
        count = len(visible)
        if count >= expected_min:
            return self._pass(f"Element count {label}", actual=count, expected=f">={expected_min}")
        if elements and not visible:
            return self._fail(
                f"Element count {label}",
                f"found={len(elements)} in DOM but none visible, expected>={expected_min}",
                actual=count, expected=expected_min,
            )
        return self._fail(f"Element count {label}", f"found={count}, expected>={expected_min}", actual=count, expected=expected_min)

    @staticmethod
    def _safe_displayed(element) -> bool:
        try:
            return bool(element.is_visible())
        except Exception:
            return False

    def attribute_equals(self, css: str, attr: str, expected: str) -> CheckResult:
        el_list = self._driver.query_selector_all(css)
        if not el_list:
            return self._fail(f"Attribute {attr}={expected}", "Element not found")
        actual = el_list[0].get_attribute(attr) or ""
        if actual == expected:
            return self._pass(f"Attribute {attr}={expected}", actual=actual)
        return self._fail(f"Attribute {attr}={expected}", f"actual='{actual}'", actual=actual, expected=expected)

    def run_baseline(self) -> List[CheckResult]:
        return [self.page_ready(), self.no_js_errors()]
