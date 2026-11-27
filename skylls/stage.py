"""Cross-process stage channel.

The agent's ``present(view)`` runs in the ``skylls mcp`` (stdio) process; the
browser runs in the ``skylls`` HTTP process. They're separate processes, so the
"currently presented view" is shared through one small file in the private library directory
and the browser polls ``GET /api/stage``. Ponytail: a file + polling, no
websocket / IPC.

The stored view is the *agent-presented* slot (``source: "agent"``). Live file
diffs (``source: "file_event"``, from the watch layer, #09) and user tabs
(browser-local) are combined with this by the browser, which resolves
precedence file_event > agent > user.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from skylls.logger import get_logger

_log = get_logger("stage")

# Monkeypatchable in tests to keep the stage file hermetic. None means library_dir().
CACHE_DIR = None

# The fixed menu — a parameterized set, never arbitrary HTML (that escape hatch
# stays behind a flag, unbuilt, per the design). ``merge_review`` is the #07
# verdict cockpit, produced by stage_merge (not the generic present() menu).
VIEW_KINDS = ("skill_card", "table", "subgraph", "diff", "merge_review", "update_review")


def _cache() -> Path:
    from skylls.statedir import location
    return location(CACHE_DIR)


def _stage_path() -> Path:
    return _cache() / "stage.json"


def set_view(kind: str, payload: dict[str, Any], source: str = "agent") -> dict[str, Any]:
    if kind not in VIEW_KINDS:
        raise ValueError(f"unknown view {kind!r}; pick one of {VIEW_KINDS}")
    view = {"kind": kind, "source": source, "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "payload": payload}
    from skylls.statedir import write_text
    write_text(_stage_path(), json.dumps(view))
    _log.info("stage view set", kind=kind, source=source)
    return view


def get_view() -> dict[str, Any] | None:
    try:
        from skylls.statedir import read_text
        return json.loads(read_text(_stage_path()))
    except (OSError, json.JSONDecodeError):
        return None


def clear_view() -> None:
    _stage_path().unlink(missing_ok=True)


if __name__ == "__main__":  # ponytail: self-check
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        CACHE_DIR = Path(td) / ".skylls_cache"  # noqa: F811 - self-check override
        assert get_view() is None
        v = set_view("skill_card", {"row": {"id": "x"}, "content": "hi"})
        assert v["kind"] == "skill_card" and v["source"] == "agent"
        assert get_view()["payload"]["content"] == "hi"
        try:
            set_view("arbitrary_html", {})
            raise AssertionError("should reject off-menu view")
        except ValueError:
            pass
        clear_view()
        assert get_view() is None
        print("stage.py self-check OK (set/get, off-menu rejected, clear)")
