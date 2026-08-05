"""Regression — Selenium-to-Playwright migration ratchet.

Mirrors test_manufacturer_ratchet.py's pattern for a different migration: the
approved in-place, phase-by-phase Selenium -> Playwright conversion. Every
file that still imports `selenium` directly is frozen in KNOWN_SELENIUM_FILES
at the pre-migration baseline; this list must only ever shrink, never grow.

Phase 1 (Chassis, this commit) removed: runner/browser_manager.py,
utils/waits.py, pages/base_page.py.
"""
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

IMPORT_PATTERN = re.compile(r"^\s*(from|import)\s+selenium", re.MULTILINE)

# Everywhere a Selenium import can live in this repo. docs/ and reports/ are
# deliberately excluded — prose mentions of "selenium" there aren't code and
# aren't in this migration's scope.
SCANNED_DIRS = ("discovery", "runner", "pages", "validators", "adapters",
                 "plugins", "utils", "tools", "tests", "config", "diagnostics",
                 "engines", "gui", "reports")

# Frozen at the pre-migration baseline (57 files found repo-wide, minus one
# docs/*.md false positive = 56 real source files). Shrink me — never grow me.
# Phase 1 (Chassis) cleaned: runner/browser_manager.py, utils/waits.py,
# pages/base_page.py.
# Phase 2 (Launch) cleaned: pages/launch_page.py.
# Phase 3 (Variant) cleaned: pages/variant_page.py.
# Phase 4 (Discovery, in progress) cleaned so far: discovery/behavioral_probe.py,
# discovery/overlay_guard.py, discovery/selector_recipe.py,
# discovery/slider_confirmation.py, discovery/vehicle_state_guard.py,
# discovery/verification.py, discovery/component_classifier.py,
# discovery/api_variant_picker.py, discovery/generic_variant_page.py,
# discovery/url_variant_picker.py, discovery/variant_discovery.py,
# discovery/analyzer.py, tests/unit/test_slider_confirmation.py,
# tests/integration/test_component_classifier.py.
# discovery/verification.py, discovery/webgl/bridge.py, and
# discovery/variant_discovery.py were never on this list — all three
# duck-typed the driver without ever importing selenium (the same blind
# spot documented in the Phase 4 dependency-closure review).
#
# Phase 4 is now complete: all 13 originally-approved files have been
# converted. Also fixed as an approved scope expansion (js_exec calling-
# convention bug found while implementing analyzer.py, affecting real
# runtime-API detection silently everywhere it's called):
# discovery/runtime_api/detector.py, discovery/one3d_inventory.py,
# discovery/one3d_prober.py — none of these were on this list either
# (no literal selenium import), so their fix isn't reflected here, but is
# documented in the Phase 4 completion commit.
#
# Test-suite triage after discovery/verification.py's conversion surfaced one
# more file with the identical blind spot: discovery/runtime_api/
# test_generator.py called driver.execute_script(...) directly (3 call sites)
# but never imported selenium, so it was never on this list either and was
# not a ratchet violation — just previously untracked. RESOLVED: its 3 call
# sites (_call, _call0, _arity) are now native Playwright evaluate() calls
# with packed-list arguments and arrow-wrapped scripts.
#
# Phase 5 (Feature Pages, in progress) cleaned so far: pages/_toggle_mixin.py,
# pages/doors_page.py, pages/windows_page.py, pages/orvm_page.py,
# pages/lights_page.py, pages/wheels_page.py, pages/hotspots_page.py — this
# completes the toggle-mixin family (DoorsPage/WindowsPage/ORVMPage/
# LightsPage/WheelsPage/HotspotsPage). Also cleaned: pages/accessories_page.py
# (a real Selenium->Playwright API rewrite, not a dead type hint — By/
# WebElement/exception-type usage replaced with query_selector/
# query_selector_all/is_visible/PlaywrightError/PlaywrightTimeoutError) plus
# its four dedicated test files (test_accessories_camera_alignment.py,
# test_accessories_progress.py, test_accessories_remove_crosscheck.py,
# test_accessories_scene_settle.py), whose fakes moved to the
# FakePlaywrightElement/FakePlaywrightPage pattern. Also cleaned:
# pages/color_page.py (By/WebElement/WebDriverWait+expected_conditions/
# exception-type usage replaced with self.find/self.find_all/
# query_selector/self._wait.for_element_count/self._wait.for_custom/
# PlaywrightError/PlaywrightTimeoutError; no dedicated unit test exercises
# this file's real internals, so only the regression suite validates it —
# see the migration commit for the design review that covers this gap).
# Also cleaned: pages/compare_page.py (By/WebElement/is_displayed()/
# exception-type usage replaced with self.find_all/query_selector_all/
# is_visible/PlaywrightError/PlaywrightTimeoutError; the outerHTML
# diagnostic read was fixed via self.js(...) rather than a literal
# get_attribute("outerHTML") rename, since Playwright's get_attribute
# doesn't special-case DOM properties the way Selenium's does — see the
# migration commit's design review. Also no dedicated unit test exercises
# this file's real internals.
# Also cleaned: pages/environment_page.py (WebDriverWait+expected_conditions
# replaced with the existing SmartWait primitives — for_clickable/
# for_visibility/for_custom; the one until_not() negated wait has no named
# SmartWait equivalent and is expressed via for_custom with a both-arms
# condition, "element is None OR not element.is_visible()", rather than
# adding a method to SmartWait). Its unit test's fakes moved to the
# FakePlaywrightPage/FakePlaywrightElement pattern and its strict-xfail
# entry was lifted from conftest.py. Also cleaned: pages/interior_page.py
# (already partially migrated — for_clickable() calls were already routed
# through SmartWait but still passed a Selenium-style (By.CSS_SELECTOR, ...)
# tuple instead of a plain string; fixed, along with exception-type
# translation). get_attribute("innerText") was replaced with
# ElementHandle.inner_text() rather than a literal rename — Playwright's
# get_attribute() doesn't fall back to DOM properties the way Selenium's
# does, so a literal rename would have made every seat-switch check
# silently report FAIL forever. test_interior_page.py's _FakeSeatElement
# updated to match (get_attribute -> inner_text). Also cleaned:
# pages/locators/configurator_locators.py — dead scaffolding with zero
# consumers anywhere in the codebase (every value was already
# (By.CSS_SELECTOR, "") — an empty selector). Converted each placeholder
# to a bare "" string and dropped the By import; class/attribute names
# unchanged, pages/locators/__init__.py untouched. Also cleaned:
# pages/view_page.py — this completes every page file in Phase 5. Only a
# dead WebDriver type hint and one live is_displayed() -> is_visible()
# call; plugins/validators/views.py was already fully Playwright-clean
# (no Selenium import at all, unlike colors.py/environment.py/
# compare.py/interior.py's own separate plugin-level Selenium debt).
#
# adapters/base.py — RESOLVED (2026-08-01). Previously INTENTIONALLY
# DEFERRED to Phase 8 (Adapters + Execution Engine): dependency
# verification found SniffContext's four Selenium calls (current_url,
# title, find_elements(By...), execute_script) already degraded to safe
# defaults ("" /0/None) against the real Playwright driver in production,
# which made MSILNexaAdapter.sniff() (ctx.css_count(...) > 0) always
# return False — silently falling through to the generic/heuristic tiers
# even on a genuine MSIL/NEXA page (matched discovery/variant_
# discovery.py's own documented gap, lines 54-67 at the time). The
# original deferral reasoned that migrating SniffContext would re-enable
# the adapter fast-path as an unavoidable side effect, changing which
# tier discovers MSIL/NEXA's variants — a live change to MSIL's execution
# flow, which the frozen-baseline rule protects — and required design +
# explicit approval before touching it in isolation.
#
# Explicit approval given (2026-08-01) to supersede that deferral: this
# is a confirmed defect (SniffContext silently and unconditionally
# disabling the adapter tier), not a stylistic migration nicety, and
# CLAUDE.md's frozen-baseline rule protects MSIL's *behavior*
# (PASS/FAIL outcomes, selectors, validation flow), not which internal
# discovery tier happens to reach it — MSILNexaAdapter.discover_variants()
# still wraps the exact same, untouched pages/variant_page.py VariantPage
# either way. SniffContext migrated to real Playwright calls
# (query_selector_all/.url/.title()/evaluate) — no feature flag, no
# compatibility shim: the ratchet's own "must only shrink" rule (see
# test_ratchet_list_shrinks_with_migration below) means a fixed file is
# removed from this set outright, not gated. tests/unit/test_adapter_sdk.py's
# 3 SniffContext/MSILNexaAdapter tests moved from FakeDriver/FakeElement
# to FakePlaywrightPage/FakePlaywrightElement (assertions unchanged —
# test_msil_sniff_gates_on_the_expand_control's expected True/False
# outcomes were already correct, only the fixture type masked the bug).
#
# Also cleaned: plugins/validators/colors.py (By/find_elements replaced
# with query_selector_all; execute_script replaced with evaluate, packing
# the two extra args into a single list since Playwright's evaluate()
# takes one arg where Selenium's execute_script took *args). Affected
# tests in test_plugin_prechecks.py and test_colors_state_guard.py moved
# to the FakePlaywrightPage/FakePlaywrightElement pattern.
# test_colors_fove_integration.py's one remaining xfail
# (test_blind_colors_reconcile_to_fail_and_populate_fove_out) is
# unaffected by this change — confirmed via --runxfail that it still
# genuinely fails on engines/functional_outcome/state_capture.py's own
# (separate, untouched) Selenium dependency, not on anything in colors.py;
# left as-is.
#
# Also cleaned: utils/screenshot.py (Finding 4) — save_screenshot() ->
# screenshot(path=...), element.screenshot(path=...) unchanged (Playwright's
# ElementHandle.screenshot() already matched), page_source -> content(),
# get_log("browser") replaced entirely by reading driver._ucip_console_log
# directly (Playwright has no pull-based get_log(); the push-based buffer
# BrowserManager._attach_console_buffer attaches is the established
# diagnostics/console_harvester.py pattern reused here, not a new one).
# Also fixed a pre-existing, Selenium-unrelated bug found during real-
# browser verification: capture_element() called
# self._build_filename(name, suffix="element.png") but _build_filename()
# has never accepted a suffix kwarg (only ext) — this predates the
# migration entirely and would have raised TypeError under Selenium too.
# Corrected to ext="element.png".
#
# Also cleaned: runner/execution_engine.py (Finding 2) — but ONLY the
# three narrow, verified-unrelated-to-MSIL fixes: driver.refresh() ->
# reload() (_reset_for_next's hard-refresh fallback), driver.page_source
# -> content() (_save_failure_artifacts' DOM snapshot), and
# driver.execute_script passed as a bare callback -> the established
# discovery.webgl.bridge.make_js_exec(driver) adapter (already used by
# discovery/variant_discovery.py/one3d_prober.py for this exact
# Callable[[str], Any] shape), fixing _maybe_refresh_runtime_api's late
# runtime-API re-probe, which was silently a no-op under a real Playwright
# driver until now. None of these three touch AdapterRegistry, SniffContext,
# or variant-discovery routing — the Phase-8 deferral immediately above
# (adapters/base.py's SniffContext re-enabling the MSIL adapter fast-path)
# is completely unaffected and still stands. test_runtime_api_late_refresh.py
# moved to the FakePlaywrightPage pattern (make_js_exec requires .evaluate(),
# not .execute_script()).
# NOT fixed here, deliberately out of Finding 2's scope: _reuse_scout_
# blueprint's self._driver.current_url / self._driver.title (still
# Selenium-shaped, still broken under a real driver) — a separate, not-
# yet-dependency-verified finding. tests/unit/test_phase6_runtime.py's 4
# scout-blueprint-reuse xfails are unaffected by this commit; confirmed
# via --runxfail they fail earlier, in discovery/selector_recipe.py's own
# re_resolve_components (driver.evaluate on the test's Selenium-shaped
# FakeDriver fixture) — unrelated to any of the three fixes here.
# RESOLVED in Phase 12 (Migration Sign-Off Roadmap) — current_url -> .url,
# title -> .title() (a Playwright method, not a property; the old code
# silently stored a bound method as the blueprint's title string, never
# raising). Confirmed independent of adapters/base.py's SniffContext
# deferral immediately above: this path never touches AdapterRegistry or
# variant-discovery routing, only the reused blueprint's own url/title
# metadata. tests/unit/test_phase6_runtime.py's _reuse_driver() fixture
# moved from FakeDriver/FakeElement to FakePlaywrightPage/
# FakePlaywrightElement (selector_recipe.py's own re_resolve_components/
# spot_check_pattern_components were already Playwright-native — the
# fixture was the only remaining gap), unblocking all 4 scout-blueprint-
# reuse tests.
#
# Also cleaned: runner/precondition_gate.py (Migration Sign-Off Roadmap,
# Phase 1) — the universal "verify before executing" gate every plugin
# passes through. find_elements(by, selector) -> query_selector_all(query),
# with an explicit xpath= prefix for the two XPath-flavored _ENTRY_KEYS
# (matching the convention tests/unit/test_live_regression_fixes.py's
# accessories-gating test already committed to); is_displayed() ->
# is_visible(). discovery/selector_recipe.py's self-healing branch and
# utils/waits.py's SmartWait.for_react_settle (steps 1 and 5) were already
# Playwright-native and needed no changes. Confirmed only 2 of the gate's 4
# candidate test files actually exercised the broken call sites (non-empty
# selectors) — tests/unit/test_pipeline_and_matrix.py and
# tests/unit/test_observability_hooks.py's gate tests use selectors={}
# (the "indeterminate" path) and were left untouched.
#
# Also cleaned: plugins/validators/toggles.py (Migration Sign-Off Roadmap,
# Phase 2) — all 8 call sites (_any_live, _fove_observe's own candidate-
# liveness check, _wait_class_state, _js_click, _validate_generic_toggle),
# not just the ones the roadmap originally named — dependency verification
# found _fove_observe has its own find_elements call distinct from
# diagnostics/function_tracer.py's separate internals (unaffected at the
# time; migrated separately in Phase 10 — diagnostics/ was never in
# SCANNED_DIRS, so neither file ever appeared in this ledger).
# execute_script("arguments[0].
# click();", el) simplified to el.click() — Playwright elements click
# natively. Two test fixtures (test_live_regression_fixes.py's
# _ButtonWorld/_MultiChannelButtonWorld) detected clicks by matching that
# exact script string in their router; since the new code never sends it,
# the click side effect moved onto the fake element's own .click()
# override instead — the same monkey-patching technique those fixtures
# already used for find_elements/query_selector_all, just relocated.
#
# Also cleaned: plugins/validators/environment.py (Migration Sign-Off
# Roadmap, Phase 3) — its one call site, precheck()'s
# find_elements(By.CSS_SELECTOR, css) -> query_selector_all(css).
# run()/_fove_before()/_fove_after() already delegated entirely to
# already-migrated collaborators (EnvironmentPage, StateCapture,
# VerificationEngine) with no Selenium code of their own. Dependency
# verification found tests/unit/test_environment_fove_integration.py's
# 2 tracked xfails were never actually blocked by precheck()'s bug (none
# of its 11 tests call precheck() at all) — the real cause was the test's
# own FakeDriver lacking .evaluate(), needed by the already-migrated
# StateCapture/VerificationEngine it exercises via run(). Converting the
# test's shared fixture to FakePlaywrightPage (in scope regardless, as
# this phase's paired test file) resolved both as a side effect.
#
# Also cleaned: plugins/validators/generic_capability.py (Migration
# Sign-Off Roadmap, Phase 4) — all 5 call sites: precheck()'s and run()'s
# existence checks, the verify-loop's per-click re-query + click, and the
# post-loop best-effort restore click (previously a standalone JS
# querySelectorAll+click, now query_selector_all(css)[0].click() like
# everywhere else in the file). Dependency verification corrected the
# roadmap's own test-file list: tests/unit/test_generic_capability_
# confirmation.py tests discovery/generic_capability_confirmation.py, a
# different file (migrated separately in Phase 11 — never in this ledger
# either, same duck-typed-driver blind spot as function_tracer.py) that
# this file has no code dependency on despite the similar name -- confirmed
# via a repo-wide grep that tests/unit/test_generic_capability_plugin.py is
# GenericCapabilityPlugin's only test file. That file's _ItemsWorld
# fixture previously distinguished a verify click from the restore click
# via two different literal script strings; since both collapse to
# element.click() now, and real Playwright hands back a fresh
# ElementHandle per query_selector_all() call for the same node (so
# there's no element-identity signal to split on, here or in production),
# click_log now records every click by index including the restore --
# 3 assertions updated to match (e.g. [0, 1, 2] + a separate restore
# counter -> [0, 1, 2, 0]). Resolved 4 tracked xfails, same VerificationEngine-
# needs-.evaluate() root cause as Phase 2/3.
#
# Also cleaned: plugins/validators/interior.py (Migration Sign-Off
# Roadmap, Phase 5) — precheck()'s two call sites,
# find_elements(By.CSS_SELECTOR, css) -> query_selector_all(css) and
# is_displayed() -> is_visible(). Structurally identical to Phase 3
# (environment.py): run()/_fove_capture_hook()/_fove_reconcile() already
# delegated entirely to already-migrated InteriorPage/StateCapture/
# self_consistency. tests/unit/test_interior_fove_integration.py's 1
# tracked xfail was confirmed unrelated to precheck() (none of its 11
# tests call it) -- same VerificationEngine-needs-.evaluate() root cause,
# resolved by converting the paired test's shared fixture regardless.
# pages/interior_page.py (a separate, earlier, already-completed phase
# of this same overall migration effort, unrelated to this roadmap's own
# phase numbering) was not touched.
#
# Also cleaned: plugins/validators/slider_capability.py AND its own
# separately-tracked test file, tests/unit/test_slider_capability_plugin.py
# (Migration Sign-Off Roadmap, Phase 6) — the production file's 2
# find_elements(By.CSS_SELECTOR, css) -> query_selector_all(css) sites
# were mechanical; discovery/slider_confirmation.py, which run() delegates
# all real keyboard-interaction logic to, was already fully Playwright-
# native (el.press(), el.evaluate(), driver.evaluate()) and needed no
# changes. The test file's own _FakeSliderElement fake was still fully
# Selenium-shaped (send_keys()/Keys.ARROW_RIGHT, no .evaluate() at all)
# and had never been updated to match slider_confirmation's real API --
# this silently caused 4 of the file's 13 tests to xfail (read_value()
# calling the fake's nonexistent .evaluate() raised, caught by its own
# try/except, always degrading to "no readable value"). Redesigned the
# fake to speak Playwright's real API (get_attribute() unchanged,
# evaluate() added for tagName/.value, send_keys()->press() with plain
# "ArrowRight"/"ArrowLeft" strings matching what interact() actually
# sends) rather than just swapping the driver wrapper. Resolved all 4
# xfails; both KNOWN_SELENIUM_FILES entries removed together since this
# was the test file's only literal selenium import.
#
# Also cleaned: validators/base_validator.py (Migration Sign-Off Roadmap,
# Phase 7) — the one shared execute_script(script) call in js(), inherited
# by every validator subclass, plus the file's own dead WebDriver type
# hint (this file has no `from __future__ import annotations`, so simply
# deleting the import without replacing the hint would have raised
# NameError at class-definition time, not just left stale documentation).
# js() is a generic single-argument helper called by every subclass with
# arbitrary script text -- read every call site across dom_validator.py/
# js_validator.py/one3d_api_validator.py (dozens) before touching
# anything: all use bare top-level `return` or a plain no-return
# statement, none use arguments[N]. execute_script(script) ->
# evaluate(f"() => {{ {script} }}"), the same arrow-wrap
# discovery/webgl/bridge.py's make_js_exec uses, inlined directly since
# js() already IS the equivalent bound-method callable. Confirmed zero
# test coverage exists for js() anywhere, direct or indirect (searched
# for One3DAPIValidator(/.page_ready(/One3DApiPlugin().run( across the
# whole suite) -- validated via real Playwright only.
#
# validators/one3d_api_validator.py and validators/js_validator.py were
# NOT removed from this list despite having no independent Selenium call
# site of their own beyond the now-fixed js() inheritance -- both still
# carried their own separate, unfixed `from selenium.webdriver.remote.
# webdriver import WebDriver` dead type hint (confirmed directly, not
# assumed), out of this phase's scope (only base_validator.py was
# approved). RESOLVED in Phase 12 (Migration Sign-Off Roadmap) — see the
# closure note below.
#
# Also cleaned: validators/dom_validator.py (Migration Sign-Off Roadmap,
# Phase 8) — the roadmap card named only get_log("browser") (no_js_errors());
# dependency verification found 5 more call sites in the same file: the
# dead WebDriver type hint, current_url (_is_relevant_error()'s same-origin
# check), find_elements x2 (element_count(), attribute_equals()), and
# is_displayed() (_safe_displayed()). attribute_equals() has zero callers
# anywhere in the repo but was fixed anyway for file-wide consistency
# (same two-line pattern as element_count()). get_log("browser") ->
# reading driver._ucip_console_log directly, the established
# utils/screenshot.py/diagnostics/console_harvester.py pattern.
#
# The current_url -> url fix had a real cross-file test consequence,
# caught before implementing: tests/unit/test_live_regression_fixes.py's
# _dom_validator() helper built a FakeDriver (which has .current_url, not
# .url) — of its 5 tests, 4 reach the identical outcome whether the URL
# comparison works or silently raises (caught by _is_relevant_error()'s
# own except/pass), but test_third_party_and_resource_errors_ignored
# genuinely depends on .url correctly identifying a third-party origin to
# filter one of its 3 entries — converting the helper to FakePlaywrightPage
# (plus its get_log mock -> a plain ._ucip_console_log attribute) was
# required to avoid a real regression, not optional cleanup.
# tests/integration/test_learning_mode_repair.py needed zero test changes
# — its one blocked test was already written against FakePlaywrightPage,
# waiting only on this fix, the same shape as Phase 1's accessories test.
#
# Phase 12 (Migration Sign-Off Roadmap, closure) — SCANNED_DIRS widened to
# every directory in the repo containing .py files (config/diagnostics/
# engines/gui/reports added); all five scanned clean (zero selenium
# imports), so this added nothing to the set below. A repo-wide sweep for
# the duck-typed-driver blind spot (files using Selenium method names
# without ever importing selenium — the same pattern that has surfaced a
# real bug in nearly every phase) found three previously-untracked, then-
# broken call sites, all fixed: plugins/validators/compare.py's hard-
# refresh fallback (driver.get -> goto — a LIVE production path, not a
# diagnostic tool) and tools/webgl_inspect.py / tools/webgl_validate.py
# (same driver.get -> goto, standalone CLI tools). Also closed this
# phase: validators/js_validator.py and validators/one3d_api_validator.py's
# dead WebDriver type hints (deferred since the base_validator.py phase);
# validators/element_validator.py deleted outright (confirmed dead code,
# zero callers anywhere, no paired test file) rather than migrated, which
# also let tests/conftest.py drop its own selenium import (NoSuchElement-
# Exception + FakeDriver.find_element existed solely to simulate
# element_validator.py's own exception handling, confirmed via a repo-
# wide grep that nothing else called .find_element, singular, at all);
# tools/webgl_diagnostics.py deleted outright (a one-off Phase-2.5
# investigation script for an already-diagnosed historical renderer-
# timeout bug, its findings archived in docs/, not wired into anything —
# and its core technique, per-call driver.set_script_timeout(), has no
# Playwright equivalent, so migrating it in place was never an option,
# only redesign or removal); tests/integration/test_spresso_mat_swap_bug.py
# migrated (a live, opt-in-only bug-reproduction tool for a real, still-
# open production bug — its one driver.set_script_timeout() call was a
# droppable defensive guard-rail, not central to the repro logic, unlike
# webgl_diagnostics.py's use of the same method as its core measurement
# technique). adapters/base.py was, at the time, the sole deliberate
# holdout — see its own dedicated resolution note above: migrated
# 2026-08-01, closing the migration entirely. KNOWN_SELENIUM_FILES is now
# empty; kept as a set (not deleted) so a future regression has an
# obvious, already-wired place to land and immediately fail
# test_no_new_selenium_imports below.
KNOWN_SELENIUM_FILES = set()


def _current_selenium_files():
    hits = set()
    for d in SCANNED_DIRS:
        for path in (PROJECT_ROOT / d).rglob("*.py"):
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                text = path.read_text(encoding="latin-1")
            if IMPORT_PATTERN.search(text):
                hits.add(path.relative_to(PROJECT_ROOT).as_posix())
    return hits


def test_no_new_selenium_imports():
    current = _current_selenium_files()
    new = current - KNOWN_SELENIUM_FILES
    assert not new, (
        "NEW selenium imports introduced outside the tracked migration list "
        f"(forbidden — the pure-Playwright migration only shrinks this list): {sorted(new)}"
    )


def test_ratchet_list_shrinks_with_migration():
    current = _current_selenium_files()
    stale = KNOWN_SELENIUM_FILES - current
    assert not stale, (
        "These files no longer import selenium — remove them from "
        f"KNOWN_SELENIUM_FILES so the ratchet tightens: {sorted(stale)}"
    )
