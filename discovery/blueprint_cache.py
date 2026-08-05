"""
discovery/blueprint_cache.py — Learning Mode: an opt-in, signature-validated
disk cache of the component-discovery result.

Never a default-on optimization (config.json's learning_mode.enabled is
False by default). When enabled, a cache HIT skips the one genuinely
expensive discovery step — component_classifier.classify()'s multiple
pattern/DOM-scan/feature-scan JS round-trips — on a repeat run against the
same configurator, while still cheaply re-validating the page hasn't
changed shape underneath it. Region segmentation and ONE3D probing are
NOT cached: both are already cheap (one JS round-trip each), and region
segmentation in particular must run fresh every time since its DOM
chrome-tagging is a live side effect the same-session variant discovery
depends on.

Three independent signatures:
  - DOM signature — one cheap JS probe (bucketed total element count +
    a tag-name histogram), computed live every run before deciding
    whether to trust a cache entry.
  - Framework signature — hash of the already-computed FrameworkInfo
    (frameworks/canvas/webgl/shadow-dom counts), also cheap to recompute.
  - Component signature — sorted discovered component *kinds* (not
    counts, so a routine catalog change like a new color doesn't
    invalidate the cache) from the run that populated this entry. This
    can't be known without a full discovery, so it isn't a live gate — it
    is stored with the entry and logged for transparency.

A cache HIT requires the live DOM + Framework signatures to match the
stored ones; any mismatch, or a missing/expired entry, means a fresh full
discovery, which then overwrites the cache — automatic invalidation, no
manual cache management.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

from discovery.blueprint import Component

_DOM_SIGNATURE_JS = r"""
const allEls = document.querySelectorAll('*');
const total = allEls.length;
const histogram = {};
allEls.forEach(el => {
    const tag = el.tagName.toLowerCase();
    histogram[tag] = (histogram[tag] || 0) + 1;
});
const topTags = Object.entries(histogram)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 15)
    .map(([tag, count]) => tag + ':' + count);
return { total, topTags };
"""


def _bucket(n: int, size: int = 50) -> int:
    """Round down to the nearest `size` — the signature survives a handful
    of elements appearing/disappearing (lazy images, ads, live prices)
    without invalidating on every single run."""
    return (n // size) * size


def compute_dom_signature(js_exec: Callable[[str], object]) -> str:
    """Never raises — an unreadable DOM just means 'always a cache miss'."""
    try:
        raw = js_exec(_DOM_SIGNATURE_JS)
    except Exception:
        raw = None
    if not isinstance(raw, dict):
        return ""
    total_bucket = _bucket(int(raw.get("total") or 0))
    top_tags = sorted(raw.get("topTags") or [])
    payload = f"{total_bucket}|{'|'.join(top_tags)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def compute_framework_signature(framework_info: Any) -> str:
    """Never raises — hashes the already-computed FrameworkInfo.to_dict()."""
    try:
        payload = json.dumps(framework_info.to_dict(), sort_keys=True) if framework_info else ""
    except Exception:
        payload = ""
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def compute_component_signature(components: List[Component]) -> str:
    """Coarse on purpose: sorted component *kinds* only, not per-kind
    counts, so a routine catalog change (one new color added) doesn't
    invalidate a cache entry whose overall shape hasn't changed."""
    kinds = sorted({c.kind for c in components})
    return hashlib.sha256("|".join(kinds).encode("utf-8")).hexdigest()[:16]


@dataclass
class CacheEntry:
    url: str
    cached_at: float
    dom_signature: str
    framework_signature: str
    component_signature: str
    components: List[Dict[str, Any]]
    # Phase 5: the full discovery artifact set (framework fingerprint,
    # runtime-API summary, variant names, region summary) stored for
    # transparency and drift detection. Components remain the only thing
    # REUSED from cache — artifacts are compared against the live run,
    # never substituted for it.
    artifacts: Dict[str, Any] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.artifacts is None:
            self.artifacts = {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "url": self.url,
            "cached_at": self.cached_at,
            "dom_signature": self.dom_signature,
            "framework_signature": self.framework_signature,
            "component_signature": self.component_signature,
            "components": self.components,
            "artifacts": self.artifacts,
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "CacheEntry":
        return cls(
            url=raw.get("url", ""),
            cached_at=float(raw.get("cached_at", 0)),
            dom_signature=raw.get("dom_signature", ""),
            framework_signature=raw.get("framework_signature", ""),
            component_signature=raw.get("component_signature", ""),
            components=raw.get("components", []),
            artifacts=raw.get("artifacts") or {},
        )

    def deserialize_components(self) -> List[Component]:
        """Component.to_dict()'s keys match its dataclass field names
        exactly, so a stored dict reconstructs the object directly."""
        out: List[Component] = []
        for raw in self.components:
            try:
                out.append(Component(**raw))
            except TypeError:
                continue  # a schema change made an old cache entry unreadable — skip it
        return out


def _cache_path(cache_dir: Path, url: str) -> Path:
    domain = urlparse(url).netloc or "unknown"
    url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    safe_domain = "".join(c if c.isalnum() or c in "-." else "_" for c in domain)
    return cache_dir / f"{safe_domain}__{url_hash}.json"


def load(cache_dir: Path, url: str, max_age_hours: float) -> Optional[CacheEntry]:
    """Return the cache entry for this URL if the file exists and hasn't
    expired by max_age_hours. Signature comparison happens separately in
    is_valid(). Never raises — any read/parse failure is a cache miss."""
    path = _cache_path(cache_dir, url)
    if not path.exists():
        return None
    try:
        entry = CacheEntry.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except Exception:
        return None
    age_hours = (time.time() - entry.cached_at) / 3600.0
    if age_hours > max_age_hours:
        return None
    return entry


def is_valid(entry: CacheEntry, live_dom_signature: str, live_framework_signature: str) -> bool:
    """A cache HIT requires both the DOM and Framework signatures to
    match — the Component signature isn't re-checked here (it can't be
    known without a full discovery); it's surfaced for transparency only."""
    return (
        bool(live_dom_signature)
        and entry.dom_signature == live_dom_signature
        and entry.framework_signature == live_framework_signature
    )


def save(
    cache_dir: Path,
    url: str,
    dom_signature: str,
    framework_signature: str,
    components: List[Component],
    artifacts: Optional[Dict[str, Any]] = None,
) -> None:
    """Never raises — a failed cache write just means the next run
    rediscovers from scratch, exactly like today."""
    try:
        entry = CacheEntry(
            url=url,
            cached_at=time.time(),
            dom_signature=dom_signature,
            framework_signature=framework_signature,
            component_signature=compute_component_signature(components),
            components=[c.to_dict() for c in components],
            artifacts=artifacts or {},
        )
        _cache_path(cache_dir, url).write_text(
            json.dumps(entry.to_dict(), indent=2, default=str), encoding="utf-8"
        )
    except Exception:
        pass
