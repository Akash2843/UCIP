"""
MCAP v2
pages/locators/__init__.py — Public surface of the locators sub-package.

Every CSS selector and XPath expression used by the Page Objects
is centralised here so that a single HTML change only requires
one file edit.

Full implementation: Phase 5 — Page Object Model (Base Page & Locators).
"""
from pages.locators.configurator_locators import ConfiguratorLocators

__all__ = ["ConfiguratorLocators"]
