from typing import Callable, Optional

from playwright.sync_api import Page
from pages.base_page import BasePage
from pages._toggle_mixin import ToggleMixin
from utils.logger import AutoLogger


class WindowsPage(BasePage, ToggleMixin):
    """Validates window open/close toggle."""

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)

    _SELECTORS = [
        "button.interaction__windows-btn",       # Grand Vitara / Fronx
        "button.interaction__window-btn",         # singular form
        "button[class*='windows']",               # any class containing 'windows'
        "button[class*='window']",                # any class containing 'window'
        "[data-interaction='windows']",           # data-attribute variant
        "[data-action='toggle-windows']",
        ".windows-toggle",
        ".window-toggle",
    ]

    def validate(self, variant: str = "",
                 on_active: Optional[Callable[[], None]] = None) -> dict:
        return self.validate_toggle(
            module_name="WINDOWS",
            selector=self._SELECTORS,
            off_tooltip="Open Window",
            on_tooltip="Close Window",
            variant=variant,
            on_active=on_active,
        )
