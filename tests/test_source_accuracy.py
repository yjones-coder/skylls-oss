"""Source-versioned evidence exercised at the shared HTTP/MCP boundary."""
import json
import os
import site
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from tests.test_workspace_api import api


def settled(api):
    for _ in range(300):
        result = api()
        if result['usage_refresh']['status'] in ('ready', 'failed'):
            return result
        time.sleep(.01)
    raise AssertionError('refresh did not settle')


def claude_call(uid, *, parent=None, stamp=None, kind='assistant'):
    return {'type': kind, 'uuid': 'message-' + uid, 'parentUuid': parent,
            'sessionId': 'fixture-session', 'timestamp': stamp or datetime.now(timezone.utc).isoformat(),
            'message': {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': uid,
                'name': 'Skill', 'input': {'skill': 'tdd'}}]}}


def completion(uid, *, failed=False):
    return {'type': 'user', 'sessionId': 'fixture-session', 'message': {'role': 'user',
        'content': [{'type': 'tool_result', 'tool_use_id': uid, 'is_error': failed, 'content': 'RAW-MESSAGE-SENTINEL'}]}}


def write_history(home, records):
    path = home / '.claude/projects/fixture/session.jsonl'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(json.dumps(record) for record in records) + '\n')
    return path


def test_native_claude_completion_and_origin_controls_public_counts(api, tmp_path, monkeypatch):
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    stamp = datetime.now(timezone.utc).isoformat()
    human = {'type': 'user', 'uuid': 'human-command', 'sessionId': 'fixture-session',
        'timestamp': stamp, 'origin': {'kind': 'human'},
        'message': {'role': 'user', 'content': '<command-name>/tdd</command-name>'}}
    machine = {**human, 'uuid': 'machine-command', 'origin': {'kind': 'task-notification'}, 'isMeta': True}
    records = [human, claude_call('human', parent='human-command', stamp=stamp), completion('human'),
               claude_call('agent', stamp=stamp), completion('agent'),
               machine, claude_call('machine', parent='machine-command', stamp=stamp), completion('machine'),
               claude_call('unknown', kind='unqualified', stamp=stamp), completion('unknown'),
               claude_call('failed', stamp=stamp), completion('failed', failed=True),
               claude_call('pending', stamp=stamp),
               {**human, 'uuid': 'builtin', 'message': {'content': '<command-name>/help</command-name>'}}]
    write_history(home, records)
    api(command={'action': 'usage.configure', 'enabled': True})
    first = settled(api)
    assert first['rows'][0]['usage']['name_only'] == {'human': 1, 'agent': 1, 'unknown': 2, 'last_used': stamp}
    assert next(item for item in first['coverage'] if item['source'] == 'claude')['status'] == 'Partial'
    assert 'RAW-MESSAGE-SENTINEL' not in json.dumps(first)
    api(command={'action': 'usage.refresh'})
    assert settled(api)['rows'][0]['usage']['name_only'] == first['rows'][0]['usage']['name_only']


