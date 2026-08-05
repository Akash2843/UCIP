"""
MCAP v2
runner/execution_engine.py — Per-browser-session orchestrator.

"Understand First -> Execute Second": right after launch, the engine calls
discovery.analyzer.analyze() to build a WebsiteBlueprint, matches it against
plugins.registry via discovery.capability_engine to build an ExecutionPlan,
then runs ONLY the capability steps that were actually discovered — nothing
is assumed about which modules exist ahead of time. A discovered component
with no matching plugin is logged as "New Component Detected" and skipped,
never failed.

Preserved from v1.0 unchanged: VariantResult (now runner/variant_result.py,
re-exported here), pause/stop via threading.Event, per-module timing,
JS-error harvesting, on-failure DOM snapshot + console dump (now
diagnostics/failure_artifacts.py), debug_variant_limit, and the generic
result normalisation that already understood dict/list/bool return shapes
(now also the natural home for List[dict]-shaped plugin results).
"""
from __future__ import annotations

import threading
import time
import traceback
from typing import Callable, Dict, List, Optional

from playwright.sync_api import Page

from config.settings import Settings
from plugins.base import status_from_nested_dict
from utils.logger import AutoLogger

# Optional, off-by-default observability (docs/FLIGHT_RECORDER_DESIGN.md).
# No-op that costs one dict lookup when disabled.
from diagnostics.hooks import on_plugin_exception

# Shared console buffer (diagnostics/console_harvester.py): get_log('browser')
# is destructive, and forensic consumers (oracle mismatch evidence) now drain
# it mid-module — reading through the harvester's named cursors keeps this
# engine's per-module js_errors and on-failure console dump seeing every
# entry regardless of who drained the driver first.
from diagnostics import console_harvester, failure_artifacts

# VariantResult (High Priority #3, 2026-08): extracted to its own module —
# it's a pure data model with no dependency on ExecutionEngine, and is
# already imported standalone by reports/, gui/, and engines/. Re-exported
# here unchanged so every existing `from runner.execution_engine import
# VariantResult` keeps working exactly as before.
from runner.variant_result import VariantResult  # noqa: F401 (re-export)

# Chunk placeholder ParallelRunner uses when up-front discovery found no
# variant-selection UI: it only sizes the pool at 1 worker — each worker
# re-discovers and applies its own implicit-variant naming, so this string
# is never used as a variant name or shown in a report.
IMPLICIT_CHUNK = "__IMPLICIT_WHOLE_PAGE__"

# Honest name for the whole-page validation pass when a site has no
# discoverable variant selection at all and no usable page title. Never a
# fabricated "variant": the row is annotated as implicit in the Variant Map.
IMPLICIT_FALLBACK_NAME = "Implicit Whole-Page Validation"


