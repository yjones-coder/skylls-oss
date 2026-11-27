"""The browser's polling routes must not repeat expensive pool scans."""
from pathlib import Path
from unittest.mock import Mock

from skylls import stage, watch
from skylls.app import _make_handler


def request(handler_type, path):
    handler = object.__new__(handler_type)
    handler.path = path
    handler.headers = {'X-Skylls-Token': 'test'}
    output = []
    handler._send_json = lambda value, status=200: output.append((status, value))
    handler.do_GET()
    return output[0]


def test_poll_cycle_reuses_inventory_across_routes(tmp_path, monkeypatch):
    monkeypatch.setattr(stage, 'CACHE_DIR', tmp_path)
    monkeypatch.setattr(watch, 'scan', lambda rows: {'added': [], 'modified': [], 'deleted': []})
    stage.set_view('table', {'rows': []})
    inventory = Mock(return_value=[])
    handler_type = _make_handler(inventory, 'test', tmp_path)
    for path in ('/api/inventory', '/api/stage', '/api/watch', '/api/inventory'):
        assert request(handler_type, path)[0] == 200
    assert inventory.call_count == 1


import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from skylls import findings, review, usage
from skylls.companion_data import CompanionData
from skylls.inventory import Root, build_inventory


@pytest.fixture
def pool(tmp_path, monkeypatch):
    for module in (findings, review, usage):
        monkeypatch.setattr(module, 'CACHE_DIR', tmp_path / 'cache')
    clock = [100.0]
    monkeypatch.setattr('skylls.companion_data.time.monotonic', lambda: clock[0])
    root = tmp_path / 'skills'
    root.mkdir()

    def add(name):
        directory = root / name
        directory.mkdir()
        (directory / 'SKILL.md').write_text(f'---\nname: {name}\ndescription: d\n---\nBody\n')
        return directory / 'SKILL.md'

    path = add('alpha')
    findings._save_state({'baseline_ids': ['claude:global:skill:alpha']})
    provider = Mock(side_effect=lambda: build_inventory([Root(root, 'claude', 'global')], include_plugins=False, include_configs=False))
    builder = Mock(side_effect=findings.build_findings)
    data = CompanionData(provider, builder)
    return data, provider, builder, path, add, clock


def test_known_file_changes_refresh_without_waiting_for_discovery(pool):
    data, provider, _, path, _, _ = pool
    assert data.inventory()[0]['tags'] == []
    path.write_text('---\nname: alpha\ndescription: changed\ntags: [automatt]\n---\nBody\n')
    assert data.inventory()[0]['tags'] == ['automatt']
    assert data.inventory()[0]['description'] == 'changed'
    assert provider.call_count == 2


def test_discovery_picks_up_new_rows_and_removes_missing_rows(pool):
    data, _, _, path, add, clock = pool
    assert len(data.inventory()) == 1
    add('beta')
    assert len(data.inventory()) == 1
    clock[0] += 3
    assert len(data.inventory()) == 2
    # Rename only this synthetic fixture to model an externally removed file.
    path.rename(path.with_suffix('.disabled'))
    assert [r['name'] for r in data.inventory()] == ['beta']


def test_external_review_and_usage_changes_refresh_metadata(pool):
    data, _, _, _, _, _ = pool
    row = data.inventory()[0]
    assert not row['reviewed']
    review.mark_reviewed(row['id'])
    assert data.inventory()[0]['reviewed']
    usage.enable()
    usage.record_event(row['name'], 'session', 'test')
    assert data.inventory()[0]['usage_count'] == 1


def test_findings_reuse_rows_and_notice_dismissals_and_body_edits(pool):
    data, provider, builder, path, _, _ = pool
    data.findings()
    data.findings()
    assert provider.call_count == builder.call_count == 1
    findings.set_finding_state('example', 'dismissed', 'owner decision')
    data.findings()
    assert builder.call_count == 2
    assert provider.call_count == 1
    path.write_text(path.read_text() + 'Changed body\n')
    data.findings()
    assert builder.call_count == 3
    assert provider.call_count == 2


def test_findings_have_bounded_freshness_for_upstream_checks(pool):
    data, _, builder, _, _, clock = pool
    data.findings()
    clock[0] += 10
    data.findings()
    assert builder.call_count == 2


def test_explicit_invalidation_refreshes_even_before_discovery(pool):
    data, provider, _, _, _, _ = pool
    data.inventory()
    data.invalidate()
    data.inventory()
    assert provider.call_count == 2


def test_concurrent_requests_share_one_inventory_build():
    started = threading.Event()
    release = threading.Event()

    def build():
        started.set()
        assert release.wait(2)
        return []

    provider = Mock(side_effect=build)
    data = CompanionData(provider, lambda rows: [])
    with ThreadPoolExecutor(max_workers=6) as executor:
        requests = [executor.submit(data.inventory) for _ in range(6)]
        assert started.wait(2)
        release.set()
        assert all(request.result(timeout=2) == [] for request in requests)
    assert provider.call_count == 1


def test_findings_build_does_not_block_stage_inventory(pool):
    data, _, _, _, _, _ = pool
    started = threading.Event()
    release = threading.Event()

    def findings_builder(rows):
        started.set()
        assert release.wait(2)
        return []

    data._findings_provider = findings_builder
    with ThreadPoolExecutor(max_workers=2) as executor:
        pending = executor.submit(data.findings)
        assert started.wait(2)
        inventory = executor.submit(data.inventory)
        try:
            assert len(inventory.result(timeout=0.5)) == 1
        finally:
            release.set()
        pending.result(timeout=2)


def test_inventory_is_seeded_from_startup_scan(pool):
    data, provider, _, _, _, _ = pool
    initial = data.inventory()
    seeded = CompanionData(provider, lambda rows: [], initial_rows=initial)
    assert seeded.inventory() == initial
    assert provider.call_count == 1


def test_dismissal_during_findings_build_is_visible_on_next_read(pool):
    data, _, _, _, _, _ = pool
    calls = []

    def builder(rows):
        state = findings._load_state().get('overrides', {}).get('example', {}).get('state', 'open')
        if not calls:
            findings.set_finding_state('example', 'dismissed')
        calls.append(1)
        return [{'state': state}]

    data._findings_provider = builder
    assert data.findings() == [{'state': 'open'}]
    assert data.findings() == [{'state': 'dismissed'}]


def test_http_card_and_watcher_do_not_load_mcp_runtime(tmp_path):
    import subprocess
    import sys
    script = '''
import sys
from pathlib import Path
from skylls import stage, watch, review
from skylls.app import _make_handler
root = Path(sys.argv[1])
stage.CACHE_DIR = watch.CACHE_DIR = review.CACHE_DIR = root / 'cache'
skill = root / 'skill'
skill.mkdir()
(skill / 'SKILL.md').write_text('---\\nname: skill\\n---\\nBody\\n')
row = {'id': 'skill', 'kind': 'skill', 'name': 'skill', 'source': 'claude', 'path': str(skill)}
handler_type = _make_handler(lambda: [row], 'test', root)
for route in ['/api/watch', '/api/open?id=skill']:
    handler = object.__new__(handler_type)
    handler.path = route
    handler.headers = {'X-Skylls-Token': 'test'}
    responses = []
    handler._send_json = lambda value, status=200: responses.append(status)
    handler.do_GET()
    assert responses == [200]
assert not any(name == 'mcp' or name.startswith('mcp.') for name in sys.modules)
'''
    subprocess.run([sys.executable, '-c', script, str(tmp_path)], check=True, capture_output=True)
