"""
UCIP GUI
gui/panels/__init__.py — Public surface of the panels sub-package.

Each panel is a self-contained Tkinter/CustomTkinter widget wired into the
main AutomationApp window (gui/app.py) or one of the sidebar pages
(gui/pages/).
"""
from gui.panels.topbar_panel import TopbarPanel
from gui.panels.execution_panel import ExecutionPanel
from gui.panels.console_panel import ConsolePanel
from gui.panels.timeline_panel import TimelinePanel
from gui.panels.right_panel import RightPanel

__all__ = [
    "TopbarPanel",
    "ExecutionPanel",
    "ConsolePanel",
    "TimelinePanel",
    "RightPanel",
]
