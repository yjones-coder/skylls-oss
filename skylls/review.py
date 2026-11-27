"""New-skill living-pool state (#09).

The pool is living — Hermes auto-creates skills — so *new / unreviewed* is a
first-class state, like unread email. "Reviewed" is an **explicit act** (opening
a skill's card, or an agent reporting on it), never an automatic side effect of a
re-scan. This layer sits alongside #02's baseline ``new`` finding; here the
distinction is review, not first-seen.

Also assigns **provenance by location** (deterministic, no guessing): a skill
under ``.hermes/`` is Hermes-made; under ``.skylls/`` is skylls-made; anything
else has unknown origin and stays ``new``.
"""
from __future__ import annotations

import json
from pathlib import Path

from skylls.logger import get_logger

_log = get_logger("review")

CACHE_DIR = None  # monkeypatchable in tests


def _cache() -> Path:
    from skylls.statedir import location
    return location(CACHE_DIR)


def _reviewed_path() -> Path:
    return _cache() / "reviewed.json"


def _safe_reviewed_text() -> str:
    from skylls.statedir import read_text
    return read_text(_reviewed_path())


def _load() -> set[str]:
    try:
        return set(json.loads(_safe_reviewed_text()))
    except (OSError, json.JSONDecodeError):
        return set()


def is_reviewed(row_id: str) -> bool:
    return row_id in _load()


def mark_reviewed(row_id: str) -> None:
    reviewed = _load()
    if row_id in reviewed:
        return
    reviewed.add(row_id)
    from skylls.statedir import write_text
    write_text(_reviewed_path(), json.dumps(sorted(reviewed)))
    _log.info("marked reviewed", id=row_id)


def provenance(path: Path) -> str:
    """Deterministic origin by location. Anything else unknown → ``new``."""
    parts = set(Path(path).parts)
    if ".hermes" in parts:
        return "hermes"
    if ".skylls" in parts:
        return "skylls"
    if ".grok" in parts:
        return "grok"
    if ".agents" in parts:
        return "agents"
    return "new"


if __name__ == "__main__":  # ponytail: self-check
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        CACHE_DIR = Path(td) / ".skylls_cache"  # noqa: F811 - self-check override
        assert is_reviewed("a") is False
        mark_reviewed("a")
        assert is_reviewed("a") is True and is_reviewed("b") is False
        print("review.py self-check OK")
