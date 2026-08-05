"""Unit tests -- engines/baseline_comparison/storage.py (JSON persistence
for saved baselines)."""
from __future__ import annotations

import json

from engines.baseline_comparison.storage import (
    archive_snapshot,
    baseline_path,
    history_dir,
    identity_slug,
    list_snapshots,
    load_baseline,
    load_snapshot,
    save_baseline,
)


def test_identity_slug_is_stable_for_equivalent_urls():
    a = identity_slug("https://example.com/configurator/x?session=1")
    b = identity_slug("https://example.com/configurator/x?session=2")
    assert a == b
    assert a != ""


def test_identity_slug_is_empty_for_unparseable_url():
    assert identity_slug("not-a-url") == ""
    assert identity_slug(None) == ""


def test_baseline_path_is_none_for_unparseable_url(tmp_path):
    assert baseline_path(tmp_path, "not-a-url") is None


def test_load_baseline_returns_none_when_nothing_saved(tmp_path):
    assert load_baseline(tmp_path, "https://example.com/x") is None


def test_save_then_load_round_trips(tmp_path):
    bp = {"url": "https://example.com/x", "variants": ["Red", "Blue"], "components": []}
    path = save_baseline(tmp_path, "https://example.com/x", bp)
    assert path is not None
    assert path.exists()

    record = load_baseline(tmp_path, "https://example.com/x")
    assert record is not None
    assert record["blueprint"] == bp
    assert record["identity_url"] == "https://example.com/x"
    assert "saved_at" in record


def test_save_overwrites_prior_baseline_for_the_same_identity(tmp_path):
    save_baseline(tmp_path, "https://example.com/x", {"variants": ["Red"]})
    save_baseline(tmp_path, "https://example.com/x", {"variants": ["Blue"]})
    record = load_baseline(tmp_path, "https://example.com/x")
    assert record["blueprint"] == {"variants": ["Blue"]}


def test_save_baseline_returns_none_for_unparseable_url(tmp_path):
    assert save_baseline(tmp_path, "not-a-url", {"variants": []}) is None


def test_load_baseline_never_raises_on_corrupt_json(tmp_path):
    path = baseline_path(tmp_path, "https://example.com/x")
    tmp_path.mkdir(parents=True, exist_ok=True)
    path.write_text("{not valid json", encoding="utf-8")
    assert load_baseline(tmp_path, "https://example.com/x") is None


def test_load_baseline_never_raises_on_missing_blueprint_key(tmp_path):
    path = baseline_path(tmp_path, "https://example.com/x")
    tmp_path.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"identity_url": "https://example.com/x"}), encoding="utf-8")
    assert load_baseline(tmp_path, "https://example.com/x") is None


# ── Snapshot history (Enhancement 4) ────────────────────────────────────────
def test_history_dir_is_a_separate_namespace_from_the_canonical_baseline_file(tmp_path):
    directory = history_dir(tmp_path, "https://example.com/x")
    canonical = baseline_path(tmp_path, "https://example.com/x")
    assert directory != canonical
    assert canonical not in list(directory.parents) + [directory]  # canonical file sits outside history/
    assert "history" in directory.parts


def test_list_snapshots_empty_when_nothing_archived_yet(tmp_path):
    assert list_snapshots(tmp_path, "https://example.com/x") == []


def test_archive_snapshot_never_overwrites_a_prior_one(tmp_path):
    p1 = archive_snapshot(tmp_path, "https://example.com/x", {"variants": ["Red"]})
    p2 = archive_snapshot(tmp_path, "https://example.com/x", {"variants": ["Red", "Blue"]})
    assert p1 is not None and p2 is not None
    assert p1 != p2
    assert p1.exists() and p2.exists()


def test_archive_snapshot_does_not_touch_the_canonical_baseline_file(tmp_path):
    """The existing Full-Validation-integrated create()/compare() workflow
    must be completely unaffected by Discovery Compare's automatic
    per-run archiving."""
    archive_snapshot(tmp_path, "https://example.com/x", {"variants": ["Red"]})
    assert load_baseline(tmp_path, "https://example.com/x") is None
    save_baseline(tmp_path, "https://example.com/x", {"variants": ["Canonical"]})
    archive_snapshot(tmp_path, "https://example.com/x", {"variants": ["Archived"]})
    assert load_baseline(tmp_path, "https://example.com/x")["blueprint"] == {"variants": ["Canonical"]}


def test_list_snapshots_returns_run_numbers_in_chronological_order(tmp_path):
    archive_snapshot(tmp_path, "https://example.com/x", {"variants": ["v1"]})
    archive_snapshot(tmp_path, "https://example.com/x", {"variants": ["v2"]})
    archive_snapshot(tmp_path, "https://example.com/x", {"variants": ["v3"]})

    snapshots = list_snapshots(tmp_path, "https://example.com/x")
    assert [s["run_number"] for s in snapshots] == [1, 2, 3]


def test_load_snapshot_resolves_a_run_number_to_its_blueprint(tmp_path):
    archive_snapshot(tmp_path, "https://example.com/x", {"variants": ["v1"]})
    archive_snapshot(tmp_path, "https://example.com/x", {"variants": ["v2"]})

    record = load_snapshot(tmp_path, "https://example.com/x", 2)
    assert record is not None
    assert record["blueprint"] == {"variants": ["v2"]}


def test_load_snapshot_out_of_range_returns_none(tmp_path):
    archive_snapshot(tmp_path, "https://example.com/x", {"variants": ["v1"]})
    assert load_snapshot(tmp_path, "https://example.com/x", 0) is None
    assert load_snapshot(tmp_path, "https://example.com/x", 2) is None


def test_list_snapshots_never_raises_on_a_corrupt_file(tmp_path):
    archive_snapshot(tmp_path, "https://example.com/x", {"variants": ["v1"]})
    directory = history_dir(tmp_path, "https://example.com/x")
    (directory / "run_99999999_999999_000000.json").write_text("{not valid json", encoding="utf-8")

    snapshots = list_snapshots(tmp_path, "https://example.com/x")
    assert len(snapshots) == 1  # the corrupt file is excluded, not a crash


def test_history_dir_and_list_snapshots_return_none_or_empty_for_unparseable_url(tmp_path):
    assert history_dir(tmp_path, "not-a-url") is None
    assert list_snapshots(tmp_path, "not-a-url") == []
    assert archive_snapshot(tmp_path, "not-a-url", {"variants": []}) is None
    assert load_snapshot(tmp_path, "not-a-url", 1) is None
