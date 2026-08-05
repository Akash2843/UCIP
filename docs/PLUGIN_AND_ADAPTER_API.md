# UCIP Public Extension API — Plugins & Adapters

**Status: current reference.** Written 2026-07-25 (Phase 7, Public API
Review). This is UCIP's actual public API — there is no `pip`-installable
package surface; the extension points below are how new manufacturer
support or new validation logic gets added without touching engine code.

The contracts themselves are already thoroughly documented at the method
level in `plugins/base.py` and `adapters/base.py` — this doc does not
duplicate that (duplication drifts). It gives the one thing those files
don't: a short, consolidated "how do I actually add one" walkthrough, plus
pointers to real reference implementations already in the codebase.

## The one invariant that matters most

Neither the execution engine nor the discovery engine ever imports a
plugin or adapter module directly. `runner/execution_engine.py` only
calls `PluginRegistry.plugins_for(kind)`; `discovery/variant_discovery.py`
only calls `AdapterRegistry.all()`. Registration happens because the
module gets *imported* (via `plugins/__init__.py` / `adapters/__init__.py`
importing every file in their respective directories) and its
`@register_plugin` / `@register_adapter` class decorator runs at that
point. Adding a new one is adding a new file — engine code never changes.

## Adding a new validation plugin

1. Create `plugins/validators/<your_kind>.py`.
2. Subclass `plugins.base.ValidationPlugin`, decorate with
   `@plugins.registry.register_plugin`.
3. Set `kinds: List[str]` — the discovered component kind string(s) this
   plugin handles (matched against `Component.kind`, a string the
   discovery engine assigns — never hardcode a manufacturer name here).
4. Implement `run(driver, logger, component, variant, context) -> Any` —
   the only required method. Return whatever shape your validation
   naturally produces (dict/list/bool); `ExecutionEngine`'s own
   normalization handles all of those uniformly.
5. Optional overrides, only if you need them: `precheck()` (declare a
   precondition), `frequency` (`"per_variant"` default vs.
   `"once_per_run"`), `min_confidence`/`requires` (capability gating),
   `priority` (ordering within a variant).
6. Add `plugins/validators/<your_kind>.py` to whatever import list
   `plugins/__init__.py` uses to register everything at process start.
7. Reference implementations: any file in `plugins/validators/` — 15
   plugins already ship, spanning the full contract's optional surface
   (e.g. `compare.py` for `once_per_run` frequency, `runtime_api.py`/
   `one3d_api.py` for capability-gated plugins via `requires`).

## Adding a new configurator adapter (manufacturer/convention support)

1. Create `adapters/<your_adapter>.py`.
2. Subclass `adapters.base.ConfiguratorAdapter`, decorate with
   `@adapters.registry.register_adapter`.
3. Implement `discover_variants(driver, logger) -> (picker, names)` — the
   only required method. `picker` must implement the `VariantPicker`
   protocol (`list_options`/`select`/`reset`/`capabilities`); an empty
   `names` list means "this adapter's convention wasn't found here," not
   an error — `discovery/variant_discovery.py` moves on to the next
   adapter, then the generic DOM-heuristic fallback.
4. Optional: override `sniff(ctx: SniffContext) -> bool` — a cheap,
   bounded (~2s) gate answered *before* `discover_variants()`'s own,
   possibly-slower timeouts are spent. Default `True` preserves
   try-every-adapter behavior for adapters that skip this.
5. Optional: `ready_hint` — a CSS selector the launch sequence may probe
   to shorten readiness detection; absent just means the generic
   stable-state wait decides. Never lengthens the generic path.
6. Add the new module to `adapters/__init__.py`'s import list.
7. Reference implementation: `adapters/msil_nexa_adapter.py` — the one
   adapter that ships today (MSIL/NEXA's own convention). **This file
   itself is inside the MSIL/NEXA frozen boundary per `CLAUDE.md` — read
   it as a reference, do not modify it.**

## Where this fits in the wider architecture

Both registries are Universal Engine infrastructure, not MSIL-specific —
they're explicitly how the platform stays manufacturer-agnostic while
still supporting MSIL/NEXA as one (frozen) adapter among potentially many.
Adding a plugin or adapter never requires touching, and must never touch,
anything inside the frozen boundary (`pages/*`, `validators/*`,
`runner/execution_engine.py`, `adapters/msil_nexa_adapter.py`,
`plugins/validators/`'s 14 MSIL-era files — see `tests/regression/
test_manufacturer_ratchet.py` for the exact enforced list).
