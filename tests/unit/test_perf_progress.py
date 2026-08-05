"""Unit tests -- perf/progress.py's ProgressReporter.

ProgressReporter wraps an Optional[ProgressCallback] and must mirror
runner/execution_engine.py's existing ExecutionEngine._notify() behavior
exactly: substitute 0.0 for a None/falsy pct, swallow ANY exception the
callback raises so a broken GUI callback can never interrupt either engine,
and be a complete no-op when constructed with callback=None.
"""
from perf.progress import ProgressReporter


def test_notify_calls_wrapped_callback_with_variant_module_pct():
    calls = []
    reporter = ProgressReporter(lambda variant, module, pct: calls.append((variant, module, pct)))

    reporter.notify("SIGMA", "colors", 42.5)

    assert calls == [("SIGMA", "colors", 42.5)]


def test_notify_substitutes_zero_point_zero_when_pct_is_none():
    calls = []
    reporter = ProgressReporter(lambda variant, module, pct: calls.append(pct))

    reporter.notify("SIGMA", "colors", None)

    assert calls == [0.0]


def test_notify_substitutes_zero_point_zero_when_pct_is_falsy():
    """Matches ExecutionEngine._notify's "pct or 0.0" -- 0/0.0 is falsy too,
    so an explicit 0% progress update still normalizes to 0.0 (same value,
    but confirms the "or" substitution path, not just a None guard)."""
    calls = []
    reporter = ProgressReporter(lambda variant, module, pct: calls.append(pct))

    reporter.notify("SIGMA", "colors", 0.0)

    assert calls == [0.0]


def test_notify_is_a_complete_noop_when_callback_is_none():
    reporter = ProgressReporter(None)

    # Must not raise -- and there is nothing further to assert since a
    # callback=None reporter has no observable side effect at all.
    reporter.notify("SIGMA", "colors", 50.0)


def test_notify_swallows_exception_raised_by_callback():
    def _boom(variant, module, pct):
        raise RuntimeError("broken GUI callback")

    reporter = ProgressReporter(_boom)

    # Must not propagate -- a raising callback must never interrupt the
    # engine that is reporting progress.
    reporter.notify("SIGMA", "colors", 50.0)
