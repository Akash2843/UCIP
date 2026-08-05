"""
diagnostics/console_harvester.py — shared, buffered browser-console
harvesting for forensic evidence.

Why this exists as a BUFFER and not a bare read of the driver's console
log: the source, driver._ucip_console_log (populated by BrowserManager.
_attach_console_buffer via Playwright's push-based page.on("console"/
"pageerror", ...) events — there is no pull-based get_log() in Playwright),
only ever grows for the life of the page. Multiple independent consumers
(runner/execution_engine.py's per-module js_errors + on-failure console
dump, pages/base_page.py's get_js_errors, a mid-module evidence pull) each
need their own view of "what's new since I last looked" — a single shared
read position would let one consumer silently steal entries from another.
So everything harvested here lands in a per-driver buffer that multiple
consumers read through independent NAMED CURSORS: an evidence pull never
costs the module report its entries.

Why the noise filter here is NOT validators/dom_validator.py's
_is_relevant_error, deliberately:
  * dom_validator answers "is the page's own JS healthy?" — so it drops
    ALL failed-resource loads as network noise. For forensics that's
    backwards: a 404 on a .glb/.ktx2 IS the explanation for a missing
    mesh. Resource failures are kept here when they touch 3D assets.
  * dom_validator drops third-party-origin errors. A 3D engine bundle is
    routinely served from a CDN domain — dropping by origin would discard
    exactly the engine errors this module exists to catch. Only known
    analytics/tag-manager vendor SCRIPTS (matched by filename, vendor-
    neutral) are dropped here.

Never raises from any public function — forensic capture must never be
the thing that breaks a run.
"""
from __future__ import annotations

from collections import deque
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

# Evidence kinds
ASSET_LOAD_FAILURE = "asset_load_failure"   # 404/net error on a 3D asset
WEBGL_ERROR = "webgl_error"                 # context loss / renderer errors
JS_ERROR = "js_error"                       # page's own uncaught SEVERE error

# 3D-pipeline asset extensions: model, geometry, texture, environment.
_3D_ASSET_EXTENSIONS = (
    ".glb", ".gltf", ".bin", ".drc", ".fbx", ".obj", ".mtl",
    ".ktx", ".ktx2", ".basis", ".dds", ".hdr", ".exr", ".env",
)

_RESOURCE_FAILURE_MARKERS = (
    "Failed to load resource", "net::ERR_", "the server responded with a status",
)

_WEBGL_MARKERS = (
    "webglcontextlost", "context lost", "CONTEXT_LOST_WEBGL",
    "THREE.WebGLRenderer", "WebGL: ", "gl.getError",
)

# Known analytics/tag-manager vendor scripts, matched by filename so the
# filter stays manufacturer-neutral (same vocabulary — and the same
# reasoning — as validators/dom_validator.py's list; duplicated rather
# than imported because diagnostics/ must not depend on validators/).
_VENDOR_SCRIPT_NAMES = (
    "alloy.min.js", "alloy.js", "appmeasurement.js",
    "gtm.js", "gtag.js", "ga.js", "analytics.js",
    "fbevents.js",
    "analytics.min.js",
    "clarity.js",
)

_MAX_BUFFER_ENTRIES = 3000
_EVIDENCE_MESSAGE_CAP = 300


class _Buffer:
    def __init__(self) -> None:
        self.entries: deque = deque(maxlen=_MAX_BUFFER_ENTRIES)  # (seq, entry)
        self.next_seq: int = 0
        self.cursors: Dict[str, int] = {}
        # How many entries of driver._ucip_console_log have already been
        # copied into `entries` — that source list only ever grows, so
        # harvest() reads forward from here instead of assuming the read
        # itself drains the source.
        self.source_offset: int = 0


_BUFFERS: Dict[Any, _Buffer] = {}


def _key(driver: Any) -> Any:
    return getattr(driver, "session_id", None) or id(driver)


def _buffer_for(driver: Any) -> _Buffer:
    key = _key(driver)
    if key not in _BUFFERS:
        _BUFFERS[key] = _Buffer()
    return _BUFFERS[key]


