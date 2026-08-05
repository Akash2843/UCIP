"""
MCAP v2 — plugin package.

Importing this package registers every validator plugin under
plugins/validators/ into plugins.registry.PluginRegistry. The execution
engine only ever imports `plugins` (to trigger registration) and
`plugins.registry` (to look plugins up by kind) — never a validator module
directly, so adding a new plugin file is the only change needed to support
a new component kind.
"""
from plugins.base import ValidationPlugin
from plugins.registry import PluginRegistry, register_plugin

from plugins.validators import (  # noqa: F401  (import triggers registration)
    dom_baseline,
    variants,
    colors,
    views,
    environment,
    toggles,
    interior,
    accessories,
    one3d_api,
    runtime_api,
    compare,
    generic_component,
    generic_capability,
    slider_capability,
    webgl,
)

__all__ = ["ValidationPlugin", "PluginRegistry", "register_plugin"]
