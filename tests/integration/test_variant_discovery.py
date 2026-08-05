"""Integration tests — discovery/variant_discovery.py four-tier merge
(Variant Discovery / Adapter Layer).

The four strategies (adapter → generic DOM → runtime API → cross-page URL
navigation) are exercised through the real discover() orchestrator with
each tier's internals faked, locking the tier ordering, the variant-map
sources, and the never-abort fallback contract.
"""
from discovery import variant_discovery
from discovery.blueprint import One3DInfo

from tests.conftest import FakeDriver


class _StubVP:
    """Minimal picker any adapter may return."""
    def __init__(self, names):
        self._names = names

    def discover_variants(self):
        return list(self._names)


class _GoodAdapter:
    name = "good_adapter"

    def discover_variants(self, driver, logger):
        vp = _StubVP(["A", "B"])
        return vp, ["A", "B"]


class _NoMatchAdapter:
    name = "no_match"

    def discover_variants(self, driver, logger):
        return _StubVP([]), []


class _ExplodingAdapter:
    name = "exploding"

    def discover_variants(self, driver, logger):
        raise RuntimeError("adapter bug")


class _FakeGVP:
    """Stands in for GenericVariantPage."""
    kind = "cards"
    score = 3
    supports_compare = False

    def __init__(self, driver, logger, names=("X", "Y")):
        self._names = list(names)

    def discover_variants(self):
        return list(self._names)

    def select_and_confirm(self, name):
        return True


class _EmptyGVP(_FakeGVP):
    def __init__(self, driver, logger):
        super().__init__(driver, logger, names=())


def _patch_adapters(monkeypatch, adapters):
    from adapters.registry import AdapterRegistry
    monkeypatch.setattr(AdapterRegistry, "all", classmethod(lambda cls: list(adapters)))


def _patch_api_tier(monkeypatch, info=None, picker=None, names=()):
    monkeypatch.setattr(variant_discovery.one3d_prober, "probe",
                        lambda js: info or One3DInfo())
    monkeypatch.setattr(variant_discovery.api_variant_picker, "discover",
                        lambda driver, logger, one3d: (picker, list(names)))


def _patch_url_tier(monkeypatch, picker=None, names=()):
    monkeypatch.setattr(variant_discovery.url_variant_picker, "discover",
                        lambda driver, logger: (picker, list(names)))


class _SniffNoAdapter:
    """Adapter whose sniff says the convention isn't on this page — its
    discover_variants must never run (that's the whole point of the gate)."""
    name = "sniff_no"
    discover_calls = 0

    def sniff(self, ctx):
        return False

    def discover_variants(self, driver, logger):
        _SniffNoAdapter.discover_calls += 1
        return _StubVP([]), []


class _SniffExplodesAdapter(_SniffNoAdapter):
    name = "sniff_explodes"

    def sniff(self, ctx):
        raise RuntimeError("sniff bug")


def test_sniff_gate_skips_non_matching_adapter_without_page_cost(monkeypatch, fake_logger):
    _SniffNoAdapter.discover_calls = 0
    _patch_adapters(monkeypatch, [_SniffNoAdapter(), _GoodAdapter()])
    vp, names, vmap = variant_discovery.discover(FakeDriver(), fake_logger)
    assert names == ["A", "B"]
    assert _SniffNoAdapter.discover_calls == 0
    assert any("sniff" in m and "skipped" in m for m in fake_logger.messages("INFO"))


def test_sniff_exception_is_treated_as_no_match(monkeypatch, fake_logger):
    _SniffNoAdapter.discover_calls = 0
    _patch_adapters(monkeypatch, [_SniffExplodesAdapter(), _GoodAdapter()])
    vp, names, vmap = variant_discovery.discover(FakeDriver(), fake_logger)
    assert names == ["A", "B"]
    assert _SniffNoAdapter.discover_calls == 0
    assert any("sniff raised" in m for m in fake_logger.messages("WARNING"))


def test_adapter_without_sniff_is_still_tried(monkeypatch, fake_logger):
    """Back-compat: a pre-Phase-2 adapter with no sniff() keeps the old
    always-try behavior."""
    _patch_adapters(monkeypatch, [_GoodAdapter()])   # plain class, no sniff
    vp, names, vmap = variant_discovery.discover(FakeDriver(), fake_logger)
    assert names == ["A", "B"]


