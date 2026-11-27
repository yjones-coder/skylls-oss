"""Persistent owner marks shared by the HTTP and MCP processes."""
from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from skylls import stage
from skylls.statedir import location, lock_exclusive, read_text, state_dir, write_text


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _path(name: str, *, create: bool = False):
    directory = state_dir(stage.CACHE_DIR) if create else location(stage.CACHE_DIR)
    return directory / name


def _read(name: str, default: Any) -> Any:
    try:
        return json.loads(read_text(_path(name)))
    except (FileNotFoundError, OSError):
        return default


def _write(name: str, value: Any) -> None:
    write_text(_path(name, create=True), json.dumps(value))


@contextmanager
def _locked():
    with lock_exclusive(_path("verdicts.lock", create=True)):
        yield


def get_verdicts() -> dict[str, Any]:
    # No mkdir, lock file, cache, or other writes on the read-only path.
    return {"verdicts": _read("verdicts.json", {}),
            "last_sent": _read("verdicts-sent.json", None)}


def set_verdict(row: dict[str, Any], mark: str | None) -> dict[str, Any]:
    if mark not in ("keep", "delete", None):
        raise ValueError("mark must be keep, delete, or null")
    with _locked():
        live = _read("verdicts.json", {})
        if mark is None:
            live.pop(row["id"], None)
        else:
            live[row["id"]] = {key: row[key] for key in ("id", "name", "path")}
            live[row["id"]].update(mark=mark, updated_at=_now())
        _write("verdicts.json", live)
        return get_verdicts()


def send_verdicts(ids: list[str]) -> dict[str, Any]:
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise ValueError("stage_ids must be a list of inventory ids")
    with _locked():
        packet = {"sent_at": _now(), "verdicts": _read("verdicts.json", {}), "stage_ids": ids}
        _write("verdicts-sent.json", packet)
        return get_verdicts()
