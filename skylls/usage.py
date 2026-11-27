"""Usage mining: the observed signal — which skills actually fired.

Two writers, one derived index, strict privacy tiers:

  Tier 1 (raw): ``mine_transcripts`` reads ``~/.claude/projects/**/*.jsonl`` and
    the ``record_event`` path (called by the PostToolUse hook). Only these touch
    raw data, and they extract nothing but ``(skill, ts, session, project)``.
  Tier 2 (derived): the ``usage_events`` table in the private library ``usage.db`` is
    the *only* thing exposed further out — ``usage_counts`` / ``usage_for`` read
    only it. This is what the ``get_usage`` MCP tool and the browser see.
  Tier 3: skylls makes zero outbound calls.

Opt-in and default-off: ``mine_transcripts`` is a no-op until ``enable()`` is
called (a marker file), so a fresh run mines nothing.
"""
from __future__ import annotations

from skylls import safefs

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from skylls.logger import get_logger

_log = get_logger("usage")

# Monkeypatchable in tests to keep the derived DB + opt-in marker hermetic.
CACHE_DIR = None

_CREATE = """
CREATE TABLE IF NOT EXISTS usage_events (
    skill   TEXT NOT NULL,
    ts      TEXT NOT NULL,
    session TEXT NOT NULL,
    project TEXT NOT NULL,
    UNIQUE(skill, ts, session)   -- idempotent re-mining of append-only transcripts
);
"""


def _cache() -> Path:
    from skylls.statedir import location
    return location(CACHE_DIR)


def _db_path() -> Path:
    return _cache() / "usage.db"


def _opt_in_marker() -> Path:
    return _cache() / "usage_opt_in"


def _connect() -> sqlite3.Connection:
    from skylls.statedir import state_dir
    path = state_dir(CACHE_DIR) / "usage.db"
    if path.is_symlink():
        path.unlink()
    conn = sqlite3.connect(path)
    conn.execute(_CREATE)
    return conn


# --- opt-in (default off) ---

def is_enabled() -> bool:
    from skylls.workspace import Workspace
    return Workspace().read()['usage_enabled']


def enable() -> None:
    from skylls.workspace import Workspace
    with Workspace().transaction() as state:
        state['usage_enabled'] = True
    _log.info("usage mining enabled")


def disable() -> None:
    from skylls.workspace import Workspace
    Workspace().command({'action': 'usage.configure', 'enabled': False})
    _log.info("usage mining disabled")


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


# --- tier 1: record raw firings into the derived index ---

def record_event(skill: str, session: str, project: str, ts: str | None = None) -> None:
    """Record one skill firing. Used by both the live hook and the miner.

    No-op unless mining is opted in (default off)."""
    if not is_enabled() or not skill:
        return
    with _connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO usage_events (skill, ts, session, project) VALUES (?,?,?,?)",
            (skill, ts or _now_iso(), session or "unknown", project or ""),
        )
        conn.commit()


def _iter_firings(fp: Path):
    """Yield (skill, ts, session, project) for each Skill tool_use in a transcript.

    Extracts only the tuple — never message text (privacy tier 1)."""
    try:
        text = safefs.read_text(fp, errors="replace")
        for line in text.splitlines():
                try:
                    obj = json.loads(line)
                except (ValueError, json.JSONDecodeError):
                    continue
                msg = obj.get("message")
                if not isinstance(msg, dict):
                    continue
                content = msg.get("content")
                if not isinstance(content, list):
                    continue
                for b in content:
                    if not (isinstance(b, dict) and b.get("type") == "tool_use"
                            and b.get("name") == "Skill"):
                        continue
                    skill = (b.get("input") or {}).get("skill")
                    if not skill:
                        continue
                    session = obj.get("sessionId") or obj.get("session_id") or "unknown"
                    project = Path(obj.get("cwd") or "").name
                    yield skill, obj.get("timestamp") or "", session, project
    except OSError:
        return


def mine_transcripts(projects_root: Path | None = None) -> int:
    """Parse local transcripts into the derived index. Returns rows recorded.

    Default-off: returns 0 without touching anything unless opted in."""
    if not is_enabled():
        return 0
    root = projects_root or (Path.home() / ".claude" / "projects")
    if not root.exists():
        return 0
    n = 0
    with _connect() as conn:
        for fp in safefs.iter_files(root, suffix=".jsonl"):
            for skill, ts, session, project in _iter_firings(fp):
                cur = conn.execute(
                    "INSERT OR IGNORE INTO usage_events (skill, ts, session, project) VALUES (?,?,?,?)",
                    (skill, ts, session, project),
                )
                n += cur.rowcount
        conn.commit()
    _log.info("mined transcripts", root=str(root), recorded=n)
    return n


# --- tier 2: derived aggregates (the only thing that leaves the process) ---

def usage_counts() -> dict[str, int]:
    """{skill_name: firing_count} over the derived index."""
    from skylls.workspace import library_dir
    db = library_dir() / 'invocations.db'
    if db.exists():
        with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as conn:
            if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='events'").fetchone():
                return dict(conn.execute('SELECT name,COUNT(*) FROM events GROUP BY name'))
    if not _db_path().exists():
        return {}
    with _connect() as conn:
        rows = conn.execute(
            "SELECT skill, COUNT(*) FROM usage_events GROUP BY skill"
        ).fetchall()
    return {skill: n for skill, n in rows}


def usage_for(skill: str) -> dict[str, object]:
    """Per-skill aggregates; shared session count includes only proven Claude IDs.

    Other native sources may lack session attribution, so this remains a known
    session lower bound rather than fabricating one session per event.
    """
    from skylls.workspace import library_dir
    db = library_dir() / 'invocations.db'
    if db.exists():
        with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as conn:
            if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='events'").fetchone():
                row = conn.execute("SELECT COUNT(*),COUNT(DISTINCT CASE WHEN source='claude' AND instr(event_id,':')>0 THEN substr(event_id,1,instr(event_id,':')-1) END),MAX(ts) FROM events WHERE name=?", (skill,)).fetchone()
                return {'count': row[0], 'sessions': row[1], 'last_used': row[2]}
    if not _db_path().exists():
        return {"count": 0, "sessions": 0, "last_used": None}
    with _connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT session), MAX(ts) FROM usage_events WHERE skill=?",
            (skill,),
        ).fetchone()
    return {"count": row[0], "sessions": row[1], "last_used": row[2]}


if __name__ == "__main__":  # ponytail: self-check on a synthetic transcript
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        CACHE_DIR = Path(td) / ".skylls_cache"  # noqa: F811 - self-check override
        proj = Path(td) / "projects" / "demo"
        proj.mkdir(parents=True)
        firing = {
            "type": "assistant", "sessionId": "s1", "cwd": str(proj), "timestamp": "2026-07-11T10:00:00Z",
            "message": {"content": [{"type": "tool_use", "name": "Skill", "input": {"skill": "tdd"}}]},
        }
        (proj / "t.jsonl").write_text(json.dumps(firing) + "\n")

        assert not is_enabled(), "default must be off"
        assert mine_transcripts(Path(td) / "projects") == 0, "off → no mining"

        enable()
        assert mine_transcripts(Path(td) / "projects") == 1, "one firing mined"
        assert mine_transcripts(Path(td) / "projects") == 0, "re-mine is idempotent"
        assert usage_counts() == {"tdd": 1}, usage_counts()

        record_event("tdd", "s2", "demo")  # live hook path, different session
        assert usage_counts()["tdd"] == 2
        assert usage_for("tdd")["sessions"] == 2
        print("usage.py self-check OK (default-off, mine, idempotent, live record, aggregates)")