def test_tier1_adapter_match_wins_and_maps_source(monkeypatch, fake_logger):
    _patch_adapters(monkeypatch, [_NoMatchAdapter(), _GoodAdapter()])
    vp, names, vmap = variant_discovery.discover(FakeDriver(), fake_logger)
    assert names == ["A", "B"]
    assert isinstance(vp, _StubVP)
    assert vmap == {"A": {"source": "good_adapter"}, "B": {"source": "good_adapter"}}


def test_exploding_adapter_is_survived(monkeypatch, fake_logger):
    _patch_adapters(monkeypatch, [_ExplodingAdapter(), _GoodAdapter()])
    vp, names, vmap = variant_discovery.discover(FakeDriver(), fake_logger)
    assert names == ["A", "B"]
    assert vmap["A"]["source"] == "good_adapter"
    assert any("adapter bug" in m for m in fake_logger.messages("WARNING"))


_CONFIRMED_EVIDENCE = {"verdict": "confirmed", "confidence": 0.9,
                       "channels_used": ["text", "mutations"]}


def test_tier2_generic_used_when_no_adapter_matches(monkeypatch, fake_logger):
    _patch_adapters(monkeypatch, [_NoMatchAdapter()])
    monkeypatch.setattr(variant_discovery, "GenericVariantPage", _FakeGVP)
    monkeypatch.setattr(variant_discovery, "_behaviorally_confirmed",
                        lambda driver, logger, gvp, names: dict(_CONFIRMED_EVIDENCE))
    vp, names, vmap = variant_discovery.discover(FakeDriver(), fake_logger)
    assert names == ["X", "Y"]
    assert isinstance(vp, _FakeGVP)
    assert vmap["X"]["source"] == "generic_confirmed"
    assert vmap["X"]["kind"] == "cards" and vmap["X"]["score"] == 3
    # Phase 1: the Variant Map carries the verification evidence
    assert vmap["X"]["verification"]["verdict"] == "confirmed"
    assert vmap["X"]["verification"]["confidence"] == 0.9


def test_tier2_unconfirmed_candidate_is_rejected_not_trusted(monkeypatch, fake_logger):
    """A cluster that LOOKS like a picker but produces no verified state
    change must be discarded (e.g. site navigation), falling to tier 3."""
    _patch_adapters(monkeypatch, [_NoMatchAdapter()])
    monkeypatch.setattr(variant_discovery, "GenericVariantPage", _FakeGVP)
    monkeypatch.setattr(variant_discovery, "_behaviorally_confirmed",
                        lambda driver, logger, gvp, names: None)
    _patch_api_tier(monkeypatch)  # tier 3 finds nothing either
    _patch_url_tier(monkeypatch)  # tier 4 finds nothing either

    vp, names, vmap = variant_discovery.discover(FakeDriver(), fake_logger)
    assert names == []
    assert vmap == {}


def test_tier3_runtime_api_picker(monkeypatch, fake_logger):
    _patch_adapters(monkeypatch, [_NoMatchAdapter()])
    monkeypatch.setattr(variant_discovery, "GenericVariantPage", _EmptyGVP)

    class _ApiPicker:
        verification = dict(_CONFIRMED_EVIDENCE)

    api_picker = _ApiPicker()
    _patch_api_tier(monkeypatch,
                    info=One3DInfo(present=True, alias="t"),
                    picker=api_picker, names=["V1", "V2"])

    vp, names, vmap = variant_discovery.discover(FakeDriver(), fake_logger)
    assert vp is api_picker
    assert names == ["V1", "V2"]
    assert vmap["V1"]["source"] == "runtime_api"
    assert vmap["V1"]["alias"] == "t"
    assert vmap["V1"]["verification"]["verdict"] == "confirmed"


