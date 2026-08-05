"""
adapters/registry.py — self-registering adapter lookup.

Mirrors plugins/registry.py's proven pattern: adapter modules decorate
their class with @register_adapter at import time; adapters/__init__.py
imports every adapter module so registration happens once, at process
start. discovery/variant_discovery.py only ever calls
AdapterRegistry.all() — it never imports an adapter module directly, so
adding a new one never touches discovery code.
"""
from __future__ import annotations

from typing import List, Type

from adapters.base import ConfiguratorAdapter


class AdapterRegistry:
    _adapters: List[ConfiguratorAdapter] = []

    @classmethod
    def register(cls, adapter_cls: Type[ConfiguratorAdapter]) -> Type[ConfiguratorAdapter]:
        cls._adapters.append(adapter_cls())
        return adapter_cls

    @classmethod
    def all(cls) -> List[ConfiguratorAdapter]:
        return list(cls._adapters)


def register_adapter(adapter_cls: Type[ConfiguratorAdapter]) -> Type[ConfiguratorAdapter]:
    """Class decorator: registers the adapter instance at import time."""
    return AdapterRegistry.register(adapter_cls)
