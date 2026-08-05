# UCIP — Universal Configurator Intelligence Platform

## Non-negotiable boundary: MSIL/NEXA is frozen

The current MSIL/NEXA implementation is stable, fully functional, and must
remain **completely untouched**. Do NOT modify, redesign, or refactor any
existing MSIL logic, execution flow, selectors, adapters, validation flow, or
working modules. The objective is NOT to improve MSIL — MSIL is the trusted
regression baseline only.

See `tests/regression/test_manufacturer_ratchet.py` (frozen violation list,
only shrinks) before touching anything in the universal-engine layers that
MSIL depends on.

## Primary objective

Make UCIP a truly **Universal** Configurator Intelligence Platform while
preserving 100% backward compatibility with MSIL. For every non-MSIL
configurator, assume absolutely nothing — treat it as a completely unknown
system. The biggest objective is not automation alone; it is **complete
website understanding** before any validation is attempted.

Never assume: DOM structure, CSS selectors, runtime APIs, feature names,
variant workflow, compare workflow, navigation, rendering technology, website
structure, vehicle features, or manufacturer behaviour. Everything must be
discovered dynamically.

## Universal Execution Lifecycle

Website Fingerprinting → Technology Detection → Architecture Detection →
Website Blueprint → Region Segmentation → Semantic Component Discovery →
Interactive Component Discovery → Variant Discovery → Feature Discovery →
Runtime API Discovery → Capability Verification → Capability Matrix →
Execution Planning → Validation Execution → Discovery Coverage Analysis →
Self Evaluation → Final Report

## Interactive Component Discovery

Discover every possible interactive element — buttons, cards, tiles, tabs,
dropdowns, menus, hidden menus, expandable panels, accordions, sliders,
carousels, clickable images, image pickers, color pickers, variant cards,
accessories, camera controls, views, environment controls, hotspots, canvas
controls, 3D controls, vehicle controls, context menus, floating buttons,
keyboard-accessible controls, touch controls, and unknown interactive
components. Never silently ignore an interactive component.

### Unknown components

If something interactive is discovered but cannot be classified, do NOT
ignore it — report it as an **Unknown Interactive Component** with: location,
DOM path, screenshot reference, interaction type, discovery confidence, why it
could not be classified, and a recommendation.

## Discovery Coverage Analyzer

Track and report: total interactive components, successfully classified,
successfully verified, successfully executed, unknown components, untested
components, unsupported components. Derive Discovery Coverage %, Interaction
Coverage %, Verification Coverage %, Execution Coverage %, Plugin Coverage %,
and a Confidence Score. Coverage is one of UCIP's primary success metrics.

## False Pass Prevention

Never report PASS simply because something was never discovered. Never
silently skip undiscovered functionality. If confidence is insufficient,
report the uncertainty instead of a verdict.

## Where improvement effort is allowed

Only improve: Universal Discovery, Universal Verification, Runtime API
Discovery, Capability Detection, Plugin Registry, Execution Planning,
Blueprint Generation, Learning Mode, Performance, Memory, Parallel Execution,
Smart Wait, Diagnostics, Logging, Reporting, Developer Experience. Do NOT
modify the stable MSIL implementation.

## Real-world validation

Use multiple public configurators to strengthen the Universal Engine. Every
issue discovered must first be classified as one of: Universal Engine
limitation, Discovery limitation, Verification limitation, Runtime API
limitation, Plugin limitation, or Adapter optimization opportunity — only
then decide how to improve the platform. Never introduce manufacturer-specific
assumptions into universal layers.

## GUI

The GUI needs a redesign to match UCIP's enterprise architecture — modern,
professional, scalable, and clearly separating Discovery / Verification /
Execution / Reporting / Analytics / Developer Tools. Do NOT change backend
logic or execution behaviour as part of a GUI change. Suggested sections:
Dashboard, Project Home, URL Input, Browser Selection, Parallel Execution,
Execution Controls, Live Execution Console, Website Information, Technology
Detection, Blueprint Summary, Variant Discovery, Interactive Components,
Capability Matrix, Runtime API Inventory, Execution Plan, Live Progress,
Discovery Coverage, Verification Coverage, Execution Coverage, Unknown
Components, Warnings, Recommendations, Reports, Screenshots, Logs, Performance
Metrics, Settings, Developer Mode, Production Mode.

## Success criteria

Success is not measured only by PASS/FAIL. It is measured by: maximum
discovery coverage, maximum interaction coverage, maximum verification
accuracy, maximum execution coverage, zero silent misses, zero false
assumptions, transparent reporting, universal adaptability, strong
diagnostics, enterprise UX.

## Process discipline

This is run as a phased, audit-driven migration (see
`docs/ARCHITECTURE_AUDIT.md`). Per phase: Analyze → Design → Implement →
Regression Test → Measure → Document → **wait for user approval**. Never
auto-advance phases. Think like a Principal Software Architect building an
enterprise-grade platform, not a website-specific Selenium framework.
