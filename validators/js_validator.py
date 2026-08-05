from typing import List

from playwright.sync_api import Page

from validators.base_validator import BaseValidator, CheckResult
from utils.logger import AutoLogger


class JSValidator(BaseValidator):
    """Validates JavaScript API availability and return values."""

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)

    def function_exists(self, js_path: str) -> CheckResult:
        result = self.js(f"return typeof {js_path} === 'function';")
        if result:
            return self._pass(f"Function exists: {js_path}")
        return self._fail(f"Function exists: {js_path}", f"{js_path} is not a function")

    def call_no_exception(self, js_call: str, name: str = "") -> CheckResult:
        label = name or js_call[:60]
        result = self.js(f"try {{ {js_call}; return null; }} catch(e) {{ return e.toString(); }}")
        if result is None:
            return self._pass(f"No exception: {label}")
        return self._fail(f"No exception: {label}", result)

    def returns_truthy(self, js_call: str, name: str = "") -> CheckResult:
        label = name or js_call[:60]
        result = self.js(f"return {js_call};")
        if result:
            return self._pass(f"Returns truthy: {label}", actual=result)
        return self._fail(f"Returns truthy: {label}", f"returned={result}", actual=result)

    def returns_list(self, js_call: str, min_length: int = 1, name: str = "") -> CheckResult:
        label = name or js_call[:60]
        result = self.js(f"return {js_call};")
        if isinstance(result, list) and len(result) >= min_length:
            return self._pass(f"Returns list: {label}", actual=f"{len(result)} items")
        return self._fail(f"Returns list: {label}", f"got={type(result).__name__} len={len(result) if isinstance(result, list) else 'N/A'}")

    def boolean_cycles(self, enable_js: str, disable_js: str, getter_js: str, name: str) -> List[CheckResult]:
        """Call enable → assert true → call disable → assert false."""
        results = []

        # Enable
        self.js(enable_js)
        import time; time.sleep(2.5)
        val_on = self.js(f"return {getter_js};")
        if val_on:
            results.append(self._pass(f"{name} ON", actual=val_on))
        else:
            results.append(self._fail(f"{name} ON", f"getter returned {val_on}"))

        # Disable
        self.js(disable_js)
        time.sleep(2.5)
        val_off = self.js(f"return {getter_js};")
        if not val_off:
            results.append(self._pass(f"{name} OFF", actual=val_off))
        else:
            results.append(self._fail(f"{name} OFF", f"getter returned {val_off}"))

        return results
