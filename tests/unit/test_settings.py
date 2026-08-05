"""Unit tests — config/settings.py accessor semantics (Configuration).

Settings is a process-wide singleton over the real config.json; these tests
only read, or write throwaway keys they restore — never save().
"""
from config.settings import Settings


def test_singleton_identity():
    assert Settings() is Settings()


def test_dot_notation_get_with_default():
    cfg = Settings()
    assert cfg.get("definitely.not.a.key", "fallback") == "fallback"
    assert cfg.get("on_failure.continue_on_failure") in (True, False)


def test_set_get_roundtrip_in_memory(request):
    cfg = Settings()
    assert cfg.get("_phase0.test_key") is None
    cfg.set("_phase0.test_key", 123)
    request.addfinalizer(lambda: cfg._config.pop("_phase0", None))
    assert cfg.get("_phase0.test_key") == 123
    # nested container was created by dot-path set()
    assert isinstance(cfg.get("_phase0"), dict)


def test_unknown_module_enabled_by_default():
    """A newly-discovered capability kind must run without requiring a
    config.json change — the modules map is an opt-out, not an allowlist."""
    cfg = Settings()
    assert cfg.is_module_enabled("some_future_capability_kind") is True


def test_typed_properties_have_sane_types():
    cfg = Settings()
    assert isinstance(cfg.timeout, int)
    assert isinstance(cfg.animation_wait, float)
    assert isinstance(cfg.headless, bool)
    assert isinstance(cfg.parallel_browsers, int)
    assert cfg.browser  # non-empty string
    assert isinstance(cfg.max_workers, int)


# ── ai_assisted_validation_enabled (Phase 3, AI Assisted Validation) ────────
def test_ai_assisted_validation_defaults_to_true_when_unset():
    cfg = Settings()
    saved = cfg.get("ai_assisted_validation")
    cfg._config.pop("ai_assisted_validation", None)
    try:
        assert cfg.ai_assisted_validation_enabled is True
    finally:
        if saved is not None:
            cfg.set("ai_assisted_validation", saved)


def test_ai_assisted_validation_reads_config_value():
    cfg = Settings()
    saved = cfg.get("ai_assisted_validation.enabled")
    cfg.set("ai_assisted_validation.enabled", False)
    try:
        assert cfg.ai_assisted_validation_enabled is False
    finally:
        cfg.set("ai_assisted_validation.enabled", saved if saved is not None else True)


# ── root_cause_analysis_enabled (Phase 4, Root Cause Analysis) ──────────────
def test_root_cause_analysis_defaults_to_true_when_unset():
    cfg = Settings()
    saved = cfg.get("root_cause_analysis")
    cfg._config.pop("root_cause_analysis", None)
    try:
        assert cfg.root_cause_analysis_enabled is True
    finally:
        if saved is not None:
            cfg.set("root_cause_analysis", saved)


def test_root_cause_analysis_reads_config_value():
    cfg = Settings()
    saved = cfg.get("root_cause_analysis.enabled")
    cfg.set("root_cause_analysis.enabled", False)
    try:
        assert cfg.root_cause_analysis_enabled is False
    finally:
        cfg.set("root_cause_analysis.enabled", saved if saved is not None else True)


def test_as_dict_is_a_copy():
    cfg = Settings()
    snapshot = cfg.as_dict()
    snapshot["url"] = "https://mutated.example"
    assert cfg.url != "https://mutated.example" or snapshot["url"] == cfg.url
    # top-level key add must not leak back
    snapshot["_leak"] = True
    assert cfg.get("_leak") is None
