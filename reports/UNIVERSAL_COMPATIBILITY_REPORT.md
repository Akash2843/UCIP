# UCIP Universal Compatibility Report

Validation pass against four independent, real, publicly accessible vehicle
configurators — used only as **references to stress-test the Universal
Discovery Engine**, never as targets for site-specific code. No manufacturer
name, model name, or per-site selector was added to `discovery/`, `adapters/`,
or `plugins/` as a result of this pass; the only code changes are two
generalizations to the existing generic heuristics, described below.

| # | Site | URL | Run mode | Report |
|---|------|-----|----------|--------|
| 1 | MSIL/NEXA Grand Vitara | nexaexperience.com/configurator/grand-vitara | headless | `report_20260702_174134.json/html` |
| 2 | MG Majestor | cars.mgmotor.co.in/visualizer/majestor | headless | `report_20260702_175223.json/html` |
| 3 | Tata.ev Digital Showroom | ev.tatamotors.com/digital-showroom.html | headless (blocked) + non-headless | `report_20260702_175229` / `report_20260702_175456` |
| 4 | mynewcar.in — Hyundai Creta (3rd-party multi-brand configurator, chosen as the "different tech stack" reference: Angular + jQuery, zero canvas/WebGL/ONE3D — the opposite architecture from the other three) | mynewcar.in/hyundai/creta/configure | headless, before and after the fix below | `report_20260702_175236` (before) / `report_20260702_180721` (after) |

All four were run through the unmodified CLI (`launcher.py --url … --debug`),
i.e. the exact same code path a real user hits — nothing was special-cased
per site.

---

## 1. Common discovery patterns (held across all four, regardless of stack)

- **Pattern-first, DOM-confirmed, generic-fallback** ran end-to-end on every
  site: the MSIL/NEXA pattern was tried first everywhere (correctly matching
  only on site 1), and every non-matching site fell through to the DOM
  scanner → generic feature/variant scanners → runtime-API tier without
  crashing or requiring any per-site branch.
- **Chrome/nav exclusion** (`region_segmenter.py`) worked identically on a
  hand-rolled site (Nexa), two different Angular apps (MG, mynewcar.in), and
  a jQuery hub page (Tata) — landmark counts ranged 0–4 across completely
  different markup, all correctly excluded from component scans.
- **`dom_baseline` and `compare`** were attempted on every site; `compare`
  correctly self-SKIPped (not FAILed) on every single-variant debug run
  instead of reporting a false failure for a feature that legitimately
  wasn't exercised.
- **Graceful zero-variant degradation** (`analyzer.py`): when no variant
  picker could be found by any tier (Tata), the engine still validated every
  other discovered component against a single implicit variant instead of
  aborting the run — exactly the documented "never assume, never abort"
  contract.
- **`precondition_gate.py`** correctly SKIPped components that were
  discovered structurally but turned out not to be interactive at execution
  time (Tata's carousels/sliders/dropdowns belonging to an unrelated service
  calculator widget) — avoiding false FAILs for components that exist on the
  page but aren't part of the configurator.

---

## 2. Different variant-selection patterns observed

| Site | Picker shape | Tier that resolved it |
|---|---|---|
| Nexa | Click-to-open dialog → `.variant` cards → `.chip` filters → Confirm button | **Adapter** (`MSILNexaAdapter`, known convention) |
| MG Majestor | **No DOM-visible picker at rest at all** — panel only materializes after an interaction the generic scanner never performed | **Runtime API** (`ONE3D.changeVariant()`, called by verified index, behaviorally confirmed) |
| mynewcar.in (Creta) | 34 plain `<div class="trans-box … cursor …">` rows, no ARIA role, no "card/item/option" class, distinguished only by a CSS `cursor:pointer` rule and a page heading ("Select Creta Variant") several ancestors above | **Generic DOM heuristic** (fixed below — previously found nothing) |
| Tata (hub page) | None present — this URL is a marketing/model-index page, not a per-vehicle configurator | N/A — correctly reported 0 variants |

This is the clearest evidence in the whole pass that "variant picker" has no
single universal shape even among functionally similar sites: two Suzuki-
platform-adjacent sites (Nexa, MG) both use the same third-party 3D engine
(`window.ONE3D`, same ~200+ method API surface) yet expose their variant
picker through **completely different tiers** — one via clickable DOM, one
only via the runtime API.

---

## 3. Different feature-discovery patterns observed

- **Nexa**: full pattern-library hit (colors/environment/interior/
  accessories/toggle grid) *plus* 5 elements the pattern library has no name
  for (Home view, Change environment, Screenshot, Open Sun Roof, Help) —
  all correctly generalized under `toggle_generic` via the tooltip-target
  heuristic and validated by the same toggle-verification plugin used for
  named toggles.
