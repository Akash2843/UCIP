"""Integration tests — plugins/validators/variants.py's additive FOVE
reconciliation fold-in (Step 5c of the Functional Outcome roadmap).

Scope, per the design review: only the self_consistency-based
"corroborating evidence" tier is implemented — never an exact-identity
match against the variant's own name (a design review found a real
false-positive risk there: an unverified assumption that a discovered
runtime-API getter's return format matches the variant's display name).
n_way_distinctness (cross-variant, aggregate) is out of scope entirely —
deferred to a future whole-run analysis layer, not this plugin.

Mirrors test_toggles_fove_integration.py's/test_environment_fove_
integration.py's structure: non-intrusive, off-by-default, data-flow,
fault-tolerance. The real vp.select()/select_and_confirm() call is
exercised directly against a fake picker (no page-object timing to
re-drive here, unlike toggles/colors/environment) — what's isolated is
the plugin's own new before/select/after ordering and the capture->
oracle->reconcile seam.
"""
from __future__ import annotations

from discovery.blueprint import Component, RuntimeApiInfo, WebsiteBlueprint
from plugins.validators.variants import VariantsPlugin

from tests.conftest import FakeDriver, FakeLogger


class _World:
    """Minimal VerificationEngine-compatible page world whose channels
    genuinely differ between successive snapshots — mirrors
    test_toggles_fove_integration.py's own _World exactly."""

    def __init__(self):
        self.n = 0

    def router(self, script, *args):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            self.n += 1
            return {
                "url": f"https://example.com/conf#{self.n}",
                "text": 100 + self.n, "aria": self.n,
                "canvas": f"sig-{self.n}", "dom_shape": f"shape-{self.n}",
                "resources": 10 + self.n * 10, "mutations": 100 * self.n,
            }
        if "__UCIP_API_SNAPSHOT__" in script:
            return None
        return None


class _BlindWorld:
    """Every channel returns the SAME value regardless of which variant is
    showing — the "click succeeded but nothing actually changed" defect
    this whole hook exists to catch."""

    def router(self, script, *args):
        if "__UCIP_VERIF_INSTALL__" in script:
            return True
        if "__UCIP_SNAPSHOT__" in script:
            return {"url": "https://example.com/conf", "text": 1, "aria": 1,
                    "canvas": "sig", "dom_shape": "shape", "resources": 10,
                    "mutations": 100}
        return None


def _driver(world):
    return FakeDriver(script_router=world.router, elements={})


def _component():
    return Component(kind="variants", source="pattern")


def _blueprint():
    return WebsiteBlueprint(url="https://example.com/conf", one3d=RuntimeApiInfo(present=False))


class _FakePicker:
    """Universal-protocol picker (has .select()) whose result is
    controlled directly by the test — no real DOM/click timing involved,
    since VariantPage's own click/wait logic is a separate concern already
    covered elsewhere (e.g. its own page-object tests)."""

    def __init__(self, ok: bool):
        self._ok = ok
        self.calls = []

    def select(self, name):
        self.calls.append(name)
        return self._ok


def _enable_fove(monkeypatch):
    from config.settings import Settings
    monkeypatch.setattr(Settings, "get",
                        lambda self, key, default=None: True if key == "functional_outcome.enabled" else default)


def _enable_fove_with_reconciliation(monkeypatch):
    from config.settings import Settings

    def _get(self, key, default=None):
        if key in ("functional_outcome.enabled", "functional_outcome.reconciliation_enabled"):
            return True
        return default

    monkeypatch.setattr(Settings, "get", _get)


def _disable_fove(monkeypatch):
    from config.settings import Settings
    monkeypatch.setattr(Settings, "get",
                        lambda self, key, default=None: False if key == "functional_outcome.enabled" else default)


# ── Non-intrusive: return value is always identical when not folded ────────
def test_return_value_unaffected_when_fove_disabled(monkeypatch):
    _disable_fove(monkeypatch)
    vp = _FakePicker(ok=True)
    result = VariantsPlugin().run(_driver(_World()), FakeLogger(), _component(), "GT+",
                                  context={"vp": vp, "blueprint": _blueprint()})
    assert result == [{"name": "select_variant", "status": "PASS"}]


