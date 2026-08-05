"""Unit tests — discovery/blueprint.py data model (Website Discovery)."""
from discovery.blueprint import Component, One3DInfo, WebsiteBlueprint


def test_component_defaults_and_to_dict():
    c = Component(kind="colors", source="pattern")
    d = c.to_dict()
    assert d["kind"] == "colors"
    assert d["source"] == "pattern"
    assert d["confidence"] == 1.0
    assert d["count"] == 0
    assert d["region"] == "configurator"
    assert d["evidence"] == []
    assert d["semantic_kind"] == ""
    # to_dict keys must match dataclass field names exactly — the Learning
    # Mode cache relies on Component(**stored_dict) round-tripping.
    assert Component(**d).to_dict() == d


def test_one3d_info_to_dict_reports_counts_not_payloads():
    info = One3DInfo(present=True, alias="t",
                     variant_list=["A", "B"], color_list=[1, 2, 3], camera_count=4)
    d = info.to_dict()
    assert d["present"] is True
    assert d["variant_list"] == ["A", "B"]
    assert d["color_count"] == 3
    assert d["camera_count"] == 4
    assert d["api_inventory"] is None


def test_blueprint_kind_helpers():
    bp = WebsiteBlueprint(components=[
        Component(kind="colors", source="pattern"),
        Component(kind="doors", source="pattern"),
        Component(kind="doors", source="heuristic"),
    ])
    assert bp.has_kind("colors")
    assert not bp.has_kind("windows")
    assert bp.kinds() == ["colors", "doors", "doors"]
    assert len(bp.components_of("doors")) == 2
    assert [c.kind for c in bp.unimplemented_components(["colors"])] == ["doors", "doors"]


def test_blueprint_to_dict_shape():
    bp = WebsiteBlueprint(url="https://x", title="T", variants=["A"],
                          components=[Component(kind="colors", source="pattern")])
    d = bp.to_dict()
    for key in ("url", "title", "timestamp", "variants", "variant_count",
                "one3d", "framework", "region", "variant_map",
                "components", "component_count"):
        assert key in d
    assert d["variant_count"] == 1
    assert d["component_count"] == 1
    assert d["framework"] is None and d["region"] is None
