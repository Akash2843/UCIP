import time
from typing import Dict, List, Optional

from playwright.sync_api import Page

from pages.base_page import BasePage
from utils.logger import AutoLogger


class ViewPage(BasePage):
    """Handles camera view switching — Front, Rear, Left, Right, Top."""

    # Default view config, used when discovery didn't supply a better one.
    # Instance attribute (not a module constant) so ViewsPlugin can override
    # it per-component from discovery.blueprint.Component.selectors, the same
    # way ColorsPlugin/EnvironmentPlugin override their page's constants.
    _VIEW_CONFIGS = [
        {"name": "Front", "css": "button[data-view='front'], button.view-front, [data-camera='front']"},
        {"name": "Rear",  "css": "button[data-view='rear'],  button.view-rear,  [data-camera='rear']"},
        {"name": "Left",  "css": "button[data-view='left'],  button.view-left,  [data-camera='left']"},
        {"name": "Right", "css": "button[data-view='right'], button.view-right, [data-camera='right']"},
        {"name": "Top",   "css": "button[data-view='top'],   button.view-top,   [data-camera='top']"},
    ]

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)

    def switch_to_view(self, view_name: str, css_selector: str, variant: str = "") -> Optional[bool]:
        el = self.find(css_selector)
        if not el:
            return None
        if not el.is_visible():
            return None
        self.js_scroll_to_and_click(el)
        self.pause_animation()
        self._logger.pass_(f"View={view_name}", variant=variant, module="VIEW")
        return True

    def validate_all_views(self, variant: str = "") -> Dict[str, str]:
        """Click each discrete camera-view button, if the configurator has any.

        This ONE3D-based configurator (every Nexa/Arena model checked) exposes
        no dedicated Front/Rear/Left/Right/Top buttons — the 3D view is
        orbit-drag only, with a single "Home view" reset button. Rather than
        log 5 misleading "button not found" warnings every run, probe once
        and report a single clear SKIP when none of the views exist; only
        fall back to per-view attempts if a future template adds them.
        """
        results: Dict[str, str] = {}
        any_present = any(self.find(view["css"]) for view in self._VIEW_CONFIGS)

        if not any_present:
            self._logger.skip(
                "VIEWS",
                "No discrete Front/Rear/Left/Right/Top controls on this configurator "
                "(camera is orbit-drag only)",
                variant=variant, module="VIEW",
            )
            return {view["name"]: "SKIP" for view in self._VIEW_CONFIGS}

        for view in self._VIEW_CONFIGS:
            result = self.switch_to_view(view["name"], view["css"], variant)
            if result:
                results[view["name"]] = "PASS"
            else:
                self._logger.fail(f"View={view['name']}", "Button not found", variant=variant, module="VIEW")
                results[view["name"]] = "FAIL"
        return results
