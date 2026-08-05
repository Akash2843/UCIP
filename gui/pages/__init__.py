"""
UCIP GUI
gui/pages/__init__.py — Sidebar-navigated pages of the main workspace.
"""
from gui.pages.dashboard_page import DashboardPage
from gui.pages.run_page import RunPage
from gui.pages.reports_page import ReportsPage
from gui.pages.settings_page import SettingsPage

__all__ = ["DashboardPage", "RunPage", "ReportsPage", "SettingsPage"]
