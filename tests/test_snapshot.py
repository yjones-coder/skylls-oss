"""Tests for skylls.snapshot — content-addressed snapshot / undo store."""
from pathlib import Path

import pytest

from skylls.snapshot import SnapshotStore


def _store(tmp_path: Path) -> SnapshotStore:
    return SnapshotStore(tmp_path / ".skylls_cache" / "snapshots")


def test_snapshot_dedups_identical_content(tmp_path):
    f = tmp_path / "skill.md"
    f.write_text("v1")
    store = _store(tmp_path)

    h1 = store.snapshot(f, "manual edit")
    blob_count_1 = sum(1 for p in store.root.iterdir() if p.name != "history.json")

    h2 = store.snapshot(f, "unchanged re-snapshot")  # same bytes, no edit
    blob_count_2 = sum(1 for p in store.root.iterdir() if p.name != "history.json")

    assert h1 == h2
    assert blob_count_2 == blob_count_1  # no new blob file added


def test_snapshot_records_new_version_on_edit(tmp_path):
    f = tmp_path / "skill.md"
    f.write_text("v1")
    store = _store(tmp_path)

    h1 = store.snapshot(f, "manual edit")
    f.write_text("v2")
    h2 = store.snapshot(f, "manual edit")

    assert h1 != h2
    blob_count = sum(1 for p in store.root.iterdir() if p.name != "history.json")
    assert blob_count == 2


def test_history_lists_hash_timestamp_provenance(tmp_path):
    f = tmp_path / "skill.md"
    f.write_text("v1")
    store = _store(tmp_path)

    h1 = store.snapshot(f, "manual edit")
    f.write_text("v2")
    h2 = store.snapshot(f, "merge")

    hist = store.history(f)
    assert len(hist) == 2
    (hash1, ts1, prov1), (hash2, ts2, prov2) = hist
    assert (hash1, prov1) == (h1, "manual edit")
    assert (hash2, prov2) == (h2, "merge")
    assert ts1 and ts2  # non-empty ISO timestamps


def test_restore_rewrites_prior_version(tmp_path):
    f = tmp_path / "skill.md"
    f.write_text("v1")
    store = _store(tmp_path)
    h1 = store.snapshot(f, "manual edit")

    f.write_text("v2 - broken")
    store.restore(f, h1)

    assert f.read_text() == "v1"


def test_restore_unknown_hash_raises(tmp_path):
    f = tmp_path / "skill.md"
    f.write_text("v1")
    store = _store(tmp_path)

    with pytest.raises(FileNotFoundError):
        store.restore(f, "0" * 64)


def test_multi_file_merge_undo_restores_all_files(tmp_path):
    a = tmp_path / "a.md"
    b = tmp_path / "c.md"
    a.write_text("a-original")
    b.write_text("c-original")
    store = _store(tmp_path)

    txn = store.snapshot_many([a, b], "merge")

    # simulate a merge that touches both files
    a.write_text("a-merged")
    b.write_text("c-merged")

    store.restore_transaction(txn)

    assert a.read_text() == "a-original"
    assert b.read_text() == "c-original"


def test_restore_transaction_unknown_id_raises(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(KeyError):
        store.restore_transaction("does-not-exist")


def test_history_persists_across_store_instances(tmp_path):
    f = tmp_path / "skill.md"
    f.write_text("v1")
    root = tmp_path / ".skylls_cache" / "snapshots"

    store1 = SnapshotStore(root)
    h1 = store1.snapshot(f, "manual edit")

    store2 = SnapshotStore(root)  # reopen, e.g. new process
    assert store2.history(f) == [(h1, store2.history(f)[0][1], "manual edit")]
