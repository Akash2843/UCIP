import time
from typing import Dict, List, Optional

from playwright.sync_api import (
    ElementHandle,
    Error as PlaywrightError,
    Page,
    TimeoutError as PlaywrightTimeoutError,
)

from pages.base_page import BasePage
from utils.logger import AutoLogger


class ColorPage(BasePage):
    """Handles color panel — expand, select each color, verify DOM update."""

    _EXPAND_ARROW   = ".color__selector .arrow-icon"
    _COLOR_RADIO    = "label.color-radio"
    _COLOR_INPUT    = "input[name='carColor']"
    _SELECTED_NAME  = ".selected-color-name"
    _COLLAPSE_BTN   = "button.down-arrow-btn"

    # Ordered list of attributes to try when reading a color's name from an input element.
    _NAME_ATTRS = ["data-color", "value", "aria-label", "title", "id"]

    # Held after each color validates so the 3D texture swap actually
    # finishes on screen — the DOM attribute we validate against updates
    # far faster than the visible render, so without this the panel steps
    # through every color in under a second, faster than a human (or the
    # model) can register the change.
    _COLOR_DWELL_SECONDS = 1.5

    # collapse_panel()'s poll window for the "did it actually collapse" check.
    _COLLAPSE_CONFIRM_TIMEOUT = 5

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)

    # ------------------------------------------------------------------
    # Panel open / close
    # ------------------------------------------------------------------
    def expand_panel(self, variant: str = "") -> bool:
        el = self.wait_for(self._EXPAND_ARROW)
        if not el:
            self._logger.error("Color expand arrow not found", variant=variant, module="COLOR")
            return False
        self.js_click(el)
        # Wait explicitly for at least one color label to appear in the DOM.
        if not self._wait_for_color_elements(variant=variant):
            self._logger.error(
                "Color panel expanded but no color elements appeared",
                variant=variant, module="COLOR",
            )
            return False
        self._logger.info("Color panel expanded", variant=variant, module="COLOR")
        return True

    def collapse_panel(self) -> bool:
        """Collapse the color panel, verifying the color controls actually
        stop being visible rather than assuming success from a single
        click plus a fixed sleep (the previous behavior — confirmed root
        cause of the shared overlay_guard "New panel opened by a probe
        click could not be closed" warning for this module: a site whose
        collapse leaves the controls in the DOM but visually clipped
        would report success here every time regardless). Never raises."""
        self.js("""
            () => {
                const btn = document.querySelector('button.down-arrow-btn');
                if (btn) { btn.click(); return true; }
                return false;
            }
        """)

        def _collapsed(driver) -> bool:
            radios = driver.query_selector_all(self._COLOR_RADIO)
            return not any(r.is_visible() for r in radios)

        try:
            self._wait.for_custom(_collapsed, timeout=self._COLLAPSE_CONFIRM_TIMEOUT)
            return True
        except PlaywrightTimeoutError:
            self._logger.warning(
                "Color panel did not visibly collapse after clicking the "
                "collapse control — later steps may run behind it",
                module="COLOR",
            )
            return False

    # ------------------------------------------------------------------
    # Color discovery
    # ------------------------------------------------------------------
    def discover_colors(self, variant: str = "") -> List[str]:
        """
        Return unique color names in display order.

        Strategy:
        1. Re-fetch label elements fresh (avoids stale refs from panel open).
        2. For each label try to read the nested radio input using multiple
           attribute fallbacks, then fall back to the label's own visible text.
        3. Deduplicate while preserving insertion order.
        """
        names: List[str] = []
        seen: set = set()

        labels = self._fetch_color_labels()
        self._logger.info(
            f"Raw color elements found: {len(labels)}", variant=variant, module="COLOR"
        )

        for idx, label in enumerate(labels):
            name = self._read_color_name(label, idx, variant)
            if name and name not in seen:
                seen.add(name)
                names.append(name)

        self._logger.info(
            f"Unique colors ({len(names)}): {names}", variant=variant, module="COLOR"
        )
        return names

    # ------------------------------------------------------------------
    # Color selection
    # ------------------------------------------------------------------
    def select_color(self, color_name: str, variant: str = "") -> bool:
        """
        Click the radio for the given color_name.

        Attempts up to 3 times to handle stale elements and intercepted clicks.
        Falls back to alternative locator strategy on each retry.
        """
        self._logger.info(
            f"Selecting color: {color_name}", variant=variant, module="COLOR"
        )
        for attempt in range(1, 4):
            try:
                radio = self._locate_radio_for_color(color_name)
                if radio is None:
                    self._logger.warning(
                        f"Radio for '{color_name}' not found (attempt {attempt})",
                        variant=variant, module="COLOR",
                    )
                    time.sleep(1)
                    continue
                self.js_scroll_to(radio)
                self.js_click(radio)
                return True
            except PlaywrightError:
                self._logger.warning(
                    f"Stale element selecting '{color_name}' (attempt {attempt}), retrying",
                    variant=variant, module="COLOR",
                )
                time.sleep(1)
            except PlaywrightTimeoutError:
                # Playwright's click() times out (rather than raising a distinct
                # "intercepted" error) when another element blocks the target's
                # actionability check — the same real-world scenario Selenium
                # surfaced as ElementClickInterceptedException. Unreachable via
                # js_click() (a raw JS-context click bypasses actionability
                # checks entirely), same as before this migration — kept for
                # structural parity, not deleted as a cleanup.
                self._logger.warning(
                    f"Click intercepted for '{color_name}' (attempt {attempt}), retrying via JS",
                    variant=variant, module="COLOR",
                )
                time.sleep(0.5)
            except Exception as exc:
                self._logger.error(
                    f"Cannot select color '{color_name}' (attempt {attempt}): {exc}",
                    variant=variant, module="COLOR",
                )
                time.sleep(1)

        self._logger.error(
            f"Failed to select color '{color_name}' after 3 attempts",
            variant=variant, module="COLOR",
        )
        return False

    # ------------------------------------------------------------------
    # Active color reading
    # ------------------------------------------------------------------
    def get_selected_color_name(self) -> str:
        """Read the currently displayed selected-color label text."""
        el = self.find(self._SELECTED_NAME)
        return (el.text_content() or "").strip() if el else ""

    def get_active_color_from_dom(self) -> str:
        """
        Read the active/checked color directly from the DOM as a secondary source.
        Tries the checked radio's attributes in the same fallback order as discovery.

        Uses self._COLOR_INPUT / self._NAME_ATTRS (overridable by discovery via
        ColorsPlugin) rather than a hardcoded selector, so a discovery-supplied
        override actually takes effect here too.
        """
        result = self.js(
            """
            ([colorInputSelector, nameAttrs]) => {
                const radio = document.querySelector(colorInputSelector + ':checked');
                if (!radio) return '';
                for (const attr of nameAttrs) {
                    const v = radio.getAttribute(attr);
                    if (v && v.trim()) return v.trim();
                }
                return '';
            }
            """,
            self._COLOR_INPUT, self._NAME_ATTRS,
        )
        return (result or "").strip()

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------
    def validate_color(self, color_name: str, variant: str = "") -> bool:
        """
        Compare expected color_name against what the DOM reports as selected.

        Waits up to 5 seconds for the DOM to reflect the expected color before
        declaring a failure, then cross-checks with the checked radio attribute.
        """
        # Wait for the selected-color-name element to show the expected value.
        matched = self._wait_for_selected_color(color_name, timeout=5)

        selected_text = self.get_selected_color_name()
        active_attr   = self.get_active_color_from_dom()

        self._logger.info(
            f"Selected color text='{selected_text}'  active attr='{active_attr}'",
            variant=variant, module="COLOR",
        )

        # Accept a match on either the display text OR the DOM attribute value.
        if matched or self._names_match(selected_text, color_name) or self._names_match(active_attr, color_name):
            self._logger.pass_(
                f"Color={color_name}  display='{selected_text}'",
                variant=variant, module="COLOR",
            )
            return True

        self._logger.fail(
            f"Color={color_name}",
            f"Expected='{color_name}'  display='{selected_text}'  attr='{active_attr}'",
            variant=variant, module="COLOR",
        )
        return False

    # ------------------------------------------------------------------
    # Orchestration
    # ------------------------------------------------------------------
    def validate_all_colors(self, variant: str = "") -> Dict[str, bool]:
        results: Dict[str, bool] = {}

        if not self.expand_panel(variant):
            return results

        colors = self.discover_colors(variant)
        self._logger.info(
            f"Colors to validate ({len(colors)}): {colors}",
            variant=variant, module="COLOR",
        )

        for color in colors:
            clicked = self.select_color(color, variant)
            if clicked:
                # Re-fetch color list after each click so stale references don't
                # affect subsequent iterations.
                time.sleep(0.5)
                results[color] = self.validate_color(color, variant)
                time.sleep(self._COLOR_DWELL_SECONDS)
            else:
                results[color] = False

        self.collapse_panel()
        return results

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------
    def _wait_for_color_elements(self, timeout: int = 10, variant: str = "") -> bool:
        """Block until at least one color label is visible in the DOM."""
        try:
            self._wait.for_element_count(self._COLOR_RADIO, 1)
            return True
        except PlaywrightTimeoutError:
            return False

    def _fetch_color_labels(self) -> List[ElementHandle]:
        """Re-fetch all color label elements fresh to avoid stale refs."""
        try:
            return self.find_all(self._COLOR_RADIO)
        except Exception:
            return []

    def _read_color_name(
        self, label: ElementHandle, idx: int, variant: str = ""
    ) -> str:
        """
        Extract a color name from a label element.

        Priority:
        1. Attributes on the nested radio input (data-color, value, aria-label, title, id)
        2. aria-label or title on the label itself
        3. Visible text of the label
        """
        # Try nested radio input attributes first.
        for attempt in range(2):
            try:
                radio: Optional[ElementHandle] = None
                try:
                    radio = label.query_selector(self._COLOR_INPUT)
                except PlaywrightError:
                    radio = None

                if radio is not None:
                    for attr in self._NAME_ATTRS:
                        try:
                            val = (radio.get_attribute(attr) or "").strip()
                            if val:
                                return val
                        except PlaywrightError:
                            break  # radio went stale; fall through to label attrs

                # Fall back to the label element's own attributes.
                for attr in ("aria-label", "title", "data-color"):
                    try:
                        val = (label.get_attribute(attr) or "").strip()
                        if val:
                            return val
                    except PlaywrightError:
                        break

                # Last resort: visible text of the label.
                try:
                    text = (label.text_content() or "").strip()
                    if text:
                        return text
                except PlaywrightError:
                    pass

                return ""

            except PlaywrightError:
                # Whole label went stale; re-fetch and retry once.
                if attempt == 0:
                    labels = self._fetch_color_labels()
                    if idx < len(labels):
                        label = labels[idx]
                    else:
                        return ""
                else:
                    return ""
        return ""

    def _locate_radio_for_color(self, color_name: str) -> Optional[ElementHandle]:
        """
        Locate the radio input for a given color_name.

        Tries several CSS selectors before giving up, so a missing data-color
        attribute does not immediately cause a failure. Built from
        self._COLOR_INPUT (overridable by discovery via ColorsPlugin) instead
        of a hardcoded base selector.
        """
        selectors = [
            f"{self._COLOR_INPUT}[data-color='{color_name}']",
            f"{self._COLOR_INPUT}[value='{color_name}']",
            f"{self._COLOR_INPUT}[aria-label='{color_name}']",
            f"{self._COLOR_INPUT}[title='{color_name}']",
        ]
        for sel in selectors:
            try:
                el = self.find(sel)
                if el:
                    return el
            except PlaywrightError:
                continue

        # Final fallback: scan all color labels and match by discovered name.
        labels = self._fetch_color_labels()
        for idx, label in enumerate(labels):
            name = self._read_color_name(label, idx)
            if self._names_match(name, color_name):
                try:
                    radio = label.query_selector(self._COLOR_INPUT)
                    if radio is not None:
                        return radio
                except PlaywrightError:
                    pass
                try:
                    return label  # click the label directly if input not found
                except Exception:
                    continue
        return None

    def _wait_for_selected_color(self, expected: str, timeout: int = 5) -> bool:
        """
        Wait until .selected-color-name text or checked radio attribute
        matches the expected color name.
        """
        def _condition(driver):
            # Check visible text element.
            try:
                el = driver.query_selector(self._SELECTED_NAME)
                if el is not None:
                    text = (el.text_content() or "").strip()
                    if self._names_match(text, expected):
                        return True
            except PlaywrightError:
                pass

            # Check checked radio attribute — built from self._COLOR_INPUT /
            # self._NAME_ATTRS (overridable by discovery via ColorsPlugin)
            # instead of a hardcoded selector/attribute list.
            try:
                result = self.js(
                    """
                    ([colorInputSelector, nameAttrs]) => {
                        const radio = document.querySelector(colorInputSelector + ':checked');
                        if (!radio) return '';
                        for (const attr of nameAttrs) {
                            const v = radio.getAttribute(attr);
                            if (v && v.trim()) return v.trim();
                        }
                        return '';
                    }
                    """,
                    self._COLOR_INPUT, self._NAME_ATTRS,
                )
                if result and self._names_match(result.strip(), expected):
                    return True
            except Exception:
                pass

            return False

        try:
            self._wait.for_custom(_condition, timeout=timeout)
            return True
        except PlaywrightTimeoutError:
            return False

    @staticmethod
    def _names_match(a: str, b: str) -> bool:
        """
        Fuzzy comparison: normalize to lowercase, strip spaces and hyphens.
        Handles slug vs display-name mismatches (e.g. 'grandeur-grey' == 'Grandeur Grey').
        """
        def _normalize(s: str) -> str:
            return s.lower().replace("-", " ").replace("_", " ").strip()

        return bool(a) and bool(b) and _normalize(a) == _normalize(b)