def test_return_value_unaffected_when_fove_enabled_but_reconciliation_off(monkeypatch):
    _enable_fove(monkeypatch)
    vp = _FakePicker(ok=True)
    result = VariantsPlugin().run(_driver(_BlindWorld()), FakeLogger(), _component(), "GT+",
                                  context={"vp": vp, "blueprint": _blueprint()})
    assert result == [{"name": "select_variant", "status": "PASS"}]


def test_return_value_unaffected_when_fove_raises(monkeypatch):
    _enable_fove_with_reconciliation(monkeypatch)
    monkeypatch.setattr(VariantsPlugin, "_fove_after",
                        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    vp = _FakePicker(ok=True)
    result = VariantsPlugin().run(_driver(_World()), FakeLogger(), _component(), "GT+",
                                  context={"vp": vp, "blueprint": _blueprint()})
    assert result == [{"name": "select_variant", "status": "PASS"}]


def test_failed_selection_still_reports_fail_and_fove_never_runs(monkeypatch):
    _enable_fove_with_reconciliation(monkeypatch)
    vp = _FakePicker(ok=False)
    world = _World()
    result = VariantsPlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                                  context={"vp": vp, "blueprint": _blueprint()})
    assert result == [{"name": "select_variant", "status": "FAIL"}]
    # "before" is still captured (it happens ahead of the select() call
    # regardless of outcome), but "after" must never be — nothing
    # meaningful to compare against a selection that itself failed.
    assert world.n == 1


# ── Off by default: zero FOVE activity unless explicitly enabled ───────────
def test_fove_disabled_never_calls_verification_engine(monkeypatch):
    _disable_fove(monkeypatch)
    world = _World()
    vp = _FakePicker(ok=True)
    VariantsPlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                         context={"vp": vp, "blueprint": _blueprint()})
    assert world.n == 0


def test_no_variant_picker_never_touches_fove_at_all(monkeypatch):
    _enable_fove_with_reconciliation(monkeypatch)
    world = _World()
    result = VariantsPlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                                  context={"vp": None, "blueprint": _blueprint()})
    assert result == [{"name": "select_variant", "status": "SKIP",
                       "reason": "no variant picker in context"}]
    assert world.n == 0


# ── Implicit whole-page fallback: nothing real to select ────────────────────
def test_implicit_whole_page_pseudo_variant_skips_instead_of_false_failing(monkeypatch):
    """When discovery couldn't confirm any real variant-selection UI,
    ExecutionEngine._resolve_target_variants() runs a single implicit
    whole-page pass and tags it "implicit_whole_page" in blueprint.
    variant_map (runner/execution_engine.py). component_classifier.py can
    still independently schedule this plugin from the entry control's bare
    DOM presence alone — vp.select() must never be called against the
    fabricated pseudo-name in that case (it can only ever produce a
    spurious "card not found"); this must be an honest SKIP instead."""
    _enable_fove_with_reconciliation(monkeypatch)
    world = _World()
    vp = _FakePicker(ok=True)
    blueprint = _blueprint()
    blueprint.variant_map = {
        "Implicit Whole-Page Validation": {
            "source": "implicit_whole_page",
            "reason": "no variant-selection UI discovered and verified",
        }
    }
    result = VariantsPlugin().run(
        _driver(world), FakeLogger(), _component(), "Implicit Whole-Page Validation",
        context={"vp": vp, "blueprint": blueprint},
    )
    assert result == [{
        "name": "select_variant", "status": "SKIP",
        "reason": "no verified variant-selection UI was discovered for this "
                  "page — nothing real to select (see the Variant Map)",
    }]
    assert vp.calls == []          # select() never called against the fabricated name
    assert world.n == 0            # FOVE never touched either


def test_real_variant_named_same_as_a_different_pages_implicit_entry_still_runs(monkeypatch):
    """The variant_map lookup is keyed by name, scoped to THIS blueprint —
    a real per-variant loop (is_implicit=False) is unaffected regardless of
    what's in variant_map, as long as this specific variant's entry (if
    any) isn't tagged implicit_whole_page."""
    _enable_fove(monkeypatch)
    vp = _FakePicker(ok=True)
    blueprint = _blueprint()
    blueprint.variant_map = {"GT+": {"source": "generic_confirmed"}}
    result = VariantsPlugin().run(_driver(_World()), FakeLogger(), _component(), "GT+",
                                  context={"vp": vp, "blueprint": blueprint})
    assert result == [{"name": "select_variant", "status": "PASS"}]
    assert vp.calls == ["GT+"]


