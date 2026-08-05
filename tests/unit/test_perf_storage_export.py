"""Unit tests — perf/storage.py (write-only historical storage) and
perf/export.py (JSON export) for the UCIP Performance Monitor V1
foundation.

perf/storage.py's perf_sessions_dir()/write_session() derive their location
from config.settings.Settings().project_root, so every test that exercises
them monkeypatches that property to point at pytest's tmp_path -- mirroring
the tmp_path isolation convention used throughout test_baseline_store.py --
so nothing here ever creates or writes into the real repo perf_sessions/
directory. perf/export.py takes an arbitrary caller path directly and needs
no such isolation.
"""
from __future__ import annotations

import inspect
import json

import pytest

from config.settings import Settings
from perf.export import export_json, to_json_string
from perf.schema import SCHEMA_VERSION, PerfFunctionRecord, PerfSessionResult
from perf.storage import perf_sessions_dir, write_session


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
        memory=None,
        dom=None,
        runtime=None,
        renderer=None,
        network=None,
        device=None,
        error=None,
    )
    fields.update(overrides)
    return PerfFunctionRecord(**fields)


def _make_session(records=None, **overrides):
    fields = dict(
        schema_version=SCHEMA_VERSION,
        session_id="sess-abc123",
        url="https://example.com/configurator",
        started_at=1000.0,
        ended_at=1010.0,
        records=records if records is not None else [
            _make_record(variant="RED", function="select_color"),
            _make_record(variant="BLUE", function="select_color", error="boom"),
        ],
        device={"cpu_cores": 8},
    )
    fields.update(overrides)
    return PerfSessionResult(**fields)


@pytest.fixture
def isolated_project_root(tmp_path, monkeypatch):
    """Point Settings().project_root at tmp_path so perf_sessions_dir()/
    write_session() never touch the real repo perf_sessions/ directory."""
    monkeypatch.setattr(Settings, "project_root", property(lambda self: tmp_path))
    return tmp_path


# ── (1) perf_sessions_dir() ──────────────────────────────────────────────────
def test_perf_sessions_dir_is_under_project_root_and_exists_on_disk(isolated_project_root):
    result = perf_sessions_dir()

    assert result == isolated_project_root / "perf_sessions"
    assert result.is_dir()


def test_perf_sessions_dir_is_idempotent_and_reusable(isolated_project_root):
    first = perf_sessions_dir()
    second = perf_sessions_dir()

    assert first == second
    assert second.is_dir()


# ── (2) write_session() ──────────────────────────────────────────────────────
def test_write_session_writes_file_named_by_session_id(isolated_project_root):
    session = _make_session(session_id="sess-abc123")

    path = write_session(session)

    assert path == isolated_project_root / "perf_sessions" / "perf_sess-abc123.json"
    assert path.is_file()


def test_write_session_round_trips_to_an_equal_result(isolated_project_root):
    session = _make_session()

    path = write_session(session)
    restored = PerfSessionResult.from_dict(json.loads(path.read_text(encoding="utf-8")))

    assert restored == session
    assert isinstance(restored, PerfSessionResult)
    assert len(restored.records) == 2
    for record in restored.records:
        assert isinstance(record, PerfFunctionRecord)
        assert not isinstance(record, dict)
    assert restored.records[1].error == "boom"


def test_write_session_writes_valid_indented_json_matching_to_dict(isolated_project_root):
    session = _make_session()

    path = write_session(session)
    raw = path.read_text(encoding="utf-8")

    # json.dumps(..., indent=2) always emits multi-line output for a
    # non-trivial dict -- confirms the on-disk format, not just parseability.
    assert "\n" in raw
    assert json.loads(raw) == session.to_dict()


# ── (3) write-only design is intact -- no read-back function exists ────────
def test_storage_module_has_no_read_or_list_session_function():
    """perf/storage.py is deliberately write-only (per its own module
    docstring: "no comparison, no history UI, no read-back/analysis API").
    Grepping the source directly, not just checking behavior, so a future
    edit can't silently smuggle a read-back function in unnoticed."""
    import perf.storage as storage_module

    source = inspect.getsource(storage_module)
    forbidden = ("read_session", "list_sessions", "load_session", "load_sessions")
    for name in forbidden:
        assert name not in source, (
            f"perf/storage.py must stay write-only -- found unexpected {name!r}"
        )

    public_functions = {
        name for name, obj in vars(storage_module).items()
        if inspect.isfunction(obj) and obj.__module__ == storage_module.__name__
    }
    assert public_functions == {"perf_sessions_dir", "write_session"}


# ── (4) to_json_string() ─────────────────────────────────────────────────────
def test_to_json_string_returns_valid_json_matching_to_dict():
    session = _make_session()

    raw = to_json_string(session)

    assert isinstance(raw, str)
    assert json.loads(raw) == session.to_dict()


def test_to_json_string_is_indented():
    session = _make_session()

    raw = to_json_string(session)

    assert "\n" in raw


# ── (5) export_json() ────────────────────────────────────────────────────────
def test_export_json_writes_to_arbitrary_path_creating_parent_dirs(tmp_path):
    session = _make_session()
    target = tmp_path / "nested" / "does" / "not" / "exist" / "session.json"
    assert not target.parent.exists()

    returned = export_json(session, target)

    assert returned == target
    assert target.is_file()
    assert target.parent.is_dir()


def test_export_json_content_matches_to_json_string_exactly(tmp_path):
    session = _make_session()
    target = tmp_path / "export.json"

    export_json(session, target)

    assert target.read_text(encoding="utf-8") == to_json_string(session)


def test_export_json_accepts_string_path(tmp_path):
    session = _make_session()
    target = tmp_path / "as_string.json"

    returned = export_json(session, str(target))

    assert returned == target
    assert target.is_file()
