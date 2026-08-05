from typing import Callable, Optional

from playwright.sync_api import Page
from pages.base_page import BasePage
from pages._toggle_mixin import ToggleMixin
from utils.logger import AutoLogger


class ORVMPage(BasePage, ToggleMixin):
    """Validates ORVM fold/unfold toggle."""

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)

    _SELECTORS = [
        "button.interaction__orvms-btn",
        "button.interaction__orvm-btn",
        "button[class*='orvm']",
        "button[class*='mirror']",
        "[data-interaction='orvms']",
        "[data-action='toggle-orvms']",
        ".orvm-toggle",
    ]

    def validate(self, variant: str = "",
                 on_active: Optional[Callable[[], None]] = None) -> dict:
        return self.validate_toggle(
            module_name="ORVM",
            selector=self._SELECTORS,
            off_tooltip="Close Orvm",
            on_tooltip="Open Orvm",
            variant=variant,
            on_active=on_active,
        )
