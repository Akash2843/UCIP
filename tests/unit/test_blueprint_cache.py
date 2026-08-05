"""Unit tests — discovery/blueprint_cache.py (Learning Mode)."""
import time

from discovery.blueprint import Component
from discovery.blueprint_cache import (
    CacheEntry,
    _bucket,
    compute_component_signature,
    compute_dom_signature,
    compute_framework_signature,
    is_valid,
    load,
    save,
)
from discovery.framework_detector import FrameworkInfo


def _fake_js(total=1234, tags=("div:800", "span:200")):
    def _exec(script):
        return {"total": total, "topTags": list(tags)}
    return _exec


def test_bucket_rounds_down():
    assert _bucket(0) == 0
    assert _bucket(49) == 0
    assert _bucket(50) == 50
    assert _bucket(1234) == 1200


def test_dom_signature_stable_within_bucket_changes_across():
    # ±handful of elements (same 50-bucket) → same signature (lazy images
    # must not invalidate the cache)
    assert compute_dom_signature(_fake_js(1210)) == compute_dom_signature(_fake_js(1240))
    # A structural change (different bucket / tag histogram) → different signature
    assert compute_dom_signature(_fake_js(1210)) != compute_dom_signature(_fake_js(1310))
    assert compute_dom_signature(_fake_js(1210, ("div:800",))) != \
        compute_dom_signature(_fake_js(1210, ("table:800",)))


def test_dom_signature_unreadable_page_is_cache_miss():
    def _boom(script):
        raise RuntimeError("page mid-navigation")
    assert compute_dom_signature(_boom) == ""
    # An empty live signature can never validate an entry
    entry = CacheEntry("u", time.time(), "", "fw", "cs", [])
    assert not is_valid(entry, "", "fw")


def test_framework_signature_deterministic():
    a = FrameworkInfo(frameworks=["React"], canvases=1)
    b = FrameworkInfo(frameworks=["React"], canvases=1)
    c = FrameworkInfo(frameworks=["Vue"], canvases=1)
    assert compute_framework_signature(a) == compute_framework_signature(b)
    assert compute_framework_signature(a) != compute_framework_signature(c)
    assert compute_framework_signature(None) == compute_framework_signature(None)


def test_component_signature_ignores_counts_not_kinds():
    one = [Component(kind="colors", source="pattern", count=5)]
    more_of_same = [Component(kind="colors", source="pattern", count=9)]
    different = [Component(kind="doors", source="pattern", count=5)]
    assert compute_component_signature(one) == compute_component_signature(more_of_same)
    assert compute_component_signature(one) != compute_component_signature(different)


def test_save_load_roundtrip_and_validation(tmp_path):
    comps = [Component(kind="colors", source="pattern", count=3,
                       selectors={"css": ".x"}, label="COLOR")]
    save(tmp_path, "https://site/conf", "domsig", "fwsig", comps)

    entry = load(tmp_path, "https://site/conf", max_age_hours=24)
    assert entry is not None
    assert is_valid(entry, "domsig", "fwsig")
    assert not is_valid(entry, "OTHER", "fwsig")
    assert not is_valid(entry, "domsig", "OTHER")

    restored = entry.deserialize_components()
    assert len(restored) == 1
    assert restored[0].kind == "colors"
    assert restored[0].selectors == {"css": ".x"}


def test_load_expired_entry_is_miss(tmp_path):
    save(tmp_path, "https://site/conf", "d", "f",
         [Component(kind="colors", source="pattern")])
    # Rewrite cached_at into the past
    import json
    from discovery.blueprint_cache import _cache_path
    path = _cache_path(tmp_path, "https://site/conf")
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["cached_at"] = time.time() - 48 * 3600
    path.write_text(json.dumps(raw), encoding="utf-8")

    assert load(tmp_path, "https://site/conf", max_age_hours=24) is None


def test_load_missing_or_corrupt_is_miss(tmp_path):
    assert load(tmp_path, "https://never-saved/x", 24) is None
    from discovery.blueprint_cache import _cache_path
    path = _cache_path(tmp_path, "https://corrupt/x")
    path.write_text("{not json", encoding="utf-8")
    assert load(tmp_path, "https://corrupt/x", 24) is None


def test_deserialize_skips_schema_drifted_entries():
    entry = CacheEntry(
        url="u", cached_at=time.time(), dom_signature="d",
        framework_signature="f", component_signature="c",
        components=[
            {"kind": "colors", "source": "pattern"},
            {"kind": "doors", "source": "pattern", "not_a_field": 1},  # drifted
        ],
    )
    restored = entry.deserialize_components()
    assert [c.kind for c in restored] == ["colors"]


def test_artifacts_roundtrip_and_backcompat(tmp_path):
    """Phase 5: the entry stores the full discovery artifact set; entries
    written before Phase 5 (no artifacts key) still load cleanly."""
    save(tmp_path, "https://site/conf", "d", "f", [],
         artifacts={"variant_names": ["A"], "framework": {"frameworks": ["Vue"]}})
    entry = load(tmp_path, "https://site/conf", 24)
    assert entry.artifacts["variant_names"] == ["A"]
    assert entry.artifacts["framework"]["frameworks"] == ["Vue"]

    # Pre-Phase-5 entry shape (no artifacts key)
    import json
    from discovery.blueprint_cache import _cache_path
    path = _cache_path(tmp_path, "https://site/old")
    old = {"url": "https://site/old", "cached_at": time.time(),
           "dom_signature": "d", "framework_signature": "f",
           "component_signature": "c", "components": []}
    path.write_text(json.dumps(old), encoding="utf-8")
    loaded = load(tmp_path, "https://site/old", 24)
    assert loaded is not None
    assert loaded.artifacts == {}


def test_cache_path_isolates_urls(tmp_path):
    save(tmp_path, "https://a/1", "d", "f", [])
    save(tmp_path, "https://a/2", "d", "f", [])
    assert load(tmp_path, "https://a/1", 24) is not None
    assert load(tmp_path, "https://a/2", 24) is not None
    assert len(list(tmp_path.glob("*.json"))) == 2