def reset(driver: Any = None) -> None:
    """Drop buffered state — for the end of a session, or test hygiene.
    With no driver, drops every buffer."""
    if driver is None:
        _BUFFERS.clear()
        return
    _BUFFERS.pop(_key(driver), None)


# ── Harvesting ───────────────────────────────────────────────────────────────
def harvest(driver: Any) -> int:
    """Copy every entry new since the last harvest from driver._ucip_console_log
    (the growing, push-populated buffer BrowserManager._attach_console_buffer
    attaches to the page) into this driver's shared buffer. Returns how many
    new entries were buffered. Never raises — a driver without the buffer
    attribute just buffers nothing."""
    try:
        source = getattr(driver, "_ucip_console_log", None) or []
        buf = _buffer_for(driver)
        new_entries = list(source[buf.source_offset:])
        buf.source_offset = len(source)
    except Exception:
        return 0
    count = 0
    for entry in new_entries:
        if not isinstance(entry, dict):
            continue
        buf.entries.append((buf.next_seq, entry))
        buf.next_seq += 1
        count += 1
    return count


def read_new(driver: Any, cursor: str) -> List[dict]:
    """Harvest, then return every buffered entry this named cursor hasn't
    seen yet, advancing the cursor. Independent cursors never steal from
    each other — the module report and a mid-module evidence pull can
    both see the same entry."""
    try:
        harvest(driver)
        buf = _buffer_for(driver)
        seen_upto = buf.cursors.get(cursor, -1)
        out = [entry for seq, entry in buf.entries if seq > seen_upto]
        buf.cursors[cursor] = buf.next_seq - 1
        return out
    except Exception:
        return []


# ── Classification ───────────────────────────────────────────────────────────
def _source_filename(message: str) -> str:
    source = (message or "").split(" ", 1)[0]
    if not source.startswith("http"):
        return ""
    try:
        return urlparse(source).path.rsplit("/", 1)[-1].lower()
    except Exception:
        return ""


def _is_3d_asset_url(message: str) -> bool:
    source = (message or "").split(" ", 1)[0]
    if not source.startswith("http"):
        return False
    try:
        path = urlparse(source).path.lower()
    except Exception:
        return False
    return any(path.endswith(ext) for ext in _3D_ASSET_EXTENSIONS)


def classify(entry: dict) -> Optional[str]:
    """One console entry → evidence kind, or None for noise/irrelevant.
    Pure function — unit-testable without a browser."""
    try:
        message = entry.get("message", "") or ""
        level = entry.get("level", "") or ""

        filename = _source_filename(message)
        if filename and any(vendor in filename for vendor in _VENDOR_SCRIPT_NAMES):
            return None  # analytics/tag-manager vendor script — noise

        lower = message.lower()
        if any(marker.lower() in lower for marker in _WEBGL_MARKERS):
            if level in ("SEVERE", "ERROR", "WARNING"):
                return WEBGL_ERROR

        if any(marker in message for marker in _RESOURCE_FAILURE_MARKERS):
            # A resource failure only matters forensically when it's a 3D
            # asset — a blocked tracker pixel or missing favicon explains
            # nothing about a scene mismatch.
            return ASSET_LOAD_FAILURE if _is_3d_asset_url(message) else None

        if level in ("SEVERE", "ERROR"):
            return JS_ERROR

        return None
    except Exception:
        return None


# ── The forensic entry point ─────────────────────────────────────────────────
def severe_evidence(driver: Any, limit: int = 5) -> List[dict]:
    """Harvest, then return the most recent `limit` classified evidence
    entries from this driver's whole buffered session — newest last, each
    as {"kind", "level", "message"} with the message capped. Meant to be
    called AT THE MOMENT an oracle detects a mismatch, so "most recent"
    lines up with "what just happened". Never raises; empty list means
    no relevant console evidence, not proof of health."""
    try:
        harvest(driver)
        buf = _buffer_for(driver)
        evidence: List[dict] = []
        for _, entry in buf.entries:
            kind = classify(entry)
            if kind is None:
                continue
            evidence.append({
                "kind": kind,
                "level": entry.get("level", ""),
                "message": (entry.get("message", "") or "")[:_EVIDENCE_MESSAGE_CAP],
            })
        return evidence[-max(limit, 0):]
    except Exception:
        return []