def test_hermes_main_loads_use_native_occurrence_and_real_relative_paths(tmp_path, monkeypatch):
    import sqlite3
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    from skylls.app import _make_handler
    from skylls.inventory import build_inventory
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    skill = home / '.hermes/skills/category/tdd'
    skill.mkdir(parents=True)
    (skill / 'SKILL.md').write_text('---\nname: tdd\ndescription: Test first\n---\n# Fixture')
    database = home / '.hermes/state.db'
    stamp = datetime.now(timezone.utc).timestamp()
    with sqlite3.connect(database) as conn:
        conn.execute('CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, tool_name TEXT, tool_call_id TEXT, tool_calls TEXT, timestamp REAL, tool_call_uid TEXT, message_uid TEXT, tool_call_uids TEXT)')
        # Qualified schema32 structural projection; provider ID repeats but native
        # occurrence UIDs distinguish these separate activations.
        result = {'success': True, 'name': 'tdd', 'skill_dir': str(skill), 'path': 'category/tdd/SKILL.md', 'content': 'RAW-MESSAGE-SENTINEL'}
        for index, uid, file_path in [(1, 'native-one', None), (2, 'native-two', None), (3, 'support', 'references/SKILL.md')]:
            args = {'name': 'category/tdd', **({'file_path': file_path} if file_path else {})}
            calls = [{'id': 'provider-reused', 'function': {'name': 'skill_view', 'arguments': json.dumps(args)}}]
            conn.execute('INSERT INTO messages (id,session_id,role,content,tool_name,tool_call_id,tool_calls,timestamp,tool_call_uid,message_uid) VALUES (?,?,?,?,?,?,?,?,?,?)', (index*2, 's', 'assistant', None, None, None, json.dumps(calls), stamp, uid, 'assistant-'+uid))
            conn.execute('INSERT INTO messages (id,session_id,role,content,tool_name,tool_call_id,tool_calls,timestamp,tool_call_uid,message_uid) VALUES (?,?,?,?,?,?,?,?,?,?)', (index*2+1, 's', 'tool', json.dumps(result), 'skill_view', 'provider-reused', None, stamp, uid, 'result-'+uid))
            conn.execute('UPDATE messages SET tool_call_uid=NULL, tool_call_uids=? WHERE id=?', (json.dumps({'provider-reused': uid}), index*2))
        # A random tool result with the same JSON is not a native skill load.
        conn.execute('INSERT INTO messages (id,session_id,role,content,tool_name,tool_call_id,tool_calls,timestamp,tool_call_uid,message_uid) VALUES (?,?,?,?,?,?,?,?,?,?)', (20, 's', 'tool', json.dumps(result), 'terminal', 'other', None, stamp, 'unrelated', 'unrelated'))
        # Missing native call correlation retains a proven skill_view load Unknown.
        conn.execute('INSERT INTO messages (id,session_id,role,content,tool_name,tool_call_id,tool_calls,timestamp,tool_call_uid,message_uid) VALUES (?,?,?,?,?,?,?,?,?,?)', (21, 's', 'tool', json.dumps(result), 'skill_view', 'orphan', None, stamp, 'orphan', 'orphan'))
    server = ThreadingHTTPServer(('127.0.0.1', 0), _make_handler(build_inventory, 'fixture-token', tmp_path))
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    def request(path='/api/workspace', command=None):
        req = urllib.request.Request(f'http://127.0.0.1:{server.server_address[1]}{path}', headers={'X-Skylls-Token': 'fixture-token', 'Content-Type': 'application/json'}, data=json.dumps(command).encode() if command else None)
        with urllib.request.urlopen(req) as response:
            return json.load(response)
    try:
        request(command={'action': 'usage.configure', 'enabled': True})
        first = settled(request)
        row = next(row for row in first['rows'] if row['source'] == 'hermes')
        assert row['usage']['agent'] == 2
        assert row['usage']['unknown'] == 1
        assert row['usage']['human'] == 0
        assert row['usage']['coverage'] == 'Partial'
        assert row['usage']['name_only']['unknown'] == 0
        assert 'RAW-MESSAGE-SENTINEL' not in json.dumps(first)
        request(command={'action': 'usage.refresh'})
        again = next(row for row in settled(request)['rows'] if row['source'] == 'hermes')
        assert again['usage'] == row['usage']
        with sqlite3.connect(database) as conn:
            conn.execute("UPDATE messages SET content=? WHERE tool_call_uid='native-one' AND role='tool'", (json.dumps({'success': False, 'error': 'Failed load'}),))
        request(command={'action': 'usage.refresh'})
        corrected = next(row for row in settled(request)['rows'] if row['source'] == 'hermes')
        assert corrected['usage']['agent'] == 1 and corrected['usage']['unknown'] == 1
    finally:
        server.shutdown(); server.server_close(); thread.join()


def test_qualified_human_skill_body_without_tool_call_counts_once(api, tmp_path, monkeypatch):
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    stamp = datetime.now(timezone.utc).isoformat()
    command = {'type': 'user', 'uuid': 'direct-skill', 'sessionId': 'fixture-session',
        'timestamp': stamp, 'origin': {'kind': 'human'}, 'version': '2.1.318',
        'message': {'role': 'user', 'content': '<command-name>/tdd</command-name>\nBase directory for this skill: /recorded/tdd\nRAW-MESSAGE-SENTINEL'}}
    history = write_history(home, [command])
    api(command={'action': 'usage.configure', 'enabled': True})
    assert settled(api)['rows'][0]['usage']['name_only']['human'] == 1
    history.write_text(history.read_text() + '\n'.join(json.dumps(record) for record in [claude_call('later-call', parent='direct-skill', stamp=stamp), completion('later-call')]) + '\n')
    api(command={'action': 'usage.refresh'})
    usage = settled(api)['rows'][0]['usage']['name_only']
    assert usage['human'] == 1 and usage['agent'] == 0


