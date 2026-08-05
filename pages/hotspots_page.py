from typing import Callable, Optional

from playwright.sync_api import Page
from pages.base_page import BasePage
from pages._toggle_mixin import ToggleMixin
from utils.logger import AutoLogger


class HotspotsPage(BasePage, ToggleMixin):
    """Validates hotspot panel toggle."""

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)

    def validate(self, variant: str = "",
                 on_active: Optional[Callable[[], None]] = None) -> dict:
        return self.validate_toggle(
            module_name="HOTSPOT",
            selector="button.interaction__hotspot-btn",
            off_tooltip="Hotspot ON/OFF",
            on_tooltip="Hotspot ON/OFF",
            variant=variant,
            hotspot_mode=True,
            on_active=on_active,
        )
