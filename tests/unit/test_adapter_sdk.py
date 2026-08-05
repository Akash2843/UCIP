"""Unit tests — Phase 2 Adapter SDK: VariantPicker protocol, SniffContext,
adapter sniff/ready_hint contract, and the NexaVariantPicker wrapper
(Adapter Layer)."""
import pytest

from adapters.base import ConfiguratorAdapter, SniffContext, VariantPicker
from adapters.msil_nexa_adapter import MSILNexaAdapter, NexaVariantPicker

from tests.conftest import FakePlaywrightElement, FakePlaywrightPage


# ── VariantPicker protocol ───────────────────────────────────────────────────
class _MiniPicker(VariantPicker):
    capabilities = frozenset({"compare"})

    def list_options(self):
        return ["A"]

    def select(self, name):
        return True


def test_picker_supports_declared_capabilities_only():
    p = _MiniPicker()
    assert p.supports("compare") is True
    assert p.supports("customise") is False
    assert p.reset() is None                 # default reset: nothing to do
    assert p.verification is None


def test_picker_protocol_is_abstract():
    class _Incomplete(VariantPicker):
        pass

    with pytest.raises(TypeError):
        _Incomplete()


def test_fallback_pickers_implement_the_protocol():
    """Both generic-tier pickers are real VariantPickers now — no faked
    Nexa surface as their identity."""
    from discovery.api_variant_picker import ApiVariantPicker
    from discovery.generic_variant_page import GenericVariantPage

    assert issubclass(GenericVariantPage, VariantPicker)
    assert issubclass(ApiVariantPicker, VariantPicker)
    assert GenericVariantPage.capabilities == frozenset()
    assert ApiVariantPicker.capabilities == frozenset()


# ── SniffContext ─────────────────────────────────────────────────────────────
def test_sniff_context_probes_never_raise():
    ctx = SniffContext(FakePlaywrightPage(
        elements={".x": [FakePlaywrightElement(), FakePlaywrightElement()]},
        url="https://site/conf", title="Conf"))
    assert ctx.css_count(".x") == 2
    assert ctx.css_count(".missing") == 0
    assert ctx.url == "https://site/conf"
    assert ctx.title == "Conf"

    class _Broken:
        def __getattr__(self, item):
            raise RuntimeError("driver dead")

    broken = SniffContext(_Broken())
    assert broken.css_count(".x") == 0
    assert broken.url == "" and broken.title == ""
    assert broken.js("return 1;") is None


# ── ConfiguratorAdapter contract ─────────────────────────────────────────────
def test_adapter_default_sniff_is_permissive():
    class _Plain(ConfiguratorAdapter):
        name = "_plain"

        def discover_variants(self, driver, logger):
            return object(), []

    a = _Plain()
    assert a.sniff(SniffContext(FakePlaywrightPage())) is True   # back-compat default
    assert a.ready_hint == ""


# ── MSIL/NEXA adapter ────────────────────────────────────────────────────────
def test_msil_sniff_gates_on_the_expand_control():
    adapter = MSILNexaAdapter()
    nexa_like = SniffContext(FakePlaywrightPage(
        elements={"button.variant__expand-icon": [FakePlaywrightElement()]}))
    other_site = SniffContext(FakePlaywrightPage())
    assert adapter.sniff(nexa_like) is True
    assert adapter.sniff(other_site) is False
    assert adapter.ready_hint == "button.variant__expand-icon"


class _FakeVP:
    """Records the Nexa choreography calls the wrapper must delegate."""

    def __init__(self):
        self.calls = []

    def discover_variants(self):
        self.calls.append("discover_variants")
        return ["A", "B"]

    def select_and_confirm(self, name):
        self.calls.append(f"select:{name}")
        return True

    def click_explore(self, variant=""):
        self.calls.append("click_explore")
        return True

    def open_panel(self):
        self.calls.append("open_panel")
        return True

    def open_change_variant_dialog(self):
        self.calls.append("open_change_variant_dialog")
        return True

    def reset_filters(self):
        self.calls.append("reset_filters")

    def add_to_compare(self, name, variant=""):
        self.calls.append(f"add_to_compare:{name}")
        return True


@pytest.fixture(autouse=True)
def _fast_sleep(monkeypatch):
    monkeypatch.setattr("adapters.msil_nexa_adapter.time.sleep", lambda s: None)
    yield


def test_nexa_picker_declares_its_real_capabilities():
    picker = NexaVariantPicker(_FakeVP())
    assert picker.supports("compare")
    assert picker.supports("customise")
    assert picker.supports("explore")
    assert not picker.supports("teleport")


def test_nexa_picker_protocol_delegates_to_variant_page():
    vp = _FakeVP()
    picker = NexaVariantPicker(vp)
    assert picker.list_options() == ["A", "B"]
    assert picker.select("B") is True
    assert vp.calls == ["discover_variants", "select:B"]


def test_nexa_picker_reset_owns_the_choreography():
    """The exact sequence that used to live inside
    ExecutionEngine._reset_for_next — now adapter-owned."""
    vp = _FakeVP()
    NexaVariantPicker(vp).reset()
    assert vp.calls == ["click_explore", "open_panel",
                        "open_change_variant_dialog", "reset_filters"]


def test_nexa_picker_passes_legacy_methods_through():
    vp = _FakeVP()
    picker = NexaVariantPicker(vp)
    assert picker.add_to_compare("A") is True        # compare plugin surface
    assert picker.open_panel() is True
    assert "add_to_compare:A" in vp.calls
