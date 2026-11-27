"""New-skill pool watch (#09) — mtime reconciliation, no resident daemon.

A screen-time tool shouldn't run a background process, so there is no watcher
thread. Instead ``reconcile`` is called on demand: at startup (to catch changes
made while skylls was stopped) and, optionally, on a poll while the HTTP server
is running. It compares each path's current mtime against the last recorded one
and returns the paths that changed (a first-seen path counts as changed), then
persists the new mtimes.
"""
from __future__ import annotations

from skylls import safefs

import json
import threading
from pathlib import Path

from skylls.logger import get_logger

_log = get_logger("watch")

CACHE_DIR = None  # monkeypatchable in tests
CHANGE_LOCK = threading.RLock()


_prior_state: dict[str, dict[str, Any]] = {}


def _cache() -> Path:
    from skylls.statedir import location
    return location(CACHE_DIR)


def _mtimes_path() -> Path:
    return _cache() / "mtimes.json"


def _safe_mtimes_text() -> str:
    from skylls.statedir import read_text
    return read_text(_mtimes_path())


def _load() -> dict[str, dict[str, Any]]:
    try:
        raw = json.loads(_safe_mtimes_text())
        norm: dict[str, dict[str, Any]] = {}
        for k, v in raw.items():
            if isinstance(v, (int, float)):
                norm[k] = {"mtime": float(v), "id": None, "path": None}
            elif isinstance(v, dict):
                norm[k] = v
        return norm
    except (OSError, json.JSONDecodeError):
        return {}


def _save(state: dict[str, dict[str, Any]]) -> None:
    from skylls.statedir import write_text
    write_text(_mtimes_path(), json.dumps(state))


def acknowledge_tag_write(row: dict[str, Any]) -> None:
    """Account for this UI edit only, without consuming other pending edits."""
    path = _skill_file_for_row(row)
    state = _load()
    state[str(path)] = {"mtime": safefs.lstat(path).st_mtime, "id": row["id"], "path": row["path"]}
    _save(state)


def _skill_file_for_row(r: dict[str, Any]) -> Path:
    p = Path(r["path"])
    return p / "SKILL.md" if r.get("kind") == "skill" else p


def _row_path_for_file(p: Path) -> str:
    return str(p.parent) if p.name == "SKILL.md" else str(p)


def _make_item(p: Path, row_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    r = row_map.get(str(p))
    return {
        "id": r.get("id") if r else None,
        "path": r.get("path") if r else _row_path_for_file(p),
    }


def reconcile(paths: list[Path], *, rows: list[dict[str, Any]] | None = None) -> dict[str, list[Path]]:
    """Return the paths classified as added, modified, or deleted since the
    last reconcile (a first-seen path counts as added), and record the new
    path state. Pure I/O on demand — no background thread."""
    global _prior_state
    prior = _load()
    _prior_state = prior

    row_map: dict[str, dict[str, Any]] = {}
    if rows:
        for r in rows:
            if r.get("path"):
                row_map[str(_skill_file_for_row(r))] = r

    added: list[Path] = []
    modified: list[Path] = []
    deleted: list[Path] = []
    current: dict[str, dict[str, Any]] = {}

    for p in paths:
        key = str(p)
        try:
            mt = safefs.lstat(p).st_mtime
        except OSError:
            continue

        row = row_map.get(key)
        row_id = row.get("id") if row else None
        row_path = row.get("path") if row else None

        if key not in prior:
            added.append(p)
        else:
            prior_entry = prior[key]
            prior_mt = prior_entry.get("mtime") if isinstance(prior_entry, dict) else prior_entry
            if prior_mt != mt:
                modified.append(p)
            if row_id is None and isinstance(prior_entry, dict):
                row_id = prior_entry.get("id")
                row_path = prior_entry.get("path")

        current[key] = {
            "mtime": mt,
            "id": row_id,
            "path": row_path or _row_path_for_file(p),
        }

    for key in prior:
        if key not in current:
            deleted.append(Path(key))

    _save(current)
    if added or modified or deleted:
        _log.info(
            "reconcile: changes detected",
            added=len(added),
            modified=len(modified),
            deleted=len(deleted),
        )
    return {"added": added, "modified": modified, "deleted": deleted}


def scan(rows: list[dict]) -> dict[str, Any]:
    # A browser tag write and its acknowledgement must finish together before
    # a polling request can turn that edit into a file_event stage.
    with CHANGE_LOCK:
        return _scan(rows)


def _scan(rows: list[dict]) -> dict[str, Any]:
    """Reconcile the pool's skill files and return a structured reconciliation
    result with added, modified, and deleted row descriptors.
    On a modified known row, raises a live ``file_event`` on the stage with
    current file content (precedence file_event > agent > user).
    Newly added rows do not hijack the stage.
    """
    from skylls import stage

    files = [_skill_file_for_row(r) for r in rows if r.get("kind") == "skill" and r.get("path")]
    changes = reconcile(files, rows=rows)

    row_map: dict[str, dict[str, Any]] = {
        str(_skill_file_for_row(r)): r for r in rows if r.get("kind") == "skill" and r.get("path")
    }

    added_items = [_make_item(p, row_map) for p in changes["added"]]
    modified_items = [_make_item(p, row_map) for p in changes["modified"]]

    deleted_items: list[dict[str, Any]] = []
    for p in changes["deleted"]:
        prior_info = _prior_state.get(str(p), {})
        deleted_items.append({
            "id": prior_info.get("id"),
            "path": prior_info.get("path") or _row_path_for_file(p),
        })

    if changes["modified"]:
        modified_set = {str(p) for p in changes["modified"]}
        row = next((r for r in rows if r["kind"] == "skill"
                    and str(_skill_file_for_row(r)) in modified_set), None)
        if row is not None:
            from skylls.cards import build_card_payload
            payload = build_card_payload(row, rows)
            stage.set_view("skill_card", payload, source="file_event")

    return {
        "added": added_items,
        "modified": modified_items,
        "deleted": deleted_items,
    }


if __name__ == "__main__":  # ponytail: self-check
    import os
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        CACHE_DIR = Path(td) / ".skylls_cache"  # noqa: F811 - self-check override
        f = Path(td) / "a.md"
        safefs.write_text(f, "v1")
        assert f in reconcile([f])["added"]  # first sight
        assert reconcile([f]) == {"added": [], "modified": [], "deleted": []}  # stable
        os.utime(f, (1_000_000_000, 1_000_000_000))
        assert f in reconcile([f])["modified"]  # changed
        f.unlink()
        assert f in reconcile([])["deleted"]
        print("watch.py self-check OK")
