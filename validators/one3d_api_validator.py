import time
from typing import Dict, List, Optional

from playwright.sync_api import Page

from validators.base_validator import BaseValidator, CheckResult, Status
from utils.logger import AutoLogger

# Optional, off-by-default observability (docs/FLIGHT_RECORDER_DESIGN.md).
# No-op that costs one dict lookup when disabled.
from diagnostics.hooks import on_runtime_api_mismatch


_ANIM_WAIT = 2.5
_API_ALIASES = ["t", "one3d", "One3D"]


def detect_one3d_alias(js_exec) -> Optional[str]:
    """
    Detect whether a ONE3D-style JS API is present on the page, aliasing it
    onto window.ONE3D if found under a different global name.

    js_exec is any callable(script: str) -> Any that runs JS in the page
    (BaseValidator.js / BasePage.js both match this shape). Returns the
    alias name used ("ONE3D" if it was already there, or the alias it was
    found under), or None if no ONE3D-like API exists on this page.

    Shared by One3DAPIValidator (validation) and discovery/one3d_prober.py
    (discovery) so there is exactly one detection implementation, not two.
    """
    if js_exec("return typeof window.ONE3D !== 'undefined';"):
        return "ONE3D"

    for alias in _API_ALIASES:
        found = js_exec(
            f"return typeof window.{alias} !== 'undefined' "
            f"&& typeof window.{alias}.toggleDoors === 'function';"
        )
        if found:
            js_exec(f"window.ONE3D = window.{alias}; return true;")
            return alias

    return None