# ── ExecutionEngine ───────────────────────────────────────────────────────────
class ExecutionEngine:
    """
    Drives the complete discover-then-validate workflow for one Chrome
    session. Designed to be called from TestRunner (single browser) and
    ParallelRunner (multi-browser thread pool) without modification.
    """

    def __init__(
        self,
        driver: Page,
        logger: AutoLogger,
        browser_id: int = 1,
        progress_callback: Optional[Callable[[str, str, float], None]] = None,
        pause_event: Optional[threading.Event] = None,
        stop_event: Optional[threading.Event] = None,
        settings: Optional[Settings] = None,
    ) -> None:
        self._driver    = driver
        self._logger    = logger
        self._browser_id = browser_id
        # Injected configuration (Phase 6): the singleton is only the
        # composition-root default, so tests and multi-config embedding
        # can pass their own settings object.
        self._cfg       = settings or Settings()
        self._progress  = progress_callback
        # pause_event: SET = running, CLEAR = paused (wait until set)
        self._pause_event = pause_event or threading.Event()
        self._pause_event.set()   # default: not paused
        # stop_event mirrors pause_event's own sharing design (High
        # Priority #3, 2026-08): a caller managing several engines at once
        # (ParallelRunner) passes the SAME Event to every engine it
        # constructs, including ones not built yet at the moment stop() is
        # called — closing a registration-order race that a per-engine-only
        # stop() could never close no matter when it's called. A caller
        # with just one engine (TestRunner, DiscoveryRunner) omits it, and
        # this falls back to a private Event exactly as before this
        # parameter existed — stop()/_should_stop() behave identically
        # either way, since both only ever touch self._stop_event, never
        # caring whether it's shared or private.
        self._stop_event  = stop_event or threading.Event()

        # Populated by run() — exposed for reporting.
        self.last_blueprint = None
        self.last_plan = None

    # ── Control ───────────────────────────────────────────────────────────
    def stop(self) -> None:
        self._stop_event.set()

    def pause(self) -> None:
        self._pause_event.clear()

    def resume(self) -> None:
        self._pause_event.set()

    # ── Understand (launch + discovery), reusable by the parallel scout ──
    def understand(self, url: Optional[str] = None,
                   scout_blueprint=None, discovery_only: bool = True) -> Optional[tuple]:
        """Launch the configurator and produce (blueprint, vp) — the
        complete "Understand First" step for this browser session. Returns
        None when the site itself failed to load (a hard failure).

        `scout_blueprint` (Phase 6, audit D4): a blueprint another session
        already discovered for this URL. When given, this session skips
        the expensive semantic re-discovery IF the scout's components
        re-validate live (Phase 5 recipe re-tagging + pattern spot check);
        any validation failure falls back to a full fresh analysis.
        Variant discovery always runs live — selection needs a verified
        picker bound to THIS session.

        `discovery_only` (Universal Discovery Increment 2b): True by
        default, meaning this call must never interact with the page
        beyond what discovery already did before this parameter existed
        — the optional generic-capability confirmation click
        (discovery.generic_capability_confirmation, off by default via
        its own config flag) is structurally gated on this being False,
        not just on its own config flag. Only run() (below) passes
        False, since it — unlike a caller invoking understand() directly
        for discovery-only inspection — always proceeds into full
        per-variant interaction regardless.
        """
        import adapters  # noqa: F401  (import side effect: registers all adapters)
        from adapters.registry import AdapterRegistry
        from discovery import analyzer, variant_discovery
        from pages import LaunchPage, VariantPage

        target_url = url or self._cfg.url

        # ── LAUNCH ──────────────────────────────────────────────────
        # Readiness is generic-first; adapters may contribute optional
        # ready-hint selectors that can only SHORTEN detection on a
        # matching site (the engine itself knows no selector).
        ready_hints = [getattr(a, "ready_hint", "") for a in AdapterRegistry.all()]
        self._logger.set_context(module="launch", browser_id=self._browser_id)
        launch = LaunchPage(self._driver, self._logger)
        if not launch.open(target_url, ready_hints=ready_hints, should_stop=self._should_stop):
            self._logger.error("Site failed to load. Aborting run.")
            return None

        # ── UNDERSTAND FIRST — discover before executing ─────────────
        vp_holder: Dict[str, object] = {}

        def _discover_variants() -> List[str]:
            vp_holder["vp"], names, vp_holder["variant_map"] = variant_discovery.discover(
                self._driver, self._logger, should_stop=self._should_stop
            )
            return names

        self._logger.set_context(module="discovery", browser_id=self._browser_id)

        blueprint = None
        if scout_blueprint is not None:
            blueprint = self._reuse_scout_blueprint(scout_blueprint, _discover_variants)

        if blueprint is None:
            blueprint = analyzer.analyze(
                self._driver, self._logger,
                timeout=self._cfg.timeout,
                discover_variants=_discover_variants,
                discovery_only=discovery_only,
                should_stop=self._should_stop,
            )
        # Variant Map: which adapter/path found each variant — attached
        # post-hoc since analyzer.analyze()'s discover_variants callback
        # contract only returns names (unchanged, to avoid touching its
        # tested logic for a detail the engine already has in hand here).
        blueprint.variant_map = vp_holder.get("variant_map") or {}

        # Guard against context["vp"] ever being None (e.g. discover_variants
        # raising before assigning) rather than assuming vp_holder is populated.
        vp = vp_holder.get("vp") or VariantPage(self._driver, self._logger)
        return blueprint, vp

    def _reuse_scout_blueprint(self, scout_blueprint, discover_variants) -> Optional[object]:
        """Validate the scout's components against THIS session's live page
        and, when they hold, build this session's blueprint from them —
        skipping the semantic re-discovery sweep. Returns None when the
        live page disagrees with the scout (caller re-discovers fresh)."""
        import copy
        import time as _time

        from discovery import selector_recipe
        from discovery.blueprint import WebsiteBlueprint
        from discovery.pipeline import PhaseRecord

        t0 = _time.perf_counter()
        components = copy.deepcopy(scout_blueprint.components)
        resolved, failed = selector_recipe.re_resolve_components(self._driver, components)
        spot_ok = selector_recipe.spot_check_pattern_components(self._driver, components)
        if failed or not spot_ok:
            self._logger.warning(
                "Scout blueprint did not re-validate on this session "
                f"({len(failed)} recipe failure(s), spot_check={'ok' if spot_ok else 'failed'}) "
                "— running full discovery",
                module="DISCOVERY",
            )
            return None

        variants: List[str] = []
        try:
            variants = discover_variants()
        except Exception as exc:
            self._logger.warning(f"Variant discovery failed: {exc}", module="DISCOVERY")

        blueprint = WebsiteBlueprint(
            url=self._driver.url,
            title=self._driver.title(),
            variants=variants,
            components=components,
            one3d=scout_blueprint.one3d,
            framework=scout_blueprint.framework,
            region=scout_blueprint.region,
            phase_records=[PhaseRecord(
                name="scout_blueprint_reuse", status="ok",
                duration_s=_time.perf_counter() - t0,
                summary=(
                    f"{len(components)} component(s) reused from the scout "
                    f"session ({resolved} re-tagged from recipes); variants "
                    f"re-discovered live"
                ),
            )],
        )
        self._logger.info(
            "Reusing scout blueprint — semantic re-discovery skipped "
            f"({len(components)} component(s), live-validated)",
            module="DISCOVERY",
        )
        return blueprint

    # ── Entry point ───────────────────────────────────────────────────────
    def run(self, url: Optional[str] = None, only_variants: Optional[List[str]] = None,
            scout_blueprint=None) -> List[VariantResult]:
        """Discover the configurator at `url` (or the configured default),
        then execute only the validations its discovered capabilities support.

        `only_variants`, when given, restricts the per-variant loop to that
        subset (in that order) after discovery — this is how ParallelRunner
        assigns each browser session its own chunk of an otherwise fully
        auto-discovered variant list. `scout_blueprint` lets those workers
        reuse the scout session's validated discovery (see understand()).
        """
        import plugins  # noqa: F401  (import side effect: registers all plugins)
        from plugins.registry import PluginRegistry
        from discovery import capability_engine

        self._logger.set_context(browser_id=self._browser_id)
        results: List[VariantResult] = []
        target_url = url or self._cfg.url

        # Universal Discovery Increment 2b: run() always proceeds into
        # full per-variant interaction, so its own discovery pass is not
        # "discovery-only" the way a direct understand() call is —
        # discovery_only=False here is what lets the (still off-by-
        # default) generic-capability confirmation click ever fire.
        outcome = self.understand(
            target_url, scout_blueprint=scout_blueprint, discovery_only=False)
        if outcome is None:
            return results
        blueprint, vp = outcome
        self.last_blueprint = blueprint

        target_variants, is_implicit = self._resolve_target_variants(
            blueprint.variants, only_variants, blueprint.title
        )
        if is_implicit:
            # Per the "never abort just because the structure is
            # unfamiliar" policy: no variant-selection UI could be
            # discovered AND verified on this page, but everything else
            # discovery *did* find — colors, toggles, environment, generic
            # components — still deserves to run and be reported instead
            # of a blank result. The whole page runs as ONE honestly-named
            # implicit pass; a placeholder "variant" is never invented.
            self._logger.warning(
                "No verified variant-selection UI discovered — running a "
                f"single implicit whole-page validation ('{target_variants[0]}') "
                "so already-discovered components still get validated and "
                "reported. This is not a variant; see the Variant Map.",
                module="DISCOVERY",
            )
            blueprint.variant_map = dict(blueprint.variant_map or {})
            blueprint.variant_map[target_variants[0]] = {
                "source": "implicit_whole_page",
                "reason": "no variant-selection UI discovered and verified",
            }

        if self._cfg.debug_mode:
            limit = self._cfg.debug_variant_limit
            if len(target_variants) > limit:
                self._logger.warning(
                    f"debug_mode: limiting variants to {limit} "
                    f"(was {len(target_variants)})"
                )
                target_variants = target_variants[:limit]

        # Picker-declared capabilities (Phase 2): a compare step exists
        # only when the discovered picker declares it — never injected by
        # the classifier as if every configurator had a compare tray.
        self._declare_picker_capabilities(blueprint, vp, target_variants)

        # Capability planning — recorded as a lifecycle phase so the
        # Self-Evaluation artifact sees the full understand→plan timeline.
        from discovery.pipeline import PhaseRecord
        plan_t0 = time.perf_counter()
        plan = capability_engine.build_plan(blueprint, animation_wait=self._cfg.animation_wait)
        blueprint.phase_records.append(PhaseRecord(
            name="capability_planning", status="ok",
            duration_s=time.perf_counter() - plan_t0,
            summary=(
                f"{len(plan.steps)} step(s), "
                f"{sum(1 for e in plan.capability_matrix if not e.supported)} unsupported, "
                f"{len(plan.new_components)} unmatched"
            ),
        ))
        self.last_plan = plan
        est_checks, est_seconds = capability_engine.total_estimate(plan, len(target_variants))

        self._logger.section(
            f"EXECUTION PLAN  |  {len(plan.steps)} capability(ies) discovered  |  "
            f"{len(target_variants)} variant(s)  |  ~{est_checks} checks  |  "
            f"~{est_seconds / 60:.1f} min estimated"
        )
        for nc in plan.new_components:
            self._logger.warning(
                f"New Component Detected - Validation Module Not Implemented: "
                f"kind='{nc.kind}' ({nc.label or nc.count} found)",
                module="DISCOVERY",
            )

        total = len(target_variants)
        self._logger.set_context(browser_id=self._browser_id)
        self._logger.section(
            f"Browser-{self._browser_id}  |  {total} variant(s): {target_variants}"
        )

        context = {
            "vp": vp, "target_variants": target_variants, "blueprint": blueprint,
            # Optional heartbeat hook for long-running plugins (e.g.
            # accessories validating dozens of items over several
            # minutes) to report interim progress through the same
            # callback the engine uses — without it, a long step gives
            # no external signal and looks identical to a frozen browser.
            "notify": self._notify,
            # Step 2 (Functional Outcome roadmap): the resolved ExecutionPlan,
            # so a plugin can look up its own component's declared Expected
            # Outcomes (Step 1's Capability Matrix data) via
            # ValidationPlugin.expected_outcomes_for(). Purely additive — no
            # existing plugin reads this key, so no existing behavior changes.
            "plan": plan,
            # Stop-button fix (2026-08): _run_module()/the per-variant loop
            # already re-check _should_stop() at every module/variant
            # BOUNDARY, but a single plugin call (fn()) is opaque to the
            # engine once started — a plugin with its own internal per-item
            # loop (e.g. accessories validating dozens of items over several
            # minutes, pages/accessories_page.py's validate_all()) could not
            # be interrupted mid-loop, so clicking Stop appeared to do
            # nothing until that one plugin call finally returned on its
            # own. Exposing the SAME stop_event this engine already checks
            # lets a long-running plugin poll it between its own items
            # without owning or duplicating any stop semantics — purely
            # additive; a plugin that never reads this key behaves exactly
            # as before.
            "should_stop": self._should_stop,
        }

        # ── PER-VARIANT LOOP ─────────────────────────────────────────
        for idx, variant_name in enumerate(target_variants):
            if self._should_stop():
                break

            vr = VariantResult(variant_name, self._browser_id)
            self._notify(variant_name, f"STARTING [{idx+1}/{total}]", (idx / total) * 100)

            self._logger.set_context(
                variant=variant_name, module="", browser_id=self._browser_id
            )
            self._logger.section(
                f"VARIANT [{idx+1}/{total}]  {variant_name}  (Browser-{self._browser_id})"
            )

            try:
                self._run_variant(variant_name, vr, plan, context,
                                   variant_index=idx, variant_count=total)
                # Step 5 (Functional Outcome roadmap): WARNING sits between
                # PASS and FAIL in severity — a module reporting WARNING
                # must not silently disappear into an overall PASS the way
                # it would have before this status existed at all.
                module_statuses = {m.get("status") for m in vr.modules.values()}
                if "FAIL" in module_statuses:
                    overall = "FAIL"
                elif "WARNING" in module_statuses:
                    overall = "WARNING"
                else:
                    overall = "PASS"
                vr.finish(overall)
            except Exception as exc:
                tb = traceback.format_exc()
                self._logger.error(f"CRITICAL error — {variant_name}: {exc}\n{tb}")
                # Duplicate artifact save (Medium, 2026-08): when this
                # exception is a module failure that already saved its own
                # artifacts in _run_module() (continue_on_failure=False),
                # don't capture the identical failure again here under a
                # generic "critical" label — this handler still logs and
                # marks the variant FAILED exactly as before either way, and
                # still saves fresh artifacts for any OTHER exception that
                # reaches here without having already done so.
                if not getattr(vr, "_module_failure_artifacts_saved", False):
                    self._save_failure_artifacts(variant_name, "critical", exc)
                vr.finish("FAIL", str(exc)[:300])

            results.append(vr)
            self._notify(variant_name, "COMPLETE", ((idx + 1) / total) * 100)
            self._logger.timing(f"Variant {variant_name}", vr.duration_seconds)

            if idx < total - 1 and not self._should_stop():
                self._reset_for_next(variant_name, vp)

        # ── ONCE-PER-RUN steps after the per-variant loop ─────────────
        results.extend(self._run_once_per_run_steps(plan, context))
        return results

    def _run_once_per_run_steps(self, plan, context: dict) -> List[VariantResult]:
        """Run every once_per_run PlanStep (e.g. compare) after the
        per-variant loop. Scheduled purely off PlanStep.frequency — no
        kind is special-cased here.

        A stop request used to abort this loop silently — no log line, no
        result row — which made a genuinely-skipped once-per-run step
        (e.g. compare cut short by the user) indistinguishable in the
        report from one that simply never existed. Now it produces an
        explicit SKIP result with the reason, same as any other skip."""
        out: List[VariantResult] = []
        for step in plan.steps:
            if step.frequency != "once_per_run":
                continue
            if self._should_stop():
                self._logger.warning(
                    f"{step.kind.upper()} not run — stop was requested "
                    "before the once-per-run step was reached",
                    module=step.kind,
                )
                skip_vr = VariantResult(f"VARIANT_{step.kind.upper()}",
                                        self._browser_id, synthetic=True)
                skip_vr.add_module(step.kind, "SKIP", 0.0, [], [],
                                   "run stopped before this step was reached")
                skip_vr.finish("SKIP")
                out.append(skip_vr)
                break
            once_vr = self._run_once_step(step, context)
            if once_vr:
                out.append(once_vr)
        return out

    # ── Per-variant execution ─────────────────────────────────────────────
    def _run_variant(
        self,
        variant_name: str,
        vr: VariantResult,
        plan,
        context: dict,
        variant_index: int = 0,
        variant_count: int = 1,
    ) -> None:
        from plugins.registry import PluginRegistry
        from runner import precondition_gate

        steps = [s for s in plan.steps
                 if getattr(s, "frequency", "per_variant") != "once_per_run"]
        total = len(steps)
        for done, step in enumerate(steps, start=1):
            matches = PluginRegistry.plugins_for(step.kind)
            if not matches:
                continue
            plugin = matches[0]

            # Phase 9: never execute a plugin against a component that may
            # no longer exist, be interactive, or be state-stable by the
            # time this step actually runs — skip silently instead of
            # producing a false FAIL.
            pre = precondition_gate.check(self._driver, plugin, step.component, context)
            if not pre.ok:
                self._logger.skip(step.kind, reason=pre.reason or "precondition not met")
                vr.add_module(step.kind, "SKIP", 0.0, [], [], None)
                continue

            fn = lambda p=plugin, c=step.component: p.run(
                self._driver, self._logger, c, variant=variant_name, context=context
            )
            self._run_module(
                vr, step.kind, fn, step=(done, total),
                variant_index=variant_index, variant_count=variant_count,
                context=context,
            )

    # ── One-time step run after the per-variant loop ──────────────────────
    def _run_once_step(self, step, context: dict) -> Optional[VariantResult]:
        from plugins.registry import PluginRegistry
        from runner import precondition_gate

        kind = step.kind
        matches = PluginRegistry.plugins_for(kind)
        if not matches:
            return None
        plugin = matches[0]

        vr = VariantResult(f"VARIANT_{kind.upper()}", self._browser_id, synthetic=True)
        self._logger.set_context(
            variant=vr.variant_name, module=kind, browser_id=self._browser_id
        )

        pre = precondition_gate.check(self._driver, plugin, step.component, context)
        if not pre.ok:
            self._logger.skip(kind, reason=pre.reason or "precondition not met")
            vr.add_module(kind, "SKIP", 0.0, [], [], None)
            vr.finish("SKIP")
            return vr

        self._logger.section(f"{kind.upper()} VALIDATION")

        fn = lambda: plugin.run(
            self._driver, self._logger, step.component, variant=vr.variant_name, context=context
        )
        self._run_module(vr, kind, fn, step=(1, 1))

        mod = vr.modules.get(kind)
        if mod:
            if mod["checks"] and all(c.get("status") == "SKIP" for c in mod["checks"]):
                mod["status"] = "SKIP"
            vr.finish(mod["status"])
        else:
            vr.finish("SKIP")
        return vr

    # ── Late runtime-API refresh ────────────────────────────────────────
    def _maybe_refresh_runtime_api(self) -> None:
        """Cheap single-shot re-probe, called once per module boundary.

        Discovery's own bounded retry window (discovery/one3d_prober.py)
        can't always outlast a slow-attaching runtime API under a
        software-rendered (headless) 3D engine -- observed live: several
        minutes of real attach delay against a much shorter bounded
        budget on one site, even though the exact same URL attached
        instantly under normal GPU rendering. Every module boundary is
        an already-idle moment on this same thread/driver to look again
        with a single non-blocking detect() call (no retry loop of its
        own) -- self-terminating the instant it succeeds, and a no-op
        forever after on a genuinely DOM-only site or once already found.

        Race fix (2026-08-0X): in parallel execution, every worker's
        WebsiteBlueprint.one3d starts as the SAME RuntimeApiInfo object
        reference — _reuse_scout_blueprint() deliberately shares it (unlike
        components, which are deep-copied) so one worker's late detection
        can still help siblings that haven't detected it themselves yet.
        Mutating that shared object's fields one at a time let a concurrent
        reader on another thread observe a torn, partially-updated state
        (e.g. present=True but inventory still None) — reproduced live with
        real threads. Building the replacement fully off to the side and
        publishing it with ONE assignment (`self.last_blueprint.one3d =
        new_info`) is enough to fix this WITHOUT a lock: a single attribute
        assignment is atomic under the GIL, so any reader of
        self.last_blueprint.one3d / context["blueprint"].runtime_api
        (colors' engine-signal, toggles.py's FOVE runtime_api_crosscheck)
        always sees either the complete old value or the complete new one,
        never a partial one.

        Trade-off accepted: this replaces THIS worker's own blueprint's
        one3d reference, so it no longer propagates to sibling parallel
        workers still sharing the original object (each of those now needs
        its own successful detect() on its own next module boundary,
        exactly as this method is already designed to provide). That
        cross-worker propagation was never a documented, relied-upon
        feature — see the module's own docstring history — only an
        incidental side effect of the shared reference; giving it up is
        the deliberate, sole trade-off of the fix.

        Does NOT retroactively schedule the dedicated runtime-API
        validation modules themselves (those were already fixed by
        capability planning before execution started); this only unblocks
        the corroboration consumers that read the blueprint live.

        The detect+enumerate probe itself lives in discovery.runtime_api.
        late_refresh (High Priority #3, 2026-08) — extracted there since
        it's Runtime API Discovery logic, not orchestration; this method
        keeps only the short-circuit check and the atomic publish, which
        genuinely are this engine's job (deciding WHEN to look and how to
        expose the result to the rest of the run).
        """
        runtime_api = self.last_blueprint.one3d if self.last_blueprint else None
        if runtime_api is None or runtime_api.present:
            return

        from discovery.runtime_api import late_refresh
        from discovery.webgl import bridge as webgl_bridge

        js_exec = webgl_bridge.make_js_exec(self._driver)
        info = late_refresh.probe(js_exec)
        if info is None:
            return

        # Fully-formed replacement, built off to the side — nothing else
        # can observe a partially-populated version of this object, since
        # it is never shared until the single assignment below.
        self.last_blueprint.one3d = info

        self._logger.info(
            f"Runtime API detected late (window.{info.global_name}) — Discovery's "
            "early probe missed it; every module from here on will see it",
            module="DISCOVERY",
        )

    # ── Module execution wrapper ──────────────────────────────────────────
    def _run_module(
        self,
        vr: VariantResult,
        module_name: str,
        fn: Callable,
        step: tuple = (0, 0),
        variant_index: int = 0,
        variant_count: int = 1,
        context: Optional[dict] = None,
    ) -> None:
        """
        Execute a single capability step with timing, context logging,
        JS-error collection, and on-failure artifact saving.

        Progress fix (Critical Bug #2): step=(done, total) — this module's
        1-based position among this variant's own steps — was already
        computed by every caller (see _run_variant()'s enumerate() below)
        but only ever used for the human-readable step_str log suffix;
        the progress notify() call ignored it and always reported pct=None
        (displayed as 0%) for every module, so pct stayed flat for an
        entire variant and only ever moved at variant boundaries (run()'s
        own notify() calls). With exactly one variant that boundary IS the
        whole run, so pct sat at 0% until the run ended and then jumped to
        100%. variant_index/variant_count (this variant's own position
        among ALL variants — 0 and 1 by default, matching every existing
        caller/test that never had a multi-variant run to report against)
        let this compute one smooth, real percentage across the whole run
        — no new events, no fake progress, just finally reading the
        step-position data that already existed.
        """
        if self._should_stop():
            return

        # Honour PAUSE between modules
        self._pause_event.wait()

        self._maybe_refresh_runtime_api()

        step_str = f"[{step[0]}/{step[1]}]" if step[1] else ""

        if not self._cfg.is_module_enabled(module_name):
            self._logger.skip(module_name, reason="disabled in module selection")
            vr.add_module(module_name, "SKIP", 0.0, [], [], None)
            return

        self._logger.set_context(
            variant=vr.variant_name,
            module=module_name,
            browser_id=self._browser_id,
        )
        step_fraction = (step[0] / step[1]) if step[1] else 0.0
        pct = ((variant_index + step_fraction) / variant_count) * 100 if variant_count else 0.0
        # A long module can report its own interim heartbeat mid-run (e.g.
        # plugins/validators/accessories.py's context["notify"] callback,
        # ticking once per accessory over several minutes) — stash this
        # step's already-real pct so that heartbeat can hold it steady
        # instead of resetting to 0 on every tick (its own hardcoded
        # pct=None, pre-dating this fix, was harmless when every module's
        # own pct was already always 0 too; now it would silently undo
        # this fix for the module's entire duration).
        if context is not None:
            context["_current_pct"] = pct
        self._notify(vr.variant_name, module_name.upper(), pct)
        self._logger.info(f"▶  {module_name.upper()}  {step_str}")

        # A previous step (or the site itself) may have left a full-screen
        # overlay up — help guides, panels, cookie banners. Clear it so
        # this step doesn't run "behind" it. One cheap JS probe when the
        # page is clean; never raises.
        _preclean_t0 = time.perf_counter()
        from discovery import overlay_guard
        overlay_guard.clear_blockers(self._driver, self._logger)
        # Baseline for the Module Exit Cleanup in `finally` below: whatever
        # is visible right now (post pre-clean) is "pre-existing" — any
        # panel/modal/overlay/popup THIS module opens shows up as newly
        # visible against this mark, whichever module it turns out to be.
        overlay_guard.mark_visible_baseline(self._driver)
        # Diagnostics only (Performance Investigation, 2026-08-03): purely
        # additive — the module's own aggregate TIMING line below already
        # includes this cost; logging it separately just makes a slow
        # pre-clean distinguishable from a slow module body without having
        # to guess from the gap between two log lines.
        self._logger.timing(f"{module_name}.pre_clean", time.perf_counter() - _preclean_t0)

        t0     = time.perf_counter()
        status = "PASS"
        err    = None
        result = None

        try:
            try:
                result = fn()
            except Exception as exc:
                status = "FAIL"
                err    = str(exc)[:300]
                self._logger.fail(module_name, reason=str(exc))
                on_plugin_exception(
                    module_name, reason=str(exc), variant=vr.variant_name,
                    module=module_name, browser_id=self._browser_id, driver=self._driver,
                )
                self._save_failure_artifacts(vr.variant_name, module_name, exc)
                if not self._cfg.continue_on_failure:
                    # Missing module entry (Medium, 2026-08): the normal
                    # post-try/finally vr.add_module() call further down is
                    # never reached once this raises to abort the run — that
                    # silently left the failed module missing from
                    # vr.modules entirely, even though it's exactly what
                    # caused the variant's overall FAIL. Record it now, with
                    # whatever's available at the point of failure (no
                    # checks ran, since fn() itself is what raised).
                    vr.add_module(module_name, status, time.perf_counter() - t0,
                                  [], self._collect_js_errors(), err)
                    # Duplicate artifact save (Medium, 2026-08): this
                    # exception is about to propagate into run()'s own
                    # per-variant exception handler, which has its own
                    # _save_failure_artifacts() call — mark that THIS
                    # failure already got its own artifact save above so
                    # that handler doesn't capture the identical failure a
                    # second time under a generic "critical" label.
                    vr._module_failure_artifacts_saved = True
                    raise
        finally:
            # Module Exit Cleanup (UI State Restore): close/dismiss
            # whatever this module left open and verify the configurator
            # is back to a clean, interactive state — win, fail, or raise
            # — so the next module never starts behind this one's leftover
            # panel. Polls the real DOM (no fixed sleep) and only touches
            # what became newly visible during this module's run; reuses
            # the same structural, vocabulary-free heuristics as the
            # pre-module check above, so it needs no per-module knowledge.
            if not overlay_guard.confirm_ui_clean(
                self._driver, self._logger, should_stop=self._should_stop,
            ):
                self._logger.warning(
                    f"{module_name.upper()} left the UI in a modified state "
                    "that could not be fully restored before the next module",
                    module=module_name,
                )

        elapsed  = time.perf_counter() - t0
        js_errs  = self._collect_js_errors()

        # Normalise result into a flat checks list
        checks   = self._normalise_result(result)

        # Upgrade status to the worst severity found among the checks — FAIL
        # > WARNING > PASS — the same three-tier precedence already applied
        # a few dozen lines up in _run_variant() when module_statuses is
        # folded into the variant's overall verdict. Previously this block
        # only recognized FAIL, so a WARNING-only check (e.g.
        # plugins/base.py fold_reconciliation()'s FOVE-confirmed-but-
        # unconfirmed finding) never reached vr.modules[...]["status"], and
        # the variant-level WARNING logic never got a chance to see it
        # because the signal was already capped at PASS here (Finding 5,
        # Functional Outcome real-world validation campaign).
        if status == "PASS":
            check_statuses = {c.get("status") for c in checks if isinstance(c, dict)}
            if "FAIL" in check_statuses:
                status = "FAIL"
            elif "WARNING" in check_statuses:
                status = "WARNING"

        vr.add_module(module_name, status, elapsed, checks, js_errs, err)
        self._logger.timing(module_name, elapsed)

        # Finding 6: status is provably one of PASS/FAIL/WARNING here (the
        # SKIP path is a separate early return above this point in
        # _run_module), so this three-way dispatch is exhaustive — a
        # WARNING module must not fall through to fail()'s FAIL ✘ text the
        # way the previous binary PASS/FAIL choice forced it to.
        if status == "PASS":
            level_log = self._logger.pass_
        elif status == "WARNING":
            level_log = self._logger.warn_
        else:
            level_log = self._logger.fail
        level_log(f"{module_name.upper()} finished ({elapsed:.2f}s)  {step_str}")

    # ── On-failure artifacts (DOM snapshot + console log) ─────────────────
    def _save_failure_artifacts(
        self, variant: str, module: str, exc: Exception
    ) -> None:
        """Delegates to diagnostics.failure_artifacts.save() (High Priority
        #3, 2026-08) — self-contained DOM/console-dump I/O extracted out of
        the orchestrator since it needs only driver/cfg/logger, and
        diagnostics/ already holds this kind of forensic-capture code."""
        failure_artifacts.save(self._driver, self._cfg, self._logger, variant, module, exc)

    # ── JS error harvesting ───────────────────────────────────────────────
    def _collect_js_errors(self) -> List[str]:
        if not self._cfg.include_js_errors:
            return []
        try:
            entries = console_harvester.read_new(self._driver, "module_report")
            return [
                e["message"]
                for e in entries
                if e.get("level") in ("SEVERE", "WARNING")
            ]
        except Exception:
            return []

    # ── Reset between variants ────────────────────────────────────────────
    def _reset_for_next(self, variant_name: str, vp) -> None:
        """Delegate the between-variant reset to the picker (Phase 2): each
        picker owns whatever choreography its convention needs — the engine
        knows only `reset()`. On a soft-reset failure, hard-refresh with the
        generic readiness wait, then retry the picker's reset once.

        Vehicle Runtime State Reset runs first, unconditionally: any
        toggle-kind component left "active" by the variant just finished
        is restored to default before the picker's own transition begins,
        so that transition — which this engine doesn't control — always
        starts from a known baseline rather than carrying leftover runtime
        state into the next variant. See discovery/vehicle_state_guard.py.
        """
        self._logger.set_context(
            variant=variant_name, module="reset", browser_id=self._browser_id
        )
        self._logger.info(f"Resetting UI after: {variant_name}")

        # Seed dom_baseline's console-error cursor here too: the variant
        # that just finished may have logged errors in modules well after
        # its own dom_baseline check ran (colors, environment, toggles,
        # etc.). Advancing the cursor now — discarding what it returns —
        # means the next variant's dom_baseline (its first module) only
        # ever sees errors from its own navigation/settle onward, never
        # the just-finished variant's trailing modules. validators/
        # dom_validator.py's no_js_errors() reads this same named cursor.
        console_harvester.read_new(self._driver, "dom_baseline")

        from discovery import vehicle_state_guard
        vehicle_state_guard.reset_active_toggles(
            self._driver, self.last_blueprint, self._logger)

        try:
            self._picker_reset(vp)
        except Exception as exc:
            self._logger.warning(f"Soft reset failed ({exc}) — hard refresh")
            from pages import LaunchPage
            from utils.waits import SmartWait
            self._driver.reload()
            # Smart settle instead of the old fixed 8 s: page ready →
            # network idle → DOM settled → canvas stable, returning as
            # soon as the page actually finishes.
            SmartWait(
                self._driver, self._cfg.timeout, should_stop=self._should_stop,
            ).for_full_stable_state(timeout=30)
            LaunchPage(self._driver, self._logger)._wait_for_configurator()
            self._picker_reset(vp)

    @staticmethod
    def _picker_reset(vp) -> None:
        """Protocol reset; transitional fallback drives the legacy surface
        for third-party pickers that predate VariantPicker."""
        if hasattr(vp, "reset"):
            vp.reset()
            return
        if hasattr(vp, "click_explore"):
            vp.click_explore()
            time.sleep(2)
        vp.open_panel()
        vp.open_change_variant_dialog()
        vp.reset_filters()

    # ── Helpers ───────────────────────────────────────────────────────────
    @staticmethod
    def _resolve_target_variants(
        discovered: List[str],
        only_variants: Optional[List[str]],
        title: str,
    ) -> tuple:
        """Resolve the variant list this session will run.

        Returns (names, is_implicit). When discovery found nothing, the
        session runs one implicit whole-page pass named after the page
        title (or IMPLICIT_FALLBACK_NAME) — any only_variants chunk from a
        pre-discovery pass is ignored in that case, since its contents were
        themselves placeholders (see IMPLICIT_CHUNK). A fabricated
        placeholder variant name is never produced.
        """
        target = list(discovered)
        # IMPLICIT_CHUNK is a pool-sizing placeholder, never a real name —
        # a worker that then DID discover variants must ignore it entirely.
        if only_variants:
            only_variants = [v for v in only_variants if v != IMPLICIT_CHUNK] or None
        if only_variants and target:
            allowed = set(only_variants)
            restricted = [v for v in target if v in allowed]
            # If names didn't line up (e.g. a re-render changed formatting),
            # fall back to the chunk as given rather than silently running
            # zero variants in this session.
            target = restricted or list(only_variants)

        if target:
            return target, False
        implicit = (title or "").strip() or IMPLICIT_FALLBACK_NAME
        return [implicit], True

    @staticmethod
    def _declare_picker_capabilities(blueprint, vp, target_variants: List[str]) -> None:
        """Append capability components the discovered picker DECLARES
        (Phase 2). Today that's `compare`: it exists only when the picker
        declares a compare capability (protocol `supports("compare")`, or
        the legacy `supports_compare` attr — absent means assume-yes for
        pre-protocol third-party pickers) and ≥2 variants will actually
        run. Idempotent against a blueprint that already has the kind
        (e.g. restored from the Learning Mode cache)."""
        from discovery.blueprint import Component

        if blueprint.has_kind("compare"):
            return
        if len(target_variants) < 2:
            return
        if hasattr(vp, "supports"):
            declared = bool(vp.supports("compare"))
        else:
            declared = bool(getattr(vp, "supports_compare", True))
        if declared:
            blueprint.components.append(Component(
                kind="compare", source="adapter", count=1, label="VARIANT_COMPARE",
                confidence=0.9, verification_method="adapter_declared",
            ))

    def _should_stop(self) -> bool:
        return self._stop_event.is_set()

    def _notify(self, variant: str, module: str, pct: Optional[float]) -> None:
        if self._progress:
            try:
                self._progress(variant, module, pct or 0.0)
            except Exception:
                pass

    @staticmethod
    def _normalise_result(result) -> list:
        """Flatten diverse plugin/page return types into a list of dicts."""
        if result is None:
            return []
        if isinstance(result, list):
            return [
                r.to_dict() if hasattr(r, "to_dict")
                else (r if isinstance(r, dict) else {"status": str(r)})
                for r in result
            ]
        if isinstance(result, dict):
            # Three known shapes here: {group: CheckResult} (One3DAPIValidator
            # and similar), {"on": bool, "off": bool} (ToggleMixin.
            # validate_toggle), or {item_name: {field: value, ...}} (a nested
            # per-item result — AccessoriesPage.validate_all()'s shape, one
            # dict of add/remove/thumbnail/... per accessory). A bare bool
            # has no .status, so it must be mapped to PASS/FAIL explicitly —
            # falling through to str(v) would silently produce the literal
            # string "True"/"False", which the FAIL-upgrade check below can
            # never match, letting a real toggle failure report as an
            # overall PASS. A nested dict has the identical problem one
            # level deeper — str(v) would stringify the whole per-item dict,
            # so a real accessory add/remove/thumbnail failure could never
            # surface as "FAIL" either (Production Freeze audit, Finding 1 —
            # docs/PRODUCTION_FREEZE_AUDIT.md). status_from_nested_dict()
            # derives a real verdict from that shape generically, the same
            # way plugins.base.fold_reconciliation() now does for the
            # identical shape on its own call path.
            checks = []
            for k, v in result.items():
                if isinstance(v, bool):
                    status = "PASS" if v else "FAIL"
                elif isinstance(v, dict):
                    status = status_from_nested_dict(v)
                else:
                    status = getattr(v, "status", str(v))
                checks.append({"name": k, "status": status})
            return checks
        if isinstance(result, bool):
            return [{"status": "PASS" if result else "FAIL"}]
        return [{"status": str(result)}]
