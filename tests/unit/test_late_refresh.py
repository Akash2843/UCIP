"""Unit tests — discovery/runtime_api/late_refresh.py::probe().

High Priority #3 (2026-08): this is the detect+enumerate logic extracted
out of ExecutionEngine._maybe_refresh_runtime_api() — these tests drive
it directly with a plain js_exec callable, no ExecutionEngine/driver/
logger involved at all, proving the extraction actually decouples this
from the orchestrator (the whole point of the move). Behavior coverage
for the engine's own short-circuit + atomic-publish wiring around this
function is unchanged and still lives in test_runtime_api_late_refresh.py.
"""
from __future__ import annotations

from discovery.runtime_api import late_refresh

_FOUND = [{"name": "ONE3D", "score": 5, "method_count": 2}]
_INVENTORY = {"methods": ["getColorData", "changeColor"], "properties": []}


def _js_exec(detect_result=None, alias_result=True, enumerate_result=None,
             detect_raises=None, enumerate_raises=None):
    def run(script, arg=None):
        if "__UCIP_API_DETECT__" in script:
            if detect_raises:
                raise detect_raises
            return detect_result if detect_result is not None else []
        if "__UCIP_API_ALIAS__" in script:
            return alias_result
        if "__UCIP_API_ENUMERATE__" in script:
            if enumerate_raises:
                raise enumerate_raises
            return enumerate_result
        return None
    return run


def test_probe_returns_none_when_nothing_detected():
    assert late_refresh.probe(_js_exec(detect_result=[])) is None


def test_probe_returns_none_when_detect_raises():
    assert late_refresh.probe(_js_exec(detect_raises=RuntimeError("gone"))) is None


def test_probe_returns_populated_info_when_detected():
    info = late_refresh.probe(_js_exec(detect_result=_FOUND, enumerate_result=_INVENTORY))
    assert info is not None
    assert info.present is True
    assert info.global_name == "ONE3D"
    assert info.alias == "ONE3D"
    assert info.detection == "heuristic_scan_late"
    assert info.score == 5
    assert info.inventory is not None
    assert "getColorData" in info.inventory.methods


def test_probe_keeps_present_true_when_enumerate_raises():
    info = late_refresh.probe(_js_exec(detect_result=_FOUND,
                                        enumerate_raises=RuntimeError("boom")))
    assert info is not None
    assert info.present is True
    assert info.global_name == "ONE3D"
    assert info.inventory is None
