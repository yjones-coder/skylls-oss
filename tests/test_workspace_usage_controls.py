"""Usage evidence controls through authenticated HTTP, using the UI case table."""
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from skylls.app import _make_handler
from skylls.inventory import Root, build_inventory
from skylls.workspace import Workspace, library_dir
from skylls.workspace_usage import ingest_event

CASES = json.loads((Path(__file__).parent / 'fixtures/usage-cases.json').read_text())


@pytest.mark.parametrize('case', CASES, ids=lambda item: item['name'])
def test_usage_live_set_membership_uses_displayed_scope_and_complete_zero(case, tmp_path):
    path = tmp_path / 'skills' / case['name']
    path.mkdir(parents=True)
    (path / 'SKILL.md').write_text('---\nname: ' + case['name'] + '\ndescription: Fixture\n---\n# Fixture')
    provider = lambda: build_inventory([Root(path.parent, 'claude', 'global')], include_plugins=False, include_configs=False)
    workspace = Workspace(provider)
    # Construct a persisted source fixture. Only public HTTP results are asserted.
    with workspace.transaction() as state:
        state['usage_enabled'] = True
        state['coverage'] = {'claude': case['usage'].get('source_coverage', case['usage']['coverage'])}
    usage = case['usage']
    for bucket, location in [(usage, str(path)), (usage['name_only'], None)]:
        for origin in ('human', 'agent', 'unknown'):
            for number in range(bucket[origin] or 0):
                ingest_event(library_dir(), ('claude', f'{location}:{origin}:{number}', case['name'], location, None, origin,
                    bucket['last_used'] or '2026-10-01T12:00:00+00:00'))
    if case['name'] == 'empty-unattributed':
        ingest_event(library_dir(), ('claude', 'old-name', case['name'], None, None, 'human', '2000-01-01T12:00:00+00:00'))
    if usage['coverage'] == 'Disabled':
        with workspace.transaction() as state:
            state['usage_enabled'] = False
    server = ThreadingHTTPServer(('127.0.0.1', 0), _make_handler(provider, 'fixture-token', tmp_path))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    def request(command=None, period=None):
        period = period or ('7' if case['name'] == 'empty-unattributed' else 'all')
        req = urllib.request.Request(f'http://127.0.0.1:{server.server_address[1]}/api/workspace?period={period}',
            data=json.dumps(command).encode() if command else None,
            headers={'X-Skylls-Token': 'fixture-token', 'Content-Type': 'application/json'})
        with urllib.request.urlopen(req) as response:
            return json.load(response)
    try:
        data = request()
        row = data['rows'][0]
        for rule in ('used', 'unused', 'unavailable'):
            data = request({'action': 'set.save', 'name': rule, 'kind': 'live', 'rules': {'usage': [rule]}})
            review_set = next(item for item in data['sets'] if item['name'] == rule)
            assert review_set['ids'] == ([row['id']] if case['expected'][rule] else [])
        if case['name'] == 'name-only':
            # A narrower empty period cannot assign historical name evidence to a location.
            data = request({'action': 'set.save', 'name': 'recent-unused', 'kind': 'live', 'rules': {'usage': ['unused']}}, '7')
            assert next(item for item in data['sets'] if item['name'] == 'recent-unused')['ids'] == []
            assert data['rows'][0]['usage']['human'] is None
        # Pinned locations and exclusions retain owner membership choices.
        review_set = data['sets'][-1]
        data = request({'action': 'set.members', 'id': review_set['id'], 'expected_revision': review_set['revision'],
            'operation': 'add', 'ids': [row['id']]})
        review_set = next(item for item in data['sets'] if item['id'] == review_set['id'])
        assert review_set['ids'] == [row['id']]
        data = request({'action': 'set.members', 'id': review_set['id'], 'expected_revision': review_set['revision'],
            'operation': 'remove', 'ids': [row['id']]})
        assert next(item for item in data['sets'] if item['id'] == review_set['id'])['ids'] == []
    finally:
        server.shutdown(); server.server_close(); thread.join()
