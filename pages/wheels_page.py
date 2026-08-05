from typing import Callable, Optional

from playwright.sync_api import Page
from pages.base_page import BasePage
from pages._toggle_mixin import ToggleMixin
from utils.logger import AutoLogger


class WheelsPage(BasePage, ToggleMixin):
    """Validates wheel spin/stop toggle."""

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)

    def validate(self, variant: str = "",
                 on_active: Optional[Callable[[], None]] = None) -> dict:
        return self.validate_toggle(
            module_name="WHEELS",
            selector="button.interaction__wheels-btn",
            off_tooltip="Turn Wheel",
            on_tooltip="Align Wheel",
            variant=variant,
            on_active=on_active,
        )
