"""Tests for #09 — mtime-based watch/reconcile (no resident daemon)."""
import os
from pathlib import Path

import pytest

from skylls import watch


@pytest.fixture(autouse=True)
def _hermetic(tmp_path, monkeypatch):
    monkeypatch.setattr(watch, "CACHE_DIR", tmp_path / ".skylls_cache")


def test_reconcile_quiet_baseline_and_classification(tmp_path):
    f = tmp_path / "a.md"
    f.write_text("v1")

    # first reconcile: never seen -> classified as added
    res1 = watch.reconcile([f])
    assert res1 == {"added": [f], "modified": [], "deleted": []}

    # quiet baseline: nothing changed -> nothing reported
    res2 = watch.reconcile([f])
    assert res2 == {"added": [], "modified": [], "deleted": []}

    # a change while stopped is caught at the next reconcile (mtime differs)
    os.utime(f, (1_000_000_000, 1_000_000_000))
    res3 = watch.reconcile([f])
    assert res3 == {"added": [], "modified": [f], "deleted": []}
    assert watch.reconcile([f]) == {"added": [], "modified": [], "deleted": []}

    # deletion when a previously seen file disappears
    f.unlink()
    res4 = watch.reconcile([])
    assert res4 == {"added": [], "modified": [], "deleted": [f]}
    assert watch.reconcile([]) == {"added": [], "modified": [], "deleted": []}


def test_scan_flags_changed_skill_and_raises_file_event(tmp_path, monkeypatch):
    import time
    from skylls import stage
    monkeypatch.setattr(stage, "CACHE_DIR", tmp_path / ".skylls_cache")
    d = tmp_path / "foo"
    d.mkdir()
    f = d / "SKILL.md"
    f.write_text("v1")
    rows = [{"id": "claude:global:skill:foo", "kind": "skill", "name": "foo",
             "source": "claude", "scope": "global", "path": str(d)}]

    watch.reconcile([f], rows=rows)                 # startup baseline is quiet (no stage hijack)
    assert stage.get_view() is None

    f.write_text("v2 updated content")
    os.utime(f, (time.time() + 20, time.time() + 20))  # a live edit while running
    res = watch.scan(rows)
    assert res["modified"] == [{"id": "claude:global:skill:foo", "path": str(d)}]
    view = stage.get_view()
    assert view["source"] == "file_event"                     # precedence producer
    assert view["payload"]["row"]["id"] == "claude:global:skill:foo"
    assert view["payload"]["content"] == "v2 updated content"  # current content


def test_scan_added_skill_emits_no_stage_view(tmp_path, monkeypatch):
    from skylls import stage
    monkeypatch.setattr(stage, "CACHE_DIR", tmp_path / ".skylls_cache")

    d = tmp_path / "foo"
    d.mkdir()
    f = d / "SKILL.md"
    f.write_text("v1")
    rows = [{"id": "claude:global:skill:foo", "kind": "skill", "name": "foo",
             "source": "claude", "scope": "global", "path": str(d)}]

    watch.reconcile([f], rows=rows)
    assert stage.get_view() is None

    # New skill added
    d2 = tmp_path / "bar"
    d2.mkdir()
    f2 = d2 / "SKILL.md"
    f2.write_text("new skill content")
    rows.append({"id": "claude:global:skill:bar", "kind": "skill", "name": "bar",
                 "source": "claude", "scope": "global", "path": str(d2)})

    res = watch.scan(rows)
    assert res["added"] == [{"id": "claude:global:skill:bar", "path": str(d2)}]
    assert res["modified"] == []
    assert res["deleted"] == []
    assert stage.get_view() is None  # no stage hijack on addition


def test_scan_deleted_skill_includes_id_and_path(tmp_path, monkeypatch):
    from skylls import stage
    monkeypatch.setattr(stage, "CACHE_DIR", tmp_path / ".skylls_cache")

    d = tmp_path / "foo"
    d.mkdir()
    f = d / "SKILL.md"
    f.write_text("v1")
    rows = [{"id": "claude:global:skill:foo", "kind": "skill", "name": "foo",
             "source": "claude", "scope": "global", "path": str(d)}]

    watch.reconcile([f], rows=rows)
    assert stage.get_view() is None

    # Skill removed
    f.unlink()
    d.rmdir()
    res = watch.scan([])
    assert res["deleted"] == [{"id": "claude:global:skill:foo", "path": str(d)}]
    assert res["added"] == []
    assert res["modified"] == []
    assert stage.get_view() is None
