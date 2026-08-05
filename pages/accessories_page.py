import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from playwright.sync_api import (
    ElementHandle,
    Error as PlaywrightError,
    Page,
    TimeoutError as PlaywrightTimeoutError,
)

from diagnostics import console_harvester
from engines.functional_outcome.oracles import accessory_conflict_crosscheck
from pages.base_page import BasePage
from utils.logger import AutoLogger


class AccessoriesPage(BasePage):
    """Handles accessories panel — load-more pagination, add/remove each item."""

    _EXPAND_BTN = "button.accessories__expand-icon"
    _ITEM = ".accessory-item"
    _HEADING = ".accessory-heading"
    _PRICE = ".accessory-price"
    _ADD_BTN = "button.accessory-action"
    _COUNT_MINUS = "button.count-action"
    _LOAD_MORE = "button.load-more-button"

    # Extend-only patience for a slow attach animation (Universal
    # Verification fix): ONE3D's addAccessory() only mutates
    # getAddedAccList() inside the playFTF attach-animation's completion
    # callback — an async delay the fixed post-click sleep below can lose
    # the race against on a slow animation (see docs/ONE3D_API_INVENTORY.md).
    # This NEVER shortens that sleep; it only polls a little longer, and
    # only when growth hasn't appeared yet by the time the sleep ends.
    # _settle_added_list() below polls via SmartWait.for_custom() (the
    # same shared, stop-aware condition-poll primitive already used
    # elsewhere in this file — for_canvas_stable, for_element_count) —
    # this is the DEADLINE that primitive polls against, not a bespoke
    # sleep interval of this method's own.
    #
    # Widened 4.0 -> 8.0 (camera preview investigation, 2026-08): live
    # instrumentation — wrapping window.ONE3D.addAccessory itself to log
    # every real call's resolve/reject timing during an actual accessories
    # run — proved the site's own click handler ALWAYS calls
    # addAccessory(partId) twice per click (an immediate, expected-reject
    # first call, then the real call that actually mutates
    # getAddedAccList()); the second call resolved 1.7-2.2s after the
    # click in an isolated run, comfortably inside the OLD 2s sleep + 4s
    # poll = 6s total budget. But under a full validation pass's extra
    # concurrent load (FOVE captures, console harvesting, screenshot I/O,
    # WebGL rendering all competing for the same event loop), that same
    # internal resolution measurably stretched past 6s for a growing
    # fraction of items as the run progressed — exactly the "works for
    # some accessories, not others, gets worse later in the run" pattern
    # reported. This is a genuine settle-time widening for a real,
    # measured internal delay under load, never a masked failure: an
    # accessory that still hasn't grown after the FULL widened budget is
    # still correctly reported as scene_confirmed_add=False.
    _SCENE_SETTLE_EXTRA_WAIT = 8.0

    # Ground-truth scene check: ONE3D.getAddedAccList() returns the mesh
    # names actually attached in the 3D scene. A DOM click can "succeed"
    # (button swaps, no exception) while the scene never attaches the
    # mesh — this reads the runtime API directly instead of trusting the
    # DOM alone. Returns null (never throws) when the API/method isn't on
    # this page, so callers must treat None as "unknown", never "empty".
    _GET_ADDED_ACC_LIST_JS = (
        "() => {"
        " try {"
        "  if (typeof window.ONE3D === 'undefined'"
        "      || typeof window.ONE3D.getAddedAccList !== 'function') return null;"
        "  var l = window.ONE3D.getAddedAccList();"
        "  return Array.isArray(l) ? l : null;"
        " } catch (e) { return null; }"
        "}"
    )

    # Native accessory-presentation enhancement (accessories-only, off by
    # default — see accessories.camera_alignment_enabled in config.json).
    # Live-confirmed on the real e-vitara site (2026-07-19): getAccData()
    # returns a static per-session catalog keyed by part number, each
    # entry shaped {"mesh": <str>, "camera": <named preset str>,
    # "variant": [...]}. Never throws — returns null so callers treat
    # "unavailable" as "no evidence for this accessory", never a guessed
    # fallback.
    _GET_ACC_DATA_JS = (
        "() => {"
        " try {"
        "  if (typeof window.ONE3D === 'undefined'"
        "      || typeof window.ONE3D.getAccData !== 'function') return null;"
        "  var d = window.ONE3D.getAccData();"
        "  return (d && typeof d === 'object') ? d : null;"
        " } catch (e) { return null; }"
        "}"
    )

    # setAccessorieCamera(partId) is the SAME native mechanism the
    # production site's own accessory-focus interaction uses — instrumented
    # live (2026-07-20) to confirm it does more than move the camera: it
    # internally resolves and applies whatever door/panel state, hide/show
    # groups, and camera position the engine's own catalog dictates for
    # that specific part, entirely data-driven by ONE3D itself. Confirmed
    # via real screenshot comparison to reproduce the native presentation
    # for accessories setCamera(name) alone could not (an interior-reveal
    # case showed an opaque exterior panel with setCamera alone, and the
    # correct interior view with setAccessorieCamera). The framework never
    # decides door state, hide/show groups, or anything else itself — it
    # only supplies the part ID; ONE3D decides everything else. Never
    # throws.
    _SET_ACCESSORIE_CAMERA_JS = (
        "(partId) => {"
        " try {"
        "  if (typeof window.ONE3D === 'undefined'"
        "      || typeof window.ONE3D.setAccessorieCamera !== 'function') return false;"
        "  window.ONE3D.setAccessorieCamera(partId);"
        "  return true;"
        " } catch (e) { return false; }"
        "}"
    )

    # exitAccessoriesView() is the confirmed, sufficient native cleanup —
    # instrumented live to fully revert both the camera and ONE3D's own
    # internal presentation flag (onAcc) in one call, no separate setCamera
    # call needed. Restores the runtime to a clean baseline before the next
    # accessory (or this same accessory's own REMOVE step) so nothing from
    # one accessory's presentation leaks into the next. Never throws.
    _EXIT_ACCESSORIES_VIEW_JS = (
        "() => {"
        " try {"
        "  if (typeof window.ONE3D === 'undefined'"
        "      || typeof window.ONE3D.exitAccessoriesView !== 'function') return false;"
        "  window.ONE3D.exitAccessoriesView();"
        "  return true;"
        " } catch (e) { return false; }"
        "}"
    )

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)
        # getAccData() is static per-session catalog metadata (confirmed
        # live, not assumed) — fetched at most once per page-object
        # instance and reused for every accessory, never re-queried per
        # item. _acc_data_fetched distinguishes "not yet attempted" from
        # "attempted and got nothing" so an unavailable API is never
        # retried in a way that could mask a real transient error either.
        self._acc_data_cache: Optional[Dict[str, Any]] = None
        self._acc_data_fetched: bool = False

    # ------------------------------------------------------------------
    # 3D-scene cross-check (ONE3D.getAddedAccList)
    # ------------------------------------------------------------------
    def _added_acc_list(self) -> Optional[List[str]]:
        result = self.js(self._GET_ADDED_ACC_LIST_JS)
        return result if isinstance(result, list) else None

    @staticmethod
    def _scene_grew(before: Optional[List[str]], after: Optional[List[str]]) -> Optional[bool]:
        """True/False when both captures are readable, None when the API
        wasn't available for either capture — an unreadable scene state is
        never treated as evidence either way (False Pass Prevention: no
        verdict without evidence, not a guessed one)."""
        if before is None or after is None:
            return None
        return len(after) > len(before)

    @staticmethod
    def _scene_shrank(before: Optional[List[str]], after: Optional[List[str]]) -> Optional[bool]:
        if before is None or after is None:
            return None
        return len(after) < len(before)

    def _settle_added_list(
        self, before: Optional[List[str]], after: Optional[List[str]],
    ) -> Optional[List[str]]:
        """Extend-only patience for an ADD's scene-list growth. The
        caller's fixed post-click sleep has already happened by the time
        this is called — this never shortens it, it only polls a little
        longer when `after` doesn't yet show growth over `before`, since
        ONE3D's own click handler resolves addAccessory() (and therefore
        mutates getAddedAccList(), the signal this polls) asynchronously,
        1.7-2.2s after the click under light load and measurably longer
        under a full validation run's concurrent load (see
        docs/ONE3D_API_INVENTORY.md and _SCENE_SETTLE_EXTRA_WAIT's own
        comment). Returns `after` immediately, at zero extra cost, when
        growth already shows or when either capture is unavailable
        (nothing to poll toward).

        Built on SmartWait.for_custom() (2026-08) — the same reusable,
        stop-aware polling primitive already used elsewhere in this file
        (for_canvas_stable, for_element_count) — rather than a bespoke
        `while time.time() < deadline: time.sleep(...)` loop of its own;
        this method now only supplies the condition and adapts
        for_custom()'s "raise on timeout" contract to this method's own
        "never raise, return the best-known value" one, which callers
        already depend on (a genuinely broken accessory must still
        surface as scene_confirmed_add=False, not an exception)."""
        if before is None or after is None:
            return after
        if len(after) > len(before):
            return after

        # for_custom() returns whatever the condition itself returns once
        # truthy (never a separate "stop reason") — so the condition
        # returns the actual list it read, not a bare boolean, letting
        # the caller use for_custom()'s own return value directly instead
        # of re-reading (which could observe a different, later state
        # than whatever actually satisfied the wait).
        latest_seen: List[Optional[List[str]]] = [after]

        def _grew_or_unreadable(_driver):
            latest = self._added_acc_list()
            latest_seen[0] = latest
            if latest is None:
                return True   # unreadable — nothing more to poll toward
            return latest if len(latest) > len(before) else False

        try:
            grown = self._wait.for_custom(
                _grew_or_unreadable, timeout=self._SCENE_SETTLE_EXTRA_WAIT)
            # A True return means "unreadable", not growth — the actual
            # grown list is only ever returned as a real list value.
            if isinstance(grown, list):
                return grown
        except PlaywrightTimeoutError:
            pass   # genuinely never grew within budget — fall through
        # Timed out, or stopped early on an unreadable read: return the
        # last thing actually observed, degrading to the original `after`
        # if even that first poll read came back unreadable.
        latest = latest_seen[0]
        return latest if latest is not None else after

    def _attach_console_evidence(self, results: Dict, name: str, context: str,
                                 variant: str) -> None:
        """Pull the latest severe console evidence (asset 404s, WebGL
        crashes, uncaught errors) the moment a scene mismatch is detected,
        so the report can say WHY the scene disagreed, not just that it
        did. Reads through the shared harvester buffer — never steals
        entries from the engine's per-module js_errors report."""
        evidence = console_harvester.severe_evidence(self._driver)
        if not evidence:
            return
        existing = results[name].get("console_evidence") or []
        results[name]["console_evidence"] = existing + [
            e for e in evidence if e not in existing
        ]
        self._logger.info(
            f"Console evidence attached for {context} ({name}): "
            + "; ".join(f"[{e['kind']}] {e['message'][:80]}" for e in evidence),
            variant=variant, module="ACCESSORIES",
        )

    def _dom_added_count(self) -> int:
        """How many currently-rendered accessory items show the 'remove'
        control (i.e. the DOM's own claim of how many are added). Counts
        only what's rendered so far — items behind an unclicked Load More
        aren't part of either side of this comparison, since they can't
        have been added yet."""
        count = 0
        for item in self.find_all(self._ITEM):
            try:
                if item.query_selector_all(self._COUNT_MINUS):
                    count += 1
            except PlaywrightError:
                continue
        return count

    # ------------------------------------------------------------------
    # Native accessory-presentation enhancement (accessories-only, off
    # by default)
    # ------------------------------------------------------------------
    def _acc_data(self) -> Optional[Dict[str, Any]]:
        """getAccData()'s part-number -> {mesh, camera, variant} catalog,
        fetched at most once per instance and cached (it is static
        per-session data, confirmed live — not runtime/scene state).
        Returns None (never raises) when the getter or the API itself
        is unavailable; callers must treat that as "no camera evidence
        for this site/run", never a guessed fallback."""
        if not self._acc_data_fetched:
            self._acc_data_fetched = True
            raw = self.js(self._GET_ACC_DATA_JS)
            self._acc_data_cache = raw if isinstance(raw, dict) else None
        return self._acc_data_cache

    def _part_id_for_meshes(self, meshes: Optional[List[str]], variant: str = "") -> Optional[str]:
        """Joins newly-appeared scene meshes — the SAME set-difference
        already computed for the conflict cross-check (`scene_meshes`),
        never a second identification mechanism — against getAccData()'s
        catalog to find this accessory's own part number. The part ID,
        not a camera name, is what ONE3D.setAccessorieCamera() needs —
        live instrumentation confirmed the engine resolves camera
        position, door/panel state, and hide/show groups from the part
        ID entirely on its own; this method never picks a camera or
        decides any presentation detail itself. Returns None when
        getAccData() is unavailable or no entry's mesh matches; never
        guesses a fallback.

        Root cause fix (camera navigation investigation, 2026-08):
        getAccData() catalog entries are keyed by part number and can
        carry a "variant" list — the trim codes that specific part
        applies to (confirmed live: docs/ONE3D_API_INVENTORY.md documents
        entries like {"mesh": ..., "camera": ..., "variant": [...]}, and
        the SAME physical mesh name can be reused across multiple
        trim-specific part numbers). A mesh-only join picks whichever
        entry happens to come first in the catalog's own order, which is
        only correct by coincidence for a mesh name that isn't reused —
        for a shared mesh name it can silently resolve a DIFFERENT trim's
        part ID than the one actually being validated, so
        setAccessorieCamera() either applies the wrong framing or a part
        ID that isn't valid for the active vehicle, i.e. no camera
        movement at all. This never hardcodes or branches on any specific
        accessory — it only prefers whichever matching entry's own
        "variant" list already names the variant currently being
        validated, using metadata the catalog already provides and the
        caller already has.

        Inconsistency fix (camera preview investigation, 2026-08):
        the fix above still guessed the FIRST mesh-matching entry, in
        catalog order, whenever no candidate named the active variant —
        including when MULTIPLE DISTINCT part IDs match this mesh and
        none of them names the active variant. That silently applied a
        different trim's part ID (wrong camera framing, or one invalid
        for this vehicle — an engine-side no-op) for every accessory
        whose mesh name happens to be shared across trims and whose
        active variant wasn't whichever trim came first in the catalog —
        explaining "camera works for some accessories, not others"
        reported live: accessories with a catalog-unique mesh name (only
        one candidate part ID exists, whether or not it declares a
        variant list) always resolved correctly, since there was only
        ever one possible answer; accessories sharing a mesh name across
        MULTIPLE trim-specific part IDs resolved correctly only when the
        active variant happened to match the trim that came first in the
        catalog. Now: a guess is only withheld when this mesh genuinely
        maps to more than one DISTINCT part ID and the active variant
        doesn't disambiguate which one — a single matching part ID is
        always returned regardless of its own variant list (there is
        nothing to disambiguate; guessing "the only candidate" is not
        a guess). Returning None only in the genuinely ambiguous case
        (honest "no camera evidence") beats guessing a wrong trim's part
        ID and either mis-framing the camera or silently no-op'ing."""
        acc_data = self._acc_data()
        if not acc_data or not meshes:
            return None
        mesh_set = set(meshes)
        # Collect every distinct part ID whose mesh matches, in catalog
        # order, alongside its own variant list — ambiguity is judged on
        # how many DISTINCT part IDs are in play, not on whether any one
        # of them happens to declare a variant.
        candidates: List[Tuple[str, Optional[List[str]]]] = []
        for part_id, entry in acc_data.items():
            if not isinstance(entry, dict):
                continue
            mesh = entry.get("mesh")
            entry_meshes = (
                {mesh} if isinstance(mesh, str)
                else set(mesh) if isinstance(mesh, list) else set()
            )
            if not (entry_meshes & mesh_set):
                continue
            if not (isinstance(part_id, str) and part_id):
                continue
            entry_variants = entry.get("variant")
            candidates.append(
                (part_id, entry_variants if isinstance(entry_variants, list) else None)
            )
        if not candidates:
            return None
        if len(candidates) == 1:
            # Only one possible part ID for this mesh — return it
            # regardless of variant scoping; there is nothing to
            # disambiguate, so this is not a guess.
            return candidates[0][0]
        if variant:
            for part_id, entry_variants in candidates:
                if entry_variants and variant in entry_variants:
                    return part_id
        # Multiple distinct part IDs share this mesh and none was scoped
        # to the active variant (or no variant was given) — resolving to
        # any one of them would be an arbitrary, potentially wrong-trim
        # guess. Unresolvable for this vehicle, honestly.
        return None

    def _apply_accessory_presentation(self, part_id: str) -> bool:
        """Applies the accessory's native presentation via
        ONE3D.setAccessorieCamera(partId) — confirmed live to invoke the
        same camera/door/hide-show sequence the production site's own
        accessory-focus interaction uses, entirely resolved by the
        engine from the part ID. The framework never decides door state
        or any other presentation detail — it only supplies the part
        ID; ONE3D decides everything else, data-driven from its own
        catalog. Never raises."""
        try:
            return bool(self.js(self._SET_ACCESSORIE_CAMERA_JS, part_id))
        except Exception:
            return False

    def _exit_accessory_presentation(self) -> bool:
        """Best-effort native cleanup via ONE3D.exitAccessoriesView() —
        confirmed live to be the correct, sufficient call to restore the
        camera and ONE3D's own internal presentation state after
        _apply_accessory_presentation(), so the next accessory (or this
        same one's REMOVE step) starts from a clean baseline rather than
        whatever angle/state the native presentation left behind. Never
        raises."""
        try:
            return bool(self.js(self._EXIT_ACCESSORIES_VIEW_JS))
        except Exception:
            return False

    def _attach_camera_screenshot_evidence(
        self, results: Dict, name: str, variant: str,
    ) -> None:
        """Captures a screenshot ONLY when an ADD-side failure was just
        logged for this accessory, from whatever presentation
        _apply_accessory_presentation() applied (or the session's
        current camera, if none could be resolved — still strictly more
        diagnostic than nothing). Mirrors _attach_console_evidence's
        shape: stores the path on the item's result AND logs it, so it
        surfaces through the existing checks/report pipeline without any
        shared-framework change. Guarded to capture at most once per
        accessory (a scene mismatch and a conflict-rule defect can both
        fire for the same item)."""
        if results[name].get("camera_screenshot"):
            return
        path = self._screenshot.capture(
            f"accessory_{name}", variant=variant, module="ACCESSORIES")
        if path is None:
            return
        results[name]["camera_screenshot"] = str(path)
        self._logger.info(
            f"Screenshot captured for accessory ADD failure ({name}): {path}",
            variant=variant, module="ACCESSORIES",
        )

    # ------------------------------------------------------------------
    # Thumbnail validation
    # ------------------------------------------------------------------
    def _validate_thumbnail(self, item: ElementHandle, name: str, variant: str) -> Tuple[bool, str]:
        """Validate the thumbnail image inside an accessory item.

        Finds the item's own <img> (Missing Image if none), then delegates
        the actual load/broken/placeholder validation to
        BasePage.validate_image_element() — shared with
        pages/compare_page.py's identical need (Medium: duplicate
        image-validation logic, 2026-08). Returns (passed, reason).
        reason is "" on success.
        """
        try:
            imgs = item.query_selector_all("img")
            if not imgs:
                return False, "Missing Image"

            return self.validate_image_element(imgs[0])

        except PlaywrightError:
            return False, "Missing Image"
        except Exception:
            return False, "Image Not Loaded"

    def open_panel(self, variant: str = "") -> bool:
        btn = self.js(
            """
            (cssSelector) => {
                const b = document.querySelector(cssSelector);
                if(b){ b.click(); return true; }
                return false;
            }
            """,
            self._EXPAND_BTN,
        )
        if not btn:
            self._logger.error("Accessories expand button not found", variant=variant, module="ACCESSORIES")
            return False
        time.sleep(3)
        self._logger.info("Accessories panel opened", variant=variant, module="ACCESSORIES")
        return True

    def close_panel(self) -> None:
        self.js(
            """
            (cssSelector) => {
                const btn = document.querySelector(cssSelector);
                if(btn) btn.click();
            }
            """,
            self._EXPAND_BTN,
        )
        time.sleep(2)

    # ------------------------------------------------------------------
    # Per-item ADD/REMOVE choreography (validate_all helpers)
    # ------------------------------------------------------------------
    @staticmethod
    def _new_accessory_result(price: str) -> Dict[str, Any]:
        """Fresh per-accessory result row -- the single source of truth
        for this shape, every field the ADD/REMOVE choreography below can
        populate. Extracted from validate_all()'s former inline literal
        (High Priority #4, 2026-08) -- same keys/defaults, no behavior
        change."""
        return {
            "price": price,
            "add": False,
            "remove": False,
            "thumbnail": False,
            "thumbnail_reason": "",
            "scene_confirmed_add": None,
            "scene_confirmed_remove": None,
            "conflict_finding": None,
            "conflict_finding_remove": None,
            "appearance_findings": None,
            "scene_meshes": None,
            "console_evidence": None,
            "dom_added_before_add": None,
            "dom_added_after_add": None,
            "dom_added_before_remove": None,
            "dom_added_after_remove": None,
            "accessory_part_id": None,
            "presentation_applied": None,
            "camera_screenshot": None,
        }

    def _validate_accessory_add(
        self, item: ElementHandle, name: str, variant: str,
        results: Dict[str, Dict], known_meshes: set,
    ) -> None:
        """ADD-side choreography for one accessory: click, verify the 3D
        scene actually grew (never just trust the DOM), attach evidence on
        a mismatch, cross-check the engine's own conflict-rule side
        effects, and (when enabled) apply/restore the native accessory-
        presentation camera. Mutates results[name] in place; known_meshes
        is mutated in place too (by reference) -- a LATER item's REMOVE-side
        appearance check depends on meshes mapped here by an EARLIER item,
        so this must never receive or operate on a copy.

        Extracted from validate_all() (High Priority #4, 2026-08) -- pure
        code motion, same self, same helper call order, no behavior
        change."""
        # ADD
        add_btn = item.query_selector(self._ADD_BTN)
        if add_btn is None:
            self._logger.warning(f"Accessory add button not found: {name}", variant=variant, module="ACCESSORIES")
        else:
            acc_before = self._added_acc_list()
            dom_added_before = self._dom_added_count()
            self.js_click(add_btn)
            time.sleep(2)
            results[name]["add"] = True

            # Root cause fix (camera preview investigation, 2026-08): live
            # instrumentation (wrapping ONE3D.addAccessory itself to log
            # every real call's resolve/reject) proved the DOM's own click
            # handler calls ONE3D.addAccessory(partId) TWICE per click,
            # every single time, for every accessory — never just once,
            # and never because of a PREVIOUS item's leftover state. The
            # FIRST call rejects immediately (~1ms) with {status:1,
            # message:"Accessories loading in Progress"}; the SECOND call,
            # fired by the same click handler, resolves ~1.7-2.2s later
            # with {status:0, message:"Accessory Loaded"} and is what
            # actually mutates getAddedAccList() (see docs/
            # ONE3D_API_INVENTORY.md). So growth showing up ~1.7-2.2s
            # after a click is the SITE'S OWN NORMAL BEHAVIOR for every
            # accessory, not a race or a defect — this framework's
            # existing 2s fixed sleep already usually outlasts it in a
            # light/isolated run, but a full validation pass's extra CPU
            # load (FOVE captures, console harvesting, screenshot I/O all
            # running concurrently) can stretch that same internal
            # resolution well past 2s, intermittently and increasingly as
            # the run progresses under accumulating load — exactly the
            # "works for some accessories, not others, gets worse later
            # in the run" pattern reported.
            #
            # A SECOND click here (tried and live-verified to make things
            # WORSE, not better) does not help: it just restarts the SAME
            # two-call sequence from scratch, racing its own new rejection
            # against whatever the first click's real resolution was still
            # in flight doing. The correct fix is patience, not another
            # click — _settle_added_list()'s own extend-poll already does
            # exactly this (poll the real DOM/API, never re-click), it
            # only needed a wider budget than the ~1.7-2.2s ceiling this
            # investigation actually measured under normal conditions.
            acc_after = self._settle_added_list(acc_before, self._added_acc_list())
            scene_confirmed = self._scene_grew(acc_before, acc_after)
            results[name]["scene_confirmed_add"] = scene_confirmed

            # Unconditional DOM corroboration capture (Universal
            # Verification fix): previously this was only read
            # inside the conflict-detection branch below, so a
            # bare "list didn't grow" had no independent signal
            # to cross-check against before being reported as a
            # confirmed defect. Captured once here and reused
            # below — the DOM count cannot change from pure
            # Python/logging work in between.
            dom_added_after = self._dom_added_count()
            results[name]["dom_added_before_add"] = dom_added_before
            results[name]["dom_added_after_add"] = dom_added_after

            # Behavioral mesh mapping: the meshes that appeared in
            # the scene as a result of THIS item's add click ARE
            # this item's meshes — confirmed live to be the only
            # reliable UI->mesh join (the DOM carries no part IDs
            # or mesh names in any attribute). One item can attach
            # multiple meshes (engine-side merged companions), so
            # keep the whole set; REMOVE below uses it to tell a
            # deliberate removal from a conflict-rule side effect.
            presentation_applied = False
            if acc_before is not None and acc_after is not None:
                appeared_meshes = sorted(set(acc_after) - set(acc_before))
                results[name]["scene_meshes"] = appeared_meshes
                known_meshes.update(appeared_meshes)

                # Native accessory-presentation enhancement
                # (accessories-only, off by default) — resolve
                # THIS accessory's own part ID via the mesh-diff
                # join just computed above (never a second
                # identification mechanism), then hand it to
                # ONE3D.setAccessorieCamera(), the SAME native
                # mechanism the production site's own
                # accessory-focus interaction uses. The engine
                # decides camera position, door/panel state, and
                # hide/show groups entirely on its own — this
                # never hardcodes or branches on accessory
                # category.
                if self._cfg.accessories_camera_alignment_enabled:
                    part_id = self._part_id_for_meshes(appeared_meshes, variant)
                    results[name]["accessory_part_id"] = part_id
                    if part_id:
                        applied = self._apply_accessory_presentation(part_id)
                        results[name]["presentation_applied"] = applied
                        if applied:
                            self._wait.for_canvas_stable()
                            presentation_applied = True
                            self._logger.info(
                                f"Native accessory presentation applied for "
                                f"{name} (partId={part_id})",
                                variant=variant, module="ACCESSORIES",
                            )

            if scene_confirmed is False:
                self._logger.fail(
                    f"Accessory ADD (3D SCENE): {name}",
                    "DOM click succeeded but ONE3D.getAddedAccList() did not grow "
                    "— accessory may not actually be attached in the scene",
                    variant=variant, module="ACCESSORIES",
                )
                self._attach_console_evidence(
                    results, name, "ADD scene mismatch", variant)
                if self._cfg.accessories_camera_alignment_enabled:
                    self._attach_camera_screenshot_evidence(results, name, variant)

            # Conflict-rule cross-check: did adding this accessory
            # silently remove some OTHER accessory from the scene
            # (the engine's own conditionObject-style business
            # rules)? Never assumes which accessories conflict —
            # purely behavioral, from getAddedAccList() alone.
            conflict = accessory_conflict_crosscheck.detect_conflict(
                acc_before, acc_after)
            if conflict:
                accessory_conflict_crosscheck.check_dom_scene_agreement(
                    conflict, dom_added_before, dom_added_after)
                results[name]["conflict_finding"] = conflict.to_dict()
                if conflict.is_defect:
                    self._logger.fail(
                        f"Accessory CONFLICT RULE ({conflict.kind}): {name}",
                        conflict.detail,
                        variant=variant, module="ACCESSORIES",
                    )
                    self._attach_console_evidence(
                        results, name, "conflict-rule defect", variant)
                    if self._cfg.accessories_camera_alignment_enabled:
                        self._attach_camera_screenshot_evidence(results, name, variant)
                else:
                    self._logger.info(
                        f"Accessory CONFLICT RULE observed: adding {name} "
                        f"removed {conflict.vanished_from_scene} from the scene "
                        "(DOM agrees — not a defect)",
                        variant=variant, module="ACCESSORIES",
                    )

            # Native cleanup — restore the runtime to a clean
            # baseline now that ADD-side validation (including
            # any failure screenshot, which needed the
            # presentation still active) is complete, so
            # neither this item's own REMOVE step below nor the
            # next accessory's ADD inherits a lingering preview
            # camera/state. Synchronization fix (2026-07-20,
            # runtime-instrumented): exitAccessoriesView()
            # internally calls its own tweenAnimation()s — the
            # same tween-capable mechanism that drove a ~2.2s
            # render tail on the ADD side, which is why that
            # side already waits on for_canvas_stable(). The
            # cleanup side previously had no equivalent wait
            # before REMOVE could proceed; this reuses the SAME
            # existing wait, never a fixed sleep.
            if presentation_applied:
                restored = self._exit_accessory_presentation()
                if restored:
                    self._wait.for_canvas_stable()
                self._logger.info(
                    f"Native accessory presentation restored for {name}: {restored}",
                    variant=variant, module="ACCESSORIES",
                )

            self._logger.pass_(f"Accessory ADD: {name}", variant=variant, module="ACCESSORIES")

    def _validate_accessory_remove(
        self, item: ElementHandle, name: str, variant: str,
        results: Dict[str, Dict], known_meshes: set,
    ) -> None:
        """REMOVE-side choreography for one accessory: click, verify the
        3D scene actually shrank (membership-based when this item's own
        ADD-side mesh mapping is known, length-based otherwise), attach
        evidence on a mismatch, cross-check conflict-rule side effects and
        ghost/default-restoration appearances, then confirm the DOM's own
        add button reappeared. Mutates results[name] in place; reads
        known_meshes (by reference -- see _validate_accessory_add) for the
        appearance check. Self-contained: never raises past this method,
        exactly as before extraction.

        Extracted from validate_all() (High Priority #4, 2026-08) -- pure
        code motion, same self, same helper call order, no behavior
        change."""
        # REMOVE
        try:
            minus_btns = item.query_selector_all(self._COUNT_MINUS)
            if minus_btns:
                acc_before = self._added_acc_list()
                dom_added_before = self._dom_added_count()
                self.js_click(minus_btns[0])
                time.sleep(2)

                acc_after = self._added_acc_list()
                tracked = results[name].get("scene_meshes")
                if tracked and acc_before is not None and acc_after is not None:
                    # Membership beats length: a removal that
                    # triggers a default-restoration keeps the
                    # list the SAME length (accessory out,
                    # factory default in) — a length-based
                    # check would false-FAIL a working remove.
                    scene_confirmed = not (set(tracked) & set(acc_after))
                else:
                    scene_confirmed = self._scene_shrank(acc_before, acc_after)
                results[name]["scene_confirmed_remove"] = scene_confirmed
                if scene_confirmed is False:
                    self._logger.fail(
                        f"Accessory REMOVE (3D SCENE): {name}",
                        "ONE3D.getAddedAccList() did not shrink after remove "
                        "— accessory may still be attached in the scene",
                        variant=variant, module="ACCESSORIES",
                    )
                    self._attach_console_evidence(
                        results, name, "REMOVE scene mismatch", variant)

                # Conflict-rule cross-check on REMOVE — gated on
                # the behavioral mapping captured during ADD:
                # without knowing which meshes this item owns, a
                # deliberate removal is indistinguishable from a
                # side effect, so no mapping means NO check (never
                # a guessed verdict), not a false conflict.
                dom_added_after = self._dom_added_count()
                results[name]["dom_added_before_remove"] = dom_added_before
                results[name]["dom_added_after_remove"] = dom_added_after
                if tracked:
                    conflict = accessory_conflict_crosscheck.detect_conflict(
                        acc_before, acc_after, triggering_mesh=tracked)
                    if conflict:
                        accessory_conflict_crosscheck.check_dom_scene_agreement(
                            conflict, dom_added_before, dom_added_after)
                        results[name]["conflict_finding_remove"] = conflict.to_dict()
                        if conflict.is_defect:
                            self._logger.fail(
                                f"Accessory REMOVE CONFLICT RULE ({conflict.kind}): {name}",
                                conflict.detail,
                                variant=variant, module="ACCESSORIES",
                            )
                            self._attach_console_evidence(
                                results, name, "REMOVE conflict-rule defect", variant)
                        else:
                            self._logger.info(
                                f"Accessory REMOVE CONFLICT RULE observed: removing {name} "
                                f"also removed {conflict.vanished_from_scene} from the scene "
                                "(DOM agrees — not a defect)",
                                variant=variant, module="ACCESSORIES",
                            )

                # Symmetric check: did meshes APPEAR on removal?
                # The engine legitimately restores factory
                # defaults here — the oracle separates that
                # (informational) from a catalog accessory
                # materialising in the scene while the UI shows
                # nothing newly added (a ghost — defect).
                # ui_added_count nets out the one deliberate
                # removal this click performed.
                appearances = accessory_conflict_crosscheck.check_appearances(
                    acc_before, acc_after,
                    triggering_mesh=tracked or [],
                    known_catalog_meshes=known_meshes,
                    ui_added_count=dom_added_after - dom_added_before + 1,
                )
                if appearances:
                    results[name]["appearance_findings"] = [
                        f.to_dict() for f in appearances
                    ]
                    for f in appearances:
                        if f.is_defect:
                            self._logger.fail(
                                f"Accessory REMOVE APPEARANCE ({f.kind}): {name}",
                                f.detail,
                                variant=variant, module="ACCESSORIES",
                            )
                            self._attach_console_evidence(
                                results, name, "REMOVE ghost appearance", variant)
                        else:
                            self._logger.info(
                                f"Accessory REMOVE APPEARANCE ({f.kind}) on {name}: {f.detail}",
                                variant=variant, module="ACCESSORIES",
                            )

                refreshed = self.find_all(self._ITEM)
                for r in refreshed:
                    try:
                        r_heading_el = r.query_selector(self._HEADING)
                        if r_heading_el is None:
                            continue
                        r_name = (r_heading_el.text_content() or "").strip()
                        if r_name == name:
                            has_add = bool(r.query_selector_all(self._ADD_BTN))
                            results[name]["remove"] = has_add
                            if has_add:
                                self._logger.pass_(f"Accessory REMOVE: {name}", variant=variant, module="ACCESSORIES")
                            else:
                                self._logger.fail(f"Accessory REMOVE: {name}", "Add button not restored", variant=variant, module="ACCESSORIES")
                            break
                    except PlaywrightError:
                        continue
        except PlaywrightError:
            self._logger.warning(f"Cannot remove: {name}", variant=variant, module="ACCESSORIES")

    def validate_all(
        self, variant: str = "", on_progress: Optional[Callable[[int], None]] = None,
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Dict]:
        """Iterate all accessories (with load-more) and validate add/remove
        for each. `on_progress`, when given, is called with the running
        processed-count after every item — accessories can validate dozens
        of items over several minutes with no other externally-visible
        signal, which live use showed looks identical to a stuck/frozen
        browser; this gives callers (the GUI progress bar) a heartbeat to
        report instead.

        `should_stop`, when given, is polled after every item and after
        every Load More page — accessories was the one plugin able to run
        for several minutes fully opaque to the engine's own stop_event
        (only re-checked at the NEXT module boundary), so a Stop click
        during this pass previously had no visible effect until the whole
        pass finished on its own. Returns whatever was validated so far,
        same shape as a normal completion — a stop mid-pass is a partial
        result, never a failure."""
        if not self.open_panel(variant):
            return {}

        results: Dict[str, Dict] = {}
        processed: set = set()
        # Union of every behaviorally-mapped mesh seen this run — the
        # catalog-membership evidence the REMOVE-side appearance check
        # classifies against (a factory-default mesh is never in here).
        known_meshes: set = set()

        while True:
            if should_stop and should_stop():
                self._logger.warning(
                    "Accessories validation stopped by user "
                    f"({len(processed)} item(s) checked so far)",
                    variant=variant, module="ACCESSORIES",
                )
                break
            items = self.find_all(self._ITEM)
            for item in items:
                if should_stop and should_stop():
                    break
                name = ""
                try:
                    heading_el = item.query_selector(self._HEADING)
                    if heading_el is None:
                        continue
                    name = (heading_el.text_content() or "").strip()
                    if not name or name in processed:
                        continue

                    self.js_scroll_to(item)
                    time.sleep(0.4)

                    price = ""
                    price_el = item.query_selector(self._PRICE)
                    if price_el is not None:
                        price = (price_el.text_content() or "").strip()

                    results[name] = self._new_accessory_result(price)

                    # THUMBNAIL — validated before ADD so the item ref is still fresh
                    thumb_ok, thumb_reason = self._validate_thumbnail(item, name, variant)
                    results[name]["thumbnail"] = thumb_ok
                    results[name]["thumbnail_reason"] = thumb_reason
                    if thumb_ok:
                        self._logger.pass_(
                            f"Accessory THUMBNAIL: {name}",
                            variant=variant, module="ACCESSORIES",
                        )
                    else:
                        self._logger.fail(
                            f"Accessory THUMBNAIL: {name}",
                            thumb_reason,
                            variant=variant, module="ACCESSORIES",
                        )

                    self._validate_accessory_add(item, name, variant, results, known_meshes)
                    self._validate_accessory_remove(item, name, variant, results, known_meshes)

                    processed.add(name)
                    if on_progress:
                        try:
                            on_progress(len(processed))
                        except Exception:
                            pass

                except PlaywrightError:
                    if name:
                        processed.add(name)
                        if on_progress:
                            try:
                                on_progress(len(processed))
                            except Exception:
                                pass
                    continue

            # Load more
            load_btns = self.find_all(self._LOAD_MORE)
            if load_btns and load_btns[0].is_enabled():
                self.js_scroll_to(load_btns[0])
                time.sleep(0.5)
                before = len(self.find_all(self._ITEM))
                self.js_click(load_btns[0])
                self._logger.info("Load More clicked", variant=variant, module="ACCESSORIES")
                try:
                    self._wait.for_element_count(self._ITEM, before + 1)
                except PlaywrightTimeoutError:
                    self._logger.warning("No new accessories loaded after Load More", variant=variant, module="ACCESSORIES")
                    break
            else:
                break

        self._logger.info(
            f"Accessories complete. Total unique: {len(processed)}",
            variant=variant, module="ACCESSORIES",
        )
        self.close_panel()
        return results