- **MG Majestor**: only one `feature_cluster` (colors) found generically;
  environment/interior/accessories are legitimately absent from this
  vehicle's configurator build — confirmed by the ONE3D method inventory
  itself lacking `toggleDoors`/`isDoorOpen`/etc., which the `one3d_api`
  plugin correctly SKIPped rather than false-failing against a fixed method
  list.
- **Tata**: 14 `feature_cluster` hits plus carousels/sliders/dropdowns/
  videos — all correctly SKIPped at execution time as belonging to the
  page's service-cost-calculator widget, not a vehicle configurator.
- **mynewcar.in**: before the fix, only `tabs`(1)/`dropdowns`(1) were found
  generically and the 34-row trim list was invisible to discovery entirely;
  after the fix it is correctly classified as `variants` (not left as an
  anonymous `feature_cluster`).

---

## 4. Different rendering technologies observed

| Site | Frameworks detected | Canvas / WebGL | Shadow DOM hosts | Runtime 3D API |
|---|---|---|---|---|
| Nexa | `unknown` (hand-rolled/vanilla + Three.js-based engine, no React/Vue/Angular/jQuery globals) | 1 canvas, WebGL | 0 | `window.ONE3D` (225 methods) |
| MG Majestor | Angular | 1 canvas, WebGL | 1 (see note) | `window.ONE3D` (same vendor as Nexa) |
| Tata (hub page) | jQuery | 0 | 1 | none |
| mynewcar.in | Angular + jQuery | 0 | 0 | none |

Note on MG's shadow host: verified live (not assumed) that it is a single
`<ion-router-outlet>` whose shadow tree contains only a `<slot>` — a
passthrough wrapper, not encapsulated content. Slotted children remain
normal light-DOM nodes and were still visible to plain
`document.querySelectorAll`, so shadow DOM was **not** the reason MG's
variant picker went undiscovered by the DOM tiers; it genuinely isn't
rendered until an interaction the generic scanner doesn't attempt (see
Limitation 2 below). This was confirmed with a live diagnostic script before
writing any fix, specifically to avoid chasing the wrong root cause.

---

## 5. Fixes applied (generic, not manufacturer-specific)

Both changes are in `discovery/generic_variant_scanner.py` (mirrored into
`discovery/generic_feature_scanner.py` for consistency, since it reuses the
same clustering approach for non-variant feature pickers). Neither touches
`adapters/`, `pattern_library.py`, or anything MSIL/Nexa/MG/Tata-specific.

1. **Framework-agnostic clickability signal.** The clickable-cluster
   detector previously only matched `button, a, li, [role='button'],
   [role='listitem'], [onclick]`, or a class containing `card`/`item`/
   `option`. Real sites (confirmed live on mynewcar.in) commonly build a
   picker out of plain `<div>`s styled clickable via a CSS class that sets
   `cursor: pointer` (e.g. Bootstrap's `.cursor` convention) with no
   semantic hook at all. Added a second tier that groups `div/span/p`
   elements by tag+class and checks the group's *computed* CSS cursor
   (one `getComputedStyle` call per unique class signature, not per
   element, to stay cheap) — a signal that survives regardless of naming
   convention or framework.
2. **Nearby-heading keyword scoring.** Previously a candidate cluster only
   scored a keyword match from its own `class`/`id`/`aria-label`. Real
   sites commonly put the section title as a sibling heading above the list
   ("Select Creta Variant") rather than on the list itself. Added
   `nearbyHeadingText()`, which walks up to 6 ancestors collecting short
   text from heading-ish nodes, and folds it into the same scoring function
   used everywhere else — so this is an *additional* signal, not a
   replacement; a cluster still needs `score ≥ MIN_SCORE` to ever be
   trusted, and the existing behavioral-confirmation step
   (`variant_discovery._behaviorally_confirmed`) still gates final
   acceptance by verifying a click actually changes rendered state, so a
   broadened heuristic cannot silently start trusting a false positive like
   site navigation.
3. **Cluster size cap raised 20 → 60** (`MAX_CLUSTER`) across the cards,
   `<select>`, radio-group, and tab-strip tiers in both scanners. The old
   cap of 20 was an arbitrary guess; mynewcar.in's real trim × fuel ×
   transmission matrix has 34 rows and was being rejected purely on count
   before it was even scored.

**Verified impact:** mynewcar.in went from 0 discovered variants to 34,
correctly classified, behaviorally confirmed, and successfully driven
through a full `VARIANTS` plugin execution (PASS) — reran the complete CLI
pipeline before and after, not just the isolated scanner. Re-tested Nexa's
and MG's discovery afterward too: no change in either (Nexa never reaches
the generic tier since its pattern always matches first; MG's picker is
still absent at rest post-fix, confirming the miss there is a different,
untouched limitation — see below — not something this change was meant to
address).