def test_recorded_history_refines_hook_time_and_exact_native_failure(api, tmp_path, monkeypatch):
    from skylls import hook
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    api(command={'action': 'usage.configure', 'enabled': True})
    settled(api)
    hook._handle({'hook_event_name': 'PostToolUse', 'tool_name': 'Skill', 'tool_input': {'skill': 'tdd'}, 'session_id': 'fixture-session', 'tool_use_id': 'call', 'timestamp': '2026-11-06T12:00:00Z'})
    history = write_history(home, [claude_call('call', stamp='2025-01-01T00:00:00Z'), completion('call')])
    api(command={'action': 'usage.refresh'})
    data = settled(api)
    assert data['rows'][0]['usage']['name_only']['last_used'] == '2025-01-01T00:00:00+00:00'
    assert api('/api/workspace?period=7')['rows'][0]['usage']['name_only']['agent'] == 0
    history.write_text('\n'.join(json.dumps(record) for record in [claude_call('call'), completion('call', failed=True)]) + '\n')
    api(command={'action': 'usage.refresh'})
    assert settled(api)['rows'][0]['usage']['name_only']['agent'] == 0


def test_old_unqualified_index_is_preserved_but_cannot_claim_proven_usage(api, tmp_path, monkeypatch):
    import sqlite3
    from skylls.workspace import library_dir
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    write_history(home, [{'type': 'future-schema', 'message': {'content': 'RAW-MESSAGE-SENTINEL'}}])
    directory = library_dir()
    directory.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(directory / 'invocations.db') as conn:
        conn.execute('CREATE TABLE events (source TEXT, event_id TEXT, name TEXT, path TEXT, fingerprint TEXT, initiator TEXT, ts TEXT, PRIMARY KEY(source,event_id))')
        conn.execute('INSERT INTO events VALUES (?,?,?,?,?,?,?)', ('claude', 'old-guessed', 'tdd', None, None, 'human', '2026-11-06T12:00:00Z'))
    api(command={'action': 'usage.configure', 'enabled': True})
    data = settled(api)
    assert data['rows'][0]['usage']['name_only']['human'] == 0
    assert any('unqualified usage evidence' in warning for warning in data['warnings'])
    assert next(item for item in data['coverage'] if item['source'] == 'claude')['status'] == 'Partial'


def test_periods_and_source_coverage_agree_over_real_http_and_stdio_mcp(api, tmp_path, monkeypatch):
    dependency_site = site.getusersitepackages()
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    skill = home / '.claude/skills/tdd'
    skill.mkdir(parents=True)
    (skill / 'SKILL.md').write_text('---\nname: tdd\ndescription: Source fixture\n---\n# Fixture')
    recent = claude_call('recent')
    old = claude_call('old', stamp='2025-01-01T00:00:00Z')
    ambiguous = claude_call('naive', stamp='2026-11-06T12:00:00')
    write_history(home, [recent, completion('recent'), old, completion('old'), ambiguous, completion('naive')])
    api(command={'action': 'usage.configure', 'enabled': True})
    settled(api)
    expected = {period: api('/api/workspace?period=' + period) for period in ('all', '7', '30', '90')}
    assert expected['all']['rows'][0]['usage']['name_only']['agent'] == 2
    assert expected['7']['rows'][0]['usage']['name_only']['agent'] == 1
    script = '''
import anyio, json, os, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
async def main():
    params = StdioServerParameters(command=sys.executable, args=['-m', 'skylls.cli', 'mcp'], env=dict(os.environ))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            snapshots = {}
            for period in ('all','7','30','90'):
                result = await session.call_tool('get_workspace', {'period': period})
                assert not result.isError
                snapshots[period] = result.structuredContent or json.loads(result.content[0].text)
            print(json.dumps(snapshots))
anyio.run(main)
'''
    result = subprocess.run([sys.executable, '-c', script], text=True, capture_output=True, check=True,
        timeout=30, cwd=tmp_path, env={**os.environ, 'PYTHONPATH':
        str(Path(__file__).resolve().parents[1]) + os.pathsep + dependency_site})
    snapshots = json.loads(result.stdout)
    for period, data in snapshots.items():
        row = next(row for row in data['rows'] if row['name'] == 'tdd')
        assert row['usage']['name_only'] == expected[period]['rows'][0]['usage']['name_only']
        assert data['coverage'] == expected[period]['coverage']
    assert 'RAW-MESSAGE-SENTINEL' not in result.stdout + result.stderr
