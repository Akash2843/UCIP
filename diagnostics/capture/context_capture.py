"""
diagnostics/capture/context_capture.py — serializes whatever richer
engine context the caller chose to attach to a TriggerEvent
(event.extra_context): blueprint, capability matrix, runtime API
inventory, verification timeline, discovery timeline, plugin state,
adapter state.

Nothing here re-derives or re-probes anything — it only serializes
objects the caller already had in hand, using to_dict()/as_dict() if the
object provides one, else a best-effort __dict__ read, else str(). If a
key is absent from extra_context the item is recorded as "not supplied"
rather than skipped silently, so a manifest reader can tell "we didn't
have it" apart from "it was empty".

No driver access — this capturer works even when browser_id has no
registered driver (e.g. a future confidence-only trigger with no live
page reference).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

_KEYS = [
    "blueprint",
    "capability_matrix",
    "runtime_api_inventory",
    "verification_timeline",
    "discovery_timeline",
    "plugin_state",
    "adapter_state",
]


def _serialize(obj: Any) -> Any:
    if obj is None:
        return None
    for attr in ("to_dict", "as_dict"):
        fn = getattr(obj, attr, None)
        if callable(fn):
            return fn()
    if isinstance(obj, (dict, list, str, int, float, bool)):
        return obj
    if hasattr(obj, "__dict__"):
        return {k: str(v) for k, v in vars(obj).items()}
    return str(obj)


def capture(driver: Any, out_dir: Path, event: Any) -> Dict[str, Any]:
    extra = getattr(event, "extra_context", None) or {}
    out: Dict[str, Any] = {}
    for key in _KEYS:
        if key in extra:
            out[key] = _serialize(extra[key])
        else:
            out[key] = "not supplied in this trigger context"
    return out