---

## 6. Remaining architecture limitations

1. **Bot-mitigation WAFs can block headless automation independent of UCIP's
   own correctness.** Tata's URL returned a CloudFront "request could not be
   satisfied" error page only under headless Chrome; a plain HTTP GET with a
   normal User-Agent and a non-headless Selenium session both got the real
   page. This is an infrastructure/network-fingerprint constraint outside
   the discovery engine, not a defect in it. No evasion technique was added
   — that's out of scope and inappropriate to build proactively.
2. **No generic equivalent to "open the panel first."** The adapter layer
   explicitly clicks to open Nexa's variant dialog before scanning; the
   generic fallback only ever inspects the DOM at rest. MG's picker isn't
   present until some interaction reveals it, and the run only succeeded
   because a verified runtime API happened to exist as a third fallback
   tier. A closed-panel site with no such API would report zero variants.
   Not fixed in this pass — no confirmed-failing site in this batch would
   be solved by it without risking false interaction elsewhere (clicking
   the wrong "trigger"), so building it speculatively was avoided.
3. **Only *open* shadow roots are inspectable at all** — true of every
   browser-automation tool, not fixable. More relevantly, none of the
   generic scanners (`dom_scanner`, `generic_variant_scanner`,
   `generic_feature_scanner`, `region_segmenter`) currently pierce even
   *open* shadow roots with real encapsulated content (MG's host happened
   to be a harmless slot passthrough, so this wasn't the actual blocker
   here, but a genuinely encapsulated open shadow root elsewhere still
   would be invisible to all three).
4. **Cluster detection still requires an exact shared tag+class signature.**
   A picker whose per-item class includes a per-instance hash (common with
   CSS-in-JS like styled-components/emotion) would still fail to group.
   Not observed as an actual failure in this batch, so left undone rather
   than speculatively built.
5. **Framework fingerprint list is necessarily incomplete** (React/Vue/
   Angular/Svelte/jQuery only). This never gates behavior — it's report-only
   — so the risk of leaving it as-is is low, but "unknown" is being reported
   for any newer framework (Solid, Qwik, Lit/vanilla Web Components, htmx).

---

## 7. Recommended improvements

1. Add a bounded, behaviorally-gated "try one plausible trigger control,
   then rescan" tier to the generic variant/feature scanners — mirroring
   what the adapter layer already does for Nexa, generalized: find a
   visible, non-chrome control whose text/class/aria-label matches the
   relevant keyword vocabulary and whose `aria-expanded` is `false` (or
   whose sibling panel is currently hidden), click it once, rescan, and
   require the same behavioral confirmation already used for every generic
   variant candidate before trusting anything found afterward.
2. Extend the shadow-DOM handling from "count hosts" (report-only, current)
   to an actual shadow-piercing query helper shared by all four generic
   scanners, restricted to open shadow roots (closed roots are
   fundamentally unreachable by any automation tool).
3. Expand `framework_detector.py`'s fingerprint list opportunistically
   (Solid, Qwik, Lit, htmx) — purely additive since nothing downstream
   branches on the result today.
4. Document the WAF/bot-mitigation constraint (Limitation 1) directly in
   the README's Troubleshooting table so a future "site loads fine manually
   but UCIP reports a CDN error page" report is immediately recognizable
   instead of being mistaken for a discovery-engine bug.
5. Consider relaxing the exact-class-signature grouping (Limitation 4) to
   also match on structural sibling position when class signatures differ
   only by a trailing hash-like suffix — a narrow, low-risk pattern
   (`/-[a-f0-9]{5,}$/` stripped before grouping) common to CSS-in-JS output,
   should a real failing site surface it.

---

## Bottom line

Across three genuinely different real-world configurator architectures
(hand-rolled WebGL/Three.js engine with a large custom JS API; Angular +
same third-party 3D engine with a fully API-driven variant model; Angular +
jQuery with a flat, non-semantic 2D price/trim table) plus one
non-configurator control case (a hub page that correctly produced zero
variants instead of a false discovery), the Universal Discovery Engine
never crashed, never required a manufacturer-specific branch, and degraded
gracefully every time its DOM tier didn't match. The one confirmed discovery
gap (mynewcar.in's unlabeled div-based trim list) was root-caused against
the live DOM before writing a single line of code, fixed with two additive,
site-agnostic heuristics, and re-verified end-to-end. The remaining gaps are
documented above as recommendations, not implemented speculatively against
a batch of four sites that didn't actually exercise them.