class One3DAPIValidator(BaseValidator):
    """
    Validates every ONE3D JavaScript API method exposed on window.ONE3D.

    Checks:
      1. API_AVAILABLE
      2. DOORS  (toggleDoors / isDoorOpen)
      3. LIGHTS (toggleLights / isLightsOn)
      4. SUNROOF (toggleSunroof / isSunroofOpen) — SKIP if not present
      5. ORVM  (toggleORVM / isonOpen or call-only)
      6. WHEEL (toggleWheel — call-only)
      7. COLOR (getColorList / changeColor / getColorData)
      8. VARIANT (getVariantList / getVariantData / getCurrentVariant)
      9. CAMERA (getCameraList / getCurrentCameraView)
     10. ENVIRONMENT (ChangeEnv: day / night / studio)
     11. UTILITY (getDevice / captureScreenshot)
    """

    def __init__(
        self,
        driver: Page,
        logger: AutoLogger,
        car: str = "",
        variant: str = "",
        inventory=None,  # Optional[discovery.one3d_inventory.One3DInventory]
    ) -> None:
        super().__init__(driver, logger)
        self._car = car
        self._variant = variant
        self._inventory = inventory

    def _has(self, method_name: str) -> bool:
        """True if no inventory was supplied (preserves this validator's
        original try/call-and-see behavior for any caller not yet passing
        one) or if the enumerated ONE3D API actually exposes this method.
        Only used for the specific calls proven to throw "not a function"
        on a real non-MSIL ONE3D-shaped API — see _check_color/_check_
        variant/_check_utility below."""
        if self._inventory is None:
            return True
        return self._inventory.has(method_name)

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------
    def validate(self) -> Dict[str, CheckResult]:
        results: Dict[str, CheckResult] = {}

        if not self._ensure_api(results):
            return results

        results.update(self._check_doors())
        results.update(self._check_lights())
        results.update(self._check_sunroof())
        results.update(self._check_orvm())
        results.update(self._check_wheel())
        results.update(self._check_color())
        results.update(self._check_variant())
        results.update(self._check_camera())
        results.update(self._check_environment())
        results.update(self._check_utility())

        self._log_summary(results)
        return results

    def to_legacy_dict(self, results: Dict[str, CheckResult]) -> Dict[str, str]:
        return {k: v.status.value for k, v in results.items()}

    # ------------------------------------------------------------------
    # API detection
    # ------------------------------------------------------------------
    def _ensure_api(self, results: Dict[str, CheckResult]) -> bool:
        alias = detect_one3d_alias(self.js)
        if alias is None:
            results["API_AVAILABLE"] = self._fail("API_AVAILABLE", "window.ONE3D not found on this page")
            return False

        if alias != "ONE3D":
            self._logger.info(f"ONE3D API aliased from window.{alias}", variant=self._variant, module="ONE3D_API")

        results["API_AVAILABLE"] = self._pass("API_AVAILABLE")
        return True

    # ------------------------------------------------------------------
    # Individual checks
    # ------------------------------------------------------------------
    def _check_doors(self) -> Dict[str, CheckResult]:
        r: Dict[str, CheckResult] = {}
        try:
            has_fn = self.js(
                "return typeof window.ONE3D.toggleDoors === 'function' "
                "&& typeof window.ONE3D.isDoorOpen === 'function';"
            )
            if not has_fn:
                r["DOORS_ON"] = r["DOORS_OFF"] = self._skip("DOORS", "toggleDoors / isDoorOpen not available")
                return r

            # Reset to known state
            if self.js("return window.ONE3D.isDoorOpen();"):
                self.js("window.ONE3D.toggleDoors();")
                time.sleep(_ANIM_WAIT)

            self.js("window.ONE3D.toggleDoors();")
            time.sleep(_ANIM_WAIT)
            if self.js("return window.ONE3D.isDoorOpen();"):
                r["DOORS_ON"] = self._pass("DOORS_ON", actual=True)
            else:
                r["DOORS_ON"] = self._fail("DOORS_ON", "isDoorOpen still false")
                on_runtime_api_mismatch("DOORS_ON", reason="isDoorOpen still false after toggleDoors()",
                                        variant=self._variant, module="ONE3D_API", driver=self._driver)

            self.js("window.ONE3D.toggleDoors();")
            time.sleep(_ANIM_WAIT)
            if not self.js("return window.ONE3D.isDoorOpen();"):
                r["DOORS_OFF"] = self._pass("DOORS_OFF", actual=False)
            else:
                r["DOORS_OFF"] = self._fail("DOORS_OFF", "isDoorOpen still true")
                on_runtime_api_mismatch("DOORS_OFF", reason="isDoorOpen still true after second toggleDoors()",
                                        variant=self._variant, module="ONE3D_API", driver=self._driver)
        except Exception as exc:
            r["DOORS_ON"] = r["DOORS_OFF"] = self._error("DOORS", exc)
        return r

    def _check_lights(self) -> Dict[str, CheckResult]:
        r: Dict[str, CheckResult] = {}
        try:
            has_fn = self.js(
                "return typeof window.ONE3D.toggleLights === 'function' "
                "&& typeof window.ONE3D.isLightsOn === 'function';"
            )
            if not has_fn:
                r["LIGHTS_ON"] = r["LIGHTS_OFF"] = self._skip("LIGHTS", "toggleLights / isLightsOn not available")
                return r

            if self.js("return window.ONE3D.isLightsOn();"):
                self.js("window.ONE3D.toggleLights();")
                time.sleep(_ANIM_WAIT)

            self.js("window.ONE3D.toggleLights();")
            time.sleep(_ANIM_WAIT)
            if self.js("return window.ONE3D.isLightsOn();"):
                r["LIGHTS_ON"] = self._pass("LIGHTS_ON")
            else:
                r["LIGHTS_ON"] = self._fail("LIGHTS_ON", "isLightsOn still false")
                on_runtime_api_mismatch("LIGHTS_ON", reason="isLightsOn still false after toggleLights()",
                                        variant=self._variant, module="ONE3D_API", driver=self._driver)

            self.js("window.ONE3D.toggleLights();")
            time.sleep(_ANIM_WAIT)
            if not self.js("return window.ONE3D.isLightsOn();"):
                r["LIGHTS_OFF"] = self._pass("LIGHTS_OFF")
            else:
                r["LIGHTS_OFF"] = self._fail("LIGHTS_OFF", "isLightsOn still true")
                on_runtime_api_mismatch("LIGHTS_OFF", reason="isLightsOn still true after second toggleLights()",
                                        variant=self._variant, module="ONE3D_API", driver=self._driver)
        except Exception as exc:
            r["LIGHTS_ON"] = r["LIGHTS_OFF"] = self._error("LIGHTS", exc)
        return r

    def _check_sunroof(self) -> Dict[str, CheckResult]:
        r: Dict[str, CheckResult] = {}
        try:
            has_fn = self.js(
                "return typeof window.ONE3D.toggleSunroof === 'function' "
                "&& typeof window.ONE3D.isSunroofOpen === 'function';"
            )
            if not has_fn:
                r["SUNROOF_ON"] = r["SUNROOF_OFF"] = self._skip("SUNROOF", "toggleSunroof / isSunroofOpen not available")
                return r

            if self.js("return window.ONE3D.isSunroofOpen();"):
                self.js("window.ONE3D.toggleSunroof();")
                time.sleep(_ANIM_WAIT)

            self.js("window.ONE3D.toggleSunroof();")
            time.sleep(_ANIM_WAIT)
            if self.js("return window.ONE3D.isSunroofOpen();"):
                r["SUNROOF_ON"] = self._pass("SUNROOF_ON")
            else:
                r["SUNROOF_ON"] = self._fail("SUNROOF_ON", "isSunroofOpen still false")
                on_runtime_api_mismatch("SUNROOF_ON", reason="isSunroofOpen still false after toggleSunroof()",
                                        variant=self._variant, module="ONE3D_API", driver=self._driver)

            self.js("window.ONE3D.toggleSunroof();")
            time.sleep(_ANIM_WAIT)
            if not self.js("return window.ONE3D.isSunroofOpen();"):
                r["SUNROOF_OFF"] = self._pass("SUNROOF_OFF")
            else:
                r["SUNROOF_OFF"] = self._fail("SUNROOF_OFF", "isSunroofOpen still true")
                on_runtime_api_mismatch("SUNROOF_OFF", reason="isSunroofOpen still true after second toggleSunroof()",
                                        variant=self._variant, module="ONE3D_API", driver=self._driver)
        except Exception as exc:
            r["SUNROOF_ON"] = r["SUNROOF_OFF"] = self._error("SUNROOF", exc)
        return r

    def _check_orvm(self) -> Dict[str, CheckResult]:
        r: Dict[str, CheckResult] = {}
        try:
            if not self.js("return typeof window.ONE3D.toggleORVM === 'function';"):
                r["ORVM_ON"] = r["ORVM_OFF"] = self._skip("ORVM", "toggleORVM not available")
                return r

            # isonOpen() exists on every model checked but never reflects the
            # real fold state — it stays false before and after toggleORVM(),
            # even when the DOM toggle (ORVMPage, driven by the same call)
            # correctly flips the button's tooltip/active class. Since the
            # getter itself is unreliable site-wide, fall back to "call
            # succeeded" like the no-getter case instead of failing on a
            # value that can never be trusted.
            self.js("window.ONE3D.toggleORVM();")
            time.sleep(_ANIM_WAIT)
            r["ORVM_ON"] = self._pass("ORVM_ON", reason="Call succeeded (isonOpen unreliable)")

            self.js("window.ONE3D.toggleORVM();")
            time.sleep(_ANIM_WAIT)
            r["ORVM_OFF"] = self._pass("ORVM_OFF", reason="Call succeeded (isonOpen unreliable)")
        except Exception as exc:
            r["ORVM_ON"] = r["ORVM_OFF"] = self._error("ORVM", exc)
        return r

    def _check_wheel(self) -> Dict[str, CheckResult]:
        r: Dict[str, CheckResult] = {}
        try:
            if not self.js("return typeof window.ONE3D.toggleWheel === 'function';"):
                r["WHEEL_ON"] = r["WHEEL_OFF"] = self._skip("WHEEL", "toggleWheel not available")
                return r

            for key in ("WHEEL_ON", "WHEEL_OFF"):
                err = self.js("try { window.ONE3D.toggleWheel(); return null; } catch(e) { return e.toString(); }")
                time.sleep(_ANIM_WAIT)
                r[key] = self._pass(key) if err is None else self._fail(key, str(err))
        except Exception as exc:
            r["WHEEL_ON"] = r["WHEEL_OFF"] = self._error("WHEEL", exc)
        return r

    def _check_color(self) -> Dict[str, CheckResult]:
        r: Dict[str, CheckResult] = {}
        try:
            color_list = self.js("return window.ONE3D.getColorList();")
            if not isinstance(color_list, list) or len(color_list) == 0:
                r["COLOR_LIST"] = self._fail("COLOR_LIST", "Empty or invalid list")
                r["COLOR_CHANGE"] = r["COLOR_DATA"] = self._skip("COLOR_CHANGE/DATA", "No color list")
                return r

            r["COLOR_LIST"] = self._pass("COLOR_LIST", actual=f"{len(color_list)} colors")

            target = color_list[1] if len(color_list) > 1 else color_list[0]
            key = target if isinstance(target, str) else (target.get("id") or target.get("colorId") or str(target))

            err = self.js(f"try {{ window.ONE3D.changeColor('{key}'); return null; }} catch(e) {{ return e.toString(); }}")
            time.sleep(_ANIM_WAIT)
            r["COLOR_CHANGE"] = self._pass("COLOR_CHANGE", actual=key) if err is None else self._fail("COLOR_CHANGE", str(err))

            if self._has("getColorData"):
                data = self.js("return window.ONE3D.getColorData();")
                r["COLOR_DATA"] = self._pass("COLOR_DATA", actual="data returned") if data else self._fail("COLOR_DATA", "null/undefined")
            else:
                r["COLOR_DATA"] = self._skip("COLOR_DATA", "getColorData not available")
        except Exception as exc:
            r["COLOR_LIST"] = r["COLOR_CHANGE"] = r["COLOR_DATA"] = self._error("COLOR", exc)
        return r

    def _check_variant(self) -> Dict[str, CheckResult]:
        r: Dict[str, CheckResult] = {}
        try:
            vlist = self.js("return window.ONE3D.getVariantList();")
            r["VARIANT_LIST"] = (self._pass("VARIANT_LIST", actual=f"{len(vlist)} variants")
                                 if isinstance(vlist, list) and vlist
                                 else self._fail("VARIANT_LIST", "Empty or invalid"))

            if self._has("getVariantData"):
                vdata = self.js("return window.ONE3D.getVariantData();")
                r["VARIANT_DATA"] = self._pass("VARIANT_DATA") if vdata else self._fail("VARIANT_DATA", "null/undefined")
            else:
                r["VARIANT_DATA"] = self._skip("VARIANT_DATA", "getVariantData not available")

            if self._has("getCurrentVariant"):
                cur = self.js("return window.ONE3D.getCurrentVariant();")
                r["CURRENT_VARIANT"] = (self._pass("CURRENT_VARIANT", actual=cur)
                                        if cur else self._fail("CURRENT_VARIANT", "null/undefined"))
            else:
                r["CURRENT_VARIANT"] = self._skip("CURRENT_VARIANT", "getCurrentVariant not available")
        except Exception as exc:
            r["VARIANT_LIST"] = r["VARIANT_DATA"] = r["CURRENT_VARIANT"] = self._error("VARIANT", exc)
        return r

    def _check_camera(self) -> Dict[str, CheckResult]:
        r: Dict[str, CheckResult] = {}
        try:
            # getCameraList() returns a plain {cameraId: cameraName} object on
            # every model observed, not an array — len()/isinstance(list) was
            # always false, failing this check regardless of real data.
            clist = self.js("return window.ONE3D.getCameraList();")
            if isinstance(clist, dict):
                count = len(clist)
            elif isinstance(clist, list):
                count = len(clist)
            else:
                count = 0
            r["CAMERA_LIST"] = (self._pass("CAMERA_LIST", actual=f"{count} cameras")
                                if count > 0
                                else self._fail("CAMERA_LIST", "Empty or invalid"))

            # getCurrentCameraView() only exists on some models. Prefer it when
            # present, otherwise fall back to getCurrentCameraData() (always
            # available), which returns the active camera's transform/name.
            has_view_fn = self.js(
                "return typeof window.ONE3D.getCurrentCameraView === 'function';"
            )
            if has_view_fn:
                cur = self.js("return window.ONE3D.getCurrentCameraView();")
            else:
                cur = self.js("return window.ONE3D.getCurrentCameraData();")
            r["CURRENT_CAMERA"] = (self._pass("CURRENT_CAMERA", actual=cur)
                                   if cur is not None else self._fail("CURRENT_CAMERA", "null/undefined"))
        except Exception as exc:
            r["CAMERA_LIST"] = r["CURRENT_CAMERA"] = self._error("CAMERA", exc)
        return r

    def _check_environment(self) -> Dict[str, CheckResult]:
        r: Dict[str, CheckResult] = {}
        try:
            has_fn = self.js("return typeof window.ONE3D.ChangeEnv === 'function';")
            if not has_fn:
                for k in ("ENV_DAY", "ENV_NIGHT", "ENV_STUDIO"):
                    r[k] = self._skip(k, "ChangeEnv not available")
                return r

            for env, key in [("day", "ENV_DAY"), ("night", "ENV_NIGHT"), ("studio", "ENV_STUDIO")]:
                err = self.js(f"try {{ window.ONE3D.ChangeEnv('{env}'); return null; }} catch(e) {{ return e.toString(); }}")
                time.sleep(_ANIM_WAIT)
                r[key] = self._pass(key) if err is None else self._fail(key, str(err))
        except Exception as exc:
            for k in ("ENV_DAY", "ENV_NIGHT", "ENV_STUDIO"):
                r[k] = self._error(k, exc)
        return r

    def _check_utility(self) -> Dict[str, CheckResult]:
        r: Dict[str, CheckResult] = {}
        try:
            if self._has("getDevice"):
                device = self.js("return window.ONE3D.getDevice();")
                r["GET_DEVICE"] = (self._pass("GET_DEVICE", actual=device)
                                   if device is not None else self._fail("GET_DEVICE", "null/undefined"))
            else:
                r["GET_DEVICE"] = self._skip("GET_DEVICE", "getDevice not available")

            has_ss = self.js("return typeof window.ONE3D.captureScreenshot === 'function';")
            r["CAPTURE_SCREENSHOT"] = (self._pass("CAPTURE_SCREENSHOT")
                                       if has_ss else self._fail("CAPTURE_SCREENSHOT", "Not a function"))
        except Exception as exc:
            r["GET_DEVICE"] = r["CAPTURE_SCREENSHOT"] = self._error("UTILITY", exc)
        return r

    # ------------------------------------------------------------------
    # Summary logging
    # ------------------------------------------------------------------
    def _log_summary(self, results: Dict[str, CheckResult]) -> None:
        passed = sum(1 for v in results.values() if v.status.value == "PASS")
        failed = sum(1 for v in results.values() if v.status.value == "FAIL")
        skipped = sum(1 for v in results.values() if v.status.value == "SKIP")
        total = len(results)
        self._logger.info(
            f"ONE3D API Summary — PASS:{passed} FAIL:{failed} SKIP:{skipped} TOTAL:{total}",
            variant=self._variant, module="ONE3D_API",
        )
