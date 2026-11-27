"""Content-addressed snapshot / undo store.

The safety net under every future destructive verb (merge, improve, auto-fix):
before a tool touches a file, it calls :meth:`SnapshotStore.snapshot` (or
:meth:`SnapshotStore.snapshot_many` for a multi-file op) to capture the
pre-op bytes, then the caller can always undo via :meth:`SnapshotStore.restore`
or :meth:`SnapshotStore.restore_transaction`.

Storage is content-addressed: each distinct version of a file's bytes is
written once under its SHA256 hex digest (``skill_hash``), so repeated
snapshots of unchanged content cost no extra disk. A JSON history log tracks,
per file path, which hashes were seen when and why (``provenance``).

No git dependency — stdlib hashlib/json/pathlib only.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from skylls.logger import get_logger
from skylls import safefs
from skylls.statedir import ensure_private_dir, read_bytes, read_text, write_bytes, write_text

_log = get_logger("snapshot")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _key(path: Path) -> str:
    """History/blob lookup key: string form of the given path, as-is."""
    return str(Path(path))


class SnapshotStore:
    """Content-addressed blob store + per-file history log."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        ensure_private_dir(self.root)
        self._history_path = self.root / "history.json"
        self._history: dict[str, list[dict[str, str]]] = self._load_history()

    def _load_history(self) -> dict[str, list[dict[str, str]]]:
        if self._history_path.exists():
            return json.loads(read_text(self._history_path))
        return {}

    def _save_history(self) -> None:
        write_text(self._history_path, json.dumps(self._history, indent=2))

    def _blob_path(self, skill_hash: str) -> Path:
        return self.root / skill_hash

    def snapshot(self, path: Path, provenance: str, *, txn_id: str | None = None) -> str:
        """Store the current bytes of *path*, log the version, return its hash."""
        data = safefs.read_bytes(path)
        skill_hash = hashlib.sha256(data).hexdigest()
        blob_path = self._blob_path(skill_hash)
        if not blob_path.exists():
            write_bytes(blob_path, data)

        entry = {"hash": skill_hash, "ts": _now_iso(), "provenance": provenance}
        if txn_id is not None:
            entry["txn_id"] = txn_id
        self._history.setdefault(_key(path), []).append(entry)
        self._save_history()
        _log.info("snapshot taken", path=_key(path), hash=skill_hash[:12])
        return skill_hash

    def snapshot_many(self, paths: Iterable[Path], provenance: str) -> str:
        """Snapshot every path in *paths* as one labelled transaction.

        Returns a ``txn_id`` that can later be passed to
        :meth:`restore_transaction` to undo the whole group atomically.
        """
        txn_id = uuid.uuid4().hex
        for path in paths:
            self.snapshot(path, provenance, txn_id=txn_id)
        return txn_id

    def history(self, path: Path) -> list[tuple[str, str, str]]:
        """[(hash, iso_ts, provenance), ...] for *path*, oldest first."""
        return [
            (e["hash"], e["ts"], e["provenance"])
            for e in self._history.get(_key(path), [])
        ]

    def paths_in(self, txn_id: str) -> list[Path]:
        """Every path snapshotted under *txn_id*."""
        return [
            Path(path)
            for path, versions in self._history.items()
            if any(e.get("txn_id") == txn_id for e in versions)
        ]

    def restore(self, path: Path, skill_hash: str) -> None:
        """Rewrite *path* on disk to the content stored under *skill_hash*."""
        blob_path = self._blob_path(skill_hash)
        if not blob_path.exists():
            raise FileNotFoundError(f"no snapshot blob for hash {skill_hash!r}")
        data = read_bytes(blob_path)
        safefs.write_bytes(path, data)
        _log.info("restored", path=_key(path), hash=skill_hash[:12])

    def restore_transaction(self, txn_id: str) -> None:
        """Atomically restore every file snapshotted under *txn_id*.

        Blobs are gathered first; only once every blob is confirmed present
        does it write any file back — all-or-nothing.
        """
        entries = [
            (path, e)
            for path, versions in self._history.items()
            for e in versions
            if e.get("txn_id") == txn_id
        ]
        if not entries:
            raise KeyError(f"no snapshot transaction {txn_id!r}")

        loaded: list[tuple[str, bytes]] = []
        for path, e in entries:
            blob_path = self._blob_path(e["hash"])
            if not blob_path.exists():
                raise FileNotFoundError(f"missing snapshot blob for {path}: {e['hash']!r}")
            loaded.append((path, read_bytes(blob_path)))

        for path, data in loaded:
            safefs.write_bytes(path, data)
        _log.info("transaction restored", txn_id=txn_id, files=len(loaded))


if __name__ == "__main__":  # ponytail: self-check
    import shutil
    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="skylls_snapshot_selfcheck_"))
    try:
        store = SnapshotStore(tmp / "snapshots")

        a = tmp / "a.txt"
        b = tmp / "b.txt"
        a.write_text("hello")
        b.write_text("world")

        h1 = store.snapshot(a, "manual edit")
        blobs_after_one = len(list((tmp / "snapshots").glob("*")))
        h2 = store.snapshot(a, "unchanged re-snapshot")  # same bytes
        blobs_after_two = len(list((tmp / "snapshots").glob("*")))
        assert h1 == h2, "identical content must hash the same"
        assert blobs_after_two == blobs_after_one, "dedup: no new blob for unchanged content"

        assert len(store.history(a)) == 2, "history should log both snapshot events"

        a.write_text("goodbye")
        store.restore(a, h1)
        assert a.read_text() == "hello", "restore must rewrite prior bytes"

        # multi-file transaction (simulated merge) + undo
        pre_a, pre_b = a.read_bytes(), b.read_bytes()
        txn = store.snapshot_many([a, b], "merge")
        a.write_text("merged-a")
        b.write_text("merged-b")
        store.restore_transaction(txn)
        assert a.read_bytes() == pre_a and b.read_bytes() == pre_b, "transaction undo must restore all files"

        print("snapshot self-check OK")
        print(f"  blobs after dedup: {blobs_after_two}")
        print(f"  history entries for a.txt: {len(store.history(a))}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