def test_tier4_url_variant_picker(monkeypatch, fake_logger):
    _patch_adapters(monkeypatch, [_NoMatchAdapter()])
    monkeypatch.setattr(variant_discovery, "GenericVariantPage", _EmptyGVP)
    _patch_api_tier(monkeypatch)

    class _UrlPicker:
        verification = dict(_CONFIRMED_EVIDENCE)

    url_picker = _UrlPicker()
    _patch_url_tier(monkeypatch, picker=url_picker, names=["Model A", "Model B"])

    vp, names, vmap = variant_discovery.discover(FakeDriver(), fake_logger)
    assert vp is url_picker
    assert names == ["Model A", "Model B"]
    assert vmap["Model A"]["source"] == "url_navigation"
    assert vmap["Model A"]["verification"]["verdict"] == "confirmed"


def test_all_tiers_empty_returns_usable_fallback_vp(monkeypatch, fake_logger):
    """Never-abort contract: even with nothing found, callers get a picker
    object and empty (not None) collections."""
    _patch_adapters(monkeypatch, [_NoMatchAdapter()])
    monkeypatch.setattr(variant_discovery, "GenericVariantPage", _EmptyGVP)
    _patch_api_tier(monkeypatch)
    _patch_url_tier(monkeypatch)

    vp, names, vmap = variant_discovery.discover(FakeDriver(), fake_logger)
    assert vp is not None
    assert names == [] and vmap == {}


# ── Stop-button fix (2026-08) ────────────────────────────────────────────────
# Root cause: the generic/runtime-API/URL fallback tiers below the adapter
# loop can each involve real page interaction (clicks, multi-channel
# verification, reloads) that adds up on a slow site, and the whole
# discover() call used to be one opaque pass with no stop checkpoint at all
# — a Stop click during discovery had no effect until it finished on its
# own. These tests lock the fix: should_stop is polled BETWEEN tiers (never
# inside the adapter loop itself, so a matching adapter's path — including
# every frozen adapter — is completely unaffected).
def test_should_stop_true_skips_generic_tier_after_no_adapter_match(monkeypatch, fake_logger):
    _patch_adapters(monkeypatch, [_NoMatchAdapter()])
    gvp_calls = []
    monkeypatch.setattr(
        variant_discovery, "GenericVariantPage",
        lambda driver, logger: gvp_calls.append(1) or _FakeGVP(driver, logger),
    )

    vp, names, vmap = variant_discovery.discover(
        FakeDriver(), fake_logger, should_stop=lambda: True)

    assert names == [] and vmap == {}
    assert gvp_calls == []   # generic tier never even constructed
    assert any("stopped by user" in m for m in fake_logger.messages("WARNING"))


def test_should_stop_true_skips_api_and_url_tiers_after_generic_finds_nothing(
    monkeypatch, fake_logger,
):
    _patch_adapters(monkeypatch, [_NoMatchAdapter()])
    monkeypatch.setattr(variant_discovery, "GenericVariantPage", _EmptyGVP)

    api_calls = []
    monkeypatch.setattr(variant_discovery.one3d_prober, "probe",
                        lambda js: api_calls.append(1) or One3DInfo())

    vp, names, vmap = variant_discovery.discover(
        FakeDriver(), fake_logger, should_stop=lambda: True)

    assert names == [] and vmap == {}
    assert api_calls == []   # runtime-API tier never even probed


def test_should_stop_never_true_matches_prior_behavior(monkeypatch, fake_logger):
    """A should_stop that never fires must produce byte-identical results
    to omitting it entirely — purely additive, opt-in parameter."""
    _patch_adapters(monkeypatch, [_NoMatchAdapter(), _GoodAdapter()])
    vp, names, vmap = variant_discovery.discover(
        FakeDriver(), fake_logger, should_stop=lambda: False)
    assert names == ["A", "B"]
    assert vmap == {"A": {"source": "good_adapter"}, "B": {"source": "good_adapter"}}


def test_matching_adapter_wins_even_with_should_stop_true(monkeypatch, fake_logger):
    """should_stop is only ever checked BETWEEN tiers, after the adapter
    loop — a matching adapter (the trusted, frozen path) always wins
    immediately and is never affected by a pending stop request."""
    _patch_adapters(monkeypatch, [_GoodAdapter()])
    vp, names, vmap = variant_discovery.discover(
        FakeDriver(), fake_logger, should_stop=lambda: True)
    assert names == ["A", "B"]