# ── Ordering: before happens ahead of select(), after happens behind it ────
def test_capture_order_is_before_then_select_then_after(monkeypatch):
    _enable_fove(monkeypatch)
    order = []

    class _OrderTrackingPicker:
        def select(self, name):
            order.append("select")
            return True

    world = _World()
    real_snapshot_marker = "__UCIP_SNAPSHOT__"
    orig_router = world.router

    def tracking_router(script, *args):
        if real_snapshot_marker in script:
            order.append("capture")
        return orig_router(script, *args)

    world.router = tracking_router
    VariantsPlugin().run(_driver(world), FakeLogger(), _component(), "GT+",
                         context={"vp": _OrderTrackingPicker(), "blueprint": _blueprint()})
    assert order == ["capture", "select", "capture"]


# ── Data flow: distinguishable vs blind selection ───────────────────────────
def test_distinguishable_selection_never_folds_anything_in(monkeypatch):
    """The ordinary, correctly-working case: state genuinely differs
    before vs. after, so self_consistency reports FUNCTIONALLY_CONSISTENT
    -> reconciled PASS, never worth adding."""
    _enable_fove_with_reconciliation(monkeypatch)
    vp = _FakePicker(ok=True)
    result = VariantsPlugin().run(_driver(_World()), FakeLogger(), _component(), "GT+",
                                  context={"vp": vp, "blueprint": _blueprint()})
    assert result == [{"name": "select_variant", "status": "PASS"}]


def test_blind_selection_folds_in_a_fail_when_reconciliation_enabled(monkeypatch):
    """The defect this hook exists to catch: selection reports success but
    nothing about the captured state actually moved."""
    _enable_fove_with_reconciliation(monkeypatch)
    vp = _FakePicker(ok=True)
    result = VariantsPlugin().run(_driver(_BlindWorld()), FakeLogger(), _component(), "GT+",
                                  context={"vp": vp, "blueprint": _blueprint()})
    assert isinstance(result, list)
    assert {"name": "select_variant", "status": "PASS"} in result
    extra = [c for c in result if c["name"] == "variants FUNCTIONAL OUTCOME"]
    assert len(extra) == 1
    assert extra[0]["status"] == "FAIL"


def test_legacy_select_and_confirm_surface_still_works(monkeypatch):
    """Pickers without a .select() (legacy surface) fall back to
    .select_and_confirm() — the FOVE hook must work identically either
    way, since it wraps run()'s own dispatch, not either method directly."""
    _enable_fove_with_reconciliation(monkeypatch)

    class _LegacyPicker:
        def select_and_confirm(self, name):
            return True

    result = VariantsPlugin().run(_driver(_BlindWorld()), FakeLogger(), _component(), "GT+",
                                  context={"vp": _LegacyPicker(), "blueprint": _blueprint()})
    extra = [c for c in result if c["name"] == "variants FUNCTIONAL OUTCOME"]
    assert len(extra) == 1
    assert extra[0]["status"] == "FAIL"


# ── Fault tolerance ──────────────────────────────────────────────────────────
def test_capture_hook_init_failure_never_propagates(monkeypatch):
    """Only the FOVE-enabled lookup breaks — unrelated settings reads must
    keep working, so this isolates the failure to exactly the key
    _fove_before reads."""
    _enable_fove_with_reconciliation(monkeypatch)

    from config.settings import Settings
    real_get = Settings.get

    def _broken_get(self, key, default=None):
        if key == "functional_outcome.enabled":
            raise RuntimeError("boom")
        return real_get(self, key, default)

    monkeypatch.setattr(Settings, "get", _broken_get)
    vp = _FakePicker(ok=True)
    result = VariantsPlugin().run(_driver(_World()), FakeLogger(), _component(), "GT+",
                                  context={"vp": vp, "blueprint": _blueprint()})
    assert result == [{"name": "select_variant", "status": "PASS"}]


def test_run_never_raises_even_when_select_itself_raises():
    """select() raising is a real failure of the actual selection, not a
    FOVE concern — this locks that it still propagates unchanged (the new
    hook must never mask or swallow it)."""
    class _BoomPicker:
        def select(self, name):
            raise RuntimeError("variant card vanished mid-click")

    try:
        VariantsPlugin().run(_driver(_World()), FakeLogger(), _component(), "GT+",
                             context={"vp": _BoomPicker(), "blueprint": _blueprint()})
        raised = False
    except RuntimeError:
        raised = True
    assert raised is True
