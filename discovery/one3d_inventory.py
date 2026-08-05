"""
discovery/one3d_inventory.py — "probe first, call later" for runtime
configurator APIs.

Every method a validator might call was previously assumed to exist once
*some* API-shaped object was detected — but real runtime APIs differ in
exactly which methods they implement (confirmed live: an API can exist yet
lack half the expected getters, so calling them throws "... is not a
function", reported as a false FAIL).

This module enumerates what the live object actually exposes — once, via
Object.getOwnPropertyNames + a prototype walk — so callers can gate every
call on `.has(name)` instead of hoping it exists. Phase 3: the enumeration
is generic over any window property (`global_name`), not just the ONE3D
literal; the module name is retained for import compatibility.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, FrozenSet, Optional, Set

_ENUMERATE_JS = r"""
/* __UCIP_API_ENUMERATE__ */
const globalName = __GLOBAL_NAME__;
if (typeof window[globalName] === 'undefined') return null;
const obj = window[globalName];
const methods = new Set();
const properties = new Set();
let cur = obj;
const seen = new Set();
while (cur && !seen.has(cur)) {
    seen.add(cur);
    Object.getOwnPropertyNames(cur).forEach(name => {
        if (name === 'constructor') return;
        try {
            const val = obj[name];
            (typeof val === 'function' ? methods : properties).add(name);
        } catch (e) { /* getter threw — not a usable surface, ignore */ }
    });
    cur = Object.getPrototypeOf(cur);
}
return { methods: [...methods], properties: [...properties] };
"""


@dataclass
class One3DInventory:
    """The API Inventory — every method/property the enumerated runtime
    API object actually exposes. (Name retained for import compatibility;
    the inventory itself is vendor-agnostic.)"""

    methods: Set[str] = field(default_factory=set)
    properties: Set[str] = field(default_factory=set)

    # api_state reliability remediation (2026-07-19): discovery-time,
    # one-time getter health-check result (see discovery/analyzer.py's
    # runtime-API phase + discovery/verification.py's verify_getter_health()).
    # None (the default — every inventory built by hand, e.g. every existing
    # test, and every inventory before the health check has run) means "no
    # check has happened yet"; VerificationEngine._select_getters() falls
    # back to its original name-pattern-only selection, preserving today's
    # exact behavior. A frozenset (possibly empty) means the check ran and
    # only these getters are known to return promptly — cached HERE, on the
    # shared inventory object, so every plugin's own VerificationEngine
    # construction for the rest of the session reuses it without
    # re-checking or invalidating the session's fast path.
    verified_getters: Optional[FrozenSet[str]] = None

    def has(self, name: str) -> bool:
        return name in self.methods or name in self.properties

    def to_dict(self) -> Any:
        return {
            "methods": sorted(self.methods),
            "properties": sorted(self.properties),
            "method_count": len(self.methods),
        }


# Preferred vendor-neutral name.
RuntimeApiInventory = One3DInventory


def enumerate_api(js_exec: Callable[[str], object],
                  global_name: str = "ONE3D") -> Optional[One3DInventory]:
    """One JS round-trip enumerating window[global_name]'s real surface.
    Never raises — returns None if it doesn't exist or the page can't be
    inspected, which callers should treat as "inventory unknown", not "API
    absent" (detection already answered that question)."""
    script = _ENUMERATE_JS.replace("__GLOBAL_NAME__", json.dumps(global_name))
    try:
        raw = js_exec(script)
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    return One3DInventory(
        methods=set(raw.get("methods") or []),
        properties=set(raw.get("properties") or []),
    )
