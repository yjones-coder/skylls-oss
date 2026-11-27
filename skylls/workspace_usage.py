"""Evidence-based local usage index. Raw messages never leave these collectors."""
from __future__ import annotations

from skylls import safefs

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

SOURCES = ('claude', 'codex', 'hermes', 'grok')


def _connection(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(directory / 'invocations.db', timeout=15)
    conn.execute('''CREATE TABLE IF NOT EXISTS events (
        source TEXT NOT NULL, event_id TEXT NOT NULL, name TEXT NOT NULL,
        path TEXT, fingerprint TEXT, initiator TEXT NOT NULL, ts TEXT NOT NULL,
        PRIMARY KEY(source,event_id))''')
    conn.execute('CREATE TABLE IF NOT EXISTS collector_metadata (key TEXT PRIMARY KEY, value TEXT)')
    if not conn.execute("SELECT 1 FROM collector_metadata WHERE key='qualified-v2'").fetchone():
        # Previous collectors guessed successful activations/origin. Preserve
        # their derived records separately until native evidence revalidates them.
        conn.execute('CREATE TABLE IF NOT EXISTS legacy_unqualified_events AS SELECT * FROM events WHERE 0')
        conn.execute('INSERT INTO legacy_unqualified_events SELECT * FROM events')
        conn.execute('DELETE FROM events')
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='aliases'").fetchone():
            conn.execute('CREATE TABLE IF NOT EXISTS legacy_unqualified_aliases AS SELECT * FROM aliases WHERE 0')
            conn.execute('INSERT INTO legacy_unqualified_aliases SELECT * FROM aliases')
            conn.execute('DELETE FROM aliases')
        conn.execute("INSERT INTO collector_metadata VALUES ('qualified-v2','1')")
    conn.execute('CREATE TABLE IF NOT EXISTS rejected_events (source TEXT, event_id TEXT, PRIMARY KEY(source,event_id))')
    return conn


def ingest_event(directory: Path, event, *, job=None, recorded=False) -> bool:
    """Write one qualified native event under the shared opt-in lock.

    An optional eighth field identifies a correlated command. Its standalone
    observation is replaced by the proven call without counting it twice.
    """
    from skylls.workspace import Workspace
    with Workspace(directory=directory).transaction() as state:
        if not state['usage_enabled'] or job is not None and state['usage_refresh'].get('job_id') != job:
            return False
        values = tuple(event[:7])
        if len(values) != 7 or not values[1] or not values[2] or not _time(values[6]):
            return False
        with _connection(directory) as conn:
            if conn.execute('SELECT 1 FROM rejected_events WHERE source=? AND event_id=?', values[:2]).fetchone():
                return False
            values = (*values[:6], _time(values[6]))
            conn.execute('CREATE TABLE IF NOT EXISTS aliases (source TEXT, alias TEXT, event_id TEXT, PRIMARY KEY(source,alias))')
            canonical = conn.execute('SELECT event_id FROM aliases WHERE source=? AND alias=?', values[:2]).fetchone()
            if canonical:
                return False
            correlation = event[7] if len(event) > 7 else None
            if correlation and correlation != values[1]:
                conn.execute('DELETE FROM events WHERE source=? AND event_id=?', (values[0], correlation))
                conn.execute('INSERT OR REPLACE INTO aliases VALUES (?,?,?)', (values[0], correlation, values[1]))
            # A qualified history observation may refine an unknown live origin.
            conn.execute("""INSERT INTO events VALUES (?,?,?,?,?,?,?)
                ON CONFLICT(source,event_id) DO UPDATE SET
                initiator=CASE WHEN ? THEN excluded.initiator WHEN events.initiator='unknown' THEN excluded.initiator ELSE events.initiator END,
                ts=CASE WHEN ? THEN excluded.ts ELSE events.ts END,
                path=CASE WHEN ? THEN excluded.path ELSE events.path END,
                fingerprint=CASE WHEN ? THEN excluded.fingerprint ELSE events.fingerprint END""", (*values, recorded, recorded, recorded, recorded))
            return True


def reject_event(directory: Path, source: str, event_id: str, *, job=None):
    """Invalidate only an exact native call with a qualified failure record."""
    from skylls.workspace import Workspace
    with Workspace(directory=directory).transaction() as state:
        if not state['usage_enabled'] or job is not None and state['usage_refresh'].get('job_id') != job:
            return
        with _connection(directory) as conn:
            conn.execute('INSERT OR IGNORE INTO rejected_events VALUES (?,?)', (source, event_id))
            conn.execute('DELETE FROM events WHERE source=? AND event_id=?', (source, event_id))


def _time(value) -> str | None:
    try:
        if isinstance(value, (int, float)):
            dt = datetime.fromtimestamp(value / 1000 if value > 100_000_000_000 else value, timezone.utc)
        else:
            dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if dt.tzinfo is None:
            return None
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


class IncompleteSource(ValueError):
    """Known activations were retained, but the source cannot establish zero."""


def _blocks(record):
    message = record.get('message')
    content = message.get('content') if isinstance(message, dict) else None
    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []


def _command(record):
    message = record.get('message')
    if not isinstance(message, dict):
        return None
    content = message.get('content')
    text = content if isinstance(content, str) else '\n'.join(block.get('text', '') for block in _blocks(record) if block.get('type') == 'text' and isinstance(block.get('text'), str))
    match = re.search(r'^<command-name>\s*/([^<\s]+)\s*</command-name>', text.strip())
    return match.group(1) if match else None


def _human_command(record):
    origin = record.get('origin')
    excluded = ('isMeta', 'isSidechain', 'sourceToolUseID', 'sourceToolAssistantUUID',
                'turnCompanion', 'toolUseResult', 'isCompactSummary', 'textNotTyped',
                'handedOff', 'queueSkipAttachments', 'queueTranscriptOnly')
    return record.get('type') == 'user' and isinstance(origin, dict) and origin.get('kind') == 'human' and not any(record.get(key) for key in excluded)


def claude_events(path: Path, *, rejected=None):
    """Qualified native Skill completions; source role alone never proves origin.

    A native parent chain connects an explicit command to its load. Unrelated
    same-named commands, malformed source and incomplete calls cannot prove use.
    """
    records, incomplete = [], False
    try:
        stream_text = safefs.read_text(path, errors='replace')
    except safefs.SafeFSError:
        return
    for line in stream_text.splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except (ValueError, UnicodeError):
                incomplete = True
                continue
            if not isinstance(obj, dict) or not isinstance(obj.get('message'), dict):
                incomplete = True
                continue
            records.append(obj)
    if not records:
        raise IncompleteSource('No qualified Claude history records')
    # Native records carry the writer version. Other variants are usable only
    # as partial evidence, never as a complete empty history.
    incomplete |= any(record.get('version') != '2.1.318' for record in records)
    by_uuid = {record['uuid']: record for record in records if isinstance(record.get('uuid'), str)}
    outcomes = {}
    for record in records:
        session = record.get('sessionId') or record.get('session_id') or path.stem
        for block in _blocks(record):
            if block.get('type') == 'tool_result' and isinstance(block.get('tool_use_id'), str):
                key = (session, block['tool_use_id'])
                # An explicit failure wins over an inconsistent success replay.
                outcomes[key] = outcomes.get(key, False) or bool(block.get('is_error'))
    for record in records:
        session = record.get('sessionId') or record.get('session_id') or path.stem
        content = record['message'].get('content')
        # The source's loaded-skill body distinguishes an eligible direct skill
        # invocation from bare slash requests and built-in command scaffolding.
        if _human_command(record) and _command(record) and isinstance(content, str) and re.search(r'^Base directory for this skill: /[^\n]+$', content, re.M):
            stamp = _time(record.get('timestamp'))
            if isinstance(record.get('uuid'), str) and stamp:
                yield ('claude', f'{session}:command:{record["uuid"]}', _command(record), None, None, 'human', stamp)
        for block in _blocks(record):
            if block.get('type') != 'tool_use' or block.get('name') != 'Skill':
                continue
            args = block.get('input')
            name = args.get('skill') if isinstance(args, dict) else None
            uid, stamp = block.get('id'), _time(record.get('timestamp'))
            if not isinstance(name, str) or not name or not isinstance(uid, str) or not stamp:
                incomplete = True
                continue
            native_id = f'{session}:{uid}'
            if (session, uid) not in outcomes:
                incomplete = True
                continue
            if outcomes[(session, uid)]:
                if rejected:
                    rejected('claude', native_id)
                continue
            message = record['message']
            native_model_call = record.get('type') == 'assistant' and message.get('role') == 'assistant' and isinstance(record.get('uuid'), str) and not record.get('isMeta') and not record.get('isVirtual')
            caller, correlation = 'agent' if native_model_call else 'unknown', None
            parent, seen = record.get('parentUuid'), set()
            while isinstance(parent, str) and parent not in seen and parent in by_uuid:
                seen.add(parent)
                ancestor = by_uuid[parent]
                if (ancestor.get('sessionId') or ancestor.get('session_id') or path.stem) != session:
                    break
                if _command(ancestor) == name:
                    if _human_command(ancestor):
                        caller = 'human'
                        correlation = f'{session}:command:{ancestor["uuid"]}'
                    else:
                        caller = 'unknown'
                    break
                # A different native user turn ends command correlation.
                if ancestor.get('type') == 'user' and not any(block.get('type') == 'tool_result' for block in _blocks(ancestor)):
                    break
                parent = ancestor.get('parentUuid')
            if caller == 'unknown':
                incomplete = True
            yield ('claude', native_id, name, None, None, caller, stamp, correlation)
    if incomplete:
        raise IncompleteSource('Claude source coverage is incomplete or unqualified')


def hermes_events(path: Path, *, rejected=None):
    """Native skill_view main loads from source-qualified SQLite message records.

    The returned path is root-relative, not necessarily literal SKILL.md. Native
    occurrence UIDs distinguish provider IDs reused by later model turns.
    """
    conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    incomplete, available, calls = False, False, {}
    try:
        columns = {row[1] for row in conn.execute('PRAGMA table_info(messages)')}
        if not {'id', 'session_id', 'role', 'content', 'timestamp', 'tool_name'} <= columns:
            raise IncompleteSource('Unsupported Hermes message schema')
        for item in conn.execute('SELECT * FROM messages ORDER BY id'):
            row = dict(item)
            session = row['session_id']
            if row['role'] == 'user':
                # Explicit commands persist as rendered text without trustworthy
                # actor/call provenance. Do not classify their prose as Human.
                calls = {key: value for key, value in calls.items() if key[0] != session}
                continue
            if row['role'] == 'assistant':
                try:
                    native_calls = json.loads(row.get('tool_calls') or '[]')
                    uids = json.loads(row.get('tool_call_uids') or '{}')
                except (ValueError, TypeError):
                    incomplete = True
                    continue
                if not isinstance(native_calls, list) or not isinstance(uids, dict):
                    incomplete = True
                    continue
                for call in native_calls:
                    if not isinstance(call, dict) or not isinstance(call.get('function'), dict):
                        incomplete = True
                        continue
                    function = call['function']
                    try:
                        arguments = json.loads(function.get('arguments') or '{}')
                    except (ValueError, TypeError):
                        incomplete = True
                        continue
                    if not isinstance(arguments, dict) or not isinstance(call.get('id'), str):
                        incomplete = True
                        continue
                    uid = uids.get(call['id']) or row.get('tool_call_uid')
                    calls[(session, call['id'])] = (function.get('name'), arguments, uid)
                continue
            if row['role'] != 'tool':
                continue
            native = calls.get((session, row.get('tool_call_id')))
            tool_name = row.get('tool_name') or (native[0] if native else None)
            if tool_name != 'skill_view':
                continue
            if native and (native[0] != 'skill_view' or native[1].get('file_path')):
                continue
            try:
                result = json.loads(row['content'] or '')
            except (ValueError, TypeError):
                incomplete = True
                continue
            if not isinstance(result, dict):
                incomplete = True
                continue
            if result.get('success') is False or result.get('error'):
                if rejected and row.get('tool_call_uid'):
                    rejected('hermes', str(row['tool_call_uid']))
                continue
            if result.get('success') is not True:
                incomplete = True
                continue
            directory, relative = result.get('skill_dir'), result.get('path')
            if not isinstance(directory, str) or not Path(directory).is_absolute() or not isinstance(relative, str):
                incomplete = True
                continue
            parts = Path(relative).parts
            if '..' in parts or Path(relative).is_absolute() or not parts or parts[-1] != 'SKILL.md' or len(parts) > 1 and parts[-2] != Path(directory).name:
                continue
            name, stamp = result.get('name'), _time(row['timestamp'])
            if not isinstance(name, str) or not name or not stamp:
                incomplete = True
                continue
            uid = row.get('tool_call_uid') or row.get('message_uid')
            if not uid:
                # Numeric row IDs are local to a database. Qualify their scope;
                # never use a reusable provider tool_call_id as event identity.
                uid = f'{hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:16]}:{session}:row:{row["id"]}'
                incomplete = True
            caller = 'agent' if native and native[2] and native[2] == row.get('tool_call_uid') else 'unknown'
            incomplete |= caller == 'unknown'
            available = True
            yield ('hermes', str(uid), name, directory, None, caller, stamp)
        # The qualified upstream schema lacks an actor-proof contract for
        # rendered slash/automatic preloads. Main-load coverage stays Partial.
        if incomplete or available:
            raise IncompleteSource('Hermes explicit-command coverage is incomplete')
    finally:
        conn.close()


def unqualified_evidence(directory: Path) -> bool:
    db = directory / 'invocations.db'
    if not db.exists():
        return False
    with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'collector_metadata' not in tables:
            return 'events' in tables and bool(conn.execute('SELECT 1 FROM events LIMIT 1').fetchone())
        return 'legacy_unqualified_events' in tables and bool(conn.execute('SELECT 1 FROM legacy_unqualified_events LIMIT 1').fetchone())


def refresh(directory: Path, home: Path | None = None, *, progress=None, job=None) -> dict[str, str]:
    from skylls.workspace import Workspace
    with Workspace(directory=directory).transaction() as state:
        if not state['usage_enabled'] or job is not None and state['usage_refresh'].get('job_id') != job:
            return {}
        if (directory / 'invocations.db').exists():
            with _connection(directory):
                pass
    home = home or Path.home()
    status = {}
    for source, paths, parser in (
        ('claude', sorted(safefs.iter_files(home / '.claude/projects', suffix='.jsonl')), claude_events),
        ('hermes', [home / '.hermes/state.db'], hermes_events),
    ):
        failures = 0
        available = False
        incomplete = False
        for path in paths:
            if not safefs.is_file(path):
                continue
            try:
                options = {'rejected': lambda source, uid: reject_event(directory, source, uid, job=job)}
                for event in parser(path, **options):
                    available = True
                    ingest_event(directory, event, job=job, recorded=True)
                available = True
            except IncompleteSource:
                incomplete = True
            except (OSError, ValueError, sqlite3.Error):
                failures += 1
        status[source] = 'Partial' if failures or incomplete or source == 'hermes' and available else 'Available' if available else 'Unavailable'
        if progress:
            progress(source, status[source], failures > 0)
    return status


def usage_projection(usage):
    """Project one visible evidence scope for display and live-set decisions."""
    coverage = usage.get('source_coverage', usage['coverage'])
    location = [usage.get(key) for key in ('human', 'agent', 'unknown')]
    location_known = all(isinstance(value, (int, float)) for value in location)
    location_total = sum(value or 0 for value in location)
    name = usage.get('name_only') or {}
    name_total = sum(name.get(key, 0) for key in ('human', 'agent', 'unknown'))
    enabled = coverage != 'Disabled'
    name_fallback = enabled and usage.get('evidence_scope') != 'location' and (not location_known or location_total == 0 and usage['coverage'] == 'Name-only history') and name_total > 0
    numeric_location = enabled and usage.get('evidence_scope') != 'name-only' and location_known and (location_total > 0 or coverage == 'Available')
    counts = name if name_fallback else usage if numeric_location else {}
    return {
        **{key: counts.get(key) for key in ('human', 'agent', 'unknown')},
        'total': name_total if name_fallback else location_total if numeric_location else None,
        'scope': 'name-only' if name_fallback else 'location' if numeric_location else 'unavailable',
        'complete': coverage == 'Available' and (name_fallback or numeric_location and name_total == 0),
        'last_used': counts.get('last_used'),
    }


def summary(directory: Path, rows: list[dict], enabled: bool, period: str, coverage: dict) -> tuple[dict, list]:
    if period not in ('all', '7', '30', '90'):
        raise ValueError('period must be all, 7, 30, or 90')
    details = {
        'claude': 'Structured skill calls; name-only events are kept separate from location counts.',
        'hermes': 'Successful main skill loads where structured records are available. Unproven origin stays Unknown.',
        'codex': 'No reliable activation record is available. File reads are not counted.',
        'grok': 'No reliable activation record is available. Current resolution cannot prove historical use.',
    }
    sources = [{'source': source, 'status': 'Disabled' if not enabled else coverage.get(source, 'Unavailable'), 'detail': details[source]} for source in SOURCES]
    events = []
    known_locations, unlocated_names = set(), set()
    db = directory / 'invocations.db'
    if enabled and db.exists():
        with sqlite3.connect(f'file:{db}?mode=ro', uri=True) as conn:
            conn.row_factory = sqlite3.Row
            if not conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='events'").fetchone():
                return summary(directory, rows, False, period, coverage)
            known_locations = {tuple(item) for item in conn.execute('SELECT DISTINCT source,path FROM events WHERE path IS NOT NULL')}
            unlocated_names = {tuple(item) for item in conn.execute('SELECT DISTINCT source,name FROM events WHERE path IS NULL')}
            if period == 'all':
                events = [dict(item) for item in conn.execute('SELECT * FROM events')]
            else:
                cutoff = (datetime.now(timezone.utc) - timedelta(days=int(period))).isoformat()
                events = [dict(item) for item in conn.execute('SELECT * FROM events WHERE ts>=?', (cutoff,))]
    result = {}
    for row in rows:
        status = next((item['status'] for item in sources if item['source'] == row['source']), 'Unavailable')
        records = [event for event in events if event['source'] == row['source'] and event['path'] == row['path']]
        name_only = [event for event in events if event['source'] == row['source'] and event['name'] == row['name'] and not event['path']]
        def counts(items):
            return {**{key: sum(event['initiator'] == key for event in items) for key in ('human', 'agent', 'unknown')}, 'last_used': max((event['ts'] for event in items), default=None)}
        result[row['id']] = {**(counts(records) if status == 'Available' or records else {'human': None, 'agent': None, 'unknown': None, 'last_used': None}),
                             'coverage': status, 'source_coverage': status, 'attribution': 'Location counts only. Historical versions are unknown unless explicitly recorded.',
                             'name_only': counts(name_only)}
        # Evidence scope survives period selection. Today's location cannot be
        # assigned to old unlocated events, nor can name history replace a proven path.
        name_scope = (row['source'], row['name']) in unlocated_names and (row['source'], row['path']) not in known_locations
        result[row['id']]['evidence_scope'] = 'name-only' if name_scope else 'location'
        if name_scope:
            result[row['id']].update(human=None, agent=None, unknown=None, coverage='Name-only history')
    return result, sources
