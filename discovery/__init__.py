"""
MCAP v2 — discovery package.

"Understand First -> Execute Second": before any validation runs, the
framework analyzes the live configurator DOM (and, where present, its
JS API) to build a WebsiteBlueprint, a CapabilityMap, and an
ExecutionPlan. Nothing about vehicle, manufacturer, or site structure
is assumed ahead of time.
"""
