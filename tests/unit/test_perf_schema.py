"""Unit tests — perf/schema.py's PerfFunctionRecord and PerfSessionResult.

Regression coverage for the versioned data contract itself: both dataclasses
must stay frozen (immutability is part of the contract, not an accident of
implementation), to_dict() must always yield a plain, JSON-shaped dict with
no nested dataclass instances left inside, and from_dict() must be a true
inverse of to_dict() -- PerfSessionResult.from_dict(session.to_dict()) has to
reconstruct real PerfFunctionRecord objects inside .records, not leave the
raw dicts sitting there. Optional-field defaults (None / empty dict) are
locked down too, since collectors and PerformanceEngine.run() rely on those
defaults for functions that produced no browser snapshot or errored out.
"""
import dataclasses

import pytest

from perf.schema import SCHEMA_VERSION, PerfFunctionRecord, PerfSessionResult


def _make_record(**overrides):
    fields = dict(
        schema_version=SCHEMA_VERSION,
        variant="RED",
        module="color",
        function="select_color",
        started_at=1000.0,
        duration_ms=12.5,
        runtime_state={"color": {"selected_name": "RED", "active_attr": "data-active"}},
        fps={"avg": 60.0},
        memory={"used_js_heap_size": 1234},
        dom={"node_count": 500},
        runtime={"long_tasks": 0},
        renderer={"webgl": True},
        network={"request_count": 3},
        device={"cpu_cores": 8},
        error=None,
    )
    fields.update(overrides)
    return PerfFunctionRecord(**fields)


def _make_session(records=None, **overrides):
    fields = dict(
        schema_version=SCHEMA_VERSION,
        session_id="sess-123",
        url="https://example.com/configurator",
        started_at=1000.0,
        ended_at=1010.0,
        records=records if records is not None else [_make_record()],
        device={"cpu_cores": 8},
    )
    fields.update(overrides)
    return PerfSessionResult(**fields)


# ── (1) SCHEMA_VERSION and frozen-ness ───────────────────────────────────────
def test_schema_version_is_1():
    assert SCHEMA_VERSION == 1


def test_perf_function_record_is_frozen():
    record = _make_record()
    with pytest.raises(dataclasses.FrozenInstanceError):
        record.duration_ms = 999.0


def test_perf_session_result_is_frozen():
    session = _make_session()
    with pytest.raises(dataclasses.FrozenInstanceError):
        session.url = "https://other.example.com"


# ── (2) PerfFunctionRecord.to_dict() ─────────────────────────────────────────
def test_function_record_to_dict_returns_plain_dict_with_all_fields():
    record = _make_record()

    result = record.to_dict()

    assert type(result) is dict
    assert result == {
        "schema_version": 1,
        "variant": "RED",
        "module": "color",
        "function": "select_color",
        "started_at": 1000.0,
        "duration_ms": 12.5,
        "runtime_state": {"color": {"selected_name": "RED", "active_attr": "data-active"}},
        "fps": {"avg": 60.0},
        "memory": {"used_js_heap_size": 1234},
        "dom": {"node_count": 500},
        "runtime": {"long_tasks": 0},
        "renderer": {"webgl": True},
        "network": {"request_count": 3},
        "device": {"cpu_cores": 8},
        "error": None,
    }
    # Nested runtime_state must itself be a plain dict, not some dataclass-ish
    # wrapper -- collectors/storage both assume this is JSON-serializable as-is.
    assert type(result["runtime_state"]) is dict


# ── (3) PerfSessionResult.to_dict() recursively converts records ────────────
def test_session_result_to_dict_converts_records_to_plain_dicts():
    session = _make_session(records=[_make_record(variant="RED"), _make_record(variant="BLUE")])

    result = session.to_dict()

    assert type(result) is dict
    assert type(result["records"]) is list
    assert len(result["records"]) == 2
    for record_dict in result["records"]:
        assert type(record_dict) is dict
        assert not dataclasses.is_dataclass(record_dict)
    assert result["records"][0]["variant"] == "RED"
    assert result["records"][1]["variant"] == "BLUE"


# ── (4) round-trip via from_dict(to_dict()) ─────────────────────────────────
def test_session_result_round_trips_through_to_dict_and_from_dict():
    session = _make_session(records=[_make_record(variant="RED"), _make_record(variant="BLUE", error="boom")])

    restored = PerfSessionResult.from_dict(session.to_dict())

    assert restored == session
    assert isinstance(restored, PerfSessionResult)
    assert type(restored.records) is list
    for record in restored.records:
        assert isinstance(record, PerfFunctionRecord)
        # Not just isinstance -- must not still be a plain dict masquerading.
        assert not isinstance(record, dict)
    assert restored.records[0].variant == "RED"
    assert restored.records[1].variant == "BLUE"
    assert restored.records[1].error == "boom"


def test_function_record_round_trips_through_to_dict_and_from_dict():
    record = _make_record()

    restored = PerfFunctionRecord.from_dict(record.to_dict())

    assert restored == record
    assert isinstance(restored, PerfFunctionRecord)


# ── (5) optional-field defaults ──────────────────────────────────────────────
def test_function_record_optional_fields_default_to_none_and_runtime_state_to_empty_dict():
    record = PerfFunctionRecord(
        schema_version=SCHEMA_VERSION,
        variant="RED",
        module="color",
        function="select_color",
        started_at=1000.0,
        duration_ms=12.5,
    )

    assert record.runtime_state == {}
    assert record.fps is None
    assert record.memory is None
    assert record.dom is None
    assert record.runtime is None
    assert record.renderer is None
    assert record.network is None
    assert record.device is None
    assert record.error is None


def test_session_result_optional_fields_default_to_empty_list_and_none_device():
    session = PerfSessionResult(
        schema_version=SCHEMA_VERSION,
        session_id="sess-123",
        url="https://example.com/configurator",
        started_at=1000.0,
        ended_at=1010.0,
    )

    assert session.records == []
    assert session.device is None
