"""Unit tests -- perf/session_summary.py's summarize_session().

summarize_session() is pure, read-only aggregation over an already-completed
PerfSessionResult's own records: total function count, total error count,
distinct variants touched, session wall-clock duration, and avg/min/max
stats for duration_ms (always present), fps (only when a record's fps dict
is present AND fps["fps"] is not None) and memory_used_bytes (only when a
record's memory dict is present AND memory["used_js_heap_size"] is not
None). Never raises; a stat with zero qualifying values is
{"avg": None, "min": None, "max": None} -- never 0, never an exception.
"""
from perf.schema import PerfFunctionRecord, PerfSessionResult, SCHEMA_VERSION
from perf.session_summary import summarize_session


# ── Helpers ──────────────────────────────────────────────────────────────────
def _record(variant, duration_ms, fps=None, memory=None, error=None, started_at=0.0):
    return PerfFunctionRecord(
        schema_version=SCHEMA_VERSION,
        variant=variant,
        module="MOD",
        function="fn",
        started_at=started_at,
        duration_ms=duration_ms,
        fps=fps,
        memory=memory,
        error=error,
    )


def _session(records, started_at=100.0, ended_at=142.5):
    return PerfSessionResult(
        schema_version=SCHEMA_VERSION,
        session_id="sid",
        url="https://example.com",
        started_at=started_at,
        ended_at=ended_at,
        records=records,
    )


# ── (1) Full mix: 2 variants, an error, partial fps/memory presence ────────
def test_summarize_session_computes_all_fields_over_a_mixed_record_set():
    records = [
        _record("V1", 100.0, fps={"fps": 60.0}, memory={"used_js_heap_size": 1000.0}),
        _record("V1", 200.0, fps=None, memory={"used_js_heap_size": 2000.0}, error="boom"),
        _record("V2", 150.0, fps={"fps": 30.0}, memory=None),
        # fps/memory dict present but the specific key is None: must be
        # excluded from the stat exactly like a missing dict, not counted
        # as a 0.
        _record("V2", 50.0, fps={"fps": None}, memory={"used_js_heap_size": None}),
    ]
    result = _session(records, started_at=100.0, ended_at=142.5)

    summary = summarize_session(result)

    assert summary["total_functions"] == 4
    assert summary["total_errors"] == 1
    assert summary["variants"] == ["V1", "V2"]
    assert summary["variant_count"] == 2
    assert summary["session_duration_s"] == 42.5

    # duration_ms is always present -> all 4 values participate.
    assert summary["duration_ms"] == {"avg": 125.0, "min": 50.0, "max": 200.0}

    # fps: only record 1 (60.0) and record 3 (30.0) qualify.
    assert summary["fps"] == {"avg": 45.0, "min": 30.0, "max": 60.0}

    # memory: only record 1 (1000.0) and record 2 (2000.0) qualify.
    assert summary["memory_used_bytes"] == {"avg": 1500.0, "min": 1000.0, "max": 2000.0}


# ── (2) Variants list is sorted and de-duplicated ──────────────────────────
def test_summarize_session_variants_are_sorted_and_unique():
    records = [
        _record("Zeta", 10.0),
        _record("Alpha", 20.0),
        _record("Alpha", 30.0),
        _record("Mid", 40.0),
    ]
    result = _session(records)

    summary = summarize_session(result)

    assert summary["variants"] == ["Alpha", "Mid", "Zeta"]
    assert summary["variant_count"] == 3


# ── (3) total_errors only counts truthy .error, not None/empty ─────────────
def test_summarize_session_counts_only_truthy_errors():
    records = [
        _record("V1", 10.0, error=None),
        _record("V1", 10.0, error=""),
        _record("V1", 10.0, error="timeout"),
    ]
    result = _session(records)

    summary = summarize_session(result)

    assert summary["total_errors"] == 1


# ── (4) Zero-error session ─────────────────────────────────────────────────
def test_summarize_session_zero_errors_when_none_present():
    records = [_record("V1", 10.0), _record("V1", 20.0)]
    result = _session(records)

    summary = summarize_session(result)

    assert summary["total_errors"] == 0


# ── (5) All records lack fps -> avg/min/max are None, not 0 / no crash ─────
def test_summarize_session_fps_stat_is_none_when_no_record_has_fps():
    records = [
        _record("V1", 10.0, fps=None, memory={"used_js_heap_size": 5.0}),
        _record("V1", 20.0, fps=None, memory=None),
        _record("V2", 30.0, fps={"fps": None}, memory=None),
    ]
    result = _session(records)

    summary = summarize_session(result)

    assert summary["fps"] == {"avg": None, "min": None, "max": None}
    # memory still computed correctly alongside the empty fps stat.
    assert summary["memory_used_bytes"] == {"avg": 5.0, "min": 5.0, "max": 5.0}


# ── (6) All records lack memory -> avg/min/max are None ────────────────────
def test_summarize_session_memory_stat_is_none_when_no_record_has_memory():
    records = [
        _record("V1", 10.0, memory=None),
        _record("V1", 20.0, memory={"used_js_heap_size": None}),
    ]
    result = _session(records)

    summary = summarize_session(result)

    assert summary["memory_used_bytes"] == {"avg": None, "min": None, "max": None}


# ── (7) Empty records list -> zeroed counts, all stats None, no crash ──────
def test_summarize_session_handles_empty_records_list():
    result = _session([], started_at=5.0, ended_at=5.0)

    summary = summarize_session(result)

    assert summary["total_functions"] == 0
    assert summary["total_errors"] == 0
    assert summary["variants"] == []
    assert summary["variant_count"] == 0
    assert summary["session_duration_s"] == 0.0
    assert summary["duration_ms"] == {"avg": None, "min": None, "max": None}
    assert summary["fps"] == {"avg": None, "min": None, "max": None}
    assert summary["memory_used_bytes"] == {"avg": None, "min": None, "max": None}
