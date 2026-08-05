import time
from typing import List, Optional, Tuple

from playwright.sync_api import (
    ElementHandle,
    Error as PlaywrightError,
    Page,
    TimeoutError as PlaywrightTimeoutError,
)

from config.settings import Settings
from utils.logger import AutoLogger
from utils.waits import SmartWait
from utils.screenshot import ScreenshotCapture


class BasePage:
    """Base page object. All page classes extend this."""

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        self._driver = driver
        self._logger = logger
        self._cfg = Settings()
        self._wait = SmartWait(driver, self._cfg.timeout)
        self._screenshot = ScreenshotCapture(driver)

    # ------------------------------------------------------------------
    # JS execution helpers
    # ------------------------------------------------------------------
    def js(self, script: str, *args) -> any:
        try:
            if not args:
                return self._driver.evaluate(script)
            arg = args[0] if len(args) == 1 else list(args)
            return self._driver.evaluate(script, arg)
        except PlaywrightError as exc:
            self._logger.warning(f"JS Error: {exc}")
            return None

    def js_click(self, element: ElementHandle) -> None:
        self.js("(el) => el.click()", element)

    def js_scroll_to(self, element: ElementHandle) -> None:
        self.js("(el) => el.scrollIntoView({block: 'center'})", element)

    def js_scroll_to_and_click(self, element: ElementHandle) -> None:
        self.js_scroll_to(element)
        time.sleep(0.4)
        self.js_click(element)

    # ------------------------------------------------------------------
    # Element finders
    # ------------------------------------------------------------------
    def find(self, css: str) -> Optional[ElementHandle]:
        return self._driver.query_selector(css)

    def find_all(self, css: str) -> List[ElementHandle]:
        return self._driver.query_selector_all(css)

    def find_xpath(self, xpath: str) -> Optional[ElementHandle]:
        return self._driver.query_selector(f"xpath={xpath}")

    def find_all_xpath(self, xpath: str) -> List[ElementHandle]:
        return self._driver.query_selector_all(f"xpath={xpath}")

    def wait_for(self, css: str, timeout: Optional[int] = None) -> Optional[ElementHandle]:
        try:
            return self._wait.for_clickable(css, timeout)
        except PlaywrightTimeoutError:
            return None

    def wait_visible(self, css: str, timeout: Optional[int] = None) -> Optional[ElementHandle]:
        try:
            return self._wait.for_visibility(css, timeout)
        except PlaywrightTimeoutError:
            return None

    # ------------------------------------------------------------------
    # Interaction helpers
    # ------------------------------------------------------------------
    def safe_click(self, element: ElementHandle) -> bool:
        """Click with fallback to JS click on intercept."""
        try:
            element.click()
            return True
        except PlaywrightTimeoutError:
            # Playwright's click() times out (rather than raising a distinct
            # "intercepted" error) when another element blocks the target's
            # actionability check — the same real-world scenario Selenium
            # surfaced as ElementClickInterceptedException.
            self.js_click(element)
            return True
        except PlaywrightError:
            return False

    def pause(self, seconds: float) -> None:
        self._wait.pause(seconds)

    def pause_animation(self) -> None:
        self._wait.pause(self._cfg.animation_wait)

    # ------------------------------------------------------------------
    # Image validation
    # ------------------------------------------------------------------
    def validate_image_element(self, img: ElementHandle) -> Tuple[bool, str]:
        """Validate a single, already-resolved <img> element: visible,
        loaded, not broken, not a placeholder pixel. Handles a common
        custom lazy-loading convention (data-src/data-lazy-src) by forcing
        the real src and re-checking once.

        Shared by every page that validates thumbnail/image content
        (Medium — duplicate image-validation logic, 2026-08): originally
        written independently, byte-for-byte identical, in
        pages/accessories_page.py::_validate_thumbnail() and
        pages/compare_page.py::_validate_img() — promoted here, unchanged,
        once both needed the identical logic. Callers that need to find
        the <img> first (e.g. from a container element) keep doing that
        themselves and pass the resolved element in here.

        Returns (passed, reason); reason is "" on success. Never raises —
        a PlaywrightError degrades to "Missing Image", any other
        exception to "Image Not Loaded"."""
        try:
            self.js_scroll_to(img)
            time.sleep(1.5)

            if not img.is_visible():
                return False, "Image Not Visible"

            result = self.js(
                "(el) => ({"
                "  complete: el.complete,"
                "  naturalWidth: el.naturalWidth,"
                "  naturalHeight: el.naturalHeight"
                "})",
                img,
            )

            if not result:
                return False, "Image Not Loaded"

            # Handle custom lazy-loading: if still unloaded, try data-src
            if not result.get("complete", False) or result.get("naturalWidth", 0) <= 0:
                data_src = self.js(
                    "(el) => el.getAttribute('data-src')"
                    " || el.getAttribute('data-lazy-src') || ''",
                    img,
                )
                if data_src:
                    self.js("([el, newSrc]) => { el.src = newSrc; }", img, data_src)
                    time.sleep(1.5)
                    result = self.js(
                        "(el) => ({"
                        "  complete: el.complete,"
                        "  naturalWidth: el.naturalWidth,"
                        "  naturalHeight: el.naturalHeight"
                        "})",
                        img,
                    ) or result

            if not result.get("complete", False):
                return False, "Image Not Loaded"

            nat_w = result.get("naturalWidth", 0)
            nat_h = result.get("naturalHeight", 0)

            if nat_w <= 0 or nat_h <= 0:
                return False, "Broken Image"

            # Detect 1×1 pixel placeholder (transparent GIF / tracking pixel)
            if nat_w <= 1 and nat_h <= 1:
                return False, "Placeholder Image"

            return True, ""

        except PlaywrightError:
            return False, "Missing Image"
        except Exception:
            return False, "Image Not Loaded"

    # ------------------------------------------------------------------
    # Browser console errors
    # ------------------------------------------------------------------
    def get_js_errors(self) -> List[dict]:
        try:
            logs = getattr(self._driver, "_ucip_console_log", [])
            return [e for e in logs if e.get("level") in ("SEVERE", "ERROR")]
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Page readiness
    # ------------------------------------------------------------------
    def wait_page_ready(self, timeout: Optional[int] = None) -> bool:
        return self._wait.for_page_ready(timeout)

    def get_url(self) -> str:
        return self._driver.url

    def get_title(self) -> str:
        return self._driver.title()
