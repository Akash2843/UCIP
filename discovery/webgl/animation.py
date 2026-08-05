"""
discovery/webgl/animation.py — animation-clip introspection, sourced from
the shared runtime locator (discovery/webgl/locator.py). See scene.py's
module docstring for why this changed from Phase 2's narrow top-level-
window-only scan, and locator.py's module docstring for the search
strategy itself.

The locator's mixer duck-type (`isAnimationMixer === true`, or
`typeof clipAction === 'function' && Array.isArray(_actions)`) is checked
against every object touched by the same window-graph and DOM/Fiber search
used for scene/camera/renderer — so a mixer reachable via, e.g., a React
component's state is now findable, not just one sitting bare on `window`.
Still commonly `unavailable` in practice: a mixer is often a closure-local
variable never attached to anything reachable at all, which no amount of
passive searching can find without instrumentation (out of scope — see
docs/WEBGL_FUTURE_ROADMAP.md).
"""
from __future__ import annotations

from typing import Any, Callable

from discovery.webgl import locator as _locator
from discovery.webgl.snapshot import AnimationSummary


def read(js_exec: Callable[[str], Any]) -> AnimationSummary:
    """Best-effort animation clip/playing-state summary. Never raises."""
    return _locator.discover(js_exec).animations
