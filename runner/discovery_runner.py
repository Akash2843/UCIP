"""
MCAP v2
runner/discovery_runner.py — Discovery-only session runner ("Discovery
Compare").

Everything else in runner/ ("Understand First -> Execute Second") always
takes the second step: TestRunner/ParallelRunner drive ExecutionEngine.run(),
which calls ExecutionEngine.understand() and then goes on to plan and
execute every discovered capability. This runner calls the exact same
understand() and then deliberately never takes that next step — no
ExecutionPlan, no plugin execution, no AI/RCA/Functional Outcome, no
validation report. It exists solely to answer "what does Discovery see on
this site right now", cheaply and repeatably, for the GUI's Discovery
Compare button (gui/pages/discovery_compare_page.py) to hand to
engines.baseline_comparison for a read-only diff against whatever was
previously saved.

Mirrors TestRunner's own browser lifecycle (BrowserManager.create_driver()
in a try/finally that always quits the driver) exactly, so a Discovery
Compare click has the identical create/teardown discipline a Full
Validation run already has — just stopping one step earlier.
"""
from __future__ import annotations

from typing import Callable, Optional

from config.settings import Settings
from discovery.blueprint import WebsiteBlueprint
from runner.browser_manager import BrowserManager
from runner.execution_engine import ExecutionEngine
from utils.logger import AutoLogger


class DiscoveryRunner:
    """Opens the configurator, runs ONLY discovery (ExecutionEngine.
    understand(discovery_only=True), which itself is only ever
    discovery.analyzer.analyze() plus the variant-selection picker
    discovery needs), and returns the resulting WebsiteBlueprint.

    Never constructs a discovery.capability_engine ExecutionPlan, never
    calls ExecutionEngine.run(), never touches a validator/plugin/AI/RCA/
    Functional Outcome, and never computes PASS/FAIL — there is nothing
    here for any of those to consume. A site that fails to load (the same
    hard failure ExecutionEngine.understand() already reports as None)
    yields last_blueprint=None, never a fabricated empty blueprint.
    """

    def __init__(
        self,
        logger: AutoLogger,
        completion_callback: Optional[Callable[[Optional[WebsiteBlueprint]], None]] = None,
        settings: Optional[Settings] = None,
    ) -> None:
        self._logger = logger
        self._completion = completion_callback
        self._cfg = settings or Settings()
        self._browser_mgr = BrowserManager(logger, settings=self._cfg)
        self.last_blueprint: Optional[WebsiteBlueprint] = None

    # ── Public execution API ──────────────────────────────────────────────
    def run(self, url: Optional[str] = None) -> Optional[WebsiteBlueprint]:
        """Spin up one Chrome, run Discovery only at `url` (or the
        configured default), close the browser, and return the
        WebsiteBlueprint (None if the site never loaded)."""
        BrowserManager.reset_id_counter()
        driver = None
        blueprint: Optional[WebsiteBlueprint] = None

        try:
            driver, browser_id = self._browser_mgr.create_driver("DiscoveryCompare")
            self._logger.set_context(browser_id=browser_id)

            engine = ExecutionEngine(
                driver=driver,
                logger=self._logger,
                browser_id=browser_id,
                settings=self._cfg,
            )
            understood = engine.understand(url, discovery_only=True)
            if understood is not None:
                blueprint, _vp = understood

        except Exception as exc:
            self._logger.critical(f"DiscoveryRunner fatal: {exc}")
        finally:
            if driver:
                self._browser_mgr.quit_driver(
                    driver,
                    label="DiscoveryCompare",
                    browser_id=browser_id,
                )
            self._logger.clear_context()

        self.last_blueprint = blueprint
        if self._completion:
            try:
                self._completion(blueprint)
            except Exception:
                pass
        return blueprint
