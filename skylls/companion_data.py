"""Shared, bounded-lifetime data snapshots for companion request threads.

Known file edits invalidate immediately. Discovery runs at the watch cadence,
so newly installed rows appear without rebuilding the pool for every poll.
The MCP stage and verdict channels remain file-backed and are never cached here.
"""
from __future__ import annotations

from skylls import safefs

import copy
import threading
import time
from pathlib import Path
from typing import Any, Callable

from skylls import findings, review, usage

DISCOVERY_SECONDS = 3.0
FINDINGS_SECONDS = 10.0


def _stamp(path: Path) -> tuple | None:
    try:
        info = safefs.lstat(path)
        return info.st_mtime_ns, info.st_ctime_ns, info.st_size, info.st_ino
    except OSError:
        return None


class CompanionData:
    def __init__(self, inventory_provider: Callable, findings_provider: Callable,
                 initial_rows: list[dict[str, Any]] | None = None):
        self._inventory_provider = inventory_provider
        self._findings_provider = findings_provider
        self._inventory_lock = threading.RLock()
        self._findings_lock = threading.Lock()
        self._rows = copy.deepcopy(initial_rows)
        self._inventory_stamp = self._stamp_inventory(initial_rows or [])
        self._discover_at = time.monotonic() + DISCOVERY_SECONDS if initial_rows is not None else 0.0
        self._revision = 0
        self._findings = None
        self._findings_key = None
        self._findings_at = 0.0

    def _stamp_inventory(self, rows: list[dict]) -> tuple:
        paths = [Path(row["path"]) / "SKILL.md" if row["kind"] == "skill" else Path(row["path"])
                 for row in rows if row.get("path")]
        from skylls.statedir import location
        paths.extend([
            location(review.CACHE_DIR) / "reviewed.json",
            location(usage.CACHE_DIR) / "usage.db",
            location(usage.CACHE_DIR) / "usage_opt_in",
        ])
        return tuple(_stamp(path) for path in paths)

    def inventory(self) -> list[dict[str, Any]]:
        with self._inventory_lock:
            signature = self._stamp_inventory(self._rows or [])
            if self._rows is not None and time.monotonic() < self._discover_at and signature == self._inventory_stamp:
                return self._rows
            rows = copy.deepcopy(self._inventory_provider())
            signature = self._stamp_inventory(rows)
            if rows != self._rows or signature != self._inventory_stamp:
                self._revision += 1
            self._rows, self._inventory_stamp = rows, signature
            self._discover_at = time.monotonic() + DISCOVERY_SECONDS
            return rows

    def invalidate(self) -> None:
        with self._inventory_lock:
            self._discover_at = 0.0
            self._revision += 1

    def findings(self) -> list[dict[str, Any]]:
        # The expensive findings build has its own lock: it cannot block stage,
        # inventory, skill-open or verdict requests while it computes.
        with self._findings_lock:
            rows = self.inventory()
            from skylls.statedir import location as _state_dir
            key = self._revision, _stamp(_state_dir(findings.CACHE_DIR) / "findings_state.json")
            if self._findings is not None and key == self._findings_key and time.monotonic() < self._findings_at:
                return self._findings
            result = self._findings_provider(rows)
            self._findings = result
            # Keep the version read before computing: a concurrent MCP dismissal
            # must invalidate this result, rather than pinning old state to its new file.
            self._findings_key = key
            self._findings_at = time.monotonic() + FINDINGS_SECONDS
            return result
