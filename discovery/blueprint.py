"""
discovery/blueprint.py — data model produced by the discovery engine.

Component is one discovered piece of the configurator (a toggle, a color
picker, a tab strip, ...). WebsiteBlueprint aggregates everything found
about one configurator session: variants, components, and whether a
ONE3D-style JS API is present.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional


@dataclass
class Component:
    """One discovered configurator element/feature."""

    kind: str                          # e.g. "colors", "doors", "tabs", "unknown"
    source: str                        # "pattern" | "heuristic" | "runtime" | "adapter"
    confidence: float = 1.0            # real discovery confidence (Phase 4):
                                       # 1.0 behavior-verified · 0.9 pattern/DOM-
                                       # confirmed · 0.4–0.7 heuristic
    count: int = 0
    selectors: Dict[str, Any] = field(default_factory=dict)
    sample_attrs: Dict[str, Any] = field(default_factory=dict)
    label: str = ""
    region: str = "configurator"       # best-guess page region (discovery.region_segmenter)
    evidence: List[str] = field(default_factory=list)   # text/ARIA/tooltip signals used to classify this
    semantic_kind: str = ""            # best-effort feature label from discovery.feature_vocabulary
    verification_method: str = ""      # how this discovery was confirmed (Capability Matrix input)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "source": self.source,
            "confidence": self.confidence,
            "count": self.count,
            "selectors": self.selectors,
            "sample_attrs": self.sample_attrs,
            "label": self.label,
            "region": self.region,
            "evidence": self.evidence,
            "semantic_kind": self.semantic_kind,
            "verification_method": self.verification_method,
        }


@dataclass
class RuntimeApiInfo:
    """A discovered runtime configurator API (Phase 3 generalization).

    Nothing here is vendor-specific: `global_name` is whatever window
    property the universal detector found (could be ONE3D, could be
    anything), `detection` records how it was found, and `score` is the
    detector's vehicle-vocabulary match strength. The legacy `alias` field
    mirrors global_name for transitional consumers."""

    present: bool = False
    alias: str = ""                     # transitional mirror of global_name
    variant_list: List[str] = field(default_factory=list)
    color_list: List[Any] = field(default_factory=list)
    camera_count: int = 0
    inventory: Optional[Any] = None  # discovery.one3d_inventory.One3DInventory
    global_name: str = ""               # the window property actually found
    detection: str = ""                 # "known_global" | "heuristic_scan"
    score: int = 0                      # detector vocabulary-match score

    def to_dict(self) -> Dict[str, Any]:
        return {
            "present": self.present,
            "alias": self.alias,
            "global_name": self.global_name or self.alias,
            "detection": self.detection,
            "score": self.score,
            "variant_list": self.variant_list,
            "color_count": len(self.color_list),
            "camera_count": self.camera_count,
            "api_inventory": self.inventory.to_dict() if self.inventory else None,
        }


# Deprecated name — kept as an alias so every existing constructor,
# isinstance check, and import keeps working while callers migrate.
One3DInfo = RuntimeApiInfo


@dataclass
class WebsiteBlueprint:
    """Everything the discovery engine learned about one configurator."""

    url: str = ""
    title: str = ""
    variants: List[str] = field(default_factory=list)
    components: List[Component] = field(default_factory=list)
    one3d: RuntimeApiInfo = field(default_factory=RuntimeApiInfo)  # deprecated name; use .runtime_api
    framework: Any = None  # discovery.framework_detector.FrameworkInfo
    region: Any = None     # discovery.region_segmenter.RegionMap
    variant_map: Dict[str, Any] = field(default_factory=dict)  # name -> {source, kind, score}
    phase_records: List[Any] = field(default_factory=list)     # discovery.pipeline.PhaseRecord
    timestamp: datetime = field(default_factory=datetime.now)

    @property
    def runtime_api(self) -> RuntimeApiInfo:
        """Preferred accessor for the discovered runtime API; the `one3d`
        field name is deprecated (audit L16) and kept only for constructor
        compatibility."""
        return self.one3d

    def components_of(self, kind: str) -> List[Component]:
        return [c for c in self.components if c.kind == kind]

    def kinds(self) -> List[str]:
        return [c.kind for c in self.components]

    def has_kind(self, kind: str) -> bool:
        return any(c.kind == kind for c in self.components)

    def unimplemented_components(self, known_kinds: List[str]) -> List[Component]:
        return [c for c in self.components if c.kind not in known_kinds]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "url": self.url,
            "title": self.title,
            "timestamp": self.timestamp.isoformat(),
            "variants": self.variants,
            "variant_count": len(self.variants),
            "one3d": self.one3d.to_dict(),          # deprecated key (same payload)
            "runtime_api": self.one3d.to_dict(),
            "framework": self.framework.to_dict() if self.framework else None,
            "region": self.region.to_dict() if self.region else None,
            "variant_map": self.variant_map,
            "phases": [r.to_dict() for r in self.phase_records],
            "components": [c.to_dict() for c in self.components],
            "component_count": len(self.components),
        }
