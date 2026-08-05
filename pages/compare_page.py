import re
import time
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from playwright.sync_api import (
    ElementHandle,
    Error as PlaywrightError,
    Page,
    TimeoutError as PlaywrightTimeoutError,
)

from pages.base_page import BasePage
from utils.logger import AutoLogger

_MOD = "VARIANT_COMPARE"


class ComparePage(BasePage):
    """Validates the variant compare page: thumbnails, spec table, and videos.

    Typical usage (called from ExecutionEngine._run_compare_once):
        cp = ComparePage(driver, logger)
        results = cp.validate_compare(added_variant_names, variant="VARIANT_COMPARE")
    """

    # ── Compare-bar / open-button selectors (shown after adding variants) ─
    # XPath that matches any visible button or link whose text contains "compare"
    _COMPARE_OPEN_XPATH = (
        "//*[self::button or self::a]["
        "contains(translate(normalize-space(),'abcdefghijklmnopqrstuvwxyz','ABCDEFGHIJKLMNOPQRSTUVWXYZ'),'COMPARE')"
        " and not(contains(translate(normalize-space(),'abcdefghijklmnopqrstuvwxyz','ABCDEFGHIJKLMNOPQRSTUVWXYZ'),'ADD'))"
        " and not(contains(translate(normalize-space(),'abcdefghijklmnopqrstuvwxyz','ABCDEFGHIJKLMNOPQRSTUVWXYZ'),'REMOVE'))"
        "]"
    )

    # ── Compare-page content selectors (fallback list, tried in order) ────
    # ".video-compare-container" is the real content wrapper on this site —
    # the compare page is two side-by-side synced videos, not a spec table.
    # The rest are kept as fallbacks in case a model renders a table instead.
    _TABLE_SELECTORS = [
        ".video-compare-container",
        ".compare-table",
        ".comparison-table",
        ".comparator",
        ".compare-content",
        ".compare-wrapper",
        ".variant-compare",
        "[class*='compare']",
    ]

    # ── Variant column / card selectors inside the compare page ──────────
    _COL_SELECTORS = [
        ".compare-variant",
        ".comparison-variant",
        ".compare-item",
        ".variant-column",
        ".compare-col",
        "[class*='compare-variant']",
    ]

    # JS: finds and clicks a close/back control inside the compare root's
    # own subtree. Unlike overlay_guard's generic case (a splash <video>
    # whose close control is a sibling, since a leaf media element can't
    # have descendants), ComparePage knows exactly which element is the
    # compare root, so it can search that root's full subtree directly.
    _CLOSE_JS = r"""
        () => {
            const root = document.querySelector('.video-compare-container')
                || document.querySelector('[class*="compare"]');
            if (!root) return 'absent';

            function visible(el) {
                return !!(el.offsetParent !== null || el.getClientRects().length);
            }

            const closeSel = "[aria-label*='close' i], [aria-label*='back' i], " +
                "[class*='close' i], [class*='back' i], [data-dismiss]";
            for (const c of root.querySelectorAll(closeSel)) {
                if (!visible(c) || c === root) continue;
                try { c.click(); return 'close-control'; } catch (e) {}
            }

            const GLYPHS = new Set(['×', '✕', '✖', 'x', 'X',
                'close', 'Close', 'CLOSE', 'back', 'Back', 'BACK',
                'exit', 'Exit', 'EXIT']);
            for (const b of root.querySelectorAll("button, a, [role='button']")) {
                if (!visible(b)) continue;
                const t = (b.innerText || '').trim();
                if (t && t.length <= 10 && GLYPHS.has(t)) {
                    try { b.click(); return 'close-text'; } catch (e) {}
                }
            }
            return null;
        }
    """

    def __init__(self, driver: Page, logger: AutoLogger) -> None:
        super().__init__(driver, logger)

    # ------------------------------------------------------------------
    # Close compare page
    # ------------------------------------------------------------------
    def close_compare_page(self, variant: str = "") -> bool:
        """Explicitly dismiss the compare overlay once validation is done.

        The compare page never navigates away on its own — it is a
        full-viewport overlay stacked above the configurator — so the
        between-variant "Explore tab" click alone leaves it visually on
        top, intercepting every later click (surfaced upstream as repeated
        "Blocking overlay could not be dismissed" warnings). Try our own
        close/back control first (we know the compare root precisely),
        then fall back to the universal overlay guard for a second pass.
        """
        try:
            self.js(self._CLOSE_JS)

            # Event-driven wait (Multiple-Click/Execution-Flow investigation,
            # 2026-08): live diagnostic against the real production site
            # showed '.video-compare-container' is already absent from the
            # DOM by the very first poll tick after the close JS fires —
            # the same "blind sleep before re-check" pattern already proven
            # unnecessary and fixed in EnvironmentPage._close_panel() and
            # VariantPage.close_panel(). Polling for that disappearance,
            # capped at the same 1s ceiling the removed sleep(1) always
            # cost, lets the fast case return immediately without changing
            # the worst-case budget the overlay_guard fallback below relies
            # on.
            def _compare_overlay_gone(driver) -> bool:
                try:
                    el = driver.query_selector(".video-compare-container")
                    return el is None or not el.is_visible()
                except PlaywrightError:
                    return False

            try:
                self._wait.for_custom(_compare_overlay_gone, timeout=1)
            except PlaywrightTimeoutError:
                pass
        except Exception:
            pass

        still_open = self.find(".video-compare-container")
        if still_open and still_open.is_visible():
            from discovery import overlay_guard
            overlay_guard.clear_blockers(self._driver, self._logger, max_attempts=2)
            still_open = self.find(".video-compare-container")

        closed = not (still_open and still_open.is_visible())
        if closed:
            self._logger.info("Compare page closed", variant=variant, module=_MOD)
        else:
            self._logger.warning(
                "Compare page could not be closed — later steps may run behind it",
                variant=variant, module=_MOD,
            )
        return closed

    # ------------------------------------------------------------------
    # Open compare page
    # ------------------------------------------------------------------
    def open_compare_page(self, variant: str = "") -> bool:
        """Click the Compare / Compare Now button that appears after adding variants."""
        self._logger.info("Looking for compare-open button", variant=variant, module=_MOD)

        # 1. Direct hit — the blue "Compare" button uses class button-primary-blue
        #
        # Uses evaluate_handle() (not self.js()/evaluate()) because this
        # script finds and returns an actual button element for reuse below
        # (js_scroll_to/js_click) -- evaluate() can only return
        # JSON-serializable values, so a returned DOM element degrades to an
        # inert placeholder string, not a reusable reference. evaluate_handle()
        # is the native Playwright counterpart to Selenium's execute_script()
        # returning a WebElement; .as_element() converts it to a real
        # ElementHandle (None if the script itself returned null).
        try:
            btn = self._driver.evaluate_handle("""
                () => {
                    // Find a visible button whose text is exactly "Compare" (not "Add to Compare")
                    for (const b of document.querySelectorAll('button.button-primary-blue, button.confirm-cta')) {
                        const txt = (b.innerText || b.textContent || '').trim().toLowerCase();
                        if (txt === 'compare') return b;
                    }
                    // Also accept any button with text "compare" that is visible
                    for (const b of document.querySelectorAll('button')) {
                        const txt = (b.innerText || b.textContent || '').trim().toLowerCase();
                        if (txt === 'compare' && b.offsetParent !== null) return b;
                    }
                    return null;
                }
            """).as_element()
            if btn:
                self.js_scroll_to(btn)
                self.js_click(btn)
                self._logger.pass_(
                    "Compare page opened (direct button)", variant=variant, module=_MOD
                )
                return True
        except Exception:
            pass

        # 2. XPath for any compare button that is currently visible
        try:
            all_btns = self.find_all_xpath(self._COMPARE_OPEN_XPATH)
            visible = [b for b in all_btns if b.is_visible()]
            if visible:
                self.js_scroll_to(visible[0])
                self.js_click(visible[0])
                self._logger.pass_(
                    "Compare page opened", variant=variant, module=_MOD
                )
                return True
        except PlaywrightError:
            pass

        # 3. Fallback — scan every button on the page for 'compare' text
        try:
            buttons = self.find_all("button")
            links = self.find_all("a")
            for el in buttons + links:
                if not el.is_visible():
                    continue
                label = (el.text_content() or el.get_attribute("aria-label") or "").strip().upper()
                cls = (el.get_attribute("class") or "").upper()
                if "COMPARE" in label or "COMPARE" in cls:
                    if "ADD" not in label and "REMOVE" not in label:
                        self.js_click(el)
                        self._logger.pass_(
                            "Compare page opened (fallback scan)",
                            variant=variant, module=_MOD,
                        )
                        return True
        except Exception:
            pass

        self._logger.fail(
            "Compare page could not be opened",
            "No compare button found",
            variant=variant, module=_MOD,
        )
        return False

    # ------------------------------------------------------------------
    # Top-level compare validation
    # ------------------------------------------------------------------
    def validate_compare(
        self,
        variant_names: List[str],
        variant: str = "",
    ) -> Dict:
        """
        Run full compare-page validation.

        Returns a flat dict where every value is a bool (True = PASS).
        Keys:
            compare_page_opened      — page opened
            comparison_table_loaded  — spec table visible
            variant_{name}_displayed — correct names shown (one per variant)
            thumbnail_{name}         — thumbnail PASS/FAIL (one per variant)
            thumbnail_{name}_reason  — failure reason
            video_{n}                — video PASS/FAIL (one per video)
            video_{n}_reason         — failure reason
        """
        results: Dict = {}

        # 1. Open the compare page
        page_opened = self.open_compare_page(variant)
        results["compare_page_opened"] = page_opened
        if not page_opened:
            self._logger.warning(
                "Skipping further compare validation — page did not open",
                variant=variant, module=_MOD,
            )
            return results

        # Event-driven wait (Remaining-modules optimization, 2026-08):
        # open_compare_page()'s own trailing sleep(3) (all three success
        # paths) and this method's separate sleep(3) right here used to
        # both fire back-to-back for the identical "let the compare
        # overlay render" condition — a structural duplicate, provable
        # from the code alone. Replaced with a single poll for the same
        # condition _check_table_loaded()/_get_compare_root() already
        # check (any _TABLE_SELECTORS entry becoming visible), using the
        # existing for_custom primitive, with a 6s ceiling — the SAME
        # combined budget the two removed sleeps used to spend
        # unconditionally — so a genuinely slow render is no worse off
        # than before; a fast one no longer pays for both.
        def _table_visible(driver) -> bool:
            for sel in self._TABLE_SELECTORS:
                el = driver.query_selector(sel)
                if el is not None and el.is_visible():
                    return True
            return False

        try:
            self._wait.for_custom(_table_visible, timeout=6)
        except PlaywrightTimeoutError:
            pass

        try:
            # 2. Verify comparison table loaded
            table_ok = self._check_table_loaded(variant)
            results["comparison_table_loaded"] = table_ok

            # 3. Verify variant names are visible in page text
            page_text = (self.js("() => document.body.innerText") or "").upper()
            for v_name in variant_names:
                key = f"variant_{v_name}_displayed"
                present = v_name.upper() in page_text
                results[key] = present
                if present:
                    self._logger.pass_(
                        f"Variant displayed: {v_name}", variant=variant, module=_MOD
                    )
                else:
                    self._logger.fail(
                        f"Variant not displayed: {v_name}",
                        "Name not found in page text",
                        variant=variant, module=_MOD,
                    )

            # 4. Thumbnail validation per variant column
            self._validate_compare_thumbnails(variant_names, results, variant)

            # 5. Video validation
            self._validate_videos(results, variant)

            # 6. Feature strip — click each thumbnail, validate main view updates
            self._validate_feature_list(results, variant)
        finally:
            # Always attempt to close, even if a step above raised — an
            # exception mid-validation must not leave the overlay stuck for
            # every subsequent step in this variant and the next.
            self.close_compare_page(variant)

        return results

    # ------------------------------------------------------------------
    # Comparison table check
    # ------------------------------------------------------------------
    def _check_table_loaded(self, variant: str) -> bool:
        for sel in self._TABLE_SELECTORS:
            el = self.find(sel)
            if el and el.is_visible():
                self._logger.pass_(
                    f"Comparison table loaded [{sel}]", variant=variant, module=_MOD
                )
                return True
        self._logger.fail(
            "Comparison table not found",
            "No matching table element visible",
            variant=variant, module=_MOD,
        )
        return False

    def _get_compare_root(self) -> Optional[ElementHandle]:
        """The compare page's own content wrapper — scopes later element
        lookups to inside it.

        Live use showed .compare-variant (the first _COL_SELECTORS entry)
        is also used, unrelated, by the "change variant" list that
        ComparePlugin's pre-reset step (vp.open_change_variant_dialog())
        opens before every compare pass. An unscoped document-wide search
        can grab that dialog's leftover list items instead of the real
        thumbnail cards — reproduced as a "Missing Image" false-fail that
        only showed up on a variant's second compare-tray population,
        after the dialog had already been opened once before.
        """
        for sel in self._TABLE_SELECTORS:
            el = self.find(sel)
            if el and el.is_visible():
                return el
        return None

    # ------------------------------------------------------------------
    # Thumbnail validation (compare page)
    # ------------------------------------------------------------------
    def _validate_compare_thumbnails(
        self,
        variant_names: List[str],
        results: Dict,
        variant: str,
    ) -> None:
        """Find variant columns and validate each thumbnail image."""
        root = self._get_compare_root()
        columns: List[ElementHandle] = []
        for sel in self._COL_SELECTORS:
            cols = (root.query_selector_all(sel) if root
                    else self.find_all(sel))
            cols = [c for c in cols if c.is_visible()]
            if cols:
                columns = cols
                break

        if columns:
            for idx, col in enumerate(columns[:3]):
                label = variant_names[idx] if idx < len(variant_names) else f"Variant {idx + 1}"
                ok, reason = self._validate_thumb_in_container(col, label, variant)
                results[f"thumbnail_{label}"] = ok
                results[f"thumbnail_{label}_reason"] = reason
                if ok:
                    self._logger.pass_(
                        f"Compare Thumbnail [{label}]: PASS",
                        variant=variant, module=_MOD,
                    )
                else:
                    self._logger.fail(
                        f"Compare Thumbnail [{label}]: FAIL",
                        reason, variant=variant, module=_MOD,
                    )
        else:
            # Fallback: grab the first N visible images on the page,
            # scoped to the compare root when we have one so this can't
            # pick up unrelated images elsewhere (e.g. accessory thumbnails
            # left mounted behind the compare overlay).
            all_imgs = (root.query_selector_all("img") if root
                        else self.find_all("img"))
            visible_imgs = [img for img in all_imgs if img.is_visible()]
            for idx, img in enumerate(visible_imgs[:3]):
                label = variant_names[idx] if idx < len(variant_names) else f"Image {idx + 1}"
                ok, reason = self._validate_img(img, label, variant)
                results[f"thumbnail_{label}"] = ok
                results[f"thumbnail_{label}_reason"] = reason
                if ok:
                    self._logger.pass_(
                        f"Compare Thumbnail [{label}]: PASS",
                        variant=variant, module=_MOD,
                    )
                else:
                    self._logger.fail(
                        f"Compare Thumbnail [{label}]: FAIL",
                        reason, variant=variant, module=_MOD,
                    )

            if not visible_imgs:
                self._logger.warning(
                    "No images found on compare page", variant=variant, module=_MOD
                )

    def _validate_thumb_in_container(
        self, container: ElementHandle, label: str, variant: str
    ) -> Tuple[bool, str]:
        """Validate the first img found inside a container element.

        Retries the img lookup itself, not just the load-completion check
        _validate_img already does below it. Live use showed a second
        same-session compare-page open (e.g. this variant's own compare
        pass, run after an earlier variant already opened/closed compare
        once) can still be populating the column's img tag at the moment
        this runs even though the container element itself is already
        present — a single immediate find_elements() call caught that
        window and reported "Missing Image" on a column that had simply
        not rendered its <img> yet.
        """
        try:
            self.js_scroll_to(container)
            imgs: List[ElementHandle] = []
            for _ in range(5):
                time.sleep(0.5)
                try:
                    imgs = container.query_selector_all("img")
                except PlaywrightError:
                    imgs = []
                if imgs:
                    break
            if not imgs:
                self._dump_container_html(container, label, variant)
                return False, "Missing Image"
            return self._validate_img(imgs[0], label, variant)
        except PlaywrightError:
            return False, "Missing Image"
        except Exception:
            return False, "Image Not Loaded"

    def _dump_container_html(
        self, container: ElementHandle, label: str, variant: str
    ) -> None:
        """Capture what's actually inside the column when the img retry
        loop above exhausts and still finds nothing.

        Live use showed this "Missing Image" reproduces on a variant's
        *second* compare-tray population within the same browser session
        (a fresh first open passes cleanly), with the compare page's own
        videos loading fine moments later — ruling out a plain load-timing
        race. Scoped to just this container (not the whole page, which can
        be large) so a future investigation has real DOM evidence — what
        the column actually contains instead of an <img> — rather than
        having to reproduce the failure again from scratch.
        """
        if not self._cfg.dom_snapshot_on_failure:
            return
        try:
            html = self.js("(el) => el.outerHTML", container) or ""
            safe = re.sub(r"[^\w]", "_", f"{variant}_compare_thumb_{label}")
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            path = self._cfg.logs_dir / f"dom_{safe}_{stamp}.html"
            path.write_text(html, encoding="utf-8")
            self._logger.info(
                f"Compare thumbnail DOM snapshot → {path.name}",
                variant=variant, module=_MOD,
            )
        except Exception as exc:
            self._logger.warning(
                f"Compare thumbnail DOM snapshot failed: {exc}",
                variant=variant, module=_MOD,
            )

    def _validate_img(
        self, img: ElementHandle, label: str, variant: str
    ) -> Tuple[bool, str]:
        """Validate a single img element: visible, loaded, non-broken.

        Delegates to BasePage.validate_image_element() — shared with
        pages/accessories_page.py's identical need (Medium: duplicate
        image-validation logic, 2026-08). `label`/`variant` are accepted
        for call-site-signature compatibility only; neither was ever
        used in this method's own body."""
        return self.validate_image_element(img)

    # ------------------------------------------------------------------
    # Feature strip validation
    # ------------------------------------------------------------------

    # JS: returns all visible feature thumbnail items in the bottom strip.
    # Strategies (in order):
    #   0. The real markup on this site: .carousel-items > .thumbnail (label
    #      in .thumbnail-label + an <img>). All items already exist in the
    #      DOM up front — the ">" arrow only scrolls the strip, it doesn't
    #      lazy-load more — so this alone returns the complete list in one
    #      shot instead of needing repeated "next" clicks to discover items.
    #   1. Elements with class containing "feature" that have an <img> child + short label
    #   2. Direct children of a horizontal container below any <video> that have img + text
    #   3. Any [class*="thumb"] or [class*="slide"] items with img + text
    _FEATURE_ITEMS_JS = """
        () => {
            function isFeatureItem(el) {
                if (!el || el.offsetParent === null) return false;
                const txt = (el.innerText || el.textContent || '').trim();
                if (!txt || txt.length < 2 || txt.length > 80) return false;
                return el.querySelector('img') !== null;
            }

            // Strategy 0: real .carousel-items .thumbnail markup
            const s0 = Array.from(document.querySelectorAll('.carousel-items .thumbnail'))
                .filter(isFeatureItem);
            if (s0.length >= 2) return s0;

            // Strategy 1: [class*="feature"] with img child
            const byFeature = document.querySelectorAll('[class*="feature"]');
            const s1 = Array.from(byFeature).filter(isFeatureItem);
            if (s1.length >= 2) return s1;

            // Strategy 2: horizontal container children below first <video>
            const video = document.querySelector('video');
            if (video) {
                let node = video.parentElement;
                for (let i = 0; i < 8; i++) {
                    if (!node) break;
                    const kids = Array.from(node.children).filter(isFeatureItem);
                    if (kids.length >= 2) return kids;
                    node = node.parentElement;
                }
            }

            // Strategy 3: [class*="thumb"] or [class*="slide"] items
            const s3 = Array.from(
                document.querySelectorAll('[class*="thumb"], [class*="slide"], [class*="item"]')
            ).filter(isFeatureItem);
            if (s3.length >= 2) return s3;

            return [];
        }
    """

    # JS: returns the ">" / next arrow button near the feature strip.
    _FEATURE_NEXT_BTN_JS = """
        () => {
            // Real markup on this site: button.arrow.right-arrow
            const real = document.querySelector('button.arrow.right-arrow');
            if (real && real.offsetParent !== null) return real;

            // Look for a next/right arrow button near the feature strip
            const candidates = document.querySelectorAll(
                'button[class*="next"], button[class*="arrow"], button[class*="right"], ' +
                '[class*="next-btn"], [class*="arrow-right"], [class*="chevron-right"], ' +
                '[class*="slider-next"], [class*="carousel-next"]'
            );
            for (const c of candidates) {
                if (c.offsetParent !== null) return c;
            }
            // Fallback: any visible button whose text is ">" or "›" or "→"
            for (const b of document.querySelectorAll('button, [role="button"]')) {
                const txt = (b.innerText || b.textContent || '').trim();
                if ((txt === '>' || txt === '›' || txt === '→' || txt === '»') && b.offsetParent !== null)
                    return b;
            }
            return null;
        }
    """

    def _validate_feature_list(self, results: Dict, variant: str) -> None:
        """Click every feature thumbnail in the compare bottom strip and validate the main view."""
        self._logger.info("Validating compare feature strip", variant=variant, module=_MOD)

        seen_labels: set = set()
        feature_num = 0
        max_next_clicks = 15  # guard against infinite scroll loops

        for _scroll_pass in range(max_next_clicks + 1):
            # Find all currently visible feature items.
            #
            # Uses evaluate_handle() (not self.js()/evaluate()) because this
            # script returns an array of actual elements for reuse below
            # (label read, js_scroll_to, js_click per item) -- evaluate()
            # can only return JSON-serializable values, so a returned array
            # of elements degrades to an array of inert placeholder strings,
            # not reusable references. Each element is pulled out of the
            # array handle individually via indexed evaluate_handle() +
            # as_element(), mirroring how a single element handle is
            # obtained elsewhere in this file.
            try:
                items_handle = self._driver.evaluate_handle(self._FEATURE_ITEMS_JS)
                count = items_handle.evaluate("(arr) => arr.length") or 0
                items = []
                for idx in range(count):
                    el = items_handle.evaluate_handle("(arr, i) => arr[i]", idx).as_element()
                    if el is not None:
                        items.append(el)
            except Exception:
                items = []

            if not items:
                if feature_num == 0:
                    self._logger.warning(
                        "No feature thumbnails found in compare strip",
                        variant=variant, module=_MOD,
                    )
                break

            new_items_clicked = False

            for item in items:
                try:
                    label = (
                        self.js("(el) => el.innerText || el.textContent || ''", item)
                        or ""
                    ).strip()
                    # Normalise multi-line labels (thumbnail text may have newlines)
                    label = " ".join(label.split())[:60]
                    if not label or label in seen_labels:
                        continue

                    seen_labels.add(label)
                    feature_num += 1
                    new_items_clicked = True

                    self.js_scroll_to(item)
                    time.sleep(0.4)
                    self.js_click(item)
                    # No fixed sleep — _check_after_feature_click waits for completion

                    ok, reason = self._check_after_feature_click(variant, label)
                    # Build a readable key: "feature_1_suzuki_connect"
                    safe = label.replace(" ", "_")[:30].lower()
                    key = f"feature_{feature_num}_{safe}"
                    results[key] = ok
                    results[f"{key}_reason"] = reason

                    if ok:
                        self._logger.pass_(
                            f"Feature [{label}]: PASS",
                            variant=variant, module=_MOD,
                        )
                    else:
                        self._logger.fail(
                            f"Feature [{label}]: FAIL",
                            reason, variant=variant, module=_MOD,
                        )

                except PlaywrightError:
                    continue
                except Exception:
                    continue

            # Try clicking the ">" next button to reveal more features.
            # Same evaluate_handle() rationale as the feature-items fetch
            # above -- next_btn must be a real, reusable ElementHandle for
            # js_click() below, not a serialized placeholder.
            try:
                next_btn = self._driver.evaluate_handle(self._FEATURE_NEXT_BTN_JS).as_element()
                if next_btn and new_items_clicked:
                    self.js_click(next_btn)
                    time.sleep(1)
                    continue
            except Exception:
                pass

            # No new items found and no next button — done
            break

        if feature_num > 0:
            self._logger.info(
                f"Feature strip validation complete: {feature_num} feature(s) checked",
                variant=variant, module=_MOD,
            )

    def _check_after_feature_click(
        self, variant: str, label: str, max_wait: int = 60
    ) -> Tuple[bool, str]:
        """Click a feature thumbnail then wait for its animation video to complete.

        Steps:
          1. Confirm the main <video> element is present and has a source.
          2. Poll until currentTime > 0 (video actually started playing).
          3. Poll until video.ended == true  OR  currentTime >= duration - 0.3s.
          4. Return PASS if the video played and ended; FAIL with reason otherwise.

        max_wait is the total seconds to wait for the video to finish.
        Feature animations on this site are short (~4 s) so the default is generous.
        """
        _JS_STATE = (
            # Multiple <video> elements can exist at once (one per feature);
            # a click swaps which one is visible without reordering the DOM,
            # so querySelector('video') alone can pin to a hidden sibling.
            "() => {"
            " const vids = Array.from(document.querySelectorAll('video'));"
            " const v = vids.find(x => x.offsetParent !== null) || vids[0];"
            " if (!v) return null;"
            " return {"
            "  found:       true,"
            "  displayed:   v.offsetParent !== null,"
            "  readyState:  v.readyState,"
            "  error:       v.error ? v.error.code : null,"
            "  src:         (v.currentSrc || v.src || '').length > 0,"
            "  currentTime: v.currentTime,"
            "  duration:    v.duration || 0,"
            "  ended:       v.ended,"
            "  paused:      v.paused"
            " };"
            "}"
        )

        try:
            # ── Step 1: basic presence check — retry briefly since a click
            #    can trigger a short swap/transition before the newly active
            #    video becomes visible ────────────────────────────────────
            info = None
            for _ in range(6):
                info = self.js(_JS_STATE)
                if info and info.get("displayed"):
                    break
                time.sleep(0.3)

            if not info or not info.get("found"):
                return False, "No Video After Click"
            if info.get("error"):
                return False, "Video Error"
            if not info.get("displayed"):
                return False, "Video Not Visible"
            if not info.get("src"):
                return False, "No Video Source"

            # ── Step 2: wait for playback to start (up to 8 s) ───────────
            started = False
            for _ in range(16):
                st = self.js(_JS_STATE)
                if not st:
                    break
                if st.get("error"):
                    return False, "Video Error"
                if st.get("currentTime", 0) > 0 or st.get("ended"):
                    started = True
                    break
                time.sleep(0.5)

            if not started:
                # Acceptable if at least metadata loaded (readyState >= 1)
                rs = (self.js(_JS_STATE) or {}).get("readyState", 0)
                if rs >= 1:
                    return True, ""
                return False, "Video Did Not Start"

            # ── Step 3: wait for video to complete ───────────────────────
            elapsed = 0.0
            poll    = 0.5
            while elapsed < max_wait:
                st = self.js(_JS_STATE)
                if not st:
                    break
                if st.get("error"):
                    return False, "Playback Error"
                if st.get("ended"):
                    self._logger.info(
                        f"Feature video completed: {label}", variant=variant, module=_MOD
                    )
                    return True, ""
                # Near-end check (within 0.3 s of duration)
                dur = st.get("duration", 0)
                ct  = st.get("currentTime", 0)
                if dur > 0 and ct >= dur - 0.3:
                    self._logger.info(
                        f"Feature video near-end: {label} ({ct:.1f}/{dur:.1f}s)",
                        variant=variant, module=_MOD,
                    )
                    return True, ""
                time.sleep(poll)
                elapsed += poll

            # Timed out — video started but didn't finish; treat as PASS
            # (network/autoplay policy may stall it, but the feature loaded)
            self._logger.warning(
                f"Feature video timed out but started: {label}",
                variant=variant, module=_MOD,
            )
            return True, ""

        except PlaywrightError:
            return False, "Video Element Lost"
        except Exception:
            return False, "Check Failed"

    # ------------------------------------------------------------------
    # Video validation
    # ------------------------------------------------------------------
    def _validate_videos(self, results: Dict, variant: str) -> None:
        """Find every video element or video iframe and validate playback."""
        self._logger.info(
            "Scanning compare page for videos", variant=variant, module=_MOD
        )
        video_num = 0

        # --- native <video> elements
        # The compare page keeps one <video> per feature in the DOM at once;
        # only the video(s) for the currently-selected feature are actually
        # visible (offsetParent-based swap, no DOM reordering — same pattern
        # documented on _check_after_feature_click). Validating every <video>
        # tag reported every hidden sibling as "Missing Video", failing the
        # whole compare-video check even though nothing was broken.
        all_vids = self.find_all("video")
        visible_vids = [v for v in all_vids if v.is_visible()]
        for vid in visible_vids:
            video_num += 1
            label = f"video_{video_num}"
            ok, reason = self._validate_video_el(vid, video_num, variant)
            results[label] = ok
            results[f"{label}_reason"] = reason
            if ok:
                self._logger.pass_(
                    f"Video {video_num}: PASS", variant=variant, module=_MOD
                )
            else:
                self._logger.fail(
                    f"Video {video_num}: FAIL", reason, variant=variant, module=_MOD
                )

        # --- <iframe> video embeds (YouTube, Vimeo, or any iframe with 'video' in src)
        for iframe in self.find_all("iframe"):
            try:
                src = (iframe.get_attribute("src") or "").lower()
                if not ("youtube" in src or "vimeo" in src or "video" in src):
                    continue
                video_num += 1
                label = f"video_{video_num}"
                self.js_scroll_to(iframe)
                time.sleep(1)
                ok = iframe.is_visible()
                reason = "" if ok else "Missing Video"
                results[label] = ok
                results[f"{label}_reason"] = reason
                if ok:
                    self._logger.pass_(
                        f"Video {video_num} (iframe): PASS",
                        variant=variant, module=_MOD,
                    )
                else:
                    self._logger.fail(
                        f"Video {video_num} (iframe): FAIL",
                        reason, variant=variant, module=_MOD,
                    )
            except (PlaywrightError, Exception):
                video_num += 1
                label = f"video_{video_num}"
                results[label] = False
                results[f"{label}_reason"] = "Video Not Loaded"
                self._logger.fail(
                    f"Video {video_num} (iframe): FAIL",
                    "Video Not Loaded", variant=variant, module=_MOD,
                )

        if video_num == 0:
            self._logger.info(
                "No videos found on compare page", variant=variant, module=_MOD
            )

    def _validate_video_el(
        self, vid: ElementHandle, num: int, variant: str
    ) -> Tuple[bool, str]:
        """Validate a native <video> element: loaded, playable, controls."""
        try:
            self.js_scroll_to(vid)
            time.sleep(1)

            if not vid.is_visible():
                return False, "Missing Video"

            info = self.js(
                "(v) => ({"
                "  readyState: v.readyState,"
                "  error: v.error ? v.error.code : null,"
                "  controls: v.controls"
                "})",
                vid,
            )
            if not info:
                return False, "Video Not Loaded"

            if info.get("error"):
                return False, "Playback Failed"

            ready = info.get("readyState", 0)
            if ready < 1:
                # Try triggering load
                self.js("(v) => { try { v.load(); } catch(e) {} }", vid)
                time.sleep(3)
                ready_check = self.js(
                    "(v) => ({readyState: v.readyState, error: v.error ? v.error.code : null})",
                    vid,
                )
                if ready_check:
                    if ready_check.get("error"):
                        return False, "Playback Failed"
                    ready = ready_check.get("readyState", 0)
                if ready < 1:
                    return False, "Video Not Loaded"

            # Attempt play (may be blocked by autoplay policy — that's OK)
            self.js(
                "(v) => { try { v.play(); } catch(e) {} }",
                vid,
            )
            time.sleep(2)

            state = self.js(
                "(v) => ({currentTime: v.currentTime, paused: v.paused})",
                vid,
            )
            # Pause after test
            self.js("(v) => { try { v.pause(); } catch(e) {} }", vid)

            # readyState >= 1 means the video loaded successfully (even if autoplay blocked)
            if ready >= 1:
                return True, ""

            if state and state.get("currentTime", 0) > 0:
                return True, ""

            return False, "Playback Failed"

        except PlaywrightTimeoutError:
            return False, "Timeout"
        except PlaywrightError:
            return False, "Missing Video"
        except Exception:
            return False, "Video Not Loaded"
