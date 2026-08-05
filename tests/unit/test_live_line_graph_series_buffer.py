"""Unit tests -- gui/widgets/live_line_graph.py's _SeriesBuffer.

_SeriesBuffer is the plain, Tk-independent rolling-window + min/max-scaling
class LiveLineGraph (a CTkFrame widget, out of scope -- no display in this
suite, matching this repo's zero-GUI-widget-test-coverage convention)
delegates all of its buffering/scaling math to. Covered here: max_points
validation, add/reset/values, latest/minimum/maximum on empty vs populated
buffers, the bounded rolling window (older values evicted beyond
max_points), and normalized_points()'s coordinate mapping -- including the
flat-series (span == 0) edge case, which must produce a flat mid-height
line rather than raise ZeroDivisionError.
"""
import pytest

from gui.widgets.live_line_graph import _SeriesBuffer


# ── Construction ─────────────────────────────────────────────────────────────
def test_max_points_below_two_raises_value_error():
    with pytest.raises(ValueError):
        _SeriesBuffer(max_points=1)


def test_max_points_of_zero_or_negative_also_raises_value_error():
    with pytest.raises(ValueError):
        _SeriesBuffer(max_points=0)
    with pytest.raises(ValueError):
        _SeriesBuffer(max_points=-5)


# ── add / reset / values ────────────────────────────────────────────────────
def test_add_appends_float_coerced_values_in_insertion_order():
    buf = _SeriesBuffer(max_points=10)

    buf.add(1)
    buf.add(2.5)
    buf.add("3")

    assert buf.values == [1.0, 2.5, 3.0]
    assert all(isinstance(v, float) for v in buf.values)


def test_reset_clears_the_buffer():
    buf = _SeriesBuffer(max_points=10)
    buf.add(1.0)
    buf.add(2.0)

    buf.reset()

    assert buf.values == []


def test_values_returns_a_plain_list_not_a_deque():
    buf = _SeriesBuffer(max_points=10)
    buf.add(1.0)

    values = buf.values

    assert isinstance(values, list)


# ── latest / minimum / maximum ──────────────────────────────────────────────
def test_latest_minimum_maximum_are_none_on_an_empty_buffer():
    buf = _SeriesBuffer(max_points=5)

    assert buf.latest is None
    assert buf.minimum is None
    assert buf.maximum is None


def test_latest_minimum_maximum_reflect_buffered_values():
    buf = _SeriesBuffer(max_points=5)
    for v in (3.0, 1.0, 4.0, 1.5):
        buf.add(v)

    assert buf.latest == 1.5
    assert buf.minimum == 1.0
    assert buf.maximum == 4.0


# ── Bounded rolling window ───────────────────────────────────────────────────
def test_buffer_keeps_only_the_most_recent_max_points_values():
    buf = _SeriesBuffer(max_points=3)

    for v in (1.0, 2.0, 3.0, 4.0):
        buf.add(v)

    assert buf.values == [2.0, 3.0, 4.0]


# ── normalized_points ────────────────────────────────────────────────────────
def test_normalized_points_is_empty_with_zero_buffered_values():
    buf = _SeriesBuffer(max_points=5)

    assert buf.normalized_points(100, 60) == []


def test_normalized_points_is_empty_with_only_one_buffered_value():
    buf = _SeriesBuffer(max_points=5)
    buf.add(42.0)

    assert buf.normalized_points(100, 60) == []


def test_normalized_points_returns_one_point_per_value_with_increasing_x():
    buf = _SeriesBuffer(max_points=5)
    for v in (10.0, 20.0, 5.0, 15.0):
        buf.add(v)

    points = buf.normalized_points(100, 60)

    assert len(points) == 4
    xs = [x for x, _y in points]
    for earlier, later in zip(xs, xs[1:]):
        assert later > earlier


def test_normalized_points_maps_min_to_bottom_and_max_to_top_within_padding():
    buf = _SeriesBuffer(max_points=5)
    buf.add(0.0)
    buf.add(10.0)

    points = buf.normalized_points(100, 60, pad=4)

    (_x0, y_low), (_x1, y_high) = points
    # Lower value (0.0) maps to the larger y (canvas y grows downward, so
    # the smaller value sits nearer the bottom of the plotted area) while
    # the higher value (10.0) maps to the smaller y, near the top padding.
    assert y_low > y_high
    assert y_high == pytest.approx(4.0)          # top padding
    assert y_low == pytest.approx(60.0 - 4.0)    # bottom padding


def test_normalized_points_flat_series_draws_a_flat_line_at_midpoint_without_zero_division():
    buf = _SeriesBuffer(max_points=5)
    for _ in range(4):
        buf.add(7.0)

    points = buf.normalized_points(100, 60, pad=4)

    assert len(points) == 4
    ys = [y for _x, y in points]
    assert all(y == pytest.approx(ys[0]) for y in ys)
    expected_mid = 4 + (60 - 2 * 4) / 2
    assert ys[0] == pytest.approx(expected_mid)
