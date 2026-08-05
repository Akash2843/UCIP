"""
Unit tests — ParallelRunner/ExecutionEngine shared stop_event (High
Priority #3 fix, 2026-08).

Root cause this locks in: ParallelRunner.stop() used to reach every
ExecutionEngine only by iterating self._engines — but a worker still
inside BrowserManager.create_driver() (behind its class-level, serialising
spawn lock) hadn't been appended to self._engines yet, so stop() simply
never found it and it ran its whole assigned chunk to completion, stop
request or not. The fix mirrors ParallelRunner's own existing pause_event
design exactly: every ExecutionEngine it constructs (scout included) now
shares ONE threading.Event, so stop() setting it once is visible to any
engine whether it existed yet or not — the guarantee no longer depends on
registration order at all.
"""
import threading

from runner.browser_manager import BrowserManager
from runner.execution_engine import ExecutionEngine
from runner.parallel_runner import ParallelRunner

from tests.conftest import FakeDriver, FakeLogger


# ── Shared stop_event: forward visibility (no race needed to prove this) ───
def test_engine_created_after_stop_already_requested_sees_it_immediately():
    """THE core guarantee: stop() doesn't need to find an engine in some
    list to affect it — an engine constructed with the SAME shared Event,
    even well after stop() already ran, observes the stop condition the
    moment it's constructed. This is what makes the registration-order
    race structurally impossible rather than merely less likely."""
    runner = ParallelRunner(FakeLogger(), browser_count=1)

    runner.stop()   # requested before this worker's engine even exists

    engine = ExecutionEngine(FakeDriver(), FakeLogger(),
                             stop_event=runner._stop_event)

    assert engine._should_stop() is True


# ── Standalone (single-browser) execution unchanged ─────────────────────────
def test_standalone_engine_without_stop_event_keeps_its_own_private_event():
    """Backward compatibility: a caller that never passes stop_event
    (DiscoveryRunner's one-shot discovery call, and any ad hoc/test
    construction — TestRunner itself was fixed to pass its own shared
    stop_event in a later change, tests/unit/test_test_runner.py's
    test_stop_called_before_engine_exists_is_still_honored) must keep
    getting a fresh, private Event exactly as before. Two such engines
    must NOT share state with each other."""
    a = ExecutionEngine(FakeDriver(), FakeLogger())
    b = ExecutionEngine(FakeDriver(), FakeLogger())

    assert a._should_stop() is False
    assert b._should_stop() is False

    a.stop()

    assert a._should_stop() is True
    assert b._should_stop() is False        # unaffected — independent Events
    assert a._stop_event is not b._stop_event


def test_should_stop_semantics_identical_for_shared_and_private_event():
    """_should_stop() must behave identically either way — it only ever
    reads self._stop_event, never caring whether that Event is private or
    shared with a ParallelRunner."""
    shared = threading.Event()
    shared_engine = ExecutionEngine(FakeDriver(), FakeLogger(), stop_event=shared)
    private_engine = ExecutionEngine(FakeDriver(), FakeLogger())

    assert shared_engine._should_stop() is False
    assert private_engine._should_stop() is False

    shared_engine.stop()
    private_engine.stop()

    assert shared_engine._should_stop() is True
    assert private_engine._should_stop() is True
    assert shared_engine._stop_event is shared   # genuinely the same object,
                                                  # not a copy


# ── The original race: real ParallelRunner._run_chunk + stop(), now fixed ──
def test_worker_still_inside_create_driver_now_still_receives_stop(monkeypatch):
    """Direct reproduction of the pre-fix race (High Priority #3
    investigation), now proven fixed: a worker deliberately held inside
    create_driver() — i.e. not yet appended to self._engines, exactly the
    pre-fix gap — still observes a stop() called during that window,
    because its eventual ExecutionEngine shares runner._stop_event rather
    than depending on self._engines to be told about it.

    Deterministic (Event-based), not a sleep-based race. Uses the real,
    unmodified ParallelRunner._run_chunk/stop(); only the actual Chromium
    subprocess launch and ExecutionEngine.run's real validation logic are
    replaced, since neither is what this race is about."""
    launch_started = threading.Event()
    release_launch = threading.Event()

    def _blocking_create_driver(self, label="Browser"):
        launch_started.set()
        release_launch.wait(timeout=5)
        return FakeDriver(), 999

    monkeypatch.setattr(BrowserManager, "create_driver", _blocking_create_driver)
    monkeypatch.setattr(BrowserManager, "quit_driver", lambda self, *a, **kw: None)
    monkeypatch.setattr(ExecutionEngine, "run", lambda self, *a, **kw: [])

    runner = ParallelRunner(FakeLogger(), browser_count=1)
    result = {}

    def _worker():
        result["chunk"] = runner._run_chunk(
            "https://example.com/conf", ["Variant A"], 0)

    t = threading.Thread(target=_worker, name="Browser-1")
    t.start()

    assert launch_started.wait(timeout=5), "worker never reached create_driver()"
    with runner._engines_lock:
        # Confirms we are genuinely inside the pre-fix gap: nothing
        # registered yet, exactly the state that used to make stop()
        # blind to this worker.
        assert runner._engines == []

    runner.stop()   # the real, unmodified stop()

    release_launch.set()
    t.join(timeout=5)
    assert not t.is_alive(), "worker thread did not finish"

    with runner._engines_lock:
        engines = list(runner._engines)
    assert len(engines) == 1
    assert engines[0]._should_stop() is True   # FIXED — was False pre-fix
    assert engines[0]._stop_event is runner._stop_event


# ── Scout discovery also respects Stop ──────────────────────────────────────
def test_scout_stop_requested_during_discovery_aborts_before_parallel_execution(monkeypatch):
    """The scout's own understand() has no internal stop checkpoint (it's
    a single bounded pass, not ExecutionEngine.run()'s per-variant loop),
    so a stop requested while it's in flight can only be honored once it
    returns. run() must check that and abort BEFORE spinning up N more
    browsers for a run the caller already asked to cancel."""
    class _FakeBlueprint:
        variants = ["Alpha", "Beta"]

    runner = ParallelRunner(FakeLogger(), browser_count=2)

    def _fake_scout_discover(self, url):
        # Simulate stop() having been called by someone else WHILE this
        # (slow, real) scout discovery was in flight.
        runner._stop_event.set()
        return _FakeBlueprint()

    monkeypatch.setattr(ParallelRunner, "_scout_discover", _fake_scout_discover)

    def _split_must_not_be_called(items, n):
        raise AssertionError(
            "must never reach chunk-splitting once stop was requested "
            "during scout discovery")
    monkeypatch.setattr(ParallelRunner, "_split", staticmethod(_split_must_not_be_called))

    results = runner.run("https://example.com/conf")

    assert results == []
