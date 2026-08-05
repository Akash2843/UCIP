"""Unit tests — engines/functional_outcome/baseline_store.py (the
append-only Learning Substrate ledger). Every test passes its own
tmp_path as store_dir so nothing here ever touches the real
engines/functional_outcome/baseline/ directory."""
from __future__ import annotations

import json

from engines.functional_outcome.baseline_store import (
    OutcomeRecord,
    load_all_records,
    load_history,
    record_outcome,
    record_outcomes,
)


def _rec(**kwargs):
    defaults = dict(
        site_url="https://example.com/configurator",
        capability_kind="colors",
        status="PASS",
        confidence=1.0,
        variant="GT+",
        run_id="run1",
        timestamp=1000.0,
    )
    defaults.update(kwargs)
    return OutcomeRecord(**defaults)


# ── record_outcome / load_history round-trip ────────────────────────────────
def test_record_and_load_roundtrip(tmp_path):
    record_outcome(_rec(), store_dir=tmp_path)
    history = load_history("https://example.com/configurator", "colors", store_dir=tmp_path)
    assert len(history) == 1
    assert history[0].status == "PASS"
    assert history[0].run_id == "run1"


def test_load_history_filters_by_capability_kind(tmp_path):
    record_outcome(_rec(capability_kind="colors"), store_dir=tmp_path)
    record_outcome(_rec(capability_kind="environment"), store_dir=tmp_path)
    history = load_history("https://example.com/configurator", "colors", store_dir=tmp_path)
    assert len(history) == 1
    assert history[0].capability_kind == "colors"


def test_load_history_filters_by_selected_value_when_given(tmp_path):
    record_outcome(_rec(selected_value="Red"), store_dir=tmp_path)
    record_outcome(_rec(selected_value="Blue"), store_dir=tmp_path)
    history = load_history("https://example.com/configurator", "colors", "Red", store_dir=tmp_path)
    assert len(history) == 1
    assert history[0].selected_value == "Red"


def test_load_history_no_value_filter_returns_all_values(tmp_path):
    record_outcome(_rec(selected_value="Red"), store_dir=tmp_path)
    record_outcome(_rec(selected_value="Blue"), store_dir=tmp_path)
    history = load_history("https://example.com/configurator", "colors", store_dir=tmp_path)
    assert len(history) == 2


def test_load_history_excludes_given_run_id(tmp_path):
    record_outcome(_rec(run_id="run1"), store_dir=tmp_path)
    record_outcome(_rec(run_id="run2"), store_dir=tmp_path)
    history = load_history("https://example.com/configurator", "colors",
                            exclude_run_id="run2", store_dir=tmp_path)
    assert [h.run_id for h in history] == ["run1"]


def test_load_history_respects_limit_and_orders_newest_first(tmp_path):
    for i, ts in enumerate([100.0, 300.0, 200.0]):
        record_outcome(_rec(run_id=f"run{i}", timestamp=ts), store_dir=tmp_path)
    history = load_history("https://example.com/configurator", "colors", limit=2, store_dir=tmp_path)
    assert [h.timestamp for h in history] == [300.0, 200.0]


def test_load_history_empty_when_site_never_recorded(tmp_path):
    assert load_history("https://never-seen.example", "colors", store_dir=tmp_path) == []


