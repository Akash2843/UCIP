"""
adapters — the Configurator Adapter Layer.

Importing this package registers every adapter under adapters/ into
adapters.registry.AdapterRegistry. discovery/variant_discovery.py only
ever imports `adapters` (to trigger registration) and `adapters.registry`
(to look adapters up) — never an adapter module directly, so adding a new
manufacturer/configurator convention is the only change needed.
"""
from adapters.base import ConfiguratorAdapter
from adapters.registry import AdapterRegistry, register_adapter

from adapters import msil_nexa_adapter  # noqa: F401  (import triggers registration)

__all__ = ["ConfiguratorAdapter", "AdapterRegistry", "register_adapter"]
