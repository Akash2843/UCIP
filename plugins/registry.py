"""
plugins/registry.py — self-registering plugin lookup.

Plugin modules decorate their class with @register_plugin at import time;
plugins/__init__.py imports every module under plugins/validators/ so
registration happens once, at process start. The execution engine only
ever calls PluginRegistry.plugins_for(kind) — it never imports a validator
plugin module directly, so adding a new one never touches engine code.
"""
from __future__ import annotations

from typing import List, Type

from plugins.base import ValidationPlugin


class PluginRegistry:
    _plugins: List[ValidationPlugin] = []

    @classmethod
    def register(cls, plugin_cls: Type[ValidationPlugin]) -> Type[ValidationPlugin]:
        cls._plugins.append(plugin_cls())
        return plugin_cls

    @classmethod
    def plugins_for(cls, kind: str) -> List[ValidationPlugin]:
        return sorted(
            (p for p in cls._plugins if kind in p.kinds),
            key=lambda p: p.priority,
        )

    @classmethod
    def all(cls) -> List[ValidationPlugin]:
        return list(cls._plugins)

    @classmethod
    def all_kinds(cls) -> List[str]:
        kinds: set = set()
        for p in cls._plugins:
            kinds.update(p.kinds)
        return sorted(kinds)


def register_plugin(plugin_cls: Type[ValidationPlugin]) -> Type[ValidationPlugin]:
    """Class decorator: registers the plugin instance at import time."""
    return PluginRegistry.register(plugin_cls)
