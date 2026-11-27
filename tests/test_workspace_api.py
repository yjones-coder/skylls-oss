"""Real HTTP contract checks for the new default workspace."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from skylls import stage
from skylls.app import _make_handler
from skylls.inventory import Root, build_inventory


def successful_history(record):
    """Sanitized Claude 2.1.318 native call and completion fixture."""
    record = {**record, 'uuid': record.get('uuid', 'fixture-message'), 'version': '2.1.318'}
    content = record.get('message', {}).get('content', [])
    results = [{'type': 'tool_result', 'tool_use_id': block['id'], 'content': 'Fixture skill loaded'}
               for block in content if block.get('type') == 'tool_use']
    return json.dumps(record) + '\n' + json.dumps({'type': 'user', 'version': '2.1.318', 'sessionId': record.get('sessionId'), 'message': {'role': 'user', 'content': results}})


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(stage, 'CACHE_DIR', tmp_path / 'legacy')
    root = tmp_path / 'skills'
    path = root / 'tdd'; path.mkdir(parents=True)
    (path / 'SKILL.md').write_text('---\nname: tdd\ndescription: Test first\n---\n# Test')
    provider = lambda: build_inventory([Root(root, 'claude', 'global')], include_plugins=False, include_configs=False)
    server = ThreadingHTTPServer(('127.0.0.1', 0), _make_handler(provider, 'fixture-token', tmp_path))
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    def request(path='/api/workspace', command=None, token=True):
        headers = {'Content-Type': 'application/json'}
        if token: headers['X-Skylls-Token'] = 'fixture-token'
        req = urllib.request.Request(f'http://127.0.0.1:{server.server_address[1]}{path}', headers=headers, data=json.dumps(command).encode() if command is not None else None)
        with urllib.request.urlopen(req) as response:
            return json.load(response)
    yield request
    server.shutdown(); server.server_close(); thread.join()


@pytest.mark.parametrize('path,command', [('/api/workspace', None), ('/api/workspace/detail?id=x', None), ('/api/workspace/file?id=x&file=SKILL.md', None), ('/api/workspace', {'action': 'set.save'})])
def test_all_new_routes_require_session_token(api, path, command):
    with pytest.raises(urllib.error.HTTPError) as error:
        api(path, command, token=False)
    assert error.value.code == 401


def test_manual_review_round_trip_and_conflicts(api):
    data = api(); row = data['rows'][0]
    data = api(command={'action': 'set.save', 'kind': 'fixed', 'name': 'Manual audit', 'ids': [row['id']]})
    review_set = data['sets'][0]
    api(command={'action': 'review.save', 'id': row['id'], 'fingerprint': row['fingerprint'], 'expected_revision': 0, 'review': {**row['review'], 'mark': 'keep', 'notes': 'Clear instructions'}})
    assert api()['rows'][0]['review']['notes'] == 'Clear instructions'
    assert api('/api/workspace/detail?id=' + row['id'])['content'].endswith('# Test')
    api(command={'action': 'set.save', 'id': review_set['id'], 'expected_revision': 1, 'name': 'Renamed'})
    with pytest.raises(urllib.error.HTTPError) as error:
        api(command={'action': 'set.save', 'id': review_set['id'], 'expected_revision': 1, 'name': 'Stale'})
    assert error.value.code == 409


def test_supporting_file_path_traversal_cannot_read_outside_skill(api):
    row = api()['rows'][0]
    with pytest.raises(urllib.error.HTTPError) as error:
        api('/api/workspace/file?id=' + row['id'] + '&file=../outside')
    assert error.value.code == 400


def test_review_metadata_changes_do_not_rebuild_pool_findings(api, monkeypatch):
    builds = []
    monkeypatch.setattr('skylls.app.build_findings', lambda *args, **kwargs: builds.append(True) or [])
    data = api(); row = data['rows'][0]
    assert len(builds) == 1
    api(command={'action': 'set.save', 'name': 'Fast review', 'kind': 'fixed', 'ids': [row['id']]})
    api(command={'action': 'review.save', 'id': row['id'], 'fingerprint': row['fingerprint'], 'expected_revision': 0, 'review': {**row['review'], 'mark': 'keep'}})
    assert len(builds) == 1


def test_one_usage_choice_shares_hook_history_and_refresh_with_other_processes(api, tmp_path, monkeypatch):
    import os
    import subprocess
    import sys
    import time
    from skylls import usage
    from skylls.workspace import library_dir

    import site
    dependencies = site.getusersitepackages()
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    skill = home / '.claude/skills/tdd'
    skill.mkdir(parents=True)
    (skill / 'SKILL.md').write_text('---\nname: tdd\ndescription: Test first\n---\n# Test')
    history = home / '.claude/projects/project/session.jsonl'
    history.parent.mkdir(parents=True)
    history.write_text(successful_history({'type': 'assistant', 'sessionId': 'session',
        'timestamp': '2026-11-06T12:00:00Z', 'message': {'role': 'assistant', 'content': [
        {'type': 'tool_use', 'name': 'Skill', 'id': 'call-one', 'input': {'skill': 'tdd'}}]}}) + '\n')
    assert api()['usage_enabled'] is False
    assert not (library_dir() / 'invocations.db').exists()
    api(command={'action': 'usage.configure', 'enabled': True})
    assert usage.is_enabled()
    payload = {'tool_name': 'Skill', 'tool_input': {'skill': 'tdd'},
        'tool_use_id': 'call-one', 'session_id': 'session', 'timestamp': '2026-11-06T12:00:00Z'}
    subprocess.run([sys.executable, '-m', 'skylls.hook'], input=json.dumps(payload), text=True,
        check=True, env={**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parents[1]) + os.pathsep + dependencies}, cwd=tmp_path)
    api(command={'action': 'usage.refresh'})
    for _ in range(200):
        data = api()
        if data['usage_refresh']['status'] != 'scanning':
            break
        time.sleep(.01)
    assert data['usage_refresh']['status'] == 'ready'
    assert data['usage_refresh']['last_success']
    counts = data['rows'][0]['usage']['name_only']
    assert counts['agent'] == 1 and counts['human'] == 0
    # Negotiate a real stdio MCP session in another cwd/process, not a direct
    # call to a decorated tool function.
    script = '''
import anyio, json, os, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
async def main():
    params = StdioServerParameters(command=sys.executable, args=['-m', 'skylls.cli', 'mcp'], env=dict(os.environ))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool('get_workspace', {'period': 'all'})
            assert not result.isError
            print(json.dumps(result.structuredContent or json.loads(result.content[0].text)))
anyio.run(main)
'''
    result = subprocess.run([sys.executable, '-c', script],
        text=True, capture_output=True, check=True, timeout=30, cwd=tmp_path,
        env={**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parents[1]) + os.pathsep + dependencies})
    mcp_data = json.loads(result.stdout)
    assert mcp_data['usage_enabled'] is True
    assert mcp_data['usage_refresh']['last_success']
    assert next(row for row in mcp_data['rows'] if row['name'] == 'tdd')['usage']['name_only'] == counts
    api(command={'action': 'usage.configure', 'enabled': False})
    assert not usage.is_enabled()
    assert (library_dir() / 'invocations.db').exists()


def test_disabling_during_refresh_stops_ingestion_and_concurrent_refresh_is_single_flight(api, tmp_path, monkeypatch):
    import time
    from skylls.workspace import library_dir
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    history = home / '.claude/projects/project/session.jsonl'
    history.parent.mkdir(parents=True)
    history.write_text(successful_history({'type': 'assistant', 'sessionId': 'one', 'timestamp': '2026-11-06T12:00:00Z',
        'message': {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': 'a', 'name': 'Skill', 'input': {'skill': 'tdd'}}]}}))
    entered, resume = threading.Event(), threading.Event()
    from skylls import safefs
    original = safefs.read_text
    def slow_history(path, *args, **kwargs):
        if Path(path) == history:
            entered.set()
            assert resume.wait(5)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(safefs, 'read_text', slow_history)
    try:
        first = api(command={'action': 'usage.configure', 'enabled': True})
        assert entered.wait(2)
        second = api(command={'action': 'usage.refresh'})
        assert first['usage_refresh']['job_id'] == second['usage_refresh']['job_id']
        api(command={'action': 'usage.configure', 'enabled': False})
    finally:
        resume.set()
    for _ in range(100):
        if api()['usage_refresh']['status'] == 'disabled':
            break
        time.sleep(.01)
    assert not (library_dir() / 'invocations.db').exists()
    assert api()['usage_enabled'] is False


def test_snapshot_does_not_report_settled_refresh_with_stale_coverage(tmp_path, monkeypatch):
    """If indexing finishes after the first read, coverage must come from the settled state."""
    import copy
    from skylls.workspace import Workspace

    directory = tmp_path / 'library'
    directory.mkdir()
    (directory / 'usage.lock').write_text('')
    workspace = Workspace(directory=directory, inventory_provider=lambda: [], findings_provider=lambda: [])
    with workspace.transaction() as state:
        state['usage_enabled'] = True
        state['usage_status'] = 'ready'
        state['coverage'] = {'claude': 'Partial', 'codex': 'Unavailable', 'hermes': 'Unavailable', 'grok': 'Unavailable'}
        state['usage_refresh'].update(status='ready', job_id='finished', error=None, last_success='2026-11-25T12:00:00+00:00')

    original = Workspace.read
    calls = {'n': 0}

    def spoof(self):
        state = original(self)
        calls['n'] += 1
        if calls['n'] == 1:
            stale = copy.deepcopy(state)
            stale['coverage'] = {}
            stale['usage_status'] = 'scanning'
            stale['usage_refresh'] = {**stale['usage_refresh'], 'status': 'scanning'}
            return stale
        return state

    monkeypatch.setattr(Workspace, 'read', spoof)
    snapshot = workspace.snapshot()
    claude = next(item for item in snapshot['coverage'] if item['source'] == 'claude')
    assert snapshot['usage_refresh']['status'] == 'ready'
    assert claude['status'] == 'Partial'


def test_usage_refresh_does_not_treat_a_finished_failure_as_interrupted(tmp_path):
    """A stale scanning snapshot must not mask a job that has already settled as failed."""
    import copy
    from skylls.workspace import Workspace

    directory = tmp_path / 'library'
    directory.mkdir()
    (directory / 'usage.lock').write_text('')
    workspace = Workspace(directory=directory, inventory_provider=lambda: [], findings_provider=lambda: [])
    with workspace.transaction() as state:
        state['usage_enabled'] = True
        state['usage_status'] = 'failed'
        state['usage_refresh'].update(
            status='failed',
            job_id='finished',
            error='Local usage indexing failed. Previous valid evidence is preserved; retry to continue.',
            last_success='2026-11-25T12:00:00+00:00',
        )
    stale = copy.deepcopy(workspace.read())
    stale['usage_status'] = 'scanning'
    stale['usage_refresh'] = {**stale['usage_refresh'], 'status': 'scanning'}
    result = workspace.usage_refresh(stale)
    assert result['status'] == 'failed'
    assert 'Interrupted' not in (result.get('error') or '')


def test_failed_refresh_keeps_last_success_and_retries_without_losing_counts(api, tmp_path, monkeypatch):
    import time
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    history = home / '.claude/projects/project/session.jsonl'
    history.parent.mkdir(parents=True)
    history.write_text(successful_history({'type': 'assistant', 'sessionId': 'one', 'timestamp': '2026-11-06T12:00:00Z',
        'message': {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': 'a', 'name': 'Skill', 'input': {'skill': 'tdd'}}]}}))
    def settled():
        for _ in range(200):
            data = api()
            if data['usage_refresh']['status'] != 'scanning':
                return data
            time.sleep(.01)
        raise AssertionError('Usage refresh did not settle')
    api(command={'action': 'usage.configure', 'enabled': True})
    first = settled()
    from skylls import safefs
    original = safefs.read_text
    def unreadable(path, *args, **kwargs):
        if Path(path) == history:
            raise OSError('RAW-SECRET-MUST-NOT-ESCAPE')
        return original(path, *args, **kwargs)
    monkeypatch.setattr(safefs, 'read_text', unreadable)
    api(command={'action': 'usage.refresh'})
    failed = settled()
    assert failed['usage_refresh']['status'] == 'failed'
    assert failed['usage_refresh']['last_success'] == first['usage_refresh']['last_success']
    assert failed['rows'][0]['usage']['name_only']['agent'] == 1
    assert 'RAW-SECRET' not in json.dumps(failed)
    monkeypatch.setattr(safefs, 'read_text', original)
    api(command={'action': 'usage.refresh'})
    assert settled()['usage_refresh']['status'] == 'ready'


def test_interrupted_refresh_is_visible_and_can_be_retried(api, tmp_path, monkeypatch):
    import os
    import site
    import subprocess
    import sys
    import time
    dependency_site = site.getusersitepackages()
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    history = home / '.claude/projects/project/session.jsonl'
    history.parent.mkdir(parents=True)
    history.write_text('{}\n')
    script = '''
from pathlib import Path
import time
from skylls import safefs
from skylls.workspace import Workspace
original = safefs.read_text
def held(path, *args, **kwargs):
    if Path(path).name == 'session.jsonl':
        print('reading-history', flush=True)
        time.sleep(60)
    return original(path, *args, **kwargs)
safefs.read_text = held
Workspace().command({'action': 'usage.configure', 'enabled': True})
time.sleep(60)
'''
    child = subprocess.Popen([sys.executable, '-u', '-c', script], stdout=subprocess.PIPE,
        text=True, cwd=tmp_path, env={**os.environ, 'PYTHONPATH':
        str(Path(__file__).resolve().parents[1]) + os.pathsep + dependency_site})
    try:
        assert child.stdout.readline().strip() == 'reading-history'
    finally:
        child.kill(); child.wait(timeout=5)
    interrupted = api()
    assert interrupted['usage_refresh']['status'] == 'interrupted'
    assert 'Retry' in interrupted['usage_refresh']['error']
    api(command={'action': 'usage.refresh'})
    for _ in range(200):
        current = api()
        if current['usage_refresh']['status'] != 'scanning':
            break
        time.sleep(.01)
    assert current['usage_refresh']['status'] == 'ready'


def test_unassociated_legacy_opt_in_stays_off_and_is_explained(api, tmp_path, monkeypatch):
    from skylls import usage
    legacy = tmp_path / 'old-project-cache'
    legacy.mkdir()
    marker = legacy / 'usage_opt_in'
    marker.write_text('2026-07-11T10:00:00')
    monkeypatch.setattr(usage, 'CACHE_DIR', legacy)
    result = api()
    assert result['usage_enabled'] is False
    assert any('previous usage opt-in' in warning.lower() for warning in result['warnings'])
    assert marker.read_text() == '2026-07-11T10:00:00'


def test_disable_then_reenable_cancels_old_job_and_refreshes_current_history(api, tmp_path, monkeypatch):
    import io
    import time
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    history = home / '.claude/projects/project/session.jsonl'
    history.parent.mkdir(parents=True)
    def event(call_id):
        return successful_history({'type': 'assistant', 'sessionId': 'session', 'timestamp': '2026-11-06T12:00:00Z',
            'message': {'role': 'assistant', 'content': [{'type': 'tool_use', 'id': call_id,
            'name': 'Skill', 'input': {'skill': 'tdd'}}]}})
    stale = event('cancelled-job')
    history.write_text(stale)
    entered, resume = threading.Event(), threading.Event()
    from skylls import safefs
    original = safefs.read_text
    def hold_first_read(path, *args, **kwargs):
        if Path(path) == history and not entered.is_set():
            entered.set()
            assert resume.wait(5)
            return stale
        return original(path, *args, **kwargs)
    monkeypatch.setattr(safefs, 'read_text', hold_first_read)
    try:
        api(command={'action': 'usage.configure', 'enabled': True})
        assert entered.wait(2)
        api(command={'action': 'usage.configure', 'enabled': False})
        api(command={'action': 'usage.configure', 'enabled': True})
        history.write_text(event('current-job'))
    finally:
        resume.set()
    for _ in range(200):
        current = api()
        if current['usage_refresh']['status'] == 'ready':
            break
        time.sleep(.01)
    assert current['usage_refresh']['status'] == 'ready'
    assert current['rows'][0]['usage']['name_only']['agent'] == 1


def test_invalid_hook_timestamp_is_not_replaced_by_current_time(api):
    from skylls import hook
    api(command={'action': 'usage.configure', 'enabled': True})
    hook._handle({'tool_name': 'Skill', 'tool_input': {'skill': 'tdd'},
        'session_id': 'session', 'tool_use_id': 'invalid', 'timestamp': 'not-a-time'})
    assert api()['rows'][0]['usage']['name_only']['unknown'] == 0


def test_legacy_aggregate_is_preserved_and_not_added_to_imported_history(api, tmp_path, monkeypatch):
    import time
    from skylls import usage
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setattr(usage, 'CACHE_DIR', tmp_path / 'old-cache')
    usage.enable()
    usage.record_event('tdd', 'old-session', 'demo', ts='2026-11-06T12:00:00Z')
    history = home / '.claude/projects/project/session.jsonl'
    history.parent.mkdir(parents=True)
    history.write_text(successful_history({'type': 'assistant', 'sessionId': 'session',
        'timestamp': '2026-11-06T12:00:00Z', 'message': {'role': 'assistant', 'content': [
        {'type': 'tool_use', 'id': 'native', 'name': 'Skill', 'input': {'skill': 'tdd'}}]}}))
    api(command={'action': 'usage.refresh'})
    for _ in range(200):
        data = api()
        if data['usage_refresh']['status'] != 'scanning':
            break
        time.sleep(.01)
    assert data['rows'][0]['usage']['name_only']['agent'] == 1
    assert usage.usage_counts() == {'tdd': 1}
    assert (usage.CACHE_DIR / 'usage.db').is_file()
    assert any('legacy aggregate' in warning.lower() for warning in data['warnings'])
