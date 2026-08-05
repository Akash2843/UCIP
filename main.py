"""
UCIP — Universal Configurator Intelligence Platform (MCAP execution engine v2.0)
Entry point — launches the Tkinter GUI.
"""
import sys
import os

# Ensure project root is on PYTHONPATH so all imports resolve. Still
# required even with pyproject.toml present (Phase 7): this project is
# run from source, not pip-installed, so nothing else puts the project
# root on sys.path.
sys.path.insert(0, os.path.dirname(__file__))

from config.version import __version__
from gui.app import AutomationApp


def main() -> None:
    if "--version" in sys.argv:
        print(f"UCIP {__version__}")
        return
    app = AutomationApp()
    app.mainloop()


if __name__ == "__main__":
    main()
