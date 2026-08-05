from typing import Callable, Optional

from playwright.sync_api import Page
from pages.base_page import BasePage
from pages._toggle_mixin import ToggleMixin
from utils.logger import AutoLogger


class LightsPage(BasePage, ToggleMixin):
    """Validates headlight toggle."""

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)

    def validate(self, variant: str = "",
                 on_active: Optional[Callable[[], None]] = None) -> dict:
        return self.validate_toggle(
            module_name="LIGHTS",
            selector="button.interaction__lights-btn",
            off_tooltip="Turn On Lights",
            on_tooltip="Turn Off Lights",
            variant=variant,
            on_active=on_active,
        )