# ── Never-raises discipline ──────────────────────────────────────────────────
def test_load_history_never_raises_on_corrupt_file(tmp_path):
    from engines.functional_outcome import baseline_store
    path = baseline_store._site_path("https://example.com/configurator", tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not json\n{\"partial\":\n" + json.dumps(_rec().to_dict()) + "\n",
                     encoding="utf-8")
    history = load_history("https://example.com/configurator", "colors", store_dir=tmp_path)
    assert len(history) == 1  # only the one well-formed line survives


def test_record_outcome_never_raises_on_unwritable_dir(tmp_path):
    unwritable = tmp_path / "does" / "not" / "exist_as_file"
    unwritable.parent.mkdir(parents=True)
    unwritable.write_text("i am a file, not a directory")
    ok = record_outcome(_rec(), store_dir=unwritable)  # store_dir IS a file — can't mkdir into it
    assert ok is False


# ── Append-only discipline ───────────────────────────────────────────────────
def test_append_only_never_overwrites_prior_entries(tmp_path):
    record_outcome(_rec(run_id="run1"), store_dir=tmp_path)
    record_outcome(_rec(run_id="run2"), store_dir=tmp_path)
    record_outcome(_rec(run_id="run3"), store_dir=tmp_path)
    history = load_history("https://example.com/configurator", "colors", limit=10, store_dir=tmp_path)
    assert {h.run_id for h in history} == {"run1", "run2", "run3"}


def test_record_outcomes_batch_returns_written_count(tmp_path):
    written = record_outcomes([_rec(run_id="a"), _rec(run_id="b")], store_dir=tmp_path)
    assert written == 2


def test_outcome_record_to_dict_and_from_dict_roundtrip():
    rec = _rec(reason="boom")
    restored = OutcomeRecord.from_dict(rec.to_dict())
    assert restored is not None
    assert restored.reason == "boom"
    assert restored.variant == "GT+"


def test_outcome_record_from_dict_never_raises_on_garbage():
    # confidence can't be parsed as a float -> caught, returns None, never raises
    assert OutcomeRecord.from_dict({"confidence": "not-a-number"}) is None
    # non-string-coercible values elsewhere are tolerated (str() never raises)
    assert OutcomeRecord.from_dict({"status": {"nested": "dict"}}) is not None


# ── load_all_records() (High Priority #2: single-read caching) ──────────────
def test_load_all_records_returns_every_record_unfiltered(tmp_path):
    record_outcome(_rec(capability_kind="colors"), store_dir=tmp_path)
    record_outcome(_rec(capability_kind="environment"), store_dir=tmp_path)
    records = load_all_records("https://example.com/configurator", store_dir=tmp_path)
    assert {r.capability_kind for r in records} == {"colors", "environment"}


def test_load_all_records_empty_when_site_never_recorded(tmp_path):
    assert load_all_records("https://never-seen.example", store_dir=tmp_path) == []


def test_load_all_records_never_raises_on_corrupt_file(tmp_path):
    from engines.functional_outcome import baseline_store
    path = baseline_store._site_path("https://example.com/configurator", tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not json\n{\"partial\":\n" + json.dumps(_rec().to_dict()) + "\n",
                     encoding="utf-8")
    records = load_all_records("https://example.com/configurator", store_dir=tmp_path)
    assert len(records) == 1  # only the one well-formed line survives


# ── load_history()'s new records= parameter ──────────────────────────────────
def test_load_history_with_records_matches_disk_read_byte_for_byte(tmp_path):
    """The core equivalence guarantee: passing a pre-fetched records list
    must produce the EXACT same result load_history() would produce
    reading from disk itself — this is what makes the caching change
    behavior-preserving, not just faster."""
    for i, ts in enumerate([100.0, 300.0, 200.0]):
        record_outcome(_rec(run_id=f"run{i}", timestamp=ts, selected_value="Red"),
                       store_dir=tmp_path)
    record_outcome(_rec(run_id="other-kind", capability_kind="environment"),
                   store_dir=tmp_path)

    from_disk = load_history("https://example.com/configurator", "colors",
                             "Red", limit=2, store_dir=tmp_path)

    prefetched = load_all_records("https://example.com/configurator", store_dir=tmp_path)
    from_cache = load_history("https://example.com/configurator", "colors",
                              "Red", limit=2, store_dir=tmp_path, records=prefetched)

    assert from_cache == from_disk
    assert [r.run_id for r in from_cache] == ["run1", "run2"]  # newest-first, limited


def test_load_history_with_records_never_touches_the_filesystem(tmp_path, monkeypatch):
    """Proves the actual point of this change: when records= is supplied,
    load_history() must not open the ledger file at all."""
    record_outcome(_rec(), store_dir=tmp_path)
    prefetched = load_all_records("https://example.com/configurator", store_dir=tmp_path)

    import builtins
    real_open = builtins.open
    calls = []

    def spy_open(*args, **kwargs):
        calls.append(args)
        return real_open(*args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy_open)
    load_history("https://example.com/configurator", "colors",
                 store_dir=tmp_path, records=prefetched)
    assert calls == []  # zero file opens — records= was used, not a fresh read


def test_load_history_without_records_still_reads_disk_unchanged(tmp_path):
    """Backward compatibility: every existing call site (omitting
    records=) must behave byte-for-byte as before this parameter
    existed."""
    record_outcome(_rec(run_id="run1"), store_dir=tmp_path)
    history = load_history("https://example.com/configurator", "colors", store_dir=tmp_path)
    assert len(history) == 1
    assert history[0].run_id == "run1"
