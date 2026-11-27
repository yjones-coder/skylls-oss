"""Comparison reads bodies and metadata without changing review state."""
import json
import os
import secrets
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from skylls import review, review_pages, stage, verdicts, watch
from skylls.app import _make_handler, _TOKEN_HEADER
from skylls.inventory import Root, build_inventory
from skylls.skill_metadata import skill_metadata


@pytest.fixture
def comparison_api(tmp_path, monkeypatch):
    for module in (review, stage, watch):
        monkeypatch.setattr(module, 'CACHE_DIR', tmp_path / 'cache')
    root = tmp_path / 'skills'
    for directory, text in [('left', 'Left instructions'), ('right', 'Right instructions')]:
        folder = root / directory / 'shared'
        folder.mkdir(parents=True)
        (folder / 'SKILL.md').write_text(f'---\nname: shared\ntested_date: 2026-10-21\n---\n{text}\n')
    rows = build_inventory([Root(root, 'agents', 'global')], include_plugins=False, include_configs=False)
    rows.sort(key=lambda row: row['path'])
    rows.append(dict(rows[0], id='agents:global:agent:helper', kind='agent'))
    token = secrets.token_urlsafe(24)
    server = ThreadingHTTPServer(('127.0.0.1', 0), _make_handler(lambda: rows, token, Path('/nonexistent')))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(query, authorised=True):
        headers = {_TOKEN_HEADER: token} if authorised else {}
        req = urllib.request.Request(f'http://127.0.0.1:{server.server_port}/api/' + query, headers=headers)
        return json.loads(urllib.request.urlopen(req).read())

    yield request, rows, tmp_path / 'cache'
    server.shutdown()
    server.server_close()
    thread.join()


def test_comparison_reads_current_bodies_without_writing_state(comparison_api):
    request, rows, cache = comparison_api
    left, right = rows[:2]
    review_pages.present_page([left['id'], right['id']])
    stage.set_view('diff', {'left': {'label': 'before', 'content': 'before'},
                            'right': {'label': 'after', 'content': 'after'}})
    verdicts.set_verdict(left, 'keep')
    before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in cache.iterdir()}
    files = [Path(row['path']) / 'SKILL.md' for row in rows[:2]]
    bodies = [path.read_text() for path in files]
    result = request(f"compare?left={left['id']}&right={right['id']}")
    assert [result[side]['content'] for side in ('left', 'right')] == bodies
    assert [result[side]['row']['id'] for side in ('left', 'right')] == [left['id'], right['id']]
    assert result['left']['row']['tested_date'] == '2026-10-21'
    assert result['left']['row']['file_mtime'] == datetime.fromtimestamp(files[0].stat().st_mtime, timezone.utc).isoformat()
    assert {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in cache.iterdir()} == before
    assert [path.read_text() for path in files] == bodies
    assert not review.is_reviewed(left['id'])
    files[0].write_text('---\nname: shared\ntested_date: "2026-11-01"\n---\nUpdated instructions\n')
    updated = request(f"compare?left={left['id']}&right={right['id']}")
    assert 'Updated instructions' in updated['left']['content']
    assert updated['left']['row']['tested_date'] == '2026-11-01'


def test_comparison_missing_file_keeps_row_and_other_body(comparison_api):
    request, rows, _ = comparison_api
    left, right = rows[:2]
    (Path(left['path']) / 'SKILL.md').unlink()
    result = request(f"compare?left={left['id']}&right={right['id']}")
    assert result['left']['row']['id'] == left['id']
    assert result['left']['row']['file_mtime'] is None
    assert result['left']['read_error']
    assert result['left']['content'] == ''
    assert 'Right instructions' in result['right']['content']


@pytest.mark.parametrize('query,status', [
    ('compare', 400), ('compare?left=a', 400), ('compare?left=a&right=a', 400),
    ('compare?left=a&left=b&right=c', 400),
    ('compare?left=/etc/passwd&right=agents:global:skill:left/shared', 404),
    ('compare?left=agents:global:agent:helper&right=agents:global:skill:left/shared', 400),
])
def test_comparison_rejects_invalid_ids(comparison_api, query, status):
    request, _, cache = comparison_api
    with pytest.raises(urllib.error.HTTPError) as error:
        request(query)
    assert error.value.code == status
    assert not cache.exists()


def test_comparison_requires_token(comparison_api):
    request, rows, _ = comparison_api
    with pytest.raises(urllib.error.HTTPError) as error:
        request(f"compare?left={rows[0]['id']}&right={rows[1]['id']}", authorised=False)
    assert error.value.code == 401


def test_inventory_siblings_and_skill_header_have_file_dates(comparison_api):
    request, rows, _ = comparison_api
    review_pages.present_page([rows[0]['id']])
    page_row = request('review-pages')['pages'][0]['rows'][0]
    assert page_row['file_mtime'] == rows[0]['file_mtime']
    assert page_row['tested_date'] == '2026-10-21'
    assert page_row['siblings'][0]['file_mtime'] == rows[1]['file_mtime']
    assert page_row['siblings'][0]['tested_date'] == '2026-10-21'
    assert request('open?id=' + rows[0]['id'])['row']['file_mtime'] == rows[0]['file_mtime']


def test_file_time_is_skill_mtime_even_with_invalid_frontmatter(tmp_path):
    folder = tmp_path / 'skill'
    folder.mkdir()
    path = folder / 'SKILL.md'
    path.write_text('---\nname: [broken\n---\nBody\n')
    timestamp = 1_730_000_000
    os.utime(path, (timestamp, timestamp))
    os.utime(folder, (timestamp + 3600, timestamp + 3600))
    rows = build_inventory([Root(tmp_path, 'agents', 'global')], include_plugins=False, include_configs=False)
    assert rows[0]['parse_error']
    assert rows[0]['file_mtime'] == datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
    assert rows[0]['tested_date'] is None
    path.unlink()
    assert skill_metadata(folder) == {'file_mtime': None, 'tested_date': None}
